# Sutradhar — Product Requirements Document (PRD)

## 1. Executive Summary
**Sutradhar** is an AI-powered, voice-controlled, multi-agent software engineering platform built on Google Cloud technologies (Google ADK, Gemini Live API, Gemini 4/3.5 models, and Model Context Protocol). Users describe software ideas naturally in **English, Hindi, or Hinglish**—optionally attaching UI screenshots, PRDs, Office documents, Excel/Parquet/CSV datasets, or read-only database connections—and Sutradhar plans, builds, independently tests, security-reviews, previews, and deploys applications with mandatory human approval gates.

## 2. Target Users & Personas
- **Product Owners / Builders:** Want to turn natural-language or spoken ideas (plus existing spreadsheets/PRDs/screenshots) into working, tested, deployable apps without writing boilerplate.
- **Engineering Teams / Hackathon Builders:** Need an observable, controllable multi-agent pipeline with strict separation between code generation, QA testing, and security auditing.

## 3. Core Functional Requirements

### FR-1: Continuous Voice & Text Interaction
- **FR-1.1:** Provide a real-time, bidirectional voice conversation mode powered by `gemini-3.8-live` (`/ws/live`) with continuous 16kHz PCM microphone capture, 24kHz audio playback, automatic VAD, and instant barge-in interruption.
- **FR-1.2:** Support English, Hindi, and Hinglish code-switching without forcing English-only prompts.
- **FR-1.3:** Preserve conversation context across `go_away` and WebSocket reconnects using session resumption handles.
- **FR-1.4:** Provide a **Files & Architecture** tab inside the voice UI (`POST /api/voice/blueprint`) that generates an architecture explanation, Input → Output flowchart, and downloadable Markdown/Mermaid files from the voice discussion.

### FR-2: Multimodal Input & Context Processing Pipeline
- **FR-2.1:** Accept optional uploads (`PNG/JPG/JPEG/WEBP`, `PDF`, `DOCX`, `PPTX`, `XLSX/XLSM/XLS`, `CSV`, `JSON`, `Parquet`, `TXT/MD`) and read-only database connections (`PostgreSQL`, `MySQL`, `BigQuery`, `SQLite`).
- **FR-2.2:** Profile Excel/CSV/Parquet datasets (sheets, columns, types, missing values, duplicates, candidate primary keys, cross-sheet relationships, max 3 sample rows) without dumping large datasets into LLM context.
- **FR-2.3:** **Human-in-the-Loop (HITL) Clarification Gate:** If any uploaded resource's purpose or schema is ambiguous (e.g., an Excel file without clear intent or a scanned PDF), pause in `awaiting_context_clarification` and ask the user to confirm before planning.
- **FR-2.4:** Produce a verified `UnifiedProjectContext` with preserved file references (`.sutradhar_uploads/`) for the Planning Agent.

### FR-3: Planning & Human Approval Gate 1
- **FR-3.1:** Planning Agent converts `UnifiedProjectContext` into a structured `DevelopmentPlan` (modules, tech stack, dependency-ordered tasks, acceptance criteria, security requirements).
- **FR-3.2:** Execution pauses in `awaiting_plan_approval`; owners can **Approve** or **Request Revisions** (`POST /api/projects/{id}/plan/revise`).

### FR-4: Multi-Agent Engineering, Independent QA & Security Loops
- **FR-4.1:** Google ADK `LlmAgent`s execute tasks via `GatewayRoutedLlm` and sandboxed `McpToolset` servers.
- **FR-4.2:** **Independent QA Separation:** Coding Agent (`gemini-4-neon`) writes code; a separate Independent QA Agent (`gemini-3.8-flash`) with **read-only** workspace MCP tools runs checks (`pytest -q`) and returns failures to Coding for repair.
- **FR-4.3:** **Security Review:** Security Manager (`gemini-4-carbon`, read-only) + Model Armor output screening inspect generated code before build/preview.

### FR-5: Central LLM Gateway & Disjoint Model Router ($P \cap F = \varnothing$)
- **FR-5.1:** All agent LLM traffic routes through `CentralLLMGateway` and `ModelRouter`.
- **FR-5.2:** Primary pool $P$ and Fallback pool $F$ must remain strictly disjoint ($P \cap F = \varnothing$), and Coding and Independent QA cannot share primary or fallback models.
- **FR-5.3:** On `429`/timeout/`5xx`/simulated outage, automatically fail over to Pool $F$; if all eligible models are unavailable, preserve completed tasks and pause in `paused_model_unavailable`.

### FR-6: Temporary Preview (24h TTL) & Deployment Approval Gate 2
- **FR-6.1:** DevOps Agent generates `Dockerfile` + `cloudbuild.yaml` and launches a temporary preview (`/preview/{project_id}/...`) expiring after 24 hours (`410 Gone` once expired).
- **FR-6.2:** Owner inspects the preview and either approves production promotion (`/production/{project_id}/...`) or requests changes back to the Coding Agent.

## 4. Non-Functional Requirements
- **Security:** Model Armor prompt-injection/shell-injection screening, secret redaction in logs/DB URIs, workspace path-traversal blocking, owner-level workspace/session isolation, and persistent audit trails.
- **Observability:** Real-time SSE telemetry (`/api/events`), token/cost/latency routing logs, chaos outage toggles, and structured Cloud Logging JSON output.
- **Dual-Mode Portability:** Runs 100% locally (SQLite + local filesystem + `asyncio` queue) and switches via environment variables to GCP (Firestore / Cloud SQL, GCS, Pub/Sub, Document AI, GCP Model Armor, Google OAuth).
