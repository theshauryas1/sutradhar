"""Gemini Live API (gemini-3.8-live) bidirectional voice & text concierge WebSocket bridge."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from sutradhar.agents.prompts import CONCIERGE_LIVE_SYSTEM_PROMPT
from sutradhar.security.armor import ModelArmorScreener

logger = logging.getLogger(__name__)


def _build_live_tools() -> list[types.Tool]:
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name="create_sutradhar_plan",
                    description=(
                        "Create a Sutradhar project and development plan once the owner "
                        "has explained what application they want to build."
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
                                description="Complete technical and product requirements gathered from the user.",
                            ),
                        },
                        required=["app_name", "requirements_summary"],
                    ),
                )
            ]
        )
    ]


class GeminiLiveConciergeSession:
    """Bridges browser WebSocket audio/text frames with Gemini Live API (`gemini-3.8-live`)."""

    def __init__(
        self,
        websocket: WebSocket,
        owner_id: str,
        armor: ModelArmorScreener,
        on_create_plan: Any,
        live_model: str = "gemini-3.8-live",
        project_id: str | None = None,
        language: str = "en",
    ) -> None:
        self.ws = websocket
        self.owner_id = owner_id
        self.armor = armor
        self.on_create_plan = on_create_plan
        self.live_model = live_model
        self.project_id = project_id
        self.language = language

    async def run(self) -> None:
        await self.ws.accept()
        api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not api_key:
            await self.ws.send_json(
                {
                    "type": "error",
                    "message": "GOOGLE_API_KEY or GEMINI_API_KEY is not configured for Gemini Live API.",
                }
            )
            await self.ws.close()
            return

        lang_hint = (
            "Respond naturally in Hindi or Hinglish as preferred by the user."
            if self.language == "hi"
            else "Respond in clear English (while understanding English, Hindi, and Hinglish)."
        )
        client = genai.Client(api_key=api_key)
        config = types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            system_instruction=types.Content(
                parts=[types.Part(text=f"{CONCIERGE_LIVE_SYSTEM_PROMPT}\n\n{lang_hint}")]
            ),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            tools=_build_live_tools(),
        )

        try:
            async with client.aio.live.connect(
                model=self.live_model, config=config
            ) as live_session:
                await self.ws.send_json(
                    {
                        "type": "ready",
                        "model": self.live_model,
                        "audio_input_mime": "audio/pcm;rate=16000",
                        "audio_output_sample_rate": 24000,
                    }
                )

                recv_task = asyncio.create_task(self._forward_gemini_to_client(live_session))
                send_task = asyncio.create_task(self._forward_client_to_gemini(live_session))

                done, pending = await asyncio.wait(
                    {recv_task, send_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                for task in done:
                    exc = task.exception()
                    if exc and not isinstance(exc, WebSocketDisconnect):
                        logger.warning("Gemini Live bridge ended with error: %s", exc)
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.exception("Gemini Live connection error")
            try:
                await self.ws.send_json({"type": "error", "message": str(exc)})
            except Exception as send_exc:
                logger.debug("Failed sending live error frame: %s", send_exc)

    async def _forward_client_to_gemini(self, live_session: Any) -> None:
        while True:
            raw = await self.ws.receive_text()
            msg = json.loads(raw)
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
                text = str(msg.get("text", "")).strip()
                if not text:
                    continue
                verdict = await self.armor.screen_input(text)
                await self.ws.send_json(
                    {
                        "type": "armor_verdict",
                        "verdict": verdict.model_dump(mode="json"),
                    }
                )
                if not verdict.allowed:
                    await self.ws.send_json(
                        {
                            "type": "blocked",
                            "message": f"Model Armor blocked input: {', '.join(verdict.findings)}",
                        }
                    )
                    continue
                await live_session.send_realtime_input(text=verdict.sanitized_text)
            elif kind == "ping":
                await self.ws.send_json({"type": "pong"})

    async def _forward_gemini_to_client(self, live_session: Any) -> None:
        async for response in live_session.receive():
            content = response.server_content
            if content:
                if content.model_turn and content.model_turn.parts:
                    for part in content.model_turn.parts:
                        if part.inline_data and part.inline_data.data:
                            audio_b64 = base64.b64encode(part.inline_data.data).decode("ascii")
                            await self.ws.send_json(
                                {
                                    "type": "audio",
                                    "data": audio_b64,
                                    "mime_type": part.inline_data.mime_type or "audio/pcm;rate=24000",
                                }
                            )
                        if part.text:
                            await self.ws.send_json(
                                {"type": "output_text", "text": part.text}
                            )

                if content.input_transcription and content.input_transcription.text:
                    user_text = content.input_transcription.text
                    verdict = await self.armor.screen_input(user_text)
                    await self.ws.send_json(
                        {
                            "type": "input_transcript",
                            "text": verdict.sanitized_text,
                            "armor_verdict": verdict.model_dump(mode="json"),
                        }
                    )

                if content.output_transcription and content.output_transcription.text:
                    await self.ws.send_json(
                        {
                            "type": "output_transcript",
                            "text": content.output_transcription.text,
                        }
                    )

                if content.interrupted is True:
                    await self.ws.send_json({"type": "interrupted"})

                if content.turn_complete is True:
                    await self.ws.send_json({"type": "turn_complete"})

            # Handle asynchronous tool calls from Gemini Live Concierge
            tool_call = getattr(response, "tool_call", None)
            if tool_call and getattr(tool_call, "function_calls", None):
                responses: list[types.FunctionResponse] = []
                for fc in tool_call.function_calls:
                    if fc.name == "create_sutradhar_plan":
                        args = dict(fc.args or {})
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
                                owner_id=self.owner_id,
                                name=app_name,
                                prompt=verdict.sanitized_text,
                                source="voice",
                                existing_project_id=self.project_id,
                            )
                            self.project_id = project.id
                            await self.ws.send_json(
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
                        responses.append(
                            types.FunctionResponse(
                                id=fc.id,
                                name=fc.name,
                                response=result,
                            )
                        )
                if responses:
                    await live_session.send_tool_response(function_responses=responses)
