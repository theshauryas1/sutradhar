# Sutradhar — System Architecture

## 1. End-to-End Architecture Overview

Sutradhar is organized into **9 cohesive layers** (the 8 core platform layers plus the Multimodal Input & Context Processing Pipeline between User Input and Planning):

```mermaid
flowchart TB
    subgraph L1["1. User Interaction & Auth"]
        User["Owner (Local Identity / Google OAuth)"]
        Live["Gemini Live API (gemini-3.8-live)"]
        ArmorIn["Model Armor Input Screening"]
    end

    subgraph L1b["2. Multimodal Input & Context Processing"]
        Ingest["Ingestion & Preservation (.sutradhar_uploads / GCS)"]
        Lang["English / Hindi / Hinglish Intent"]
        Parsers["Parsers: Excel, XLS, Parquet, CSV, JSON, PDF/DocAI, DOCX, PPTX, Images, DB"]
        Clarify{"Resource Purpose Clear?"}
        HITL["HITL Clarification Gate"]
        Context["UnifiedProjectContext"]
    end

    subgraph L2["3. Planning & Gate 1"]
        Planner["ADK Planning Agent (openai/gpt-oss-120b)"]
        Gate1{"Owner Approves Plan?"}
    end

    subgraph L3["4. Google ADK Multi-Agent Engineering"]
        EngMgr["Engineering Manager"]
        Coding["Coding Agent (openai/gpt-oss-120b)"]
        Analytics["Data Analytics Agent (openai/gpt-oss-120b)"]
        QA["Independent QA Agent (openai/gpt-oss-20b)"]
        Security["Security Manager (openai/gpt-oss-20b)"]
        DevOps["DevOps Agent"]
    end

    subgraph L4["5. Central LLM Gateway & Model Router"]
        GW["CentralLLMGateway + GatewayRoutedLlm"]
        Router["ModelRouter (P ∩ F = ∅, Coding ≠ QA)"]
    end

    subgraph L5["6. Sandboxed MCP Infrastructure"]
        WS_MCP["Workspace MCP (role-enforced read/write + pytest)"]
        Data_MCP["Data MCP"]
        Deploy_MCP["Deploy MCP"]
        Git_MCP["GitHub MCP"]
        GCP_MCP["Google Cloud MCP"]
    end

    subgraph L6["7. Build, Preview & Gate 2"]
        Preview["Temporary Preview (24h TTL)"]
        Gate2{"Owner Approves Deploy?"}
        Prod["Production Release"]
    end

    User --> Live & ArmorIn
    Live & ArmorIn --> Ingest --> Lang --> Parsers --> Clarify
    Clarify -- No --> HITL --> Clarify
    Clarify -- Yes --> Context --> Planner --> Gate1
    Gate1 -- Revise --> Planner
    Gate1 -- Approved --> EngMgr
    EngMgr --> Coding & Analytics
    Coding & Analytics --> QA
    QA -- Fail --> Coding
    QA -- Pass --> Security
    Security -- Issues --> Coding
    Security -- Approved --> DevOps --> Preview --> Gate2
    Gate2 -- Changes --> EngMgr
    Gate2 -- Approved --> Prod

    Planner & Coding & Analytics & QA & Security & DevOps --> GW --> Router
    Coding & Analytics & QA & Security & DevOps --> WS_MCP & Data_MCP & Deploy_MCP & Git_MCP & GCP_MCP
```

## 2. Disjoint Model Pool Architecture ($P \cap F = \varnothing$)

Enforced at startup and config updates by `ModelPoolConfig` in `backend/src/sutradhar/gateway/registry.py`:

| Agent Role | Primary Pool ($P$) | Fallback Pool ($F$) | Tool Support |
|---|---|---|---|
| `coding` | `openai/gpt-oss-120b` | `qwen/qwen3.8-27b`, `minimaxai/minimax-m3.1-flash` | Yes |
| `qa` | `openai/gpt-oss-20b` | `nvidia/nemotron-3.5-lightning-30b-a3b`, `gemini-3.5-flash-lite` | Yes |
| `security` | `openai/gpt-oss-20b` | `nvidia/nemotron-3.5-lightning-30b-a3b`, `gemini-3.5-flash-lite` | Yes |
| `data_analytics` | `openai/gpt-oss-120b` | `qwen/qwen3.8-27b`, `minimaxai/minimax-m3.1-flash` | Yes |
| `planner` / `engineering_manager` / `devops` / `input_processor` | `openai/gpt-oss-120b` | `qwen/qwen3.8-27b`, `minimaxai/minimax-m3.1-flash` | Yes |
| `concierge` (Live Voice) | `gemini-3.8-live` | Real-time WebSocket resumption / `send_client_content` | Non-blocking Live tools |

## 3. Continuous Voice-to-Voice Architecture

```mermaid
sequenceDiagram
    participant U as User Mic (16kHz PCM)
    participant UI as ContinuousVoiceInterface
    participant VSM as VoiceSessionManager (/ws/live)
    participant GL as Gemini Live (gemini-3.8-live)
    participant ST as Sutradhar Orchestrator

    U->>UI: Continuous audio stream (echoCancellation)
    UI->>VSM: WebSocket JSON {type: "audio", data: base64}
    VSM->>GL: send_realtime_input(audio=Blob)
    GL-->>VSM: audio chunks (24kHz) + transcripts + resumption_handle
    VSM-->>UI: {type: "audio"} + {type: "output_transcript"}
    U->>UI: User speaks over AI (barge-in)
    GL-->>VSM: server_content.interrupted = true
    VSM-->>UI: {type: "interrupted"} -> flush AudioBufferSourceNodes
    GL-->>VSM: tool_call (create_sutradhar_plan / generate_voice_blueprint)
    VSM->>ST: Execute asynchronously (NON_BLOCKING)
    VSM-->>GL: send_tool_response
    GL-->>VSM: go_away (connection lifetime)
    VSM->>GL: Seamless reconnect with session_resumption.handle
```

## 4. Security & Governance Boundaries
1. **Prompt & Output Screening:** `ModelArmorScreener` inspects user prompts, revisions, clarifications, and generated files.
2. **Credential Isolation:** Database passwords/tokens in URIs are stripped (`sanitize_db_connection_string`) before storage, logging, or LLM calls; permanent API keys stay on the backend.
3. **MCP Role Enforcement:** `WorkspaceSandbox` disables `write_workspace_file` and `delete_workspace_file` when `role` is `qa` or `security`, and blocks path traversal and shell chaining operators (`;`, `&&`, `||`, `|`, `` ` ``, `$(`).
4. **Audit Trail:** All approvals, Model Armor blocks, MCP calls, router chaos toggles, and voice tool invocations emit `AuditLogEntry` records.
