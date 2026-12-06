# Sutradhar — API, SSE & WebSocket Reference

## 1. Authentication Headers
- **Local Dev Mode (`SUTRADHAR_AUTH_MODE=local_dev`):** Pass `X-Sutradhar-User: <email_or_id>` (defaults to `owner@sutradhar.local`). All projects, files, and voice sessions are isolated by `owner_id`.
- **Google OAuth Mode (`SUTRADHAR_AUTH_MODE=google_oauth`):** Pass `Authorization: Bearer <google_id_token>`.

## 2. REST Endpoints (`/api`)

### Health & Auth
- `GET /api/health` — Returns backend status, active adapters (`storage_backend`, `armor_backend`, `queue_backend`), `live_voice_model`, and `router_invariants`.
- `GET /api/auth/config` — Returns `{ auth_mode, google_oauth_client_id }`.
- `GET /api/auth/me` — Returns authenticated `{ owner_id, auth_mode, provider }`.

### Projects, Multimodal Intake & Approvals
- `GET /api/projects` — List projects owned by the caller.
- `POST /api/projects` — Create a text-only project (`{ name, prompt, source }`), run Model Armor, and generate a `DevelopmentPlan`.
- `POST /api/projects/ingest` — Multipart form-data intake (`name`, `prompt`, `files[]`, `file_descriptions_json`, `databases_json`). Runs the Multimodal Input Pipeline; pauses in `awaiting_context_clarification` if any resource is ambiguous.
- `GET /api/projects/{project_id}` — Fetch full `ProjectRecord`.
- `POST /api/projects/{project_id}/context/clarify` — Submit `{ answers: { question_id: answer } }` to resolve HITL questions, build `UnifiedProjectContext`, and trigger the Planning Agent.
- `POST /api/projects/{project_id}/plan/revise` — Revise plan (`{ feedback }`) before approval.
- `POST /api/projects/{project_id}/plan/approve` — Approve Gate 1 and start asynchronous Google ADK execution.
- `POST /api/projects/{project_id}/resume` — Resume a `paused_model_unavailable` project from its last durable checkpoint.
- `POST /api/projects/{project_id}/deploy/approve` — Gate 2 decision (`{ approved: bool, feedback?: string }`): promotes preview to production or sends changes back to Coding.

### Workspace Files, Logs & Previews
- `GET /api/projects/{project_id}/files` — List generated files in the project's isolated workspace.
- `GET /api/projects/{project_id}/files/{file_path}` — Read raw file content.
- `GET /api/projects/{project_id}/routing-logs` — List `RoutingLogEntry` records (model selected, primary vs fallback, latency, tokens, USD cost).
- `GET /api/projects/{project_id}/audit-logs` — List `AuditLogEntry` records.
- `GET /preview/{project_id}/{file_path}` — Serve 24-hour temporary preview assets (`410 Gone` if expired).
- `GET /production/{project_id}/{file_path}` — Serve owner-approved production assets (`403` if not promoted).

### Central LLM Gateway & Model Router Controls
- `GET /api/router/snapshot` — Disjoint pool verification, per-model health/latency/tokens/cost, and recent routing logs.
- `POST /api/router/chaos/{model_id}` — Toggle simulated outage (`{ down: bool, reason?: string }`).
- `POST /api/router/reset/{model_id}` — Reset circuit breaker and restore quota.
- `POST /api/armor/screen` — Test Model Armor input screening (`{ text }`).

### Voice Blueprint & TTS
- `POST /api/voice/tts` — Synthesize spoken audio (`{ text, language }`) via `gemini-3.8-flash-lite-tts`.
- `POST /api/voice/blueprint` — Generate `{ title, summary, input_to_output_steps, architecture_layers, mermaid_flowchart, markdown_doc }` from voice transcripts (`{ transcripts, project_id, topic, language }`).

### Live Event Stream (SSE)
- `GET /api/events?project_id=...` — Server-Sent Events stream (`project.updated`, `context.clarification_needed`, `plan.ready`, `task.started`, `coding.activity`, `file.ready`, `task.completed`, `qa.passed`, `qa.failed`, `security.approved`, `preview.ready`, `deployment.completed`, `router.decision`, `router.health`, `security.audit`).

## 3. Gemini Live WebSocket (`/ws/live`)
Query params: `owner_id`, `lang` (`en` | `hi`), optional `project_id`, optional `session_id` (for seamless reconnection).

- **Client → Server JSON Frames:**
  - `{"type": "audio", "data": "<base64 16kHz PCM16>"}`
  - `{"type": "audio_end"}`
  - `{"type": "text", "text": "..."}`
  - `{"type": "end_session"}`
  - `{"type": "ping"}`
- **Server → Client JSON Frames:**
  - `{"type": "ready", "session_id": "...", "resumed": bool, "model": "gemini-3.8-live", ...}`
  - `{"type": "audio", "data": "<base64 24kHz PCM16>", "mime_type": "audio/pcm;rate=24000"}`
  - `{"type": "input_transcript", "text": "...", "armor_verdict": {...}}`
  - `{"type": "output_transcript", "text": "..."}`
  - `{"type": "interrupted"}` / `{"type": "turn_complete"}` / `{"type": "reconnecting"}`
  - `{"type": "plan_created", "project_id": "..."}` / `{"type": "project_updated", "project_id": "..."}` / `{"type": "blueprint_requested", "topic": "..."}`
  - `{"type": "session_ended"}` / `{"type": "blocked"}` / `{"type": "error"}`
