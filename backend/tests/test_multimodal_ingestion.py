"""Tests for Multimodal Input & Context Processing Pipeline."""

from __future__ import annotations

import io
import json
from pathlib import Path

import openpyxl
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from PIL import Image

from sutradhar.api.app import create_app
from sutradhar.config import Settings
from sutradhar.ingestion.parsers import parse_excel_bytes, sanitize_db_connection_string
from sutradhar.ingestion.pipeline import detect_languages
from sutradhar.models import ProjectStage, ResourceCategory


def _make_sample_xlsx() -> bytes:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Products"
    ws1.append(["sku", "name", "qty", "warehouse_id"])
    ws1.append(["SKU-1", "Notebook", 50, "W1"])
    ws1.append(["SKU-2", "Pen", None, "W1"])
    ws1.append(["SKU-2", "Pen", None, "W1"])  # duplicate

    ws2 = wb.create_sheet("Warehouses")
    ws2.append(["warehouse_id", "city"])
    ws2.append(["W1", "Bengaluru"])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_sample_docx() -> bytes:
    doc = DocxDocument()
    doc.add_paragraph("Product Requirements Document: Inventory Portal")
    doc.add_paragraph("Requirement 1: Track stock quantities and reorder levels.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_sample_png() -> bytes:
    img = Image.new("RGB", (120, 80), color=(20, 40, 80))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_excel_profiler_hinglish_and_db_redaction() -> None:
    prof = parse_excel_bytes(_make_sample_xlsx())
    assert prof.format == "xlsx"
    assert len(prof.sheets) == 2
    products = prof.sheets[0]
    assert products.sheet_name == "Products"
    assert products.row_count == 3
    assert products.duplicate_rows == 1
    assert products.missing_values["qty"] == 2
    assert any("warehouse_id" in rel for rel in prof.cross_sheet_relationships)

    langs = detect_languages("Yeh mera inventory database hai, isko use karke app banao")
    assert "hinglish" in langs

    redacted = sanitize_db_connection_string("postgresql://admin:top_secret_123@db.internal:5432/app")
    assert "top_secret_123" not in redacted
    assert "[REDACTED]" in redacted


def test_multimodal_ingest_hitl_clarification_and_planning_flow(tmp_path: Path) -> None:
    async def mock_invoker(model_id: str, req: LlmRequest, stream: bool):
        user_text = "\n".join(
            p.text or "" for c in req.contents for p in (c.parts or []) if p.text
        )
        if "Normalize the following software build instructions" in user_text:
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Build an inventory forecasting web app from uploaded resources.")],
                )
            )
            return
        if "Analyze this UI reference image" in user_text:
            yield LlmResponse(
                content=types.Content(
                    role="model",
                    parts=[types.Part.from_text(text="Dark slate dashboard layout with top KPI cards.")],
                )
            )
            return

        plan_json = {
            "app_name": "Inventory Forecast App",
            "summary": "Generated from UnifiedProjectContext",
            "tech_stack": {"frontend": "HTML/JS", "deployment": "Cloud Run"},
            "modules": [],
            "tasks": [
                {
                    "id": "t1",
                    "title": "Build UI",
                    "description": "Implement dashboard",
                    "assigned_role": "coding",
                    "depends_on": [],
                    "acceptance_criteria": ["ok"],
                }
            ],
            "security_requirements": ["No exposed DB credentials"],
        }
        yield LlmResponse(
            content=types.Content(
                role="model",
                parts=[types.Part.from_text(text=json.dumps(plan_json))],
            )
        )

    app = create_app(
        settings=Settings(data_dir=tmp_path / "mm_data", llm_mode="mock"),
        custom_invoker=mock_invoker,
    )

    with TestClient(app) as client:
        xlsx = _make_sample_xlsx()
        docx = _make_sample_docx()
        png = _make_sample_png()

        # Upload ambiguous Excel + UI screenshot + DOCX + DB connection with secret password
        resp = client.post(
            "/api/projects/ingest",
            headers={"X-Sutradhar-User": "owner@test.local"},
            data={
                "name": "Hinglish Inventory",
                "prompt": "Ye files use karke ek app banao",
                "file_descriptions_json": json.dumps(["", "UI screenshot", "Requirements doc"]),
                "databases_json": json.dumps(
                    [
                        {
                            "engine": "postgresql",
                            "connection_string": "postgresql://svc:super_secret_pw@10.0.0.5:5432/inv",
                            "description": "Production read-only inventory replica",
                        }
                    ]
                ),
            },
            files=[
                ("files", ("data.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                ("files", ("wireframe.png", png, "image/png")),
                ("files", ("spec.docx", docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ],
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["stage"] == ProjectStage.AWAITING_CONTEXT_CLARIFICATION.value
        assert len(body["clarifications"]) >= 1
        assert body["plan"] is None  # Planning Agent did NOT run before clarification!
        assert "super_secret_pw" not in json.dumps(body)

        # Resolve clarifications via HITL endpoint
        answers = {
            q["question_id"]: (
                "A dataset for machine learning or demand predictions"
                if "xlsx" in q["question"]
                else "Use read-only access for schema & reporting"
            )
            for q in body["clarifications"]
        }
        clarified = client.post(
            f"/api/projects/{body['id']}/context/clarify",
            headers={"X-Sutradhar-User": "owner@test.local"},
            json={"answers": answers},
        )
        assert clarified.status_code == 200
        after = clarified.json()
        assert after["stage"] == ProjectStage.AWAITING_PLAN_APPROVAL.value
        assert after["unified_context"] is not None
        assert "hinglish" in after["unified_context"]["detected_languages"]
        assert any(
            r["confirmed_category"] == ResourceCategory.ML_DATASET.value
            for r in after["resources"]
        )
        assert after["plan"] is not None
        assert after["plan"]["app_name"] == "Inventory Forecast App"
        assert "super_secret_pw" not in json.dumps(after)
