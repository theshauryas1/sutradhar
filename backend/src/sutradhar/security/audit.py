"""Structured Cloud Audit Logging with secret redaction & live dashboard streaming."""

from __future__ import annotations

import logging
from typing import Any, Protocol

from sutradhar.events import EventBus
from sutradhar.models import AuditLogEntry
from sutradhar.security.armor import redact_secrets

logger = logging.getLogger("sutradhar.audit")


class AuditSink(Protocol):
    async def save_audit_log(self, entry: AuditLogEntry) -> None: ...


def _sanitize_dict(data: dict[str, Any]) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for k, v in data.items():
        if isinstance(v, str):
            cleaned[k] = redact_secrets(v)
        elif isinstance(v, dict):
            cleaned[k] = _sanitize_dict(v)
        elif isinstance(v, list):
            cleaned[k] = [redact_secrets(i) if isinstance(i, str) else i for i in v]
        else:
            cleaned[k] = v
    return cleaned


class AuditLogger:
    """Records governance & MCP tool audit events to durable storage and SSE."""

    def __init__(self, sink: AuditSink | None = None, event_bus: EventBus | None = None) -> None:
        self.sink = sink
        self.event_bus = event_bus or EventBus()

    async def log(
        self,
        *,
        actor: str,
        action: str,
        resource: str,
        outcome: str = "success",
        project_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> AuditLogEntry:
        entry = AuditLogEntry(
            project_id=project_id,
            actor=actor,
            action=action,
            resource=redact_secrets(resource),
            outcome=outcome,
            details=_sanitize_dict(details or {}),
        )
        logger.info(
            "AUDIT actor=%s action=%s resource=%s outcome=%s project=%s",
            entry.actor,
            entry.action,
            entry.resource,
            entry.outcome,
            entry.project_id,
        )
        if self.sink is not None:
            await self.sink.save_audit_log(entry)
        await self.event_bus.publish(
            event_type="security.audit",
            project_id=entry.project_id,
            payload=entry.model_dump(mode="json"),
        )
        return entry
