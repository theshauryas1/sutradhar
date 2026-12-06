# Sutradhar — Local Setup & Google Cloud Deployment Guide

## 1. Local Development Setup

### Prerequisites
- Python 3.13 (`uv` package manager)
- Node.js 24+ / `npm`
- `GOOGLE_API_KEY` or `GEMINI_API_KEY` environment variable (or in `backend/.env`)

### Backend Setup & Verification
```powershell
cd d:\education\backend
uv sync --python 3.13 --extra dev
uv run ruff check src tests
uv run pytest -v
```

### Frontend Build & Dev
```powershell
cd d:\education\frontend
npm install
npm run build
```

### Run Integrated Server
```powershell
cd d:\education\backend
$env:SUTRADHAR_PORT="8010"
uv run python -m sutradhar
```
Open `http://127.0.0.1:8010`.

## 2. Environment Variables (`.env.example`)

| Variable | Local Default | Cloud Production Value |
|---|---|---|
| `SUTRADHAR_ENVIRONMENT` | `local` | `gcp` |
| `SUTRADHAR_STORAGE_BACKEND` | `sqlite` | `firestore` or `cloudsql` |
| `SUTRADHAR_BLOB_BACKEND` | `local` | `gcs` |
| `SUTRADHAR_ARMOR_BACKEND` | `local` | `gcp` |
| `SUTRADHAR_AUTH_MODE` | `local_dev` | `google_oauth` |
| `SUTRADHAR_QUEUE_BACKEND` | `local` | `pubsub` |
| `SUTRADHAR_LIVE_VOICE_MODEL` | `gemini-3.8-live` | `gemini-3.8-live` |
| `SUTRADHAR_PREVIEW_TTL_HOURS` | `24` | `24` |
| `SUTRADHAR_ENABLE_GCP_TELEMETRY` | `false` | `true` |

Optional GCP resource identifiers:
- `SUTRADHAR_GCP_PROJECT_ID`
- `SUTRADHAR_GCP_REGION` (default `us-central1`)
- `SUTRADHAR_CLOUD_SQL_DSN` (when `storage_backend=cloudsql`)
- `SUTRADHAR_GCS_BUCKET` (when `blob_backend=gcs`)
- `SUTRADHAR_MODEL_ARMOR_TEMPLATE` (when `armor_backend=gcp`)
- `SUTRADHAR_DOCUMENTAI_PROCESSOR` (for scanned PDF OCR)
- `SUTRADHAR_PUBSUB_TOPIC` (when `queue_backend=pubsub`)
- `SUTRADHAR_GOOGLE_OAUTH_CLIENT_ID` (for Google Sign-In UI)

## 3. Deploying to Google Cloud Run

Manifests live in `infra/gcp/`:
- `infra/gcp/Dockerfile.backend` — Control plane + built React UI (`uv pip install --system ".[gcp]"`).
- `infra/gcp/Dockerfile.gateway` — Standalone Central LLM Gateway & Model Router service.
- `infra/gcp/cloudbuild.yaml` — Builds frontend, builds & pushes Docker images to Artifact Registry, and deploys `sutradhar-gateway` and `sutradhar-control-plane` to Cloud Run.
- `infra/gcp/cloudrun-backend.yaml` & `infra/gcp/cloudrun-gateway.yaml` — Declarative Cloud Run service specs.

Submit a Cloud Build deployment (or run the automated setup script `infra/gcp/deploy.ps1`):
```powershell
.\infra\gcp\deploy.ps1 -ProjectId <PROJECT_ID>
```
Or manually:
```powershell
gcloud builds submit --config infra/gcp/cloudbuild.yaml --substitutions="_TAG=latest" .
```

### Live Cloud Run Deployment Notes
- **Vertex AI:** Set `GOOGLE_GENAI_USE_VERTEXAI=true`, `GOOGLE_CLOUD_PROJECT=$PROJECT_ID`, and `GOOGLE_CLOUD_LOCATION=us-central1` (Gemini Live uses `us-central1`; text/ADK models use `global`). Grant `roles/aiplatform.user` to the Cloud Run compute service account.
- **Persistence & Messaging:** Uses Firestore `(default)`, GCS (`<PROJECT_ID>-sutradhar-workspaces`), Pub/Sub (`sutradhar-events`), and Secret Manager (`sutradhar-google-api-key`).
- **Live URL:** `https://sutradhar-control-plane-409695228229.us-central1.run.app`
