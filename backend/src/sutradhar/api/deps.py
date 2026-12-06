"""Dependency wiring, storage selection, and owner authentication."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Header, HTTPException, Request

from sutradhar.agents.orchestrator import SutradharOrchestrator
from sutradhar.agents.voice_session_manager import VoiceSessionManager
from sutradhar.config import Settings, get_settings
from sutradhar.events import EventBus
from sutradhar.gateway.client import CentralLLMGateway, ModelInvokeFn
from sutradhar.gateway.registry import ModelRegistry
from sutradhar.gateway.router import ModelRouter
from sutradhar.ingestion.pipeline import MultimodalInputPipeline
from sutradhar.ingestion.queue import (
    GCPPubSubIngestionQueue,
    IngestionQueue,
    LocalAsyncIngestionQueue,
)
from sutradhar.preview.manager import PreviewManager
from sutradhar.security.armor import ModelArmorScreener
from sutradhar.security.audit import AuditLogger
from sutradhar.storage.base import BlobStore, StateStore
from sutradhar.storage.gcp_adapters import (
    CloudSQLPostgresStateStore,
    FirestoreStateStore,
    GCSBlobStore,
)
from sutradhar.storage.sqlite_store import LocalBlobStore, SQLiteStateStore
from sutradhar.telemetry import configure_observability


@dataclass
class AppContainer:
    settings: Settings
    event_bus: EventBus
    state_store: StateStore
    blob_store: BlobStore
    registry: ModelRegistry
    router: ModelRouter
    gateway: CentralLLMGateway
    armor: ModelArmorScreener
    audit: AuditLogger
    preview_manager: PreviewManager
    ingestion_queue: IngestionQueue
    orchestrator: SutradharOrchestrator
    voice_manager: VoiceSessionManager


def build_container(
    settings: Settings | None = None,
    custom_invoker: ModelInvokeFn | None = None,
) -> AppContainer:
    cfg = settings or get_settings()
    configure_observability(enable_gcp_telemetry=cfg.enable_gcp_telemetry)
    event_bus = EventBus()

    if cfg.storage_backend == "firestore":
        if not cfg.gcp_project_id:
            raise ValueError("SUTRADHAR_GCP_PROJECT_ID required when storage_backend=firestore.")
        state_store: StateStore = FirestoreStateStore(
            project_id=cfg.gcp_project_id,
            database=cfg.firestore_database,
        )
    elif cfg.storage_backend == "cloudsql":
        if not cfg.cloud_sql_dsn:
            raise ValueError("SUTRADHAR_CLOUD_SQL_DSN required when storage_backend=cloudsql.")
        state_store = CloudSQLPostgresStateStore(dsn=cfg.cloud_sql_dsn)
    else:
        state_store = SQLiteStateStore(cfg.sqlite_path)

    if cfg.blob_backend == "gcs":
        if not cfg.gcs_bucket:
            raise ValueError("SUTRADHAR_GCS_BUCKET required when blob_backend=gcs.")
        blob_store: BlobStore = GCSBlobStore(
            bucket_name=cfg.gcs_bucket,
            local_cache_dir=cfg.workspaces_dir,
        )
    else:
        blob_store = LocalBlobStore(cfg.workspaces_dir)

    registry = ModelRegistry()
    router = ModelRouter(registry=registry)
    gateway = CentralLLMGateway(
        router=router,
        event_bus=event_bus,
        routing_sink=state_store,
        custom_invoker=custom_invoker,
        timeout_seconds=cfg.model_timeout_seconds,
    )
    armor = ModelArmorScreener(
        backend=cfg.armor_backend,
        gcp_project_id=cfg.gcp_project_id,
        gcp_region=cfg.gcp_region,
        template_id=cfg.model_armor_template,
    )
    audit = AuditLogger(sink=state_store, event_bus=event_bus)
    preview_manager = PreviewManager(ttl_hours=cfg.preview_ttl_hours)
    input_pipeline = MultimodalInputPipeline(
        gateway=gateway,
        documentai_processor=cfg.documentai_processor,
        gcp_region=cfg.gcp_region,
    )
    ingestion_queue: IngestionQueue = (
        GCPPubSubIngestionQueue(cfg.pubsub_topic)
        if cfg.queue_backend == "pubsub" and cfg.pubsub_topic
        else LocalAsyncIngestionQueue()
    )
    orchestrator = SutradharOrchestrator(
        settings=cfg,
        state_store=state_store,
        blob_store=blob_store,
        gateway=gateway,
        armor=armor,
        audit=audit,
        preview_manager=preview_manager,
        event_bus=event_bus,
        input_pipeline=input_pipeline,
    )
    voice_manager = VoiceSessionManager(
        armor=armor,
        audit=audit,
        on_create_plan=orchestrator.create_project_and_plan,
        on_revise_plan=orchestrator.revise_plan,
        on_get_project=state_store.get_project,
        on_approve_plan=orchestrator.approve_plan,
        live_model=cfg.live_voice_model,
        state_store=state_store,
    )

    return AppContainer(
        settings=cfg,
        event_bus=event_bus,
        state_store=state_store,
        blob_store=blob_store,
        registry=registry,
        router=router,
        gateway=gateway,
        armor=armor,
        audit=audit,
        preview_manager=preview_manager,
        ingestion_queue=ingestion_queue,
        orchestrator=orchestrator,
        voice_manager=voice_manager,
    )


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


async def get_current_owner(
    request: Request,
    x_sutradhar_user: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> str:
    container = get_container(request)
    if container.settings.auth_mode == "google_oauth":
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Google OAuth Bearer token required.")
        token = authorization.removeprefix("Bearer ").strip()
        try:
            from google.auth.transport import requests as google_requests
            from google.oauth2 import id_token

            info = id_token.verify_oauth2_token(token, google_requests.Request())
            return str(info.get("email") or info["sub"])
        except Exception as exc:
            raise HTTPException(status_code=401, detail=f"Invalid OAuth token: {exc}") from exc

    # Local dev mode: workspace isolation via header or default owner
    owner = (x_sutradhar_user or "owner@sutradhar.local").strip()
    return owner or "owner@sutradhar.local"
