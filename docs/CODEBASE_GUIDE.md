# Sutradhar — Codebase & File Guide

## Backend (`backend/src/sutradhar/`)

### Core & Configuration
- `config.py` — `Settings` (Pydantic Settings with `SUTRADHAR_` env prefix): local vs GCP adapter toggles (`storage_backend`, `blob_backend`, `armor_backend`, `auth_mode`, `queue_backend`), retry limits, preview TTL (`24h`), and `live_voice_model`.
- `models.py` — Core domain models (`ProjectRecord`, `ProjectStage`, `AgentRole`, `DevelopmentPlan`, `TaskRecord`, `QAReport`, `SecurityReport`, `PreviewDeployment`, `IngestedResource`, `ClarificationQuestion`, `UnifiedProjectContext`, `RoutingLogEntry`, `AuditLogEntry`).
- `events.py` — In-memory `EventBus` broadcasting SSE updates to connected dashboard clients.
- `telemetry.py` — `CloudJsonFormatter` and optional Google Cloud Logging setup.
- `__main__.py` — Uvicorn entrypoint serving FastAPI + built `frontend/dist`.

### Central LLM Gateway & Model Router (`gateway/`)
- `gateway/registry.py` — `ModelRegistry` and `ModelPoolConfig` enforcing $P \cap F = \varnothing$ (`PoolOverlapError`) and Coding $\neq$ QA isolation (`RoleIsolationError`).
- `gateway/router.py` — `ModelRouter` tracking per-model health (`healthy`, `degraded`, `circuit_open`, `quota_exhausted`, `simulated_down`), latency EMA, quota, and chaos toggles.
- `gateway/client.py` — `CentralLLMGateway` (automatic failover across Pool $F$, token/cost telemetry) and `GatewayRoutedLlm(BaseLlm)` for Google ADK agents.
- `gateway/standalone_app.py` — Independently deployable FastAPI microservice for the Gateway & Router on Cloud Run.

### Multimodal Input Processing (`ingestion/`)
- `ingestion/parsers.py` — Isolated parsers for `.xlsx`/`.xlsm` (`openpyxl`), `.xls` (`xlrd`), `.parquet` (`pyarrow`), `.csv`, `.json`, `.pdf` (`pypdf` + Document AI OCR), `.docx`, `.pptx`, images (`Pillow`), and read-only DB introspection (`sqlite`, `postgresql`, `mysql`, `bigquery`) with URI credential redaction.
- `ingestion/pipeline.py` — `MultimodalInputPipeline`: preserves originals in `.sutradhar_uploads/`, detects English/Hindi/Hinglish, classifies resources, raises HITL `ClarificationQuestion`s when uncertain, and builds `UnifiedProjectContext`.
- `ingestion/queue.py` — `LocalAsyncIngestionQueue` (`asyncio`) and `GCPPubSubIngestionQueue` (`google-cloud-pubsub`).

### Agents & Voice (`agents/`)
- `agents/prompts.py` — System instructions for Planning, Coding, Data Analytics, Independent QA, Security Manager, DevOps, and Gemini Live Concierge.
- `agents/orchestrator.py` — `SutradharOrchestrator`: coordinates Planning, Gate 1, ADK `LlmAgent` + `Runner` + `McpToolset` execution, QA repair loops, Security remediation loops, DevOps preview creation, Gate 2, and `PAUSED_MODEL_UNAVAILABLE` recovery.
- `agents/voice_session_manager.py` — `VoiceSessionManager`: manages `gemini-3.8-live` WebSocket sessions, `SessionResumptionConfig`, `go_away` reconnects, exponential backoff, and non-blocking voice tools.
- `agents/live_concierge.py` — Initial Gemini Live concierge module (superseded on `/ws/live` by `VoiceSessionManager`).

### Sandboxed MCP Servers (`mcp_servers/`)
- `mcp_servers/workspace_mcp.py` — `WorkspaceSandbox` + stdio `MCPServer` (`list_workspace_files`, `read_workspace_file`, `search_workspace`, `run_workspace_checks`, plus `write_workspace_file` / `delete_workspace_file` blocked for `qa` and `security` roles).
- `mcp_servers/deploy_mcp.py` — `DeploySandbox` + stdio `MCPServer` (`inspect_build_readiness`, `generate_cloud_run_bundle`).
- `mcp_servers/data_mcp.py` — `DataSandbox` + stdio `MCPServer` (`inspect_data_files`, `validate_json_dataset`).
- `mcp_servers/github_mcp.py` — `GitHubSandbox` + stdio `MCPServer` (`git_status`, `git_init_and_commit`, `git_diff`, `github_create_repo_and_push`).
- `mcp_servers/gcp_mcp.py` — `GCPSandbox` + stdio `MCPServer` (`inspect_gcp_config`, `list_cloud_run_services`, `list_gcs_buckets`, `validate_cloudbuild_manifest`).

### Security, Storage, Preview & API
- `security/armor.py` & `security/audit.py` — `ModelArmorScreener` (local + GCP REST adapter), `redact_secrets`, and `AuditLogger`.
- `storage/base.py`, `storage/sqlite_store.py`, `storage/gcp_adapters.py` — `StateStore` / `BlobStore` interfaces, local SQLite/filesystem stores, and `FirestoreStateStore`, `CloudSQLPostgresStateStore`, `GCSBlobStore`.
- `preview/manager.py` — `PreviewManager` enforcing 24-hour TTL expiration and production promotion.
- `api/deps.py`, `api/routes.py`, `api/app.py` — FastAPI DI container, auth, REST/SSE/WebSocket routes, and preview/production static file serving.

## Frontend (`frontend/src/`)
- `App.tsx` — 3-column Royal Blue & Purple glassmorphic shell with Pitch Black dark mode, view switcher, composer with multimodal upload drawer, and collapsible `Your Files` panel.
- `hooks/useGeminiLive.ts` — Continuous 16kHz mic capture, 24kHz audio playback, instant barge-in flushing, 8 UI states, and automatic WebSocket reconnection.
- `components/ContinuousVoiceInterface.tsx` — Dedicated Voice-to-Voice Orb stage + **Files & Architecture** tab (Input → Output flowchart, layers, downloadable Markdown/Mermaid).
- `components/ProjectSidebar.tsx` — Project list, Light/Pitch Black toggle, English/Hindi selector, and Workspace Identity / Google Sign-In.
- `components/RightFilesPanel.tsx` — Collapsible `Your Files` code viewer, Copy/Download actions, live preview shortcut, and Audit JSON export.
- `components/ContextClarificationPanel.tsx`, `PlanApprovalPanel.tsx`, `AgentPipelinePanel.tsx`, `RouterMonitorPanel.tsx`, `WorkspacePreviewPanel.tsx`, `ArchitectureDiagram.tsx` — Interactive pipeline, HITL, router chaos/cost, preview, and architecture map views.

## Tests (`backend/tests/`)
- `test_model_router.py` — Pool disjointness, Coding/QA isolation, failover, exhaustion.
- `test_security_armor.py` — Prompt/shell injection blocking and secret redaction.
- `test_mcp_workspace.py` — Sandbox path traversal, read-only QA enforcement, ADK `McpToolset` stdio connection.
- `test_multimodal_ingestion.py` — Excel multi-sheet profiling, Hinglish detection, DB redaction, HITL clarification flow.
- `test_voice_session.py` — Hinglish voice turn, barge-in interruption, `go_away` resumption handle, non-blocking tool call, `end_session`, cross-user isolation, and `/api/voice/blueprint`.
- `test_workflow_e2e.py` — Full Plan → Revise → Approve → Coding (with failover) → QA fail/repair/pass → Security → Preview (24h TTL) → Deploy + task recovery.
- `test_api.py` & `test_extensions.py` — REST isolation, Model Armor `403`, Parquet, SQLite introspection, GitHub/GCP MCPs, local queue, and auth config.
