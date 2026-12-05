"""Tests for Continuous Voice Interaction (VoiceSessionManager, GoAway resumption, barge-in, tools, isolation)."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi.testclient import TestClient
from google.genai import types

from sutradhar.agents.voice_session_manager import VoiceSessionManager
from sutradhar.api.app import create_app
from sutradhar.config import Settings


class FakeLiveSession:
    def __init__(self, script: list[Any], sent_inputs: list[Any], tool_responses: list[Any]) -> None:
        self._script = list(script)
        self._sent_inputs = sent_inputs
        self._tool_responses = tool_responses
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        for item in self._script:
            self._queue.put_nowait(item)

    async def __aenter__(self) -> FakeLiveSession:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None

    async def send_realtime_input(self, **kwargs: Any) -> None:
        self._sent_inputs.append(kwargs)

    async def send_client_content(self, **kwargs: Any) -> None:
        self._sent_inputs.append({"client_content": kwargs})

    async def send_tool_response(self, **kwargs: Any) -> None:
        self._tool_responses.append(kwargs)
        # Emit turn_complete after tool response so test finishes cleanly
        await self._queue.put(
            SimpleNamespace(
                server_content=SimpleNamespace(
                    model_turn=None,
                    input_transcription=None,
                    output_transcription=types.Transcription(text="Plan is ready for your approval."),
                    interrupted=False,
                    turn_complete=True,
                ),
                tool_call=None,
                go_away=None,
                session_resumption_update=None,
            )
        )

    async def receive(self):
        while True:
            item = await self._queue.get()
            if item is None:
                return
            yield item


def test_continuous_voice_goaway_resumption_barge_in_and_tools(tmp_path: Path) -> None:
    app = create_app(settings=Settings(data_dir=tmp_path / "voice_data", llm_mode="mock"))
    container = app.state.container

    sent_inputs: list[Any] = []
    tool_responses: list[Any] = []
    connect_configs: list[types.LiveConnectConfig] = []
    connect_count = 0

    async def fake_create_plan(**kwargs: Any) -> Any:
        await asyncio.sleep(0.05)  # simulate backend agent latency
        return SimpleNamespace(id="proj_voice1", name=kwargs["name"], stage=SimpleNamespace(value="awaiting_plan_approval"))

    async def fake_revise_plan(project_id: str, feedback: str) -> Any:
        return SimpleNamespace(
            id=project_id,
            stage=SimpleNamespace(value="awaiting_plan_approval"),
            plan=SimpleNamespace(version=2),
        )

    async def fake_get_project(project_id: str) -> Any:
        return SimpleNamespace(
            id=project_id,
            owner_id="alice@test.local",
            name="Inventory App",
            stage=SimpleNamespace(value="awaiting_plan_approval"),
            tasks=[],
            preview=None,
        )

    async def fake_approve_plan(project_id: str) -> Any:
        return SimpleNamespace(id=project_id, stage=SimpleNamespace(value="orchestrating"))

    def fake_connector(model: str, config: types.LiveConnectConfig) -> FakeLiveSession:
        nonlocal connect_count
        connect_count += 1
        connect_configs.append(config)

        if connect_count == 1:
            # Turn 1: Hinglish transcript + audio + interruption + session_resumption_update + GoAway
            script = [
                SimpleNamespace(
                    server_content=SimpleNamespace(
                        model_turn=SimpleNamespace(
                            parts=[types.Part(inline_data=types.Blob(data=b"\x01\x02", mime_type="audio/pcm;rate=24000"))]
                        ),
                        input_transcription=types.Transcription(
                            text="Is application mein inventory management aur demand forecasting implement karna hai."
                        ),
                        output_transcription=types.Transcription(text="Samajh gaya, main plan banata hoon."),
                        interrupted=True,  # Barge-in
                        turn_complete=False,
                    ),
                    tool_call=None,
                    go_away=None,
                    session_resumption_update=SimpleNamespace(new_handle="handle_v1"),
                ),
                SimpleNamespace(
                    server_content=None,
                    tool_call=None,
                    go_away=SimpleNamespace(time_left="5s"),
                    session_resumption_update=None,
                ),
            ]
        else:
            # Resumed session triggers non-blocking tool call -> create_sutradhar_plan
            script = [
                SimpleNamespace(
                    server_content=None,
                    tool_call=SimpleNamespace(
                        function_calls=[
                            SimpleNamespace(
                                id="fc_voice_1",
                                name="create_sutradhar_plan",
                                args={
                                    "app_name": "Inventory AI",
                                    "requirements_summary": "Inventory management aur demand forecasting",
                                },
                            )
                        ]
                    ),
                    go_away=None,
                    session_resumption_update=SimpleNamespace(new_handle="handle_v2"),
                )
            ]
        return FakeLiveSession(script, sent_inputs, tool_responses)

    container.voice_manager = VoiceSessionManager(
        armor=container.armor,
        audit=container.audit,
        on_create_plan=fake_create_plan,
        on_revise_plan=fake_revise_plan,
        on_get_project=fake_get_project,
        on_approve_plan=fake_approve_plan,
        live_model="gemini-3.8-live",
        live_connector=fake_connector,
    )

    with TestClient(app) as client, client.websocket_connect(
        "/ws/live?owner_id=alice@test.local&lang=hi"
    ) as ws:
        ready1 = ws.receive_json()
        assert ready1["type"] == "ready"
        assert ready1["model"] == "gemini-3.8-live"
        sid = ready1["session_id"]

        # Send continuous 16kHz PCM audio + Hinglish text turn
        ws.send_json({"type": "audio", "data": base64.b64encode(b"\x00\x01" * 16).decode("ascii")})
        ws.send_json({"type": "text", "text": "Change database to PostgreSQL"})

        events: list[dict[str, Any]] = []
        for _ in range(20):
            ev = ws.receive_json()
            events.append(ev)
            if ev["type"] == "turn_complete":
                break

        types_seen = [e["type"] for e in events]
        assert "audio" in types_seen
        assert "interrupted" in types_seen
        assert "reconnecting" in types_seen  # Seamless GoAway resumption
        assert "plan_created" in types_seen
        assert "turn_complete" in types_seen

        # Verify second upstream connection received the saved resumption handle
        assert connect_count == 2
        assert connect_configs[0].session_resumption is not None
        assert connect_configs[0].session_resumption.handle is None
        assert connect_configs[1].session_resumption is not None
        assert connect_configs[1].session_resumption.handle == "handle_v1"

        # End conversation cleanly
        ws.send_json({"type": "end_session"})
        ended = ws.receive_json()
        assert ended["type"] == "session_ended"

        # Multi-user isolation: Bob cannot hijack Alice's session_id
        with client.websocket_connect(
            f"/ws/live?owner_id=bob@test.local&session_id={sid}"
        ) as ws_bob:
            err = ws_bob.receive_json()
            assert err["type"] == "error"
            assert "another user" in err["message"].lower()

        # Voice Blueprint endpoint generates architecture & input->output flowchart
        bp_resp = client.post(
            "/api/voice/blueprint",
            headers={"X-Sutradhar-User": "alice@test.local"},
            json={
                "transcripts": [
                    {"role": "user", "text": "Build an inventory forecasting system with Excel input and email alerts."}
                ],
                "topic": "Inventory Forecasting",
                "language": "en",
            },
        )
        assert bp_resp.status_code == 200
        bp = bp_resp.json()
        assert len(bp["input_to_output_steps"]) >= 3
        assert len(bp["architecture_layers"]) >= 2
        assert "flowchart" in bp["mermaid_flowchart"].lower()
        assert "Input to Output Flow" in bp["markdown_doc"]
