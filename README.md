# Sutradhar — Autonomous Multi-Agent Software Engineering Platform

Sutradhar is a voice-controlled, multi-agent software engineering platform built around Google ADK, Gemini Live API, a centralized LLM Gateway & Model Router with disjoint primary/fallback pools ($P \cap F = \varnothing$), sandboxed MCP tool servers, independent QA & security review loops, 24-hour temporary previews, and human approval gates.

## Architecture Flowchart

```mermaid
flowchart LR
    Owner["Owner / User (Google OAuth / Local Identity)"] --> Live["Gemini Live API (gemini-3.8-live)"]
    Owner --> ArmorIn["Model Armor Input Screening"]
    Live --> ArmorIn
    ArmorIn --> Planner["Planning Agent (Google ADK)"]
    Planner --> Gate1{"Owner approves plan?"}
    Gate1 -- Revise --> Planner
    Gate1 -- Approved --> EngMgr["Engineering Manager (Google ADK)"]

    EngMgr --> Coding["Coding Agent (gemini-4-neon)"]
    EngMgr --> Analytics["Data Analytics Agent (gemini-4-hydrogen)"]
    Coding --> QA["Independent QA Agent (gemini-3.8-flash)"]
    Analytics --> QA
    QA -- Tests fail --> Coding
    QA -- Tests pass --> Security["Security Manager (gemini-4-carbon)"]
    Security -- Security issues --> Coding
    Security -- Approved --> DevOps["DevOps Agent"]

    Planner & Coding & Analytics & QA & Security & DevOps --> Gateway["Central LLM Gateway & Model Router (P ∩ F = ∅)"]
    Coding & Analytics & QA & Security & DevOps --> MCP["Sandboxed MCP Servers (Workspace, Data, Deploy)"]

    DevOps --> Preview["Temporary Preview (24h TTL)"]
    Preview --> Gate2{"Owner approves deployment?"}
    Gate2 -- Changes requested --> EngMgr
    Gate2 -- Approved --> Prod["Production Release"]
```

## Implemented Disjoint Model Allocation ($P \cap F = \varnothing$)

| Role | Primary Pool ($P$) | Fallback Pool ($F$) |
|---|---|---|
| Planning / Manager / DevOps | `gemini-4-hydrogen` | `gemini-3.5-flash`, `gemini-3.5-flash-lite` |
| Coding Agent | `gemini-4-neon` | `gemini-3.5-flash`, `gemma-4-31b-it` |
| Data Analytics Agent | `gemini-4-hydrogen` | `gemini-3.5-flash-lite`, `gemma-4-26b-a4b-it` |
| Independent QA Agent | `gemini-3.8-flash` | `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite` |
| Security Manager | `gemini-4-carbon` | `gemini-3.5-flash`, `gemma-4-31b-it` |
| Voice Concierge | `gemini-3.8-live` | Real-time Gemini Live WebSocket |

- $P \cap F = \varnothing$ is validated at startup by `ModelPoolConfig`.
- Coding and Independent QA share zero primary or fallback models.

## Documentation

- [Product Requirements Document (PRD)](docs/PRD.md)
- [System Architecture & Diagrams](docs/ARCHITECTURE.md)
- [Unified Architecture Take-Notes](docs/ARCHITECTURE_NOTES.md)
- [REST, SSE & Gemini Live WebSocket API](docs/API_AND_WEBSOCKET.md)
- [Codebase & File Guide](docs/CODEBASE_GUIDE.md)
- [Local Setup & Google Cloud Deployment](docs/DEPLOYMENT_AND_GCP.md)

## Local Quickstart

### 1. Configure environment
Ensure `GOOGLE_API_KEY` (or `GEMINI_API_KEY`) is exported, or copy `.env.example` to `backend/.env`.

### 2. Start Backend (FastAPI + Google ADK + MCP + Gateway + Live Bridge)
```powershell
cd d:\education\backend
uv sync --python 3.13 --extra dev
uv run python -m sutradhar
```
Backend runs at `http://127.0.0.1:8000` (and serves the built dashboard if `frontend/dist` exists).

### 3. Start Frontend Dev Server (Optional hot-reload mode)
```powershell
cd d:\education\frontend
npm install
npm run dev
```
Open `http://127.0.0.1:5173`.

## Running Tests & Verification

```powershell
cd d:\education\backend
uv run pytest -v
uv run ruff check src tests

cd d:\education\frontend
npm run build
```

## Deploying to Google Cloud Run

Deployment manifests live in `infra/gcp/`:
- `infra/gcp/cloudbuild.yaml`: Builds frontend, `sutradhar-gateway`, and `sutradhar-control-plane` images to Artifact Registry and deploys to Cloud Run.
- `infra/gcp/cloudrun-backend.yaml` & `infra/gcp/cloudrun-gateway.yaml`: Declarative Knative / Cloud Run service configs wired to Firestore, Cloud Storage, Secret Manager, and GCP Model Armor.
