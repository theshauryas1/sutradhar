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
| **Continuous Voice** | `gemini-3.8-live` | `gemini-live-2.5-flash-native-audio` | Fallback retiring **Dec 13, 2026** (temporary only). Note: `gemini-4-live` is not in official model lifecycle docs. |
| **Engineering Manager** | `gemini-4-neon` | `gemini-3.5-flash` | Coordinates engineering sub-agents & repair loops. |
| **Coding Agent** | `gemini-4-argon` | `gemini-3.7-flash` | Fallback noted as retiring **Jan 28, 2027**. |
| **Data Analytics / ML** | `gemini-4-hydrogen` | `gemini-3.5-flash-lite` | Conditional Vertex AI / BigQuery workloads. |
| **Independent QA Manager** | `gemini-3.8-flash` | `gemini-3.1-flash-lite` | Kept on a separate model family from Coding/EngMgr. |
| **Security Manager** | `gemini-4-carbon` | `gemini-3.8-flash-cyber` | Security audits, guardrails, vulnerability checks. |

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
