"""Asynchronous ingestion job queue (local asyncio worker or Google Cloud Pub/Sub)."""

from __future__ import annotations

import asyncio
import json
import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger(__name__)


class IngestionQueue(ABC):
    """Dispatches multimodal ingestion jobs asynchronously."""

    @abstractmethod
    async def enqueue(
        self,
        job_payload: dict[str, Any],
        handler: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> str: ...


class LocalAsyncIngestionQueue(IngestionQueue):
    """In-process asyncio background worker queue for local development."""

    def __init__(self) -> None:
        self.tasks: dict[str, asyncio.Task[None]] = {}

    async def enqueue(
        self,
        job_payload: dict[str, Any],
        handler: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> str:
        job_id = str(job_payload.get("project_id", "job"))
        self.tasks[job_id] = asyncio.create_task(handler(job_payload))
        return f"local:{job_id}"


class GCPPubSubIngestionQueue(IngestionQueue):
    """Publishes ingestion jobs to Google Cloud Pub/Sub (requires `gcp` extra)."""

    def __init__(self, topic_path: str) -> None:
        self.topic_path = topic_path
        try:
            from google.cloud import pubsub_v1  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "google-cloud-pubsub is not installed. Install with `uv sync --extra gcp`."
            ) from exc
        self._publisher = pubsub_v1.PublisherClient()

    async def enqueue(
        self,
        job_payload: dict[str, Any],
        handler: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> str:
        del handler  # Handled by Cloud Run push subscriber at /api/internal/pubsub/ingest
        data = json.dumps(job_payload).encode("utf-8")
        future = self._publisher.publish(self.topic_path, data)
        msg_id = await asyncio.to_thread(future.result, 15.0)
        logger.info("Published ingestion job to Pub/Sub topic=%s msg_id=%s", self.topic_path, msg_id)
        return str(msg_id)
