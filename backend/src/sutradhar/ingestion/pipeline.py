"""Multimodal Input & Context Processing Pipeline sitting before Google ADK Planning."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from google.adk.models.llm_request import LlmRequest
from google.genai import types

from sutradhar.gateway.client import CentralLLMGateway
from sutradhar.ingestion.parsers import (
    inspect_database_connection,
    inspect_image_bytes,
    parse_csv_bytes,
    parse_docx_bytes,
    parse_excel_bytes,
    parse_json_bytes,
    parse_parquet_bytes,
    parse_pdf_bytes,
    parse_pptx_bytes,
    parse_xls_bytes,
)
from sutradhar.models import (
    AgentRole,
    ClarificationQuestion,
    IngestedResource,
    ProjectRecord,
    ResourceCategory,
    UnifiedProjectContext,
)
from sutradhar.security.armor import redact_secrets

_HINGLISH_MARKERS = {
    "mera",
    "meri",
    "mere",
    "hai",
    "hain",
    "chahiye",
    "banao",
    "banana",
    "karo",
    "karke",
    "yeh",
    "ye",
    "jaisa",
    "liye",
    "use",
    "mujhe",
    "apna",
}

_INTENT_KEYWORDS: list[tuple[ResourceCategory, tuple[str, ...]]] = [
    (
        ResourceCategory.SPREADSHEET_DATABASE,
        ("inventory", "database", "db", "customer", "stock", "records", "table", "catalog"),
    ),
    (
        ResourceCategory.ML_DATASET,
        ("forecast", "forecasting", "predict", "prediction", "ml", "machine learning", "train", "model"),
    ),
    (
        ResourceCategory.UI_REFERENCE,
        ("ui", "frontend", "design", "layout", "screenshot", "wireframe", "jaisa", "look like"),
    ),
    (
        ResourceCategory.PRD_SPEC,
        ("prd", "requirement", "requirements", "specification", "spec", "project reference"),
    ),
]


@dataclass
class RawUploadInput:
    filename: str
    content: bytes
    mime_type: str = "application/octet-stream"
    user_description: str | None = None


@dataclass
class RawDatabaseInput:
    engine: str
    connection_string: str
    description: str | None = None


def detect_languages(text: str) -> list[str]:
    langs: list[str] = []
    if re.search(r"[\u0900-\u097F]", text):
        langs.append("hi")
    tokens = {tok.lower() for tok in re.findall(r"[a-zA-Z]+", text)}
    if tokens & _HINGLISH_MARKERS:
        langs.append("hinglish")
    if tokens - _HINGLISH_MARKERS:
        langs.append("en")
    return langs or ["en"]


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", Path(name).name)
    return cleaned or "upload.bin"


class MultimodalInputPipeline:
    """Ingests, classifies, analyzes, clarifies (HITL), and prepares UnifiedProjectContext."""

    def __init__(
        self,
        gateway: CentralLLMGateway,
        documentai_processor: str | None = None,
        gcp_region: str = "us",
    ) -> None:
        self.gateway = gateway
        self.documentai_processor = documentai_processor
        self.gcp_region = gcp_region

    async def process_inputs(
        self,
        *,
        project: ProjectRecord,
        workspace_dir: Path,
        uploads: list[RawUploadInput],
        databases: list[RawDatabaseInput],
    ) -> tuple[list[IngestedResource], list[ClarificationQuestion], UnifiedProjectContext | None]:
        uploads_dir = (workspace_dir / ".sutradhar_uploads").resolve()
        uploads_dir.mkdir(parents=True, exist_ok=True)

        resources: list[IngestedResource] = []
        clarifications: list[ClarificationQuestion] = []

        combined_user_text = project.prompt

        # 1. Process uploaded files
        for item in uploads:
            res, question = await self._process_single_upload(
                project_id=project.id,
                uploads_dir=uploads_dir,
                item=item,
                project_prompt=combined_user_text,
            )
            resources.append(res)
            if question is not None:
                clarifications.append(question)

        # 2. Process external database connections (read-only + credential-redacted)
        for db_in in databases:
            profile = inspect_database_connection(db_in.engine, db_in.connection_string)
            desc = redact_secrets(db_in.description or "")
            needs_confirm = len(profile.tables) == 0
            res = IngestedResource(
                filename=f"{profile.engine}_connection",
                mime_type="application/x-database-connection",
                storage_ref=profile.display_target,
                user_description=desc or None,
                detected_category=ResourceCategory.DATABASE_CONNECTION,
                confirmed_category=None if needs_confirm else ResourceCategory.DATABASE_CONNECTION,
                confidence=0.65 if needs_confirm else 0.95,
                extracted_summary=profile.notes or "",
                database_profile=profile,
                needs_clarification=needs_confirm,
                clarification_reason=(
                    "External database requires explicit read-only table scope & authorization confirmation."
                    if needs_confirm
                    else None
                ),
            )
            resources.append(res)
            if needs_confirm:
                clarifications.append(
                    ClarificationQuestion(
                        resource_id=res.resource_id,
                        question=(
                            f"Confirm authorized scope for {profile.engine} connection "
                            f"({profile.display_target}). Which tables/operations should Sutradhar use?"
                        ),
                        uncertainty_reason=res.clarification_reason or "Database scope unclear.",
                        suggested_options=[
                            "Use read-only access for schema & reporting",
                            "Use as primary application database (requires write approval)",
                            "Exclude this database connection",
                        ],
                    )
                )

        if clarifications:
            return resources, clarifications, None

        ctx = await self.build_unified_context(project, resources, clarifications)
        return resources, clarifications, ctx

    async def _process_single_upload(
        self,
        *,
        project_id: str,
        uploads_dir: Path,
        item: RawUploadInput,
        project_prompt: str,
    ) -> tuple[IngestedResource, ClarificationQuestion | None]:
        safe_name = _safe_filename(item.filename)
        ext = Path(safe_name).suffix.lower()

        res = IngestedResource(
            filename=safe_name,
            mime_type=item.mime_type,
            size_bytes=len(item.content),
            storage_ref="",
            user_description=item.user_description,
        )
        target_path = (uploads_dir / f"{res.resource_id}_{safe_name}").resolve()
        target_path.write_bytes(item.content)
        res.storage_ref = f".sutradhar_uploads/{target_path.name}"

        context_hint = f"{project_prompt} {item.user_description or ''}".lower()

        # Images / UI references
        if ext in (".png", ".jpg", ".jpeg", ".webp"):
            meta = inspect_image_bytes(item.content)
            ui_analysis = await self._analyze_ui_image(
                project_id=project_id,
                image_bytes=item.content,
                mime_type=item.mime_type if item.mime_type.startswith("image/") else f"image/{ext.lstrip('.')}",
                user_hint=item.user_description or project_prompt,
                meta=meta,
            )
            res.detected_category = ResourceCategory.UI_REFERENCE
            res.confirmed_category = ResourceCategory.UI_REFERENCE
            res.confidence = 0.92
            res.ui_analysis = ui_analysis
            res.extracted_summary = f"UI reference image ({meta['width']}x{meta['height']} {meta['format']}): {ui_analysis[:240]}"
            return res, None

        # Excel / CSV / JSON / Parquet Datasets
        if ext in (".xlsx", ".xlsm", ".xls", ".csv", ".json", ".parquet"):
            if ext in (".xlsx", ".xlsm"):
                profile = parse_excel_bytes(item.content)
            elif ext == ".xls":
                profile = parse_xls_bytes(item.content)
            elif ext == ".parquet":
                profile = parse_parquet_bytes(item.content)
            elif ext == ".csv":
                profile = parse_csv_bytes(item.content)
            else:
                profile, preview_txt = parse_json_bytes(item.content)
                res.extracted_text_preview = preview_txt

            res.dataset_profile = profile
            sheet_summaries = [
                f"{s.sheet_name} ({s.row_count} rows, cols={s.columns[:8]})"
                for s in profile.sheets
            ]
            res.extracted_summary = "; ".join(sheet_summaries) or f"{profile.format} dataset"

            # Infer purpose from BOTH spreadsheet columns AND user's description
            cols_text = " ".join(c.lower() for s in profile.sheets for c in s.columns)
            category, confidence, reason, options = self._classify_dataset(
                filename=safe_name,
                context_hint=context_hint,
                cols_text=cols_text,
                profile=profile,
            )
            res.detected_category = category
            res.confidence = confidence

            if confidence < 0.75 or (len(profile.sheets) > 1 and not profile.cross_sheet_relationships):
                res.needs_clarification = True
                res.clarification_reason = reason
                q_text = (
                    f"Analyzed '{safe_name}' ({res.extracted_summary}). "
                    f"{reason} What does this file represent?"
                )
                return res, ClarificationQuestion(
                    resource_id=res.resource_id,
                    question=q_text,
                    uncertainty_reason=reason,
                    suggested_options=options,
                )

            res.confirmed_category = category
            return res, None

        # PDF
        if ext == ".pdf":
            text, warnings = parse_pdf_bytes(
                item.content,
                documentai_processor=self.documentai_processor,
                gcp_region=self.gcp_region,
            )
            res.extracted_text_preview = text[:1500]
            if not text:
                res.detected_category = ResourceCategory.DOCUMENT
                res.confidence = 0.35
                res.needs_clarification = True
                res.clarification_reason = "; ".join(warnings)
                res.extracted_summary = res.clarification_reason
                return res, ClarificationQuestion(
                    resource_id=res.resource_id,
                    question=(
                        f"Could not extract embedded text from '{safe_name}' (likely scanned PDF). "
                        "Please describe what this document contains or upload a searchable PDF/DOCX."
                    ),
                    uncertainty_reason=res.clarification_reason,
                    suggested_options=[
                        "It is the Product Requirements Document (PRD)",
                        "It contains UI/wireframe specifications",
                        "Skip this file and proceed with text instructions",
                    ],
                )
            cat = (
                ResourceCategory.PRD_SPEC
                if any(k in context_hint or k in text.lower() for k in ("requirement", "prd", "user story", "acceptance"))
                else ResourceCategory.DOCUMENT
            )
            res.detected_category = cat
            res.confirmed_category = cat
            res.confidence = 0.88
            res.extracted_summary = f"PDF extracted ({len(text)} chars): {text[:240]}"
            return res, None

        # Word (DOCX)
        if ext in (".docx", ".doc"):
            text = parse_docx_bytes(item.content) if ext == ".docx" else ""
            res.extracted_text_preview = text[:1500]
            cat = (
                ResourceCategory.PRD_SPEC
                if any(k in context_hint or k in text.lower() for k in ("requirement", "prd", "feature", "scope"))
                else ResourceCategory.DOCUMENT
            )
            res.detected_category = cat
            res.confirmed_category = cat
            res.confidence = 0.88 if text else 0.6
            res.extracted_summary = f"Document extracted ({len(text)} chars): {text[:240]}"
            if not text:
                res.needs_clarification = True
                res.clarification_reason = "Legacy .doc or empty document could not be parsed."
                return res, ClarificationQuestion(
                    resource_id=res.resource_id,
                    question=f"Could not extract text from '{safe_name}'. What does this document contain?",
                    uncertainty_reason=res.clarification_reason,
                    suggested_options=[
                        "Product Requirements Document (PRD)",
                        "Reference notes (describe in reply)",
                    ],
                )
            return res, None

        # PowerPoint (PPTX)
        if ext in (".pptx", ".ppt"):
            text = parse_pptx_bytes(item.content) if ext == ".pptx" else ""
            res.extracted_text_preview = text[:1500]
            res.detected_category = ResourceCategory.PRESENTATION
            res.confirmed_category = ResourceCategory.PRESENTATION
            res.confidence = 0.86 if text else 0.55
            res.extracted_summary = f"Presentation slides extracted ({len(text)} chars): {text[:240]}"
            return res, None

        # Plaintext / Markdown
        if ext in (".txt", ".md"):
            text = item.content.decode("utf-8", errors="replace")[:12000]
            res.extracted_text_preview = text[:1500]
            res.detected_category = ResourceCategory.PRD_SPEC if "requirement" in text.lower() else ResourceCategory.DOCUMENT
            res.confirmed_category = res.detected_category
            res.confidence = 0.9
            res.extracted_summary = f"Text file ({len(text)} chars): {text[:220]}"
            return res, None

        # Unknown format -> ask user!
        res.detected_category = ResourceCategory.UNKNOWN
        res.confidence = 0.2
        res.needs_clarification = True
        res.clarification_reason = f"Unsupported or ambiguous file type '{ext}'."
        return res, ClarificationQuestion(
            resource_id=res.resource_id,
            question=f"Uploaded '{safe_name}' ({ext}) has an unrecognized format. How should Sutradhar treat it?",
            uncertainty_reason=res.clarification_reason,
            suggested_options=["Reference documentation", "Ignore this file"],
        )

    def _classify_dataset(
        self,
        *,
        filename: str,
        context_hint: str,
        cols_text: str,
        profile: Any,
    ) -> tuple[ResourceCategory, float, str, list[str]]:
        if any(k in context_hint for k in ("forecast", "predict", "ml", "machine learning", "train")):
            profile.ml_feasibility = self._assess_ml_feasibility(profile)
            return (
                ResourceCategory.ML_DATASET,
                0.9,
                "User requested ML / forecasting dataset.",
                [],
            )
        if any(k in context_hint for k in ("inventory", "database", "db", "customer", "sales", "expense", "finance", "analytics", "reporting")):
            cat = (
                ResourceCategory.SPREADSHEET_DATABASE
                if any(k in context_hint for k in ("inventory", "database", "db", "customer"))
                else ResourceCategory.DATASET
            )
            return (cat, 0.88, "Purpose aligned with user description.", [])

        # Check columns for strong domain clues, but STILL ask user to confirm!
        if any(k in cols_text for k in ("sku", "reorder", "warehouse", "stock", "qty")):
            return (
                ResourceCategory.SPREADSHEET_DATABASE,
                0.6,
                f"Detected inventory-like columns in '{filename}', but its exact role (app database vs. ML vs. analytics) was not specified.",
                [
                    "Inventory management data (application data source)",
                    "An existing database / application data source",
                    "A dataset for machine learning or demand predictions",
                    "Analytics and reporting data",
                ],
            )
        return (
            ResourceCategory.DATASET,
            0.45,
            f"Purpose of '{filename}' is unclear from filename and instructions alone.",
            [
                "Application database / structured records",
                "Analytics and reporting dataset",
                "Machine learning / prediction dataset",
                "Reference document only",
            ],
        )

    @staticmethod
    def _assess_ml_feasibility(profile: Any) -> str:
        total_rows = sum(s.row_count for s in profile.sheets)
        if total_rows < 20:
            return f"Low row count ({total_rows} rows); suitable for prototype rules or synthetic augmentation, not standalone ML training."
        return f"Sufficient tabular volume ({total_rows} rows across {len(profile.sheets)} sheet(s)) for feature engineering and baseline forecasting."

    async def _analyze_ui_image(
        self,
        *,
        project_id: str,
        image_bytes: bytes,
        mime_type: str,
        user_hint: str,
        meta: dict[str, Any],
    ) -> str:
        """Analyze UI wireframe/screenshot via CentralLLMGateway multimodal call."""
        req = LlmRequest(
            model=self.gateway.router.registry.get_policy(AgentRole.INPUT_PROCESSOR).primary_model,
            contents=[
                types.Content(
                    role="user",
                    parts=[
                        types.Part.from_text(
                            text=(
                                "Analyze this UI reference image for software planning. "
                                "Summarize layout structure, navigation, key UI components, color theme, and data widgets concisely.\n"
                                f"User hint: {user_hint}"
                            )
                        ),
                        types.Part.from_bytes(data=image_bytes, mime_type=mime_type),
                    ],
                )
            ],
        )
        try:
            chunks: list[str] = []
            async for resp in self.gateway.execute_adk_request(
                agent_role=AgentRole.INPUT_PROCESSOR,
                llm_request=req,
                stream=False,
                project_id=project_id,
            ):
                if resp.content and resp.content.parts:
                    for part in resp.content.parts:
                        if part.text:
                            chunks.append(part.text)
            text = "".join(chunks).strip()
            if text:
                return text[:1200]
        except Exception:
            pass
        return f"UI image ({meta['width']}x{meta['height']} {meta['format']}) preserved as visual design reference."

    async def apply_clarifications(
        self,
        *,
        project: ProjectRecord,
        answers: dict[str, str],
    ) -> tuple[list[IngestedResource], list[ClarificationQuestion], UnifiedProjectContext | None]:
        """Apply human-in-the-loop answers to uncertain resources and rebuild context."""
        res_by_id = {r.resource_id: r for r in project.resources}

        for q in project.clarifications:
            if q.resolved or q.question_id not in answers:
                continue
            ans = answers[q.question_id].strip()
            if not ans:
                continue
            q.answer = ans
            q.resolved = True
            res = res_by_id.get(q.resource_id or "")
            if res is not None:
                lower = ans.lower()
                if any(k in lower for k in ("ml", "machine learning", "predict", "forecast")):
                    res.confirmed_category = ResourceCategory.ML_DATASET
                    if res.dataset_profile:
                        res.dataset_profile.ml_feasibility = self._assess_ml_feasibility(
                            res.dataset_profile
                        )
                elif any(k in lower for k in ("inventory", "database", "data source", "records")):
                    res.confirmed_category = ResourceCategory.SPREADSHEET_DATABASE
                elif any(k in lower for k in ("analytics", "reporting")):
                    res.confirmed_category = ResourceCategory.DATASET
                elif any(k in lower for k in ("prd", "requirement")):
                    res.confirmed_category = ResourceCategory.PRD_SPEC
                elif any(k in lower for k in ("ui", "wireframe", "screenshot")):
                    res.confirmed_category = ResourceCategory.UI_REFERENCE
                else:
                    res.confirmed_category = res.detected_category
                q.confirmed_category = res.confirmed_category
                res.needs_clarification = False
                res.extracted_summary = f"{res.extracted_summary} | Confirmed: {ans}".strip(" |")

        unresolved = [q for q in project.clarifications if not q.resolved]
        if unresolved:
            return project.resources, project.clarifications, None

        ctx = await self.build_unified_context(
            project, project.resources, project.clarifications
        )
        return project.resources, project.clarifications, ctx

    async def build_unified_context(
        self,
        project: ProjectRecord,
        resources: list[IngestedResource],
        clarifications: list[ClarificationQuestion],
    ) -> UnifiedProjectContext:
        """Synthesize verified UnifiedProjectContext for the Google ADK Planning Agent."""
        langs = detect_languages(project.prompt)
        normalized_intent = project.prompt
        try:
            prompt = (
                "Normalize the following software build instructions into a clear, concise English engineering intent summary. "
                "The input may be in English, Hindi, or Hinglish; preserve every requirement accurately.\n\n"
                f"Original Instructions:\n{project.prompt}\n\n"
                f"Confirmed Resources:\n"
                + json.dumps(
                    [
                        {
                            "filename": r.filename,
                            "category": (r.confirmed_category or r.detected_category).value,
                            "summary": r.extracted_summary,
                        }
                        for r in resources
                    ],
                    indent=2,
                )
            )
            norm, _ = await self.gateway.generate_text(
                agent_role=AgentRole.INPUT_PROCESSOR,
                prompt=prompt,
                project_id=project.id,
            )
            if norm.strip():
                normalized_intent = norm.strip()[:2000]
        except Exception:
            normalized_intent = project.prompt

        doc_analysis: list[str] = []
        ui_analysis: list[str] = []
        dataset_analysis: list[str] = []
        database_analysis: list[str] = []
        ml_notes: list[str] = []
        refs: list[dict[str, str]] = []

        for r in resources:
            cat = r.confirmed_category or r.detected_category
            refs.append(
                {
                    "resource_id": r.resource_id,
                    "filename": r.filename,
                    "category": cat.value,
                    "storage_ref": r.storage_ref,
                }
            )
            if cat == ResourceCategory.UI_REFERENCE:
                ui_analysis.append(f"{r.filename}: {r.ui_analysis or r.extracted_summary}")
            elif cat in (ResourceCategory.PRD_SPEC, ResourceCategory.DOCUMENT, ResourceCategory.PRESENTATION):
                doc_analysis.append(f"{r.filename} ({cat.value}): {r.extracted_summary}")
            elif cat in (ResourceCategory.DATASET, ResourceCategory.SPREADSHEET_DATABASE, ResourceCategory.ML_DATASET):
                prof_str = r.dataset_profile.model_dump_json() if r.dataset_profile else r.extracted_summary
                dataset_analysis.append(f"{r.filename} ({cat.value}): {prof_str[:1600]}")
                if r.dataset_profile and r.dataset_profile.ml_feasibility:
                    ml_notes.append(f"{r.filename}: {r.dataset_profile.ml_feasibility}")
            elif cat == ResourceCategory.DATABASE_CONNECTION and r.database_profile:
                database_analysis.append(r.database_profile.model_dump_json())

        confirmations = [
            f"{q.question} -> {q.answer}" for q in clarifications if q.resolved and q.answer
        ]

        return UnifiedProjectContext(
            project_description=project.name,
            original_instructions=project.prompt,
            detected_languages=langs,
            normalized_intent=normalized_intent,
            document_analysis=doc_analysis,
            ui_analysis=ui_analysis,
            dataset_analysis=dataset_analysis,
            database_analysis=database_analysis,
            ml_feasibility_notes=ml_notes,
            user_confirmations=confirmations,
            resource_refs=refs,
        )
