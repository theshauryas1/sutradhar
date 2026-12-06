# Sutradhar — Unified System Architecture Take-Notes

> Distilled from the **SUTRADHAR — Complete Unified System Architecture** specification (*Voice-Driven Agentic Workflow Automation · Google Cloud · Build with Gemini Hackathon*).

---

## 1. Core Concept & Workflow

Sutradhar is a voice-driven autonomous software engineering platform where teams plan a project through natural conversation, collaboratively modify the architecture, approve the plan, and delegate implementation, testing, security review, and deployment to a governed multi-agent system.

**Core Principles:**
- **Plan-first workflow** with explicit human approval gates (including spoken approval gates) before execution.
- **Hierarchical multi-agent execution** with independent QA and security validation.
- **Temporary preview + dashboard + cost controls** tailored for hackathon & GCP governance.

---

## 2. The 9-Layer Unified Architecture

1. **User Experience Layer:** Google OAuth, team collaboration, React live console (voice & text).
2. **Continuous Voice Interaction:** Gemini Live API (`gemini-3.8-live`), bidirectional audio, automatic VAD, turn detection, barge-in, session resumption.
3. **Multimodal Input Processing:** Images, PRDs, PDF, Word, PPT, Excel, CSV, database connections via Gemini Multimodal, Document AI, Cloud Run parsers, and Human-in-the-Loop (HITL) clarification.
4. **Security & Model Infrastructure:** Model Armor, LLM Gateway, Model Router, Fallback Registry, IAM.
5. **Planning & Human Approval:** Google ADK Planning Agent, Live Architecture Graph, persistent in-session decisions, owner feedback.
6. **Hierarchical Multi-Agent Engineering System:** Engineering Manager coordinating Coding, Data Analytics/ML, Independent QA Manager, Security Manager, and DevOps Manager (parallel execution, specialized sub-agents, automated repair loops).
7. **MCP Tool Infrastructure:** MCP Clients, Cloud Run MCP Servers, Google Cloud APIs, tool audit logs.
8. **Validation & Safety:** QA, Security Audit, Model Armor, output guardrails, spoken read-back.
9. **Build, Preview & Deployment:** Cloud Build, Artifact Registry, Cloud Run 24h temporary preview, human approval, production deployment.

**Cross-Cutting Infrastructure:** Cloud Storage, Firestore, Cloud SQL, BigQuery, Secret Manager, Cloud Logging, Cloud Monitoring, Cloud Trace, Cloud Billing.

---

## 3. Continuous Voice & Interruption Mechanics

- **Single-click continuous session:** Native audio input/output via `gemini-3.8-live` (no separate STT/TTS pipeline).
- **Bidirectional streaming** with automatic Voice Activity Detection (VAD), turn detection, and **barge-in** (user can interrupt AI mid-response).
- **Language support:** English, Hindi, and Hinglish (including mixed-language sentences).
- **Resilience:** Session resumption handles, context window compression for longer sessions, automatic reconnection, mute/resume/end controls.
- **Security:** Server-side `VoiceSessionManager`; never expose permanent GCP credentials or API keys in frontend code.

---

## 4. Multimodal Input & HITL Clarification

- **Supported inputs:** Images, PRDs, PDF, Word, PPT, Excel, CSV, and database connections.
- **Processing stack:** Gemini Multimodal, Document AI, Cloud Run parsers.
- **HITL rule:** Ambiguous inputs (e.g., unclear Excel schemas, DB structures, diagrams, or docs) trigger human clarification before planning/execution proceeds.

---

## 5. Model Routing & Disjoint Fallback Pools

> [!IMPORTANT]
> Primary and fallback pools are **disjoint**, and the **Independent QA Manager** uses a different model from the Coding Agent and Engineering Manager to avoid self-review bias.

| Role | Primary Model | Fallback Model | Lifecycle / Notes |
| :--- | :--- | :--- | :--- |
| **Continuous Voice** | `gemini-3.8-live` | Real-time WebSocket resumption | Google Gemini Live API (`GOOGLE_API_KEY`). |
| **Planning & Coding** | `openai/gpt-oss-120b` (Groq) | `qwen/qwen3.8-27b` (Groq), `minimaxai/minimax-m3.1-flash` (NVIDIA NIM) | Same primary model for Planning & Coding; paced for Groq free-tier limits (~30 RPM, 8,000 TPM). |
| **Engineering Manager / Analytics / DevOps** | `openai/gpt-oss-120b` (Groq) | `qwen/qwen3.8-27b` (Groq), `minimaxai/minimax-m3.1-flash` (NVIDIA NIM) | Coordinates engineering tasks & build/preview. |
| **Independent QA & Security Manager** | `openai/gpt-oss-20b` (Groq) | `nvidia/nemotron-3.5-lightning-30b-a3b` (NVIDIA NIM), `gemini-3.5-flash-lite` | Isolated from Planning/Coding models (`CODING ∩ QA = ∅`) to avoid self-review bias. |

All model calls pass through **Model Armor -> LLM Gateway -> Model Router -> Fallback Registry** under IAM controls.

---

## 6. Execution, Validation & Deployment Rules

- **Automated Repair Loops:** Engineering Manager dispatches parallel specialized agents; Independent QA & Security Manager validate outputs and trigger repair loops on failure.
- **Spoken Read-Back & Approval Gates:** Validation summaries and deployment readiness are surfaced back to the user for explicit (including spoken) approval.
- **24-Hour Temporary Previews:** Cloud Build -> Artifact Registry -> Cloud Run deploys temporary previews with a **24-hour expiry** prior to human-approved production promotion.
- **MCP Governance:** Agents interact with external/GCP tools through Cloud Run MCP Servers with full tool audit logs.

---

## 7. Data Retention & Hackathon Cost Controls

- **Session Retention Policy:** Temporary conversation transcripts and intermediate planning drafts are **deleted post-session**, while **final deliverables and a short summary** are retained.
- **Cost Controls:** Tracked against the **\$100 GCP hackathon credit** budget via Cloud Billing, Cloud Monitoring, Cloud Logging, and Cloud Trace.

---

## 8. Live Prototype Implementation Notes (Cloud Run + Vertex AI)

- **Auth & Isolation:** Google-only OAuth (`SUTRADHAR_AUTH_MODE=google_oauth`); each owner sees only their own projects, memory, and workspace files.
- **Per-Account Memory (`AccountMemory`):** Plain-text 2–4 line summary (`GET/PUT/DELETE /api/memory`) stored per account, injected into voice & planning prompts, auto-refreshed after plans/builds/voice sessions, and editable/deletable in the sidebar.
- **Chat-First Flow & Live Coding:** Plan appears in chat with a **Download Plan** (`.md`) button; no files are generated until owner approval. After approval, coding tasks stream real-time `coding.activity` and `file.ready` SSE events to the **Live Coding Activity** feed (`openai/gpt-oss-120b`, serialized & TPM-paced for Groq free tier), while Independent QA and Security (`openai/gpt-oss-20b`, fallback `nvidia/nemotron-3.5-lightning-30b-a3b` → `gemini-3.5-flash-lite`) run in parallel with a 2-try repair cap (surfacing only real blockers).
- **Delivery (Preview + ZIP):** Stops at the 24-hour temporary preview + single **Download ZIP** (`GET /api/projects/{id}/download`), skipping production deployment for hackathon speed and cost safety.
- **Active Disjoint Model Pools (`P ∩ F = ∅`, `CODING ∩ QA = ∅`):**
  - Primary `P`: `openai/gpt-oss-120b` (Planning, Coding, Concierge, Analytics, DevOps, Input Processor), `openai/gpt-oss-20b` (QA, Security)
  - Fallback `F`: `qwen/qwen3.8-27b`, `minimaxai/minimax-m3.1-flash` (Planning/Coding/Analytics/DevOps fallback); `nvidia/nemotron-3.5-lightning-30b-a3b`, `gemini-3.5-flash-lite` (QA/Security fallback)
  - Voice Live: `gemini-3.8-live` via Gemini Live API (`GOOGLE_API_KEY`) with live mid-session `EN` / `HI` switching.
