# Natural Language SQLite MCP Server & AI Agent Playground

A full-stack **Model Context Protocol (MCP)** platform written in Python, FastAPI, React, TypeScript, and SQLite. It preserves a standalone stdio MCP server (`server.py`) exposing **8 strictly validated SQLite tools** while adding a **FastAPI bridge**, **official MCP stdio client (`ClientSession`)**, **OpenAI-compatible / Anthropic Claude AI agent orchestration**, **deterministic offline rule mode**, **mandatory server-side write confirmations**, and a **7-view React developer console**.

---

## 1. Architecture Overview

```text
React 19 + TypeScript Frontend (Vite, 7 Views)
        │  HTTP / JSON + Session-Bound Approval Calls
        ▼
FastAPI Bridge (bridge/main.py — 15 /api/* Endpoints, CORS & Input Guards)
        ├──► Server-Side ApprovalManager (bridge/approvals.py — Protects Writes)
        ├──► AgentOrchestrator (bridge/agent/)
        │       ├── Mode 1: Live AI (OpenAI-compatible / Anthropic Claude)
        │       └── Mode 2: Offline Deterministic Regex Rules (Non-LLM)
        │
        ▼  Official Python MCP Client (ClientSession + stdio_client)
MCP Server Subprocess (server.py — JSON-RPC 2.0 over stdin/stdout, logs on stderr)
        │  Pydantic v2 Validation (src/models.py, src/validation.py)
        ▼
8 Domain Tools (src/tools.py) ──► Parameterized SQLite DAO (src/database.py, WAL/FK/ACID)
```

> **Trust Boundary:** The FastAPI bridge enforces write confirmation (`create_task`, `update_task_status`), session binding, argument-digest checks, and expiration on web/API routes. When `server.py` is launched standalone by a trusted local MCP host (e.g., Claude Desktop), the host/client controls user confirmation.

---

## 2. Verified Component Inventory

- **MCP Server (`server.py`, `src/`):**
  - Official Python `mcp` SDK (`2.x` `MCPServer` with v1 `FastMCP` fallback), JSON-RPC 2.0 over `stdio`, logging strictly isolated to `stderr`.
  - **8 Registered MCP Tools:** `list_tasks`, `get_task`, `search_tasks`, `list_projects`, `get_project_tasks`, `create_task`, `update_task_status`, `get_task_summary`.
  - **MCP Error Signalling:** Failed tool calls return `CallToolResult(..., is_error=True)` with structured JSON (`success`, `error_type`, `error`), distinguishing `validation_error`, `not_found`, `database_error`, and `internal_error`.
  - **Pydantic v2 Validation:** Every tool validates inputs and outputs against strict models (`extra="forbid"`, boolean-as-int rejection, enum validation, whitespace stripping, ISO date parsing, length bounds) in [src/models.py](src/models.py).
- **SQLite Database (`src/database.py`):**
  - Normalized relational tables: `projects`, `tasks`, and `task_projects` junction table with `ON DELETE CASCADE` foreign keys, `CHECK` constraints, `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 5000`, ACID transactions, and `?` parameterized queries (no raw SQL execution tool).
- **FastAPI Bridge (`bridge/`):**
  - **15 Unique `/api/*` Method+Path Endpoints** across `tools`, `chat`, `approvals`, `inspector`, `database` (read-only explorer), and `system` routers (counting methodology: distinct `(HTTP method, path)` pairs under `/api/*` in OpenAPI schema, excluding auto-generated Swagger/OpenAPI routes `/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`, static `/assets` mount, and the SPA `GET /{full_path:path}` fallback).
  - Manages persistent `stdio_client` + `ClientSession` lifecycle with asyncio locks, per-tool execution timeouts (no unsafe auto-retries on write timeouts), overall agent request timeouts, secret redaction in traces, and configurable CORS (`CORS_ORIGINS`).
- **Two Explicit Execution Modes:**
  1. **Live AI Mode (`live_ai`):** Dynamically converts discovered MCP JSON Schemas for OpenAI-compatible (`/chat/completions`, including OpenAI, Groq, local Ollama) or Anthropic (`/messages`) APIs, preserves multi-tool calls, enforces max iterations and loop detection, treats tool outputs as untrusted data, and resumes multi-step workflows across write approvals.
  2. **Offline Mode (`offline`):** Explicit non-LLM deterministic regex/keyword matcher supporting read queries, single-step writes (with approval), and refusal of raw SQL / destructive deletes / unknown entities. Never presented as LLM reasoning and never used as a silent fallback when Live AI fails.
- **React 19 Frontend (`frontend/`):**
  - 7 views: Overview, AI Chat (with multi-step trace badges & inline write approval cards), Tool Explorer (with write confirmation prompt), Execution Inspector (JSON-RPC 2.0 request/response payload trace), Database Explorer, Execution History, and Settings.

---

## 3. Prerequisites & Installation

- **Python:** 3.11+ (verified on Python 3.12.10)
- **Node.js:** 20+ / npm (for building or running React frontend)

### Backend Setup
```bash
python -m venv .venv
# Windows:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
python scripts/init_db.py
python scripts/seed_db.py
```

### Frontend Build
```bash
cd frontend
npm ci
npm run build
cd ..
```

---

## 4. Environment Configuration

Copy `.env.example` to `.env` (never commit `.env` or real API keys):

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `DB_PATH` | `data/tasks.db` | SQLite database file path |
| `DEFAULT_EXECUTION_MODE` | `offline` | Default chat mode (`offline` or `live_ai`) |
| `CORS_ORIGINS` | Localhost dev ports | Comma-separated allowed browser origins |
| `LLM_PROVIDER` | `openai` | `openai`, `anthropic`, `groq`, `ollama`, or `custom` |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible or Anthropic base URL |
| `LLM_MODEL` | `gpt-4o-mini` | Target model identifier |
| `LLM_API_KEY` | *(empty)* | Secret provider key (only needed for hosted Live AI) |
| `APPROVAL_TTL_SECONDS` | `300.0` | Expiration window for pending write approvals |
| `MCP_TOOL_TIMEOUT_SECONDS` | `15.0` | Per-tool stdio execution timeout |
| `AGENT_MAX_STEPS` | `6` | Maximum tool-calling iterations per request |

---

## 5. Running the Application

### Option A: Full-Stack Web App (Single Origin after Frontend Build)
```bash
python -m uvicorn bridge.main:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000`.

### Option B: Separate Dev Servers (React HMR + FastAPI)
```bash
# Terminal 1 (Backend Bridge + stdio MCP Server)
python -m uvicorn bridge.main:app --host 127.0.0.1 --port 8000 --reload

# Terminal 2 (Vite React Dev Server on port 3000 proxying /api)
cd frontend && npm run dev
```

### Option C: Standalone Stdio MCP Server (Claude Desktop / MCP Inspector)
```bash
python server.py
```

### Option D: Docker Compose
```bash
docker compose up --build
```

---

## 6. Security & Approval Workflow

1. **No Arbitrary SQL:** Neither the agent nor frontend can execute raw SQL; all writes/reads run through the 8 parameterized domain tools.
2. **Server-Side Write Confirmation Gate:** Any call to `create_task` or `update_task_status`—whether from Live AI Chat, Offline Chat, or manual `POST /api/tools/execute`—returns `status: "awaiting_approval"` with a unique `approval_id` and SHA-256 `args_digest` bound to the initiating `session_id` without modifying SQLite.
3. **Replay, Expiry & Tamper Protection:** Approving via `POST /api/approvals/{approval_id}/approve` verifies session ownership (`403`), TTL (`410`), single-use lock (`409` on concurrent/replay calls), and argument digest integrity (`400`) before executing once over MCP stdio.
4. **Prompt Injection & Secret Redaction:** Tool results are wrapped as untrusted data (`untrusted_tool_data`), and API keys / bearer tokens are redacted before storing execution telemetry.

---

## 7. Testing & Verified Metrics

- **Automated Test Suite:** **122 Pytest tests passing (100% pass rate)** across database ACID transactions, SQL injection & fuzzing, Pydantic v2 validation, in-process & real stdio MCP protocol error propagation, MCP client timeouts/cleanup, multi-step mocked agent loops, approval security gates, and FastAPI integration tests.
- **Measured Code Coverage (`pytest-cov`, statement & branch):**
  - **Core MCP Server (`server.py`, `src/`):** **92.86% statement coverage** (`442/476`), **88.75% branch coverage** (`71/80`), **`92%` combined**.
  - **Full Production Codebase (`server.py`, `src/`, `bridge/`, `config.py`):** **85.31% statement coverage** (`1,556/1,824`), **76.81% branch coverage** (`361/470`), **`82%` combined**.
- **Frontend Build:** `tsc -b && vite build` succeeds (`0` errors); `oxlint` reports `0` errors (`17` harmless unused-import warnings; all React hook/effect correctness warnings fixed).
- **60-Case Offline Deterministic Evaluation:** `75.0%` (`75.00%`) tool selection accuracy, `73.33%` overall completion, `0.0%` multi-step completion (single-turn regex limitation), `93.33%` invalid/adversarial handling, `100.0%` approval compliance, `100.0%` unauthorized mutation prevention within evaluated cases, `11.94 ms` median latency (`46.18 ms` P95).
- **Runtime E2E Verification (`9/9` Scenarios Pass):** Live Uvicorn + built React SPA + stdio MCP Server + SQLite verified across read, approved write + replay block (`409`), simulated localhost OpenAI-compatible multi-step workflow across approval resume, SQLi refusal, rejected write, `not_found`/`database_error` `is_error=True` propagation, and upstream LLM `502` failure without offline fallback.
- **Not Yet Verified:** Docker container startup (Docker Desktop daemon offline locally), browser-level DOM interaction automation (Playwright/Selenium), and live external LLM evaluation (**Pending external API credentials / Ollama runtime**; no synthetic live LLM metrics fabricated).

See [docs/TESTING_AND_EVALUATION_REPORT.md](docs/TESTING_AND_EVALUATION_REPORT.md) and [docs/EVALUATION_REPRODUCTION_GUIDE.md](docs/EVALUATION_REPRODUCTION_GUIDE.md) for reproduction commands.

---

## 8. Known Limitations

- **Single-User Local Security Model:** The FastAPI bridge has no multi-tenant user login or RBAC; `session_id` correlation is intended for single-user local or demo sessions, and runtime settings updates affect the single in-process orchestrator.
- **Offline Rule Scope:** Offline deterministic mode cannot chain multi-step queries (`0/15` on multi-step eval) and exists strictly so demos run without API keys.
- **Server PID Telemetry:** The official `mcp` SDK `stdio_client` does not expose the spawned child process object through its public interface, so `/api/system/health` reports `mcp_server_pid: null` (`"unavailable (hidden by MCP SDK stdio_client)"`).
- **Standalone Trust Boundary:** Direct invocation of `server.py` over stdio by an external MCP client (bypassing `bridge/`) delegates confirmation UX to that external host.
- **Docker Startup:** Docker build files are included (`Dockerfile`, `docker-compose.yml`, `.dockerignore`), though container startup was not executed locally because the local Docker daemon was offline.
