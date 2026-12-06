"""Voice Session Manager for continuous bidirectional Gemini Live API conversations."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from sutradhar.agents.prompts import CONCIERGE_LIVE_SYSTEM_PROMPT
from sutradhar.models import AccountMemory
from sutradhar.security.armor import ModelArmorScreener
from sutradhar.security.audit import AuditLogger
from sutradhar.storage.base import StateStore

logger = logging.getLogger(__name__)


@dataclass
class VoiceSessionState:
    session_id: str
    owner_id: str
    project_id: str | None = None
    language: str = "en"
    resumption_handle: str | None = None
    active: bool = True
    reconnect_attempts: int = 0
    memory_summary: str = ""
    history: list[dict[str, str]] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


def build_voice_tools() -> list[types.Tool]:
    """Controlled non-blocking function declarations connecting Voice to Sutradhar agents."""
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name="create_sutradhar_plan",
                    description=(
                        "Create a Sutradhar project and development plan via the Planning Agent "
                        "once the owner describes what application they want to build."
                    ),
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "app_name": types.Schema(
                                type=types.Type.STRING,
                                description="Short human-readable name for the application.",
                            ),
                            "requirements_summary": types.Schema(
                                type=types.Type.STRING,
                                description="Complete requirements gathered in English, Hindi, or Hinglish.",
                            ),
                        },
                        required=["app_name", "requirements_summary"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="update_project_context",
                    description=(
                        "Update the active project's requirements or technology choices (e.g., change database "
                        "to PostgreSQL) and regenerate the plan via the Planning Agent."
                    ),
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "instructions_update": types.Schema(
                                type=types.Type.STRING,
                                description="The requested change or clarification to apply.",
                            ),
                        },
                        required=["instructions_update"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="get_project_status",
                    description=(
                        "Get the active project's current stage, task progress, QA/Security status, "
                        "and preview URL."
                    ),
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters=types.Schema(type=types.Type.OBJECT, properties={}),
                ),
                types.FunctionDeclaration(
                    name="approve_and_start_build",
                    description=(
                        "Approve the pending development plan and start the Engineering Manager, "
                        "Coding, QA, and Security agents. Only call when the user explicitly confirms approval."
                    ),
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters=types.Schema(type=types.Type.OBJECT, properties={}),
                ),
                types.FunctionDeclaration(
                    name="generate_voice_blueprint",
                    description=(
                        "Generate a detailed architecture explanation and input-to-output flowchart "
                        "from the current voice conversation and save it to the Voice Files tab."
                    ),
                    behavior=types.Behavior.NON_BLOCKING,
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "topic": types.Schema(
                                type=types.Type.STRING,
                                description="Topic or system discussed in the conversation.",
                            )
                        },
                        required=["topic"],
                    ),
                ),
            ]
        )
    ]


class VoiceSessionManager:
    """Manages isolated continuous Gemini Live sessions, resumption handles, and tool execution."""

    def __init__(
        self,
        *,
        armor: ModelArmorScreener,
        audit: AuditLogger,
        on_create_plan: Callable[..., Awaitable[Any]],
        on_revise_plan: Callable[..., Awaitable[Any]],
        on_get_project: Callable[[str], Awaitable[Any]],
        on_approve_plan: Callable[[str], Awaitable[Any]],
        live_model: str = "gemini-3.8-live",
        live_connector: Callable[[str, types.LiveConnectConfig], Any] | None = None,
        state_store: StateStore | None = None,
    ) -> None:
        self.armor = armor
        self.audit = audit
        self.on_create_plan = on_create_plan
        self.on_revise_plan = on_revise_plan
        self.on_get_project = on_get_project
        self.on_approve_plan = on_approve_plan
        self.live_model = live_model
        self._live_connector = live_connector
        self.state_store = state_store
        self._sessions: dict[str, VoiceSessionState] = {}

    def get_or_create_session(
        self,
        *,
        owner_id: str,
        session_id: str | None = None,
        project_id: str | None = None,
        language: str = "en",
    ) -> VoiceSessionState:
        if session_id and session_id in self._sessions:
            existing = self._sessions[session_id]
            if existing.owner_id != owner_id:
                raise PermissionError("Voice session belongs to another user.")
            existing.active = True
            existing.language = language or existing.language
            if project_id:
                existing.project_id = project_id
            existing.updated_at = datetime.now(UTC)
            return existing

        sid = session_id or f"voice_{uuid4().hex[:12]}"
        state = VoiceSessionState(
            session_id=sid,
            owner_id=owner_id,
            project_id=project_id,
            language=language,
        )
        self._sessions[sid] = state
        return state

    def get_session(self, session_id: str) -> VoiceSessionState | None:
        return self._sessions.get(session_id)

    def end_session(self, session_id: str, owner_id: str) -> None:
        state = self._sessions.get(session_id)
        if state and state.owner_id == owner_id:
            state.active = False
            state.updated_at = datetime.now(UTC)

    def _build_config(self, state: VoiceSessionState) -> types.LiveConnectConfig:
        lang_hint = (
            "LANGUAGE MODE: Hindi / Hinglish. Always respond naturally in conversational Hindi or Hinglish "
            "(everyday mixed Hindi-English, e.g., 'Haan bilkul, chaliye iska architecture plan karte hain') "
            "unless the user explicitly asks for pure English."
            if state.language == "hi"
            else "LANGUAGE MODE: Auto / English. Mirror the user's spoken language: if the user speaks in "
            "Hindi or Hinglish, respond naturally in Hindi or Hinglish; if they speak in English, respond in clear English."
        )
        return types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Aoede")
                )
            ),
            system_instruction=types.Content(
                parts=[
                    types.Part(
                        text=(
                            f"{CONCIERGE_LIVE_SYSTEM_PROMPT}\n\n{lang_hint}"
                            + (
                                f"\n\nOwner Account Memory (do not re-ask known facts):\n{state.memory_summary}"
                                if state.memory_summary
                                else ""
                            )
                        )
                    )
                ]
            ),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    disabled=False
                )
            ),
            session_resumption=types.SessionResumptionConfig(
                handle=state.resumption_handle
            ),
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
            tools=build_voice_tools(),
        )

    def _connect_upstream(self, state: VoiceSessionState) -> Any:
        config = self._build_config(state)
        if self._live_connector is not None:
            return self._live_connector(self.live_model, config)
        use_vertex = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in {"1", "true", "yes"}
        if use_vertex:
            project = os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("SUTRADHAR_GCP_PROJECT_ID")
            location = (
                os.getenv("GOOGLE_CLOUD_LOCATION")
                or os.getenv("SUTRADHAR_GCP_REGION")
                or "us-central1"
            )
            client = genai.Client(vertexai=True, project=project, location=location)
            return client.aio.live.connect(model=self.live_model, config=config)
        api_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
        if not api_key:
            raise RuntimeError(
                "GOOGLE_API_KEY or GEMINI_API_KEY is not configured for Gemini Live API."
            )
        client = genai.Client(api_key=api_key)
        return client.aio.live.connect(model=self.live_model, config=config)

    async def handle_websocket(
        self,
        websocket: WebSocket,
        *,
        owner_id: str,
        session_id: str | None = None,
        project_id: str | None = None,
        language: str = "en",
    ) -> None:
        await websocket.accept()
        try:
            state = self.get_or_create_session(
                owner_id=owner_id,
                session_id=session_id,
                project_id=project_id,
                language=language,
            )
        except PermissionError as exc:
            await websocket.send_json({"type": "error", "message": str(exc)})
            await websocket.close()
            return

        if self.state_store is not None:
            try:
                mem = await self.state_store.get_memory(owner_id)
                if mem and mem.summary.strip():
                    state.memory_summary = mem.summary.strip()
            except Exception:
                pass

        await self.audit.log(
            actor=f"owner:{owner_id}",
            action="voice.session_start",
            resource=state.session_id,
            project_id=state.project_id,
            details={"language": state.language, "resumed": bool(state.resumption_handle)},
        )

        # Outbound client->Gemini queue preserves audio/text across transparent GoAway reconnects
        outbound_queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=400)
        client_task = asyncio.create_task(
            self._read_client_ws(websocket, state, outbound_queue)
        )

        try:
            backoff = 0.5
            max_attempts = 5
            while state.active and not client_task.done():
                try:
                    async with self._connect_upstream(state) as live_session:
                        backoff = 0.5
                        state.reconnect_attempts = 0

                        # If reconnecting without a valid server handle, replay preserved history
                        if state.history and not state.resumption_handle:
                            turns = [
                                types.Content(
                                    role="user" if h["role"] == "user" else "model",
                                    parts=[types.Part(text=h["text"])],
                                )
                                for h in state.history[-10:]
                            ]
                            await live_session.send_client_content(
                                turns=turns, turn_complete=False
                            )

                        await websocket.send_json(
                            {
                                "type": "ready",
                                "session_id": state.session_id,
                                "resumed": bool(state.resumption_handle),
                                "model": self.live_model,
                                "audio_input_mime": "audio/pcm;rate=16000",
                                "audio_output_sample_rate": 24000,
                            }
                        )

                        go_away_event = asyncio.Event()
                        send_task = asyncio.create_task(
                            self._drain_outbound_to_gemini(
                                live_session, state, outbound_queue, go_away_event
                            )
                        )
                        recv_task = asyncio.create_task(
                            self._forward_gemini_to_client(
                                websocket, live_session, state, go_away_event
                            )
                        )

                        done, pending = await asyncio.wait(
                            {client_task, send_task, recv_task},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for p in pending:
                            if p is not client_task:
                                p.cancel()

                        if client_task in done or not state.active:
                            break

                        # Check if GoAway triggered a graceful seamless session resumption
                        if go_away_event.is_set():
                            await websocket.send_json(
                                {
                                    "type": "reconnecting",
                                    "reason": "session_resumption",
                                    "session_id": state.session_id,
                                }
                            )
                            continue

                        # Inspect task exception for unexpected upstream drop
                        for d in done:
                            exc = d.exception()
                            if exc is not None:
                                raise exc
                        break

                except WebSocketDisconnect:
                    break
                except Exception as exc:
                    if not state.active or client_task.done():
                        break
                    state.reconnect_attempts += 1
                    if state.reconnect_attempts > max_attempts:
                        await websocket.send_json(
                            {
                                "type": "error",
                                "message": f"Voice session failed after {max_attempts} reconnects: {exc}",
                            }
                        )
                        break
                    logger.warning(
                        "Upstream Gemini Live dropped (%s); reconnecting attempt=%d handle=%s",
                        exc,
                        state.reconnect_attempts,
                        bool(state.resumption_handle),
                    )
                    try:
                        await websocket.send_json(
                            {
                                "type": "reconnecting",
                                "reason": "upstream_reconnect",
                                "attempt": state.reconnect_attempts,
                                "session_id": state.session_id,
                            }
                        )
                    except Exception:
                        break
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, 8.0)
        finally:
            if not client_task.done():
                client_task.cancel()
            if self.state_store is not None and state.history:
                try:
                    user_turns = [h["text"] for h in state.history if h.get("role") == "user" and h.get("text")]
                    if user_turns:
                        mem = await self.state_store.get_memory(owner_id)
                        lines = [
                            ln.strip()
                            for ln in (mem.summary.splitlines() if mem else [])
                            if ln.strip() and not ln.startswith("Recent voice:") and not ln.startswith("Language:")
                        ]
                        if not lines:
                            lines = [f"Owner: {owner_id}"]
                        lines.append(f"Language: {'Hindi/Hinglish' if state.language == 'hi' else 'English'}")
                        lines.append(f"Recent voice: {' | '.join(user_turns[-2:])[:120]}")
                        await self.state_store.save_memory(
                            AccountMemory(owner_id=owner_id, summary="\n".join(lines[:4]))
                        )
                except Exception:
                    pass
            await self.audit.log(
                actor=f"owner:{owner_id}",
                action="voice.session_close",
                resource=state.session_id,
                project_id=state.project_id,
            )

    async def _read_client_ws(
        self,
        websocket: WebSocket,
        state: VoiceSessionState,
        outbound_queue: asyncio.Queue[dict[str, Any]],
    ) -> None:
        try:
            while state.active:
                raw = await websocket.receive_text()
                msg = json.loads(raw)
                kind = msg.get("type")

                if kind == "end_session":
                    self.end_session(state.session_id, state.owner_id)
                    await websocket.send_json({"type": "session_ended", "session_id": state.session_id})
                    return
                if kind == "ping":
                    await websocket.send_json({"type": "pong"})
                    continue
                if kind == "set_language":
                    new_lang = "hi" if str(msg.get("language", "")).lower() == "hi" else "en"
                    state.language = new_lang
                    state.updated_at = datetime.now(UTC)
                    msg["language"] = new_lang
                    await websocket.send_json({"type": "language_updated", "language": new_lang})
                if kind == "text":
                    text = str(msg.get("text", "")).strip()
                    if not text:
                        continue
                    verdict = await self.armor.screen_input(text)
                    await websocket.send_json(
                        {"type": "armor_verdict", "verdict": verdict.model_dump(mode="json")}
                    )
                    if not verdict.allowed:
                        await websocket.send_json(
                            {
                                "type": "blocked",
                                "message": f"Model Armor blocked input: {', '.join(verdict.findings)}",
                            }
                        )
                        continue
                    msg["text"] = verdict.sanitized_text
                    state.history.append({"role": "user", "text": verdict.sanitized_text})

                if outbound_queue.full():
                    with contextlib.suppress(asyncio.QueueEmpty):
                        outbound_queue.get_nowait()
                await outbound_queue.put(msg)
        except WebSocketDisconnect:
            return

    async def _drain_outbound_to_gemini(
        self,
        live_session: Any,
        state: VoiceSessionState,
        outbound_queue: asyncio.Queue[dict[str, Any]],
        go_away_event: asyncio.Event,
    ) -> None:
        while state.active and not go_away_event.is_set():
            msg = await outbound_queue.get()
            kind = msg.get("type")
            if kind == "audio":
                audio_b64 = msg.get("data", "")
                if audio_b64:
                    pcm_bytes = base64.b64decode(audio_b64)
                    await live_session.send_realtime_input(
                        audio=types.Blob(data=pcm_bytes, mime_type="audio/pcm;rate=16000")
                    )
            elif kind == "audio_end":
                await live_session.send_realtime_input(audio_stream_end=True)
            elif kind == "text":
                await live_session.send_realtime_input(text=msg["text"])
            elif kind == "set_language":
                instruction = (
                    "[Language preference switched to Hindi/Hinglish. From now on, reply naturally in conversational Hindi or Hinglish.]"
                    if msg.get("language") == "hi"
                    else "[Language preference switched to English/Auto. Reply in English, or mirror Hindi/Hinglish if the user speaks it.]"
                )
                await live_session.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text=instruction)]),
                    turn_complete=False,
                )

    async def _forward_gemini_to_client(
        self,
        websocket: WebSocket,
        live_session: Any,
        state: VoiceSessionState,
        go_away_event: asyncio.Event,
    ) -> None:
        async for response in live_session.receive():
            # Track session resumption handles for seamless reconnects
            resumption_update = getattr(response, "session_resumption_update", None)
            if resumption_update and getattr(resumption_update, "new_handle", None):
                state.resumption_handle = resumption_update.new_handle
                state.updated_at = datetime.now(UTC)

            go_away = getattr(response, "go_away", None)
            if go_away is not None:
                go_away_event.set()
                return

            content = getattr(response, "server_content", None)
            if content:
                if content.model_turn and content.model_turn.parts:
                    for part in content.model_turn.parts:
                        if part.inline_data and part.inline_data.data:
                            audio_b64 = base64.b64encode(part.inline_data.data).decode("ascii")
                            await websocket.send_json(
                                {
                                    "type": "audio",
                                    "data": audio_b64,
                                    "mime_type": part.inline_data.mime_type
                                    or "audio/pcm;rate=24000",
                                }
                            )
                        if part.text:
                            await websocket.send_json({"type": "output_text", "text": part.text})

                if content.input_transcription and content.input_transcription.text:
                    user_text = content.input_transcription.text
                    verdict = await self.armor.screen_input(user_text)
                    state.history.append({"role": "user", "text": verdict.sanitized_text})
                    await websocket.send_json(
                        {
                            "type": "input_transcript",
                            "text": verdict.sanitized_text,
                            "armor_verdict": verdict.model_dump(mode="json"),
                        }
                    )

                if content.output_transcription and content.output_transcription.text:
                    out_txt = content.output_transcription.text
                    state.history.append({"role": "model", "text": out_txt})
                    await websocket.send_json(
                        {"type": "output_transcript", "text": out_txt}
                    )

                if content.interrupted is True:
                    await websocket.send_json({"type": "interrupted"})

                if content.turn_complete is True:
                    await websocket.send_json({"type": "turn_complete"})

            # Non-blocking function calls executed in background so audio never stalls
            tool_call = getattr(response, "tool_call", None)
            if tool_call and getattr(tool_call, "function_calls", None):
                asyncio.create_task(
                    self._execute_tool_calls(
                        websocket, live_session, state, list(tool_call.function_calls)
                    )
                )

    async def _execute_tool_calls(
        self,
        websocket: WebSocket,
        live_session: Any,
        state: VoiceSessionState,
        function_calls: list[Any],
    ) -> None:
        responses: list[types.FunctionResponse] = []
        for fc in function_calls:
            args = dict(fc.args or {})
            result: dict[str, Any]
            try:
                if fc.name == "create_sutradhar_plan":
                    app_name = str(args.get("app_name", "Sutradhar App"))
                    req_summary = str(args.get("requirements_summary", ""))
                    verdict = await self.armor.screen_input(req_summary)
                    if not verdict.allowed:
                        result = {
                            "status": "blocked_by_model_armor",
                            "findings": verdict.findings,
                        }
                    else:
                        project = await self.on_create_plan(
                            owner_id=state.owner_id,
                            name=app_name,
                            prompt=verdict.sanitized_text,
                            source="voice",
                            existing_project_id=state.project_id,
                        )
                        state.project_id = project.id
                        await websocket.send_json(
                            {
                                "type": "plan_created",
                                "project_id": project.id,
                                "app_name": app_name,
                            }
                        )
                        result = {
                            "status": "plan_awaiting_owner_approval",
                            "project_id": project.id,
                            "app_name": app_name,
                        }

                elif fc.name == "update_project_context":
                    if not state.project_id:
                        result = {"status": "error", "message": "No active project yet."}
                    else:
                        proj = await self.on_get_project(state.project_id)
                        if proj is None or proj.owner_id != state.owner_id:
                            result = {"status": "denied", "message": "Project access denied."}
                        else:
                            updated = await self.on_revise_plan(
                                state.project_id, str(args.get("instructions_update", ""))
                            )
                            await websocket.send_json(
                                {
                                    "type": "project_updated",
                                    "project_id": updated.id,
                                    "stage": updated.stage.value,
                                }
                            )
                            result = {
                                "status": "plan_updated_awaiting_approval",
                                "project_id": updated.id,
                                "plan_version": updated.plan.version if updated.plan else 1,
                            }

                elif fc.name == "get_project_status":
                    if not state.project_id:
                        result = {"status": "no_active_project"}
                    else:
                        proj = await self.on_get_project(state.project_id)
                        if proj is None or proj.owner_id != state.owner_id:
                            result = {"status": "denied"}
                        else:
                            result = {
                                "project_id": proj.id,
                                "name": proj.name,
                                "stage": proj.stage.value,
                                "tasks_total": len(proj.tasks),
                                "tasks_completed": sum(
                                    1 for t in proj.tasks if t.status.value == "completed"
                                ),
                                "preview_url": proj.preview.url if proj.preview else None,
                            }

                elif fc.name == "approve_and_start_build":
                    if not state.project_id:
                        result = {"status": "error", "message": "No active project to approve."}
                    else:
                        proj = await self.on_get_project(state.project_id)
                        if proj is None or proj.owner_id != state.owner_id:
                            result = {"status": "denied"}
                        else:
                            approved = await self.on_approve_plan(state.project_id)
                            await websocket.send_json(
                                {
                                    "type": "project_updated",
                                    "project_id": approved.id,
                                    "stage": approved.stage.value,
                                }
                            )
                            result = {
                                "status": "build_started",
                                "project_id": approved.id,
                                "stage": approved.stage.value,
                            }
                elif fc.name == "generate_voice_blueprint":
                    await websocket.send_json(
                        {
                            "type": "blueprint_requested",
                            "topic": str(args.get("topic", "Discussed System")),
                        }
                    )
                    result = {
                        "status": "blueprint_generation_triggered",
                        "message": "Architecture & input-to-output flowchart is being generated in the Files tab.",
                    }
                else:
                    result = {"status": "unknown_tool", "tool": fc.name}

                await self.audit.log(
                    actor=f"voice:{state.owner_id}",
                    action=f"voice.tool.{fc.name}",
                    resource=state.project_id or state.session_id,
                    project_id=state.project_id,
                    details={"status": result.get("status")},
                )
            except Exception as exc:
                result = {"status": "error", "message": str(exc)}

            responses.append(
                types.FunctionResponse(id=fc.id, name=fc.name, response=result)
            )
        if responses:
            try:
                await live_session.send_tool_response(function_responses=responses)
            except Exception as exc:
                logger.warning("Failed to send tool response to closed live session: %s", exc)
