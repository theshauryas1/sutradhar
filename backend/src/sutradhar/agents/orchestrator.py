"""Google ADK multi-agent orchestration engine for Sutradhar."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from google.adk.agents import LlmAgent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools.mcp_tool import McpToolset, StdioConnectionParams
from google.genai import types
from mcp import StdioServerParameters

from sutradhar.agents.prompts import (
    ANALYTICS_SYSTEM_PROMPT,
    CODING_SYSTEM_PROMPT,
    DEVOPS_SYSTEM_PROMPT,
    PLANNING_SYSTEM_PROMPT,
    QA_SYSTEM_PROMPT,
    SECURITY_SYSTEM_PROMPT,
)
from sutradhar.config import Settings
from sutradhar.events import EventBus
from sutradhar.gateway.client import CentralLLMGateway, set_execution_context
from sutradhar.gateway.router import NoEligibleModelError
from sutradhar.ingestion.pipeline import (
    MultimodalInputPipeline,
    RawDatabaseInput,
    RawUploadInput,
)
from sutradhar.mcp_servers.workspace_mcp import WorkspaceSandbox
from sutradhar.models import (
    AccountMemory,
    AgentRole,
    ChatMessage,
    DevelopmentPlan,
    ProjectRecord,
    ProjectStage,
    QAIssue,
    QAReport,
    SecurityFinding,
    SecurityReport,
    TaskRecord,
    TaskStatus,
    utc_now,
)
from sutradhar.preview.manager import PreviewManager
from sutradhar.security.armor import ModelArmorScreener
from sutradhar.security.audit import AuditLogger
from sutradhar.storage.base import BlobStore, StateStore

logger = logging.getLogger(__name__)


def _extract_json_block(text: str) -> dict[str, Any]:
    """Extract JSON payload cleanly from model output (handles ```json fences)."""
    raw = text.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            return loaded
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if match:
        loaded = json.loads(match.group(0))
        if isinstance(loaded, dict):
            return loaded
    raise ValueError(f"Expected JSON object from agent response, got: {raw[:200]}")


@dataclass
class AgentRunResult:
    text: str
    model_used: str


class SutradharOrchestrator:
    """Drives the end-to-end Sutradhar lifecycle using Google ADK, Gateway, and MCP."""

    def __init__(
        self,
        settings: Settings,
        state_store: StateStore,
        blob_store: BlobStore,
        gateway: CentralLLMGateway,
        armor: ModelArmorScreener,
        audit: AuditLogger,
        preview_manager: PreviewManager,
        event_bus: EventBus,
        input_pipeline: MultimodalInputPipeline | None = None,
    ) -> None:
        self.settings = settings
        self.state_store = state_store
        self.blob_store = blob_store
        self.gateway = gateway
        self.armor = armor
        self.audit = audit
        self.preview_manager = preview_manager
        self.event_bus = event_bus
        self.input_pipeline = input_pipeline or MultimodalInputPipeline(gateway=gateway)
        self._running_jobs: dict[str, asyncio.Task[None]] = {}
        self._audit_offsets: dict[str, int] = {}

    async def _upsert_memory_line(self, owner_id: str, line: str) -> None:
        existing_mem = await self.state_store.get_memory(owner_id)
        prefix = line.split(":", 1)[0] + ":"
        existing_lines = [
            ln.strip()
            for ln in (existing_mem.summary.splitlines() if existing_mem else [])
            if ln.strip() and not ln.startswith(prefix)
        ]
        if not existing_lines:
            existing_lines = [f"Owner: {owner_id}"]
        new_lines = (existing_lines[:3] + [line])[:4]
        await self.state_store.save_memory(
            AccountMemory(owner_id=owner_id, summary="\n".join(new_lines))
        )

    async def _save_and_broadcast(
        self, project: ProjectRecord, event_type: str = "project.updated"
    ) -> None:
        project.updated_at = utc_now()
        await self.state_store.save_project(project)
        await self.event_bus.publish(
            event_type=event_type,
            project_id=project.id,
            payload=project.model_dump(mode="json"),
        )

    async def _sync_mcp_audit_logs(self, project: ProjectRecord) -> None:
        """Ingest newly appended MCP sandbox audit entries into Cloud Audit Logs."""
        ws_dir = Path(self.blob_store.workspace_path(project.owner_id, project.id))
        audit_file = ws_dir / ".sutradhar_audit.jsonl"
        if not audit_file.exists():
            return
        lines = audit_file.read_text(encoding="utf-8").splitlines()
        seen = self._audit_offsets.get(project.id, 0)
        for line in lines[seen:]:
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                await self.audit.log(
                    actor=str(rec.get("actor", "mcp:workspace")),
                    action=str(rec.get("action", "tool_call")),
                    resource=str(rec.get("resource", ".")),
                    outcome=str(rec.get("outcome", "success")),
                    project_id=project.id,
                    details=dict(rec.get("details", {})),
                )
            except json.JSONDecodeError:
                continue
        self._audit_offsets[project.id] = len(lines)

    def _build_mcp_toolsets(
        self, role: AgentRole, workspace_dir: Path
    ) -> list[McpToolset]:
        toolsets: list[McpToolset] = []
        ws_role = "qa" if role == AgentRole.QA else (
            "security" if role == AgentRole.SECURITY else "coding"
        )
        if role in (
            AgentRole.CODING,
            AgentRole.DATA_ANALYTICS,
            AgentRole.QA,
            AgentRole.SECURITY,
            AgentRole.DEVOPS,
        ):
            toolsets.append(
                McpToolset(
                    connection_params=StdioConnectionParams(
                        server_params=StdioServerParameters(
                            command=sys.executable,
                            args=[
                                "-m",
                                "sutradhar.mcp_servers.workspace_mcp",
                                "--workspace",
                                str(workspace_dir),
                                "--role",
                                ws_role,
                            ],
                        ),
                        timeout=20.0,
                    )
                )
            )
        if role == AgentRole.DATA_ANALYTICS:
            toolsets.append(
                McpToolset(
                    connection_params=StdioConnectionParams(
                        server_params=StdioServerParameters(
                            command=sys.executable,
                            args=[
                                "-m",
                                "sutradhar.mcp_servers.data_mcp",
                                "--workspace",
                                str(workspace_dir),
                            ],
                        ),
                        timeout=20.0,
                    )
                )
            )
        if role == AgentRole.DEVOPS:
            toolsets.append(
                McpToolset(
                    connection_params=StdioConnectionParams(
                        server_params=StdioServerParameters(
                            command=sys.executable,
                            args=[
                                "-m",
                                "sutradhar.mcp_servers.deploy_mcp",
                                "--workspace",
                                str(workspace_dir),
                            ],
                        ),
                        timeout=20.0,
                    )
                )
            )
            toolsets.append(
                McpToolset(
                    connection_params=StdioConnectionParams(
                        server_params=StdioServerParameters(
                            command=sys.executable,
                            args=[
                                "-m",
                                "sutradhar.mcp_servers.gcp_mcp",
                                "--workspace",
                                str(workspace_dir),
                            ],
                        ),
                        timeout=20.0,
                    )
                )
            )
        return toolsets

    async def _emit_live_activity(
        self,
        *,
        project: ProjectRecord,
        role: AgentRole,
        task_id: str | None,
        part: Any,
    ) -> None:
        """Broadcast real-time tool/text progress for coding and verification agents."""
        fn_call = getattr(part, "function_call", None)
        if fn_call is not None:
            fn_name = getattr(fn_call, "name", None) or "tool"
            raw_args = getattr(fn_call, "args", None)
            args = raw_args if isinstance(raw_args, dict) else {}
            rel_path = str(args.get("relative_path") or args.get("path") or "").strip()
            command = str(args.get("command") or "").strip()
            if fn_name == "write_workspace_file" and rel_path:
                detail = f"Writing {rel_path}"
            elif fn_name == "read_workspace_file" and rel_path:
                detail = f"Reading {rel_path}"
            elif fn_name == "delete_workspace_file" and rel_path:
                detail = f"Deleting {rel_path}"
            elif fn_name == "run_workspace_checks":
                detail = f"Running checks: {command or 'pytest -q'}"
            elif fn_name == "search_workspace":
                detail = f"Searching workspace: {args.get('query', '')}"
            elif fn_name == "list_workspace_files":
                detail = "Listing workspace files"
            else:
                detail = f"{fn_name}({rel_path or command})".rstrip("()")

            if task_id:
                for t in project.tasks:
                    if t.id == task_id and t.status == TaskStatus.RUNNING:
                        t.output_summary = detail
                        break

            await self.event_bus.publish(
                event_type="coding.activity",
                project_id=project.id,
                payload={
                    "task_id": task_id,
                    "role": role.value,
                    "kind": "tool_call",
                    "tool": fn_name,
                    "path": rel_path or None,
                    "detail": detail,
                },
            )
            return

        fn_resp = getattr(part, "function_response", None)
        if fn_resp is not None:
            fn_name = getattr(fn_resp, "name", None) or ""
            if fn_name == "write_workspace_file":
                await self.event_bus.publish(
                    event_type="file.ready",
                    project_id=project.id,
                    payload={"task_id": task_id, "role": role.value},
                )
            return

        text = getattr(part, "text", None)
        if isinstance(text, str) and text.strip():
            snippet = " ".join(text.strip().split())[:200]
            await self.event_bus.publish(
                event_type="coding.activity",
                project_id=project.id,
                payload={
                    "task_id": task_id,
                    "role": role.value,
                    "kind": "message",
                    "detail": snippet,
                },
            )

    async def _run_adk_agent(
        self,
        *,
        project: ProjectRecord,
        role: AgentRole,
        instruction: str,
        prompt: str,
        task_id: str | None = None,
        use_mcp: bool = True,
    ) -> AgentRunResult:
        """Execute a specialized Google ADK LlmAgent through CentralLLMGateway + MCP."""
        set_execution_context(project_id=project.id, task_id=task_id)
        ws_dir = Path(self.blob_store.workspace_path(project.owner_id, project.id))
        toolsets = self._build_mcp_toolsets(role, ws_dir) if use_mcp else []
        routed_llm = self.gateway.as_adk_llm(
            role=role, project_id=project.id, task_id=task_id
        )

        agent = LlmAgent(
            name=f"sutradhar_{role.value}",
            model=routed_llm,
            description=f"Sutradhar {role.value} agent",
            instruction=instruction,
            tools=toolsets,
        )
        session_service = InMemorySessionService()
        runner = Runner(
            app_name="sutradhar",
            agent=agent,
            session_service=session_service,
        )
        session = await session_service.create_session(
            app_name="sutradhar",
            user_id=project.owner_id,
        )

        final_texts: list[str] = []
        try:
            async for event in runner.run_async(
                user_id=project.owner_id,
                session_id=session.id,
                new_message=types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=prompt)],
                ),
            ):
                if getattr(event, "content", None) and event.content.parts:
                    for part in event.content.parts:
                        await self._emit_live_activity(
                            project=project,
                            role=role,
                            task_id=task_id,
                            part=part,
                        )
                        if getattr(part, "text", None):
                            final_texts.append(part.text)
        finally:
            for ts in toolsets:
                try:
                    await ts.close()
                except Exception as close_exc:
                    logger.debug("MCP toolset close ignored: %s", close_exc)
            await self._sync_mcp_audit_logs(project)
            set_execution_context(None, None)

        model_used = self.gateway.router.registry.get_policy(role).primary_model
        for log in reversed(self.gateway.recent_logs(project_id=project.id, limit=25)):
            if log.agent_role == role.value and log.status in ("success", "fallback_success"):
                model_used = log.selected_model
                break

        return AgentRunResult(text="\n".join(final_texts).strip(), model_used=model_used)

    async def create_project_and_plan(
        self,
        *,
        owner_id: str,
        name: str,
        prompt: str,
        source: str = "text",
        existing_project_id: str | None = None,
        uploads: list[RawUploadInput] | None = None,
        databases: list[RawDatabaseInput] | None = None,
    ) -> ProjectRecord:
        """Screen input with Model Armor, process multimodal resources, and generate DevelopmentPlan."""
        verdict = await self.armor.screen_input(prompt)
        await self.audit.log(
            actor=f"owner:{owner_id}",
            action="model_armor.screen_input",
            resource=name,
            outcome="success" if verdict.allowed else "denied",
            project_id=existing_project_id,
            details={"risk_level": verdict.risk_level, "findings": verdict.findings},
        )
        if not verdict.allowed:
            raise PermissionError(
                f"Input blocked by Model Armor ({verdict.risk_level}): {', '.join(verdict.findings)}"
            )

        if existing_project_id:
            project = await self.state_store.get_project(existing_project_id)
            if project is None:
                raise KeyError(f"Unknown project {existing_project_id}")
            project.prompt = verdict.sanitized_text
            project.name = name or project.name
        else:
            project = ProjectRecord(
                owner_id=owner_id,
                name=name.strip() or "Sutradhar App",
                prompt=verdict.sanitized_text,
            )

        project.messages.append(
            ChatMessage(
                role="user",
                source=source,
                content=verdict.sanitized_text,
                armor_verdict=verdict,
            )
        )

        # New Multimodal Input & Context Processing Pipeline (between User Input and Planning Agent)
        if uploads or databases:
            project.stage = ProjectStage.INGESTING_CONTEXT
            await self._save_and_broadcast(project, event_type="context.ingesting")
            ws_dir = Path(self.blob_store.workspace_path(project.owner_id, project.id))
            resources, clarifications, unified_ctx = await self.input_pipeline.process_inputs(
                project=project,
                workspace_dir=ws_dir,
                uploads=uploads or [],
                databases=databases or [],
            )
            project.resources = resources
            project.clarifications = clarifications
            project.unified_context = unified_ctx

            for res in resources:
                await self.audit.log(
                    actor=f"owner:{owner_id}",
                    action="context.ingest_resource",
                    resource=res.filename,
                    project_id=project.id,
                    details={
                        "category": (res.confirmed_category or res.detected_category).value,
                        "needs_clarification": res.needs_clarification,
                    },
                )

            if clarifications:
                project.stage = ProjectStage.AWAITING_CONTEXT_CLARIFICATION
                project.messages.append(
                    ChatMessage(
                        role="concierge",
                        source="workflow",
                        content=(
                            f"Processed {len(resources)} resource(s). "
                            f"Please clarify {len(clarifications)} ambiguous item(s) before planning."
                        ),
                    )
                )
                await self._save_and_broadcast(
                    project, event_type="context.clarification_needed"
                )
                return project
        else:
            # Text-only intake still builds a normalized UnifiedProjectContext
            project.unified_context = await self.input_pipeline.build_unified_context(
                project, [], []
            )

        project.stage = ProjectStage.PLANNING
        await self._save_and_broadcast(project)

        plan = await self._generate_plan(project, revision_notes=None)
        project.plan = plan
        project.stage = ProjectStage.AWAITING_PLAN_APPROVAL
        project.messages.append(
            ChatMessage(
                role="concierge",
                source="workflow",
                content=(
                    f"Created architecture plan v{plan.version} for '{plan.app_name}' "
                    f"with {len(plan.tasks)} tasks. Please approve or request revisions."
                ),
            )
        )
        await self._upsert_memory_line(
            project.owner_id,
            f"Recent chat: {plan.app_name} — {plan.summary[:120]}",
        )
        await self._save_and_broadcast(project, event_type="plan.ready")
        return project

    async def clarify_context(
        self, project_id: str, answers: dict[str, str]
    ) -> ProjectRecord:
        """Apply HITL clarifications to ambiguous multimodal resources, then run Planning Agent."""
        project = await self._require_project(project_id)
        sanitized_answers: dict[str, str] = {}
        for q_id, ans in answers.items():
            verdict = await self.armor.screen_input(ans)
            if not verdict.allowed:
                raise PermissionError(
                    f"Clarification blocked by Model Armor: {', '.join(verdict.findings)}"
                )
            sanitized_answers[q_id] = verdict.sanitized_text

        resources, clarifications, unified_ctx = await self.input_pipeline.apply_clarifications(
            project=project,
            answers=sanitized_answers,
        )
        project.resources = resources
        project.clarifications = clarifications
        project.unified_context = unified_ctx

        await self.audit.log(
            actor=f"owner:{project.owner_id}",
            action="context.clarify",
            resource=project.id,
            project_id=project.id,
            details={"answers_count": len(sanitized_answers)},
        )

        if unified_ctx is None:
            project.stage = ProjectStage.AWAITING_CONTEXT_CLARIFICATION
            await self._save_and_broadcast(
                project, event_type="context.clarification_needed"
            )
            return project

        project.stage = ProjectStage.PLANNING
        await self._save_and_broadcast(project)
        plan = await self._generate_plan(project, revision_notes=None)
        project.plan = plan
        project.stage = ProjectStage.AWAITING_PLAN_APPROVAL
        project.messages.append(
            ChatMessage(
                role="concierge",
                source="workflow",
                content=(
                    f"Context confirmed. Created architecture plan v{plan.version} for '{plan.app_name}' "
                    f"with {len(plan.tasks)} tasks."
                ),
            )
        )
        await self._upsert_memory_line(
            project.owner_id,
            f"Recent chat: {plan.app_name} — {plan.summary[:120]}",
        )
        await self._save_and_broadcast(project, event_type="plan.ready")
        return project

    async def revise_plan(self, project_id: str, feedback: str) -> ProjectRecord:
        project = await self._require_project(project_id)
        verdict = await self.armor.screen_input(feedback)
        if not verdict.allowed:
            raise PermissionError(
                f"Revision blocked by Model Armor: {', '.join(verdict.findings)}"
            )
        project.messages.append(
            ChatMessage(
                role="user",
                source="text",
                content=f"Plan revision requested: {verdict.sanitized_text}",
                armor_verdict=verdict,
            )
        )
        project.stage = ProjectStage.PLANNING
        await self._save_and_broadcast(project)

        prev_version = project.plan.version if project.plan else 0
        plan = await self._generate_plan(project, revision_notes=verdict.sanitized_text)
        plan.version = prev_version + 1
        plan.revision_notes = verdict.sanitized_text
        project.plan = plan
        project.stage = ProjectStage.AWAITING_PLAN_APPROVAL
        await self.audit.log(
            actor=f"owner:{project.owner_id}",
            action="plan.revise",
            resource=plan.plan_id,
            project_id=project.id,
        )
        await self._upsert_memory_line(
            project.owner_id,
            f"Recent chat: {plan.app_name} — {plan.summary[:120]}",
        )
        await self._save_and_broadcast(project, event_type="plan.ready")
        return project

    async def _generate_plan(
        self, project: ProjectRecord, revision_notes: str | None
    ) -> DevelopmentPlan:
        prompt_parts = [
            f"Project Name: {project.name}",
            f"Owner Request: {project.prompt}",
        ]
        memory = await self.state_store.get_memory(project.owner_id)
        if memory and memory.summary.strip():
            prompt_parts.append(
                f"Owner Account Memory (do not re-ask known facts):\n{memory.summary.strip()}"
            )
        if project.unified_context is not None and (
            project.resources or project.clarifications
        ):
            prompt_parts.append(
                "Unified Project Context (Validated Multimodal Inputs):\n"
                + project.unified_context.model_dump_json(indent=2)
            )
        if project.plan and revision_notes:
            prompt_parts.append(f"Previous Plan JSON:\n{project.plan.model_dump_json(indent=2)}")
            prompt_parts.append(f"Owner Revision Feedback: {revision_notes}")

        res = await self._run_adk_agent(
            project=project,
            role=AgentRole.PLANNER,
            instruction=PLANNING_SYSTEM_PROMPT,
            prompt="\n\n".join(prompt_parts),
            use_mcp=False,
        )
        payload = _extract_json_block(res.text)
        return DevelopmentPlan.model_validate(payload)

    def start_build_pipeline(self, project_id: str) -> None:
        """Schedule asynchronous multi-agent execution in background."""
        existing = self._running_jobs.get(project_id)
        if existing and not existing.done():
            return
        task = asyncio.create_task(self.run_pipeline(project_id))
        self._running_jobs[project_id] = task

    async def approve_plan(self, project_id: str) -> ProjectRecord:
        project = await self._require_project(project_id)
        if project.plan is None:
            raise ValueError("Project has no development plan to approve.")
        project.plan.approved = True
        project.tasks = [
            TaskRecord(
                id=t.id,
                project_id=project.id,
                title=t.title,
                description=t.description,
                assigned_role=t.assigned_role,
                depends_on=t.depends_on,
                acceptance_criteria=t.acceptance_criteria,
            )
            for t in project.plan.tasks
        ]
        project.stage = ProjectStage.ORCHESTRATING
        project.error_message = None
        await self.audit.log(
            actor=f"owner:{project.owner_id}",
            action="plan.approve",
            resource=project.plan.plan_id,
            project_id=project.id,
        )
        await self._save_and_broadcast(project, event_type="plan.approved")
        self.start_build_pipeline(project_id)
        return project

    async def resume_project(self, project_id: str) -> ProjectRecord:
        project = await self._require_project(project_id)
        if not project.plan or not project.plan.approved:
            raise ValueError("Cannot resume before plan approval.")
        project.error_message = None
        project.stage = ProjectStage.ORCHESTRATING
        await self.audit.log(
            actor=f"owner:{project.owner_id}",
            action="workflow.resume",
            resource=project.id,
            project_id=project.id,
        )
        await self._save_and_broadcast(project, event_type="project.resumed")
        self.start_build_pipeline(project_id)
        return project

    async def approve_deployment(
        self, project_id: str, approved: bool, feedback: str | None = None
    ) -> ProjectRecord:
        project = await self._require_project(project_id)
        if project.preview is None:
            raise ValueError("No temporary preview exists to approve or reject.")

        if approved:
            if self.preview_manager.is_expired(project.preview):
                project.preview.expired = True
                await self._save_and_broadcast(project)
                raise ValueError(
                    "Temporary preview expired after 24 hours. Please trigger a rebuild."
                )
            self.preview_manager.promote_to_production(project.preview)
            project.stage = ProjectStage.DEPLOYED
            project.messages.append(
                ChatMessage(
                    role="concierge",
                    source="workflow",
                    content=(
                        f"Production deployment approved! Live at {project.preview.production_url}"
                    ),
                )
            )
            await self.audit.log(
                actor=f"owner:{project.owner_id}",
                action="deployment.approve_production",
                resource=project.preview.preview_id,
                project_id=project.id,
                details={"production_url": project.preview.production_url},
            )
            await self._save_and_broadcast(project, event_type="deployment.completed")
            return project

        # Owner rejected preview / requested changes
        change_note = (feedback or "Owner requested revisions after preview review.").strip()
        verdict = await self.armor.screen_input(change_note)
        if not verdict.allowed:
            raise PermissionError(
                f"Feedback blocked by Model Armor: {', '.join(verdict.findings)}"
            )

        await self.audit.log(
            actor=f"owner:{project.owner_id}",
            action="deployment.request_changes",
            resource=project.preview.preview_id,
            project_id=project.id,
            details={"feedback": verdict.sanitized_text},
        )
        project.messages.append(
            ChatMessage(
                role="user",
                source="text",
                content=f"Preview changes requested: {verdict.sanitized_text}",
                armor_verdict=verdict,
            )
        )
        repair_task = TaskRecord(
            id=f"task_rev_{len(project.tasks) + 1}",
            project_id=project.id,
            title="Apply owner preview feedback",
            description=f"Update the application based on owner preview feedback: {verdict.sanitized_text}",
            assigned_role=AgentRole.CODING,
            status=TaskStatus.PENDING,
            acceptance_criteria=[verdict.sanitized_text, "All tests and security checks pass"],
        )
        project.tasks.append(repair_task)
        project.stage = ProjectStage.ORCHESTRATING
        await self._save_and_broadcast(project, event_type="deployment.changes_requested")
        self.start_build_pipeline(project_id)
        return project

    async def run_pipeline(self, project_id: str) -> None:
        """Full durable multi-agent execution pipeline with QA & Security loops."""
        project = await self._require_project(project_id)
        try:
            # 1. Execute incomplete Coding & Data Analytics tasks in dependency order
            await self._execute_engineering_tasks(project)

            # 2. Parallel Independent QA + Security Review with combined remediation loop
            qa_passed = False
            sec_passed = False
            max_attempts = max(self.settings.max_qa_retries, self.settings.max_security_retries) + 1

            for attempt in range(1, max_attempts + 1):
                qa_report, sec_report = await asyncio.gather(
                    self._run_qa_once(project, attempt=attempt),
                    self._run_security_review(project, attempt=attempt),
                )
                qa_passed = qa_report.passed
                sec_passed = sec_report.approved

                if qa_passed and sec_passed:
                    break

                if attempt >= max_attempts:
                    project.stage = ProjectStage.FAILED
                    if not sec_passed:
                        project.error_message = (
                            "Security Manager blocked release after max remediation attempts."
                        )
                        await self._save_and_broadcast(project, event_type="security.blocked")
                    else:
                        project.error_message = (
                            f"Independent QA still failing after {self.settings.max_qa_retries} repair retries."
                        )
                        await self._save_and_broadcast(project, event_type="qa.exhausted")
                    return

                remediation_parts: list[str] = []
                if not qa_passed:
                    remediation_parts.append(
                        "Independent QA failures:\n" + qa_report.model_dump_json(indent=2)
                    )
                if not sec_passed:
                    remediation_parts.append(
                        "Security Manager findings:\n" + sec_report.model_dump_json(indent=2)
                    )
                await self._run_coding_remediation(
                    project,
                    title=f"QA & Security remediation (attempt {attempt})",
                    instructions="\n\n".join(remediation_parts),
                )

            if not (qa_passed and sec_passed):
                return

            # 3. DevOps build & Temporary Preview (24h expiry)
            await self._run_devops_preview(project)

        except NoEligibleModelError as exc:
            logger.warning("Pipeline paused for %s due to model outage: %s", project_id, exc)
            project.stage = ProjectStage.PAUSED_MODEL_UNAVAILABLE
            project.error_message = (
                f"Preserved all completed tasks and workspace artifacts. {exc}"
            )
            for t in project.tasks:
                if t.status == TaskStatus.RUNNING:
                    t.status = TaskStatus.PAUSED
            await self.audit.log(
                actor="system:router",
                action="workflow.pause_for_recovery",
                resource=project.id,
                outcome="error",
                project_id=project.id,
                details={"reason": str(exc)},
            )
            await self._save_and_broadcast(project, event_type="project.paused")
        except Exception as exc:
            logger.exception("Pipeline error for %s", project_id)
            project.stage = ProjectStage.FAILED
            project.error_message = str(exc)
            await self._save_and_broadcast(project, event_type="project.failed")

    async def _execute_engineering_tasks(self, project: ProjectRecord) -> None:
        assert project.plan is not None
        completed_ids = {t.id for t in project.tasks if t.status == TaskStatus.COMPLETED}
        save_lock = asyncio.Lock()
        file_queue: asyncio.Queue[str | None] = asyncio.Queue()
        seen_files: set[str] = set(self.blob_store.list_files(project.owner_id, project.id))

        async def _streaming_file_scanner() -> None:
            while True:
                rel = await file_queue.get()
                if rel is None:
                    break
                try:
                    content = self.blob_store.read_file(project.owner_id, project.id, rel)
                    verdict = await self.armor.screen_output(content)
                    await self.event_bus.publish(
                        event_type="file.ready",
                        owner_id=project.owner_id,
                        project_id=project.id,
                        payload={
                            "file": rel,
                            "clean": verdict.allowed,
                            "findings": verdict.findings,
                        },
                    )
                except Exception as exc:
                    logger.warning("Streaming file scan skipped for %s: %s", rel, exc)

        scanner_task = asyncio.create_task(_streaming_file_scanner())

        async def _run_single_task(task: TaskRecord) -> None:
            role = (
                AgentRole.DATA_ANALYTICS
                if task.assigned_role == AgentRole.DATA_ANALYTICS
                else AgentRole.CODING
            )
            sys_prompt = (
                ANALYTICS_SYSTEM_PROMPT
                if role == AgentRole.DATA_ANALYTICS
                else CODING_SYSTEM_PROMPT
            )
            ws_files = self.blob_store.list_files(project.owner_id, project.id)
            prompt = (
                f"App Name: {project.plan.app_name}\n"
                f"Overall Summary: {project.plan.summary}\n"
                f"Current Workspace Files: {ws_files}\n\n"
                f"Assigned Task ({task.id}): {task.title}\n"
                f"Details: {task.description}\n"
                f"Acceptance Criteria: {task.acceptance_criteria}\n\n"
                "Implement this task completely using your MCP workspace tools, then summarize files created/updated."
            )
            result = await self._run_adk_agent(
                project=project,
                role=role,
                instruction=sys_prompt,
                prompt=prompt,
                task_id=task.id,
                use_mcp=True,
            )
            async with save_lock:
                for rel in self.blob_store.list_files(project.owner_id, project.id):
                    if rel not in seen_files:
                        seen_files.add(rel)
                        await file_queue.put(rel)
                task.status = TaskStatus.COMPLETED
                task.last_model_used = result.model_used
                task.output_summary = result.text[:1000]
                task.updated_at = utc_now()
                completed_ids.add(task.id)
                await self._save_and_broadcast(project, event_type="task.completed")

        coding_primary = self.gateway.router.registry.get_policy(AgentRole.CODING).primary_model
        serialize_coding = (
            self.gateway.router.registry.get_model(coding_primary).provider
            in {"groq", "nvidia_nim"}
        )

        try:
            while True:
                pending = [t for t in project.tasks if t.status != TaskStatus.COMPLETED]
                if not pending:
                    break
                ready = [
                    t for t in pending if all(dep in completed_ids for dep in t.depends_on)
                ]
                if serialize_coding:
                    batch = [ready[0]] if ready else [pending[0]]
                else:
                    batch = ready if ready else [pending[0]]
                for task in batch:
                    task.status = TaskStatus.RUNNING
                    task.updated_at = utc_now()
                project.stage = ProjectStage.CODING
                await self._save_and_broadcast(project, event_type="task.started")
                await asyncio.gather(*(_run_single_task(task) for task in batch))
        finally:
            await file_queue.put(None)
            await scanner_task

    async def _run_qa_once(self, project: ProjectRecord, attempt: int) -> QAReport:
        assert project.plan is not None
        ws_dir = Path(self.blob_store.workspace_path(project.owner_id, project.id))
        sandbox = WorkspaceSandbox(ws_dir, role="qa")

        project.stage = ProjectStage.QA_TESTING
        await self._save_and_broadcast(project, event_type="qa.started")

        files = self.blob_store.list_files(project.owner_id, project.id)
        criteria = [
            c for t in project.plan.tasks for c in t.acceptance_criteria
        ]
        qa_prompt = (
            f"App Name: {project.plan.app_name}\n"
            f"Workspace Files: {files}\n"
            f"Acceptance Criteria: {criteria}\n\n"
            "Inspect workspace files with read-only MCP tools, run `run_workspace_checks` if tests/code exist, "
            "and return your strict JSON QAReport."
        )
        res = await self._run_adk_agent(
            project=project,
            role=AgentRole.QA,
            instruction=QA_SYSTEM_PROMPT,
            prompt=qa_prompt,
            task_id=f"qa_attempt_{attempt}",
            use_mcp=True,
        )
        raw = _extract_json_block(res.text)

        # Ground QA verdict with real test runner evidence if Python tests exist
        test_files = [f for f in files if "test" in f.lower() and f.endswith(".py")]
        cmd_output = ""
        deterministic_fail = False
        if test_files:
            check = sandbox.run_checks("pytest -q")
            cmd_output = f"{check['stdout']}\n{check['stderr']}".strip()
            if not check["passed"]:
                deterministic_fail = True

        issues = [QAIssue.model_validate(i) for i in raw.get("issues", [])]
        passed = bool(raw.get("passed", False)) and not deterministic_fail
        if deterministic_fail and not issues:
            issues.append(
                QAIssue(
                    severity="high",
                    description="Automated pytest execution failed inside workspace sandbox.",
                    reproduction=cmd_output[:500],
                )
            )

        report = QAReport(
            project_id=project.id,
            attempt=attempt,
            model_used=res.model_used,
            passed=passed,
            tests_run=int(raw.get("tests_run", len(test_files))),
            tests_passed=0 if deterministic_fail else int(raw.get("tests_passed", 0)),
            tests_failed=max(1, int(raw.get("tests_failed", 1))) if deterministic_fail else int(raw.get("tests_failed", 0)),
            summary=str(raw.get("summary", "QA inspection completed.")),
            issues=issues,
            command_output=cmd_output,
        )
        project.qa_reports.append(report)
        await self.audit.log(
            actor=f"agent:qa:{res.model_used}",
            action="qa.verify",
            resource=project.id,
            outcome="success" if report.passed else "error",
            project_id=project.id,
            details={"attempt": attempt, "passed": report.passed, "issues": len(report.issues)},
        )
        await self._save_and_broadcast(
            project, event_type="qa.passed" if report.passed else "qa.failed"
        )
        return report

    async def _run_qa_loop(self, project: ProjectRecord) -> bool:
        for attempt in range(1, self.settings.max_qa_retries + 2):
            report = await self._run_qa_once(project, attempt=attempt)
            if report.passed:
                return True
            if attempt > self.settings.max_qa_retries:
                return False

            await self._run_coding_remediation(
                project,
                title=f"QA bug repair (attempt {attempt})",
                instructions=(
                    "Independent QA reported failures. Repair the workspace code and tests:\n"
                    + report.model_dump_json(indent=2)
                ),
            )
        return False

    async def _run_security_review(
        self, project: ProjectRecord, attempt: int
    ) -> SecurityReport:
        project.stage = ProjectStage.SECURITY_REVIEW
        await self._save_and_broadcast(project, event_type="security.started")

        files = self.blob_store.list_files(project.owner_id, project.id)
        armor_findings: list[SecurityFinding] = []
        for rel in files[:25]:
            content = self.blob_store.read_file(project.owner_id, project.id, rel)
            verdict = await self.armor.screen_output(content)
            if verdict.findings:
                armor_findings.append(
                    SecurityFinding(
                        severity="high",
                        category="model_armor_output",
                        file=rel,
                        description=f"Model Armor flagged output patterns: {', '.join(verdict.findings)}",
                        remediation="Remove exposed credentials or unsafe patterns from file.",
                    )
                )

        sec_prompt = (
            f"Workspace Files: {files}\n"
            f"Pre-scan Model Armor Findings: {[f.model_dump() for f in armor_findings]}\n\n"
            "Inspect files with your read-only MCP tools and return your strict JSON SecurityReport."
        )
        res = await self._run_adk_agent(
            project=project,
            role=AgentRole.SECURITY,
            instruction=SECURITY_SYSTEM_PROMPT,
            prompt=sec_prompt,
            task_id=f"sec_attempt_{attempt}",
            use_mcp=True,
        )
        raw = _extract_json_block(res.text)
        findings = [SecurityFinding.model_validate(f) for f in raw.get("findings", [])]
        findings.extend(armor_findings)
        has_blocking = any(f.severity.lower() in ("critical", "high") for f in findings)
        approved = bool(raw.get("approved", False)) and not has_blocking

        report = SecurityReport(
            project_id=project.id,
            attempt=attempt,
            model_used=res.model_used,
            approved=approved,
            summary=str(raw.get("summary", "Security review completed.")),
            findings=findings,
        )
        project.security_reports.append(report)
        await self.audit.log(
            actor=f"agent:security:{res.model_used}",
            action="security.review",
            resource=project.id,
            outcome="success" if report.approved else "denied",
            project_id=project.id,
            details={"attempt": attempt, "approved": report.approved, "findings": len(findings)},
        )
        await self._save_and_broadcast(
            project,
            event_type="security.approved" if report.approved else "security.issues_found",
        )
        return report

    async def _run_coding_remediation(
        self, project: ProjectRecord, title: str, instructions: str
    ) -> None:
        project.stage = ProjectStage.CODING
        await self._save_and_broadcast(project, event_type="coding.remediation_started")
        res = await self._run_adk_agent(
            project=project,
            role=AgentRole.CODING,
            instruction=CODING_SYSTEM_PROMPT,
            prompt=f"{title}\n\n{instructions}",
            task_id=f"remediation_{len(project.tasks) + 1}",
            use_mcp=True,
        )
        project.messages.append(
            ChatMessage(
                role="agent",
                source="workflow",
                content=f"Coding Agent ({res.model_used}) completed {title}: {res.text[:400]}",
            )
        )
        await self._save_and_broadcast(project)

    async def _run_devops_preview(self, project: ProjectRecord) -> None:
        assert project.plan is not None
        project.stage = ProjectStage.BUILDING
        await self._save_and_broadcast(project, event_type="build.started")

        ws_dir = Path(self.blob_store.workspace_path(project.owner_id, project.id))
        res = await self._run_adk_agent(
            project=project,
            role=AgentRole.DEVOPS,
            instruction=DEVOPS_SYSTEM_PROMPT,
            prompt=(
                f"App Name: {project.plan.app_name}\n"
                "Inspect build readiness and generate Cloud Run Dockerfile + cloudbuild.yaml via Deploy MCP tools."
            ),
            task_id="devops_build",
            use_mcp=True,
        )
        preview = self.preview_manager.create_preview(
            project_id=project.id,
            app_name=project.plan.app_name,
            workspace_dir=ws_dir,
            build_logs=[
                f"DevOps Agent ({res.model_used}) prepared deployment bundle",
                res.text[:300] or "Dockerfile and cloudbuild.yaml generated",
                f"Temporary preview expires in {self.settings.preview_ttl_hours}h unless owner approves production.",
            ],
        )
        project.preview = preview
        project.stage = ProjectStage.AWAITING_DEPLOY_APPROVAL

        await self._upsert_memory_line(
            project.owner_id,
            f"Recent build: {project.plan.app_name} — {project.plan.summary[:120]}",
        )
        project.messages = [
            ChatMessage(
                role="concierge",
                source="workflow",
                content=(
                    f"Build ready for '{project.plan.app_name}': {project.plan.summary} "
                    "Use Preview or Download ZIP below."
                ),
            )
        ]
        await self.audit.log(
            actor=f"agent:devops:{res.model_used}",
            action="preview.create",
            resource=preview.preview_id,
            project_id=project.id,
            details={"url": preview.url, "expires_at": preview.expires_at.isoformat()},
        )
        await self._save_and_broadcast(project, event_type="preview.ready")

    async def _require_project(self, project_id: str) -> ProjectRecord:
        project = await self.state_store.get_project(project_id)
        if project is None:
            raise KeyError(f"Project not found: {project_id}")
        return project
