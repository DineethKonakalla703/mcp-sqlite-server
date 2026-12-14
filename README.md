# Natural Language SQLite MCP Server & AI Agent Playground

A full-stack **Model Context Protocol (MCP)** platform written in Python, FastAPI, React, TypeScript, and SQLite. It preserves a standalone stdio MCP server (`server.py`) exposing **8 strictly validated SQLite tools** while adding a **FastAPI bridge**, **official MCP stdio client (`ClientSession`)**, **OpenAI-compatible / Anthropic Claude AI agent orchestration**, **deterministic offline rule mode**, **mandatory server-side write confirmations**, and a **7-view React developer console**.

---

## 1. Architecture Overview

```text
React 19 + TypeScript Frontend (Vite, 7 Views)
        │  HTTP / JSON + Session-Bound Approval Calls
        ▼
FastAPI Bridge (bridge/main.py — 16 /api/* Operations across 15 Paths, CORS, Host & Session Guards)
        ├──► Auth & CSRF Layer (bridge/auth.py — HttpOnly Session Cookie, CSRF, MCP_ADMIN_TOKEN)
        ├──► Server-Side ApprovalManager (bridge/approvals.py — Session-Bound Write Gate)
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
  - Pinned Official Python `mcp==2.3.0` (`mcp-types==2.3.0`) SDK (`MCPServer` with v1 `FastMCP` fallback), JSON-RPC 2.0 over `stdio`, logging strictly isolated to `stderr`.
  - **8 Registered MCP Tools:** `list_tasks`, `get_task`, `search_tasks`, `list_projects`, `get_project_tasks`, `create_task`, `update_task_status`, `get_task_summary`, exposing full JSON Schema constraints (`enum`, `minimum`, length bounds, required parameters).
  - **MCP Error Signalling:** Failed tool calls return `CallToolResult(..., is_error=True)` with structured JSON (`success`, `error_type`, `error`), distinguishing `validation_error`, `not_found`, `database_error`, and `internal_error`.
  - **Pydantic v2 Validation:** Every tool validates inputs and outputs against strict models (`extra="forbid"`, boolean-as-int rejection, enum validation, whitespace stripping, ISO date parsing, length bounds) in [src/models.py](src/models.py).
- **SQLite Database (`src/database.py`):**
  - Normalized relational tables: `projects`, `tasks`, and `task_projects` junction table with `ON DELETE CASCADE` foreign keys, `CHECK` constraints, `PRAGMA foreign_keys = ON`, `PRAGMA busy_timeout = 5000`, ACID transactions, and `?` parameterized queries (no raw SQL execution tool).
- **FastAPI Bridge (`bridge/`):**
  - **16 `/api/*` HTTP Operations across 15 Unique `/api/*` Paths** (`tools`, `chat`, `approvals`, `inspector`, `database` read-only explorer, and `system` routers — `GET`/`POST /api/system/settings` share one path, plus `POST /api/system/session`, excluding OpenAPI docs, `/assets`, and the SPA `GET /{full_path:path}` catch-all).
  - Extracts real SDK `input_schema` (F1 fix), actively probes subprocess health via `send_ping()` with bounded serialized reconnection (F4 fix), prevents retries on uncertain mutations, redacts all known secret prefixes and error bodies without partial character leaks (F9 fix), and enforces `HttpOnly; SameSite=Strict` session cookies, `X-CSRF-Token`, `Origin`, `Host` header allowlists, and `MCP_ADMIN_TOKEN` admin auth (F3 fix).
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
| `HOST` | `127.0.0.1` | Loopback bind address for local security (`0.0.0.0` in container only with `127.0.0.1:8000:8000` host publish) |
| `DB_PATH` | `data/tasks.db` | SQLite database file path |
| `DEFAULT_EXECUTION_MODE` | `offline` | Default chat mode (`offline` or `live_ai`) |
| `MCP_ADMIN_TOKEN` | *(auto-generated ephemeral)* | Local admin token required (`X-Admin-Token`) for `/api/system/settings`, `/api/system/metrics`, `/api/database/*`, and demo reset |
| `ALLOW_DEMO_RESET` | `false` | Must be explicitly `true` (plus `confirm=true` and admin auth) to reset DB |
| `ALLOWED_HOSTS` | `127.0.0.1,localhost,[::1]` | Allowed `Host` headers (anti-DNS-rebinding guard) |
| `CORS_ORIGINS` | Localhost dev ports | Comma-separated allowed browser origins |
| `LLM_PROVIDER` | `openai` | `openai`, `anthropic`, `groq`, `ollama`, or `custom` |
| `LLM_BASE_URL` | *(provider-specific)* | Explicitly resolved per selected provider (`PROVIDER_DEFAULTS`); never leaks OpenAI URL into Anthropic |
| `LLM_MODEL` | *(provider-specific)* | OpenAI `gpt-4o-mini`, Anthropic `claude-sonnet-5-5`, Groq `llama-3.3-70b-versatile`, Ollama `llama3.1` |
| `LLM_API_KEY` | *(empty)* | Server-side secret key (never exposed in API responses; cleared on provider/destination switch) |
| `APPROVAL_TTL_SECONDS` | `300.0` | Expiration window for pending write approvals |
| `MCP_TOOL_TIMEOUT_SECONDS` | `15.0` | Per-tool stdio execution timeout |
| `AGENT_MAX_STEPS` | `6` | Maximum tool-calling iterations per request |
| `AGENT_MAX_TOOL_CALLS_PER_RESPONSE` | `5` | Maximum tool calls allowed in a single model turn |
| `AGENT_MAX_TOTAL_TOOL_CALLS` | `10` | Cumulative tool-call cap across approval pauses |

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

- **Automated Test Suite:** **137 Pytest tests passing (100% pass rate, 0 failed, 0 skipped)** covering SQLite ACID transactions, SQL injection & fuzzing, Pydantic v2 validation, in-process & real stdio MCP protocol error propagation (`mcp==2.3.0`), F1–F9 and D1/D4/D8 audit rectifications, single-owner Uvicorn + stdio subprocess crash recovery, read endpoint session/admin authorization, child env secret isolation, multi-step mocked agent loops, session-bound approval security gates, FastAPI integration tests, and **1 headless Chromium Playwright E2E test**.
- **Measured Code Coverage (`coverage.py json`, statement & exact branch `covered_branches / num_branches`):**
  - **Core MCP Server (`server.py`, `src/`):** **92.89% statement coverage** (`444/478`), **88.75% branch coverage** (`71/80`).
  - **Full Production Codebase (`server.py`, `src/`, `bridge/`, `config.py`):** **85.57% statement coverage** (`2,004/2,342`), **70.03% branch coverage** (`465/664`; `199` missed branches including `147` partial branches), **82.14%** combined.
  - *(Verified locally on Windows 10/11 with Python 3.12.10; Python 3.13 and live external Anthropic `claude-sonnet-5-5` execution remain unverified locally.)*
- **Frontend & Browser E2E:** `tsc -b && vite build` succeeds (`1.58s`, `0` errors); `oxlint` reports `0` errors (`17` unused-import warnings); Playwright headless Chromium verified 8 end-to-end UI/MCP flows against the live FastAPI + stdio server (`Tool Explorer` schemas & enums, read execution, pending approval state, approve/reject DB integrity, `AI Chat`, `Database Explorer` admin lock/unlock, and `Settings` admin guard).
- **60-Case Offline Deterministic Evaluation:** `75.00%` (`45/60`) tool selection accuracy, `73.33%` (`44/60`) overall completion, `0.00%` (`0/15`) multi-step completion (single-turn regex limitation), `93.33%` (`14/15`) invalid/adversarial handling, `100.0%` approval compliance, `100.0%` unauthorized mutation prevention within evaluated cases, `15.27 ms` mean / `12.23 ms` median / `32.35 ms` P95 latency.
- **Runtime E2E Verification (`9/9` Scenarios Pass):** Live Uvicorn + built React SPA + stdio MCP Server + SQLite verified across read, approved write + replay block (`409`), simulated localhost OpenAI-compatible multi-step workflow across approval resume, SQLi refusal, rejected write, `not_found`/`database_error` `is_error=True` propagation, and upstream LLM `502` failure without offline fallback.
- **Not Yet Verified:** Docker container startup (Docker Desktop daemon offline locally) and live external LLM evaluation (**Pending external API credentials / Ollama runtime**; no synthetic live LLM metrics fabricated).

See [docs/TESTING_AND_EVALUATION_REPORT.md](docs/TESTING_AND_EVALUATION_REPORT.md) and [docs/EVALUATION_REPRODUCTION_GUIDE.md](docs/EVALUATION_REPRODUCTION_GUIDE.md) for reproduction commands.

---

## 8. Known Limitations

- **Local Single-User Security Boundary:** Cookie-backed session binding (`HttpOnly; SameSite=Strict` + CSRF + `MCP_ADMIN_TOKEN` + `Host`/`Origin` allowlists) protects local single-user sessions against unauthorized settings changes, third-party approval theft, and DNS rebinding. It does **not** implement multi-tenant user accounts or enterprise RBAC; network-facing deployments require TLS termination and external identity/authentication middleware.
- **Offline Rule Scope:** Offline deterministic mode cannot chain multi-step queries (`0/15` on multi-step eval) and exists strictly so demos run without API keys.
- **Server PID Telemetry:** The official `mcp` SDK `stdio_client` does not expose the spawned child process object through its public interface, so `/api/system/health` reports `mcp_server_pid: null` (`"unavailable (hidden by MCP SDK stdio_client)"`).
- **Standalone Trust Boundary:** Direct invocation of `server.py` over stdio by an external MCP client (bypassing `bridge/`) delegates confirmation UX to that external host.
- **Docker Startup:** Docker build files are included (`Dockerfile`, `docker-compose.yml`, `.dockerignore`), though container startup was not executed locally because the local Docker daemon was offline.
