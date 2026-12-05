"""Real-time SSE event bus for streaming Sutradhar telemetry to the Live Dashboard."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any


@dataclass
class DashboardEvent:
    event_type: str
    project_id: str | None
    payload: dict[str, Any]
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    def to_sse(self) -> str:
        body = {
            "event_type": self.event_type,
            "project_id": self.project_id,
            "timestamp": self.timestamp,
            "payload": self.payload,
        }
        return f"event: {self.event_type}\ndata: {json.dumps(body, default=str)}\n\n"


class EventBus:
    """Broadcasts live workflow, routing, MCP, QA, security, and preview events."""

    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[DashboardEvent]] = set()
        self._history: list[DashboardEvent] = []
        self._max_history = 250

    async def publish(
        self,
        event_type: str,
        payload: dict[str, Any],
        project_id: str | None = None,
    ) -> DashboardEvent:
        event = DashboardEvent(
            event_type=event_type,
            project_id=project_id,
            payload=payload,
        )
        self._history.append(event)
        if len(self._history) > self._max_history:
            self._history = self._history[-self._max_history :]

        stale: list[asyncio.Queue[DashboardEvent]] = []
        for queue in self._subscribers:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                stale.append(queue)
        for q in stale:
            self._subscribers.discard(q)
        return event

    def recent_events(self, project_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        events = [
            {
                "event_type": e.event_type,
                "project_id": e.project_id,
                "timestamp": e.timestamp,
                "payload": e.payload,
            }
            for e in self._history
            if project_id is None or e.project_id in (None, project_id)
        ]
        return events[-limit:]

    async def subscribe(self, project_id: str | None = None) -> AsyncIterator[str]:
        queue: asyncio.Queue[DashboardEvent] = asyncio.Queue(maxsize=200)
        self._subscribers.add(queue)
        try:
            # Send initial heartbeat/replay marker
            yield DashboardEvent(
                event_type="connected",
                project_id=project_id,
                payload={"status": "streaming"},
            ).to_sse()
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                    if project_id is None or event.project_id in (None, project_id):
                        yield event.to_sse()
                except TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            self._subscribers.discard(queue)
