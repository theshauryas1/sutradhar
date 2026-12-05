"""Structured Cloud Logging & Observability setup for local and GCP Cloud Run."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any


class CloudJsonFormatter(logging.Formatter):
    """Formats logs as structured JSON compatible with Google Cloud Logging."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_observability(enable_gcp_telemetry: bool = False) -> None:
    """Configure structured logging and optional Google Cloud Logging integration."""
    root = logging.getLogger("sutradhar")
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(CloudJsonFormatter())
        root.addHandler(handler)
        root.setLevel(logging.INFO)

    if enable_gcp_telemetry:
        try:
            import google.cloud.logging as gcp_logging  # type: ignore[import-not-found]

            client = gcp_logging.Client()
            client.setup_logging()
        except Exception as exc:
            root.warning("GCP Cloud Logging setup skipped: %s", exc)
