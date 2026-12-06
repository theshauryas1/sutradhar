"""REST & SSE routes for Sutradhar control plane."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import zipfile
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse, StreamingResponse
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from sutradhar.api.deps import AppContainer, get_container, get_current_owner
from sutradhar.ingestion.pipeline import RawDatabaseInput, RawUploadInput
from sutradhar.models import AccountMemory, AgentRole, ProjectRecord

router = APIRouter(prefix="/api")

ContainerDep = Annotated[AppContainer, Depends(get_container)]
OwnerDep = Annotated[str, Depends(get_current_owner)]


class CreateProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    prompt: str = Field(min_length=3, max_length=8000)
    source: str = "text"


class RevisePlanRequest(BaseModel):
    feedback: str = Field(min_length=2, max_length=4000)


class ClarifyContextRequest(BaseModel):
    answers: dict[str, str] = Field(min_length=1)


class DeployDecisionRequest(BaseModel):
    approved: bool
    feedback: str | None = None


class ChaosToggleRequest(BaseModel):
    down: bool
    reason: str | None = None


class ScreenRequest(BaseModel):
    text: str


class TTSRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    language: str = "en"


class VoiceBlueprintRequest(BaseModel):
    transcripts: list[dict[str, str]] = Field(default_factory=list)
    project_id: str | None = None
    topic: str | None = None
    language: str = "en"


async def _load_owned_project(
    container: AppContainer, project_id: str, owner_id: str
) -> ProjectRecord:
    project = await container.state_store.get_project(project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    if project.owner_id != owner_id:
        raise HTTPException(status_code=403, detail="Workspace access denied")
    return project


@router.get("/health")
async def health(container: ContainerDep) -> dict[str, object]:
    return {
        "status": "ok",
        "app": container.settings.app_name,
        "auth_mode": container.settings.auth_mode,
        "storage_backend": container.settings.storage_backend,
        "armor_backend": container.settings.armor_backend,
        "queue_backend": container.settings.queue_backend,
        "live_voice_model": container.settings.live_voice_model,
        "router_invariants": container.registry.verify_disjoint_pools(),
    }


@router.get("/auth/config")
async def auth_config(container: ContainerDep) -> dict[str, object]:
    return {
        "auth_mode": container.settings.auth_mode,
        "google_oauth_client_id": container.settings.google_oauth_client_id,
    }


@router.get("/auth/me")
async def auth_me(
    owner_id: OwnerDep,
    container: ContainerDep,
) -> dict[str, str]:
    return {
        "owner_id": owner_id,
        "auth_mode": container.settings.auth_mode,
        "provider": "Google Identity Platform"
        if container.settings.auth_mode == "google_oauth"
        else "Local Dev Workspace Identity",
    }


class MemoryUpdateRequest(BaseModel):
    summary: str = Field(max_length=1000)


@router.get("/memory")
async def get_account_memory(
    owner_id: OwnerDep,
    container: ContainerDep,
) -> AccountMemory:
    mem = await container.state_store.get_memory(owner_id)
    return mem or AccountMemory(owner_id=owner_id, summary="")


@router.put("/memory")
async def update_account_memory(
    req: MemoryUpdateRequest,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> AccountMemory:
    lines = [ln.strip() for ln in req.summary.splitlines() if ln.strip()][:4]
    mem = AccountMemory(owner_id=owner_id, summary="\n".join(lines))
    await container.state_store.save_memory(mem)
    return mem


@router.delete("/memory")
async def delete_account_memory(
    owner_id: OwnerDep,
    container: ContainerDep,
) -> dict[str, str]:
    await container.state_store.delete_memory(owner_id)
    return {"status": "deleted", "owner_id": owner_id}


@router.get("/projects")
async def list_projects(
    owner_id: OwnerDep,
    container: ContainerDep,
) -> list[ProjectRecord]:
    return await container.state_store.list_projects(owner_id=owner_id)


@router.post("/projects")
async def create_project(
    req: CreateProjectRequest,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> ProjectRecord:
    try:
        return await container.orchestrator.create_project_and_plan(
            owner_id=owner_id,
            name=req.name,
            prompt=req.prompt,
            source=req.source,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/projects/ingest")
async def create_project_multimodal(
    owner_id: OwnerDep,
    container: ContainerDep,
    name: Annotated[str, Form()],
    prompt: Annotated[str, Form()],
    source: Annotated[str, Form()] = "multimodal",
    file_descriptions_json: Annotated[str, Form()] = "[]",
    databases_json: Annotated[str, Form()] = "[]",
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> ProjectRecord:
    try:
        descriptions = json.loads(file_descriptions_json or "[]")
        db_specs = json.loads(databases_json or "[]")
        uploads: list[RawUploadInput] = []
        for idx, upload in enumerate(files or []):
            data = await upload.read()
            desc = (
                str(descriptions[idx])
                if isinstance(descriptions, list) and idx < len(descriptions)
                else None
            )
            uploads.append(
                RawUploadInput(
                    filename=upload.filename or f"file_{idx}",
                    content=data,
                    mime_type=upload.content_type or "application/octet-stream",
                    user_description=desc,
                )
            )
        databases = [
            RawDatabaseInput(
                engine=str(d.get("engine", "postgresql")),
                connection_string=str(d.get("connection_string", "")),
                description=d.get("description"),
            )
            for d in (db_specs if isinstance(db_specs, list) else [])
            if isinstance(d, dict) and d.get("connection_string")
        ]
        return await container.orchestrator.create_project_and_plan(
            owner_id=owner_id,
            name=name,
            prompt=prompt,
            source=source,
            uploads=uploads,
            databases=databases,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/projects/{project_id}/context/clarify")
async def clarify_context(
    project_id: str,
    req: ClarifyContextRequest,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> ProjectRecord:
    await _load_owned_project(container, project_id, owner_id)
    try:
        return await container.orchestrator.clarify_context(project_id, req.answers)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/projects/{project_id}")
async def get_project(
    project_id: str,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> ProjectRecord:
    return await _load_owned_project(container, project_id, owner_id)


@router.post("/projects/{project_id}/plan/revise")
async def revise_plan(
    project_id: str,
    req: RevisePlanRequest,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> ProjectRecord:
    await _load_owned_project(container, project_id, owner_id)
    try:
        return await container.orchestrator.revise_plan(project_id, req.feedback)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/projects/{project_id}/plan/approve")
async def approve_plan(
    project_id: str,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> ProjectRecord:
    await _load_owned_project(container, project_id, owner_id)
    try:
        return await container.orchestrator.approve_plan(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/{project_id}/resume")
async def resume_project(
    project_id: str,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> ProjectRecord:
    await _load_owned_project(container, project_id, owner_id)
    try:
        return await container.orchestrator.resume_project(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/{project_id}/deploy/approve")
async def deploy_decision(
    project_id: str,
    req: DeployDecisionRequest,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> ProjectRecord:
    await _load_owned_project(container, project_id, owner_id)
    try:
        return await container.orchestrator.approve_deployment(
            project_id=project_id,
            approved=req.approved,
            feedback=req.feedback,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/{project_id}/download")
async def download_project_zip(
    project_id: str,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> StreamingResponse:
    project = await _load_owned_project(container, project_id, owner_id)
    files = container.blob_store.list_files(project.owner_id, project.id)
    if not files:
        raise HTTPException(status_code=404, detail="No generated files available to download yet.")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in files:
            content = container.blob_store.read_file(project.owner_id, project.id, rel)
            zf.writestr(rel, content)
    buf.seek(0)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "-", project.name).strip("-").lower() or project.id
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.zip"'},
    )


@router.get("/projects/{project_id}/files")
async def list_project_files(
    project_id: str,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> dict[str, object]:
    project = await _load_owned_project(container, project_id, owner_id)
    files = container.blob_store.list_files(project.owner_id, project.id)
    return {"project_id": project.id, "files": files}


@router.get("/projects/{project_id}/files/{file_path:path}")
async def read_project_file(
    project_id: str,
    file_path: str,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> PlainTextResponse:
    project = await _load_owned_project(container, project_id, owner_id)
    try:
        content = container.blob_store.read_file(project.owner_id, project.id, file_path)
        return PlainTextResponse(content)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"File not found: {file_path}") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/projects/{project_id}/routing-logs")
async def get_routing_logs(
    project_id: str,
    owner_id: OwnerDep,
    container: ContainerDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[dict[str, object]]:
    await _load_owned_project(container, project_id, owner_id)
    logs = await container.state_store.list_routing_logs(project_id=project_id, limit=limit)
    return [log.model_dump(mode="json") for log in logs]


@router.get("/projects/{project_id}/audit-logs")
async def get_audit_logs(
    project_id: str,
    owner_id: OwnerDep,
    container: ContainerDep,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[dict[str, object]]:
    await _load_owned_project(container, project_id, owner_id)
    logs = await container.state_store.list_audit_logs(project_id=project_id, limit=limit)
    return [log.model_dump(mode="json") for log in logs]


@router.get("/router/snapshot")
async def router_snapshot(
    container: ContainerDep,
) -> dict[str, object]:
    snap = container.router.snapshot()
    snap["recent_logs"] = [
        log.model_dump(mode="json") for log in container.gateway.recent_logs(limit=40)
    ]
    return snap


@router.post("/router/chaos/{model_id:path}")
async def toggle_model_outage(
    model_id: str,
    req: ChaosToggleRequest,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> dict[str, object]:
    if model_id not in container.registry.config.models:
        raise HTTPException(status_code=404, detail=f"Unknown model {model_id}")
    state = container.router.set_simulated_outage(model_id, down=req.down, reason=req.reason)
    await container.audit.log(
        actor=f"owner:{owner_id}",
        action="router.chaos_toggle",
        resource=model_id,
        details={"down": req.down, "reason": state.simulated_reason},
    )
    await container.event_bus.publish(
        event_type="router.health",
        payload=container.router.snapshot(),
    )
    return state.model_dump(mode="json")


@router.post("/router/reset/{model_id:path}")
async def reset_model_health(
    model_id: str,
    container: ContainerDep,
) -> dict[str, object]:
    if model_id not in container.registry.config.models:
        raise HTTPException(status_code=404, detail=f"Unknown model {model_id}")
    state = container.router.reset_model(model_id)
    await container.event_bus.publish(
        event_type="router.health",
        payload=container.router.snapshot(),
    )
    return state.model_dump(mode="json")


@router.post("/armor/screen")
async def screen_text(
    req: ScreenRequest,
    container: ContainerDep,
) -> dict[str, object]:
    verdict = await container.armor.screen_input(req.text)
    return verdict.model_dump(mode="json")


@router.post("/voice/tts")
async def synthesize_speech(req: TTSRequest) -> dict[str, str]:
    """Synthesize spoken audio using Gemini 3.8 Flash-Lite TTS when API key is available."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise HTTPException(status_code=503, detail="API key not configured for TTS")
    try:
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model="gemini-3.8-flash-lite-tts",
            contents=req.text,
            config=types.GenerateContentConfig(response_modalities=["AUDIO"]),
        )
        if resp.candidates:
            for part in resp.candidates[0].content.parts or []:
                if part.inline_data and part.inline_data.data:
                    audio_b64 = base64.b64encode(part.inline_data.data).decode("ascii")
                    return {
                        "audio_base64": audio_b64,
                        "mime_type": part.inline_data.mime_type or "audio/wav",
                        "model": "gemini-3.8-flash-lite-tts",
                    }
        raise HTTPException(status_code=502, detail="No audio returned by TTS model")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/voice/blueprint")
async def generate_voice_blueprint(
    req: VoiceBlueprintRequest,
    owner_id: OwnerDep,
    container: ContainerDep,
) -> dict[str, object]:
    """Generate architecture, input-to-output flowchart, and downloadable files from voice discussion."""
    transcript_text = "\n".join(
        f"{t.get('role', 'user')}: {t.get('text', '')}"
        for t in req.transcripts
        if t.get("text")
    ).strip()

    project = None
    if req.project_id:
        project = await _load_owned_project(container, req.project_id, owner_id)
        if not transcript_text and project.prompt:
            transcript_text = f"user: {project.prompt}"

    if not transcript_text:
        transcript_text = f"user: {req.topic or 'End-to-end voice-controlled software system'}"

    prompt = (
        "Based on the following voice conversation, create a clear architecture and input-to-output "
        "flowchart explaining how data/requests flow from user input to final output.\n"
        f"Conversation:\n{transcript_text}\n\n"
        "Return STRICT JSON ONLY matching:\n"
        "{\n"
        '  "title": "string",\n'
        '  "summary": "2-3 sentence overview of how input becomes output",\n'
        '  "input_to_output_steps": [\n'
        '    {"step": 1, "stage": "Input / Trigger", "component": "...", "input_data": "...", "action": "...", "output_data": "..."}\n'
        "  ],\n"
        '  "architecture_layers": [\n'
        '    {"layer": "string", "components": ["..."], "responsibility": "string"}\n'
        "  ],\n"
        '  "mermaid_flowchart": "flowchart LR\\n  A[Input] --> B[Process] --> C[Output]"\n'
        "}"
    )

    try:
        raw_text, model_used = await container.gateway.generate_text(
            agent_role=AgentRole.PLANNER,
            prompt=prompt,
            system_instruction="You are a principal software architect. Return strictly valid JSON.",
            project_id=req.project_id,
        )
        cleaned = raw_text.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        blueprint = json.loads(cleaned)
    except Exception:
        # Deterministic fallback if LLM offline/unavailable so the Files tab always renders cleanly
        blueprint = {
            "title": req.topic or (project.name if project else "Discussed System Architecture"),
            "summary": "End-to-end flow from user voice/text input through screening, planning, processing, quality verification, and final output delivery.",
            "input_to_output_steps": [
                {
                    "step": 1,
                    "stage": "User Input",
                    "component": "Gemini Live / Multimodal Intake",
                    "input_data": "Voice speech or text/files",
                    "action": "Captures intent & screens via Model Armor",
                    "output_data": "Validated request context",
                },
                {
                    "step": 2,
                    "stage": "Planning & Routing",
                    "component": "ADK Planner + LLM Gateway",
                    "input_data": "Validated request context",
                    "action": "Breaks down architecture & routes to models",
                    "output_data": "Approved execution plan",
                },
                {
                    "step": 3,
                    "stage": "Execution & QA",
                    "component": "Coding + Independent QA + Security",
                    "input_data": "Execution plan",
                    "action": "Builds artifacts via MCP & runs tests/audit",
                    "output_data": "Verified, secure build",
                },
                {
                    "step": 4,
                    "stage": "Output Delivery",
                    "component": "Preview & Production Runtime",
                    "input_data": "Verified build",
                    "action": "Publishes live preview & final response",
                    "output_data": "Running output & downloadable files",
                },
            ],
            "architecture_layers": [
                {
                    "layer": "1. Voice & Input Layer",
                    "components": ["Gemini Live (gemini-3.8-live)", "Model Armor"],
                    "responsibility": "Captures continuous speech/text and screens inputs.",
                },
                {
                    "layer": "2. Orchestration & Gateway",
                    "components": ["Google ADK", "Central LLM Gateway", "Model Router"],
                    "responsibility": "Coordinates specialized agents with automatic fallback.",
                },
                {
                    "layer": "3. Verification & Output",
                    "components": ["Independent QA", "Security Manager", "Preview Runtime"],
                    "responsibility": "Tests, secures, and delivers final output.",
                },
            ],
            "mermaid_flowchart": (
                "flowchart LR\n"
                "  U[User Voice / Input] --> P[Intent & Context Processing]\n"
                "  P --> PL[Architecture & Planning]\n"
                "  PL --> EX[Execution & Verification]\n"
                "  EX --> OUT[Final Output & Artifacts]"
            ),
        }
        model_used = "deterministic-fallback"

    steps_md = "\n".join(
        f"{s.get('step', i + 1)}. **{s.get('stage')}** (`{s.get('component')}`): "
        f"{s.get('input_data')} → *{s.get('action')}* → {s.get('output_data')}"
        for i, s in enumerate(blueprint.get("input_to_output_steps", []))
    )
    layers_md = "\n".join(
        f"- **{layer.get('layer')}** ({', '.join(layer.get('components', []))}): {layer.get('responsibility')}"
        for layer in blueprint.get("architecture_layers", [])
    )
    markdown_doc = (
        f"# {blueprint.get('title', 'Architecture Blueprint')}\n\n"
        f"{blueprint.get('summary', '')}\n\n"
        f"## Input to Output Flow\n{steps_md}\n\n"
        f"## Architecture Layers\n{layers_md}\n\n"
        f"## Flowchart (Mermaid)\n```mermaid\n{blueprint.get('mermaid_flowchart', '')}\n```\n"
    )
    blueprint["markdown_doc"] = markdown_doc
    blueprint["model_used"] = model_used

    if project is not None:
        container.blob_store.write_file(
            project.owner_id, project.id, "docs/architecture-blueprint.md", markdown_doc
        )
        container.blob_store.write_file(
            project.owner_id,
            project.id,
            "docs/flowchart.mmd",
            str(blueprint.get("mermaid_flowchart", "")),
        )
        await container.audit.log(
            actor=f"voice:{owner_id}",
            action="voice.generate_blueprint",
            resource=project.id,
            project_id=project.id,
            details={"model_used": model_used},
        )

    return blueprint


@router.get("/events")
async def sse_events(
    container: ContainerDep,
    project_id: Annotated[str | None, Query()] = None,
) -> StreamingResponse:
    return StreamingResponse(
        container.event_bus.subscribe(project_id=project_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
