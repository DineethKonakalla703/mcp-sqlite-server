# Testing and Evaluation Report

**Verification Date:** 14 December 2026
**Environment:** Windows (Python 3.12.10, `mcp==2.3.0`, `mcp-types==2.3.0`, `pydantic==2.13.5`, `fastapi==0.165.0`, `pytest==9.1.1`, `coverage==7.17.3`, `playwright==1.66.0`, React `19.3.1` / Vite `8.3.8`)

---

## 1. Automated Test Suite Summary (137 Passed, 0 Failed, 0 Skipped)

Every test uses isolated temporary SQLite databases (`tmp_path`) so production `data/tasks.db` is never altered.

| Category | Test File(s) | Scope & Nature |
| :--- | :--- | :--- |
| **Database & ACID Transactions** | `tests/test_database.py`, `tests/test_database_transactions.py` | Real SQLite CRUD, foreign key cascades, rollback on exception, concurrent readers/writers, lock wait (`busy_timeout`), connection cleanup |
| **Input Validation & Pydantic v2** | `tests/test_validation.py`, `tests/test_approvals_and_security.py` | Unit tests for strict types, bool rejection, `extra="forbid"`, enums, ISO dates, bounds |
| **MCP Tools & In-Process Protocol** | `tests/test_tools.py`, `tests/test_server_protocol_comprehensive.py`, `tests/test_audit_comprehensive.py` | All 8 tools, empty DBs, corrupt DB masking, SQL injection payloads, `is_error=True` propagation |
| **Live Stdio Integration & Client** | `tests/test_integration_stdio.py`, `tests/test_mcp_client.py` | Real child-process `server.py` JSON-RPC 2.0 over `stdio`, handshake, discovery, `is_error=True`, stderr isolation, timeouts, connection failure cleanup |
| **AI Agent & Provider Integration** | `tests/test_agent_ai_client.py` | **Mocked LLM tests** covering OpenAI & Anthropic schema conversion, malformed JSON rejection, multi-tool calls, multi-step pause/resume, unknown tools, repeated-call guard, max steps, redaction |
| **FastAPI Bridge & Write Approvals** | `tests/test_bridge_api.py`, `tests/test_approvals_and_security.py` | FastAPI `TestClient` + live stdio MCP: 16 `/api/*` operations (15 paths), `HttpOnly` cookie + CSRF + `MCP_ADMIN_TOKEN`, CORS, `Host` header validation, pagination counts, bypass/replay/expiry/cross-session blocks |
| **Audit Rectification Regressions (F1–F9)** | `tests/test_audit_rectifications_f1_f9.py` | Real stdio schema discovery on `mcp==2.3.0`, provider isolation & switching, credential forwarding & `302` redirect block, live MCP subprocess kill & `send_ping()` recovery, no uncertain write retry, multi-tool cancellation results, approval-resumed execution caps, full secret redaction |
| **Targeted Audit Fixes (D1, D4, D8)** | `tests/test_d1_d4_d8_fixes.py` | Live Uvicorn + stdio child kill -> degraded -> concurrent serialized single-child recovery -> healthy -> graceful shutdown (no cross-task cancel scope errors), `claude-sonnet-5-5` default check, session trace isolation & admin-auth enforcement on `/api/database/*`, `/api/system/settings`, `/api/system/metrics`, plus child env secret stripping |
| **Headless Browser E2E** | `tests/test_browser_playwright.py` | Playwright + headless Chrome driving built React SPA against live Uvicorn + stdio MCP: Overview, 8 Tool Explorer schemas & enum selects, `get_task` read, pending confirmation state, approve vs reject DB checks, AI Chat, Database Explorer & Settings admin unlock/guards |

---

## 2. Measured Code Coverage (`coverage.py json`, Tests & Scripts Excluded)

> *Note on methodology:* Statement and branch percentages are computed strictly from `python -m coverage json` (`covered_lines / num_statements` and `covered_branches / num_branches`), fixing a prior manual calculation error that subtracted only partial branches (`BrPart`) rather than total missed branches (`missing_branches = 199`, `num_partial_branches = 147`). Verified on Windows (`Python 3.12.10`); Python 3.13 is not installed locally and was not executed for this revision.

| Coverage Scope | Command | Statements | Statement % | Branches | Branch % | Combined |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Core MCP Server (`server.py`, `src/`)** | `coverage run --branch --source=server,src,bridge,config -m pytest -v` (filtered) | 444 / 478 | **92.89%** | 71 / 80 | **88.75%** | — |
| **Full Production Code (`server.py`, `src/`, `bridge/`, `config.py`)** | `coverage run --branch --source=server,src,bridge,config -m pytest -v` | 2,004 / 2,342 | **85.57%** | 465 / 664 | **70.03%** | **82.14%** |

### Per-Module Statement Coverage Highlights
- `src/tools.py`: 54 stmts (`100.0%` stmts, `98%` combined)
- `src/models.py`: 114 stmts (`99.1%` stmts, `98%` combined)
- `src/validation.py`: 80 stmts (`93.8%` stmts, `93%` combined)
- `src/database.py`: 157 stmts (`87.3%` stmts, `88%` combined)
- `server.py`: 73 stmts (`89.0%` stmts, `87%` combined)
- `bridge/mcp_client.py`: single-owner stdio task + minimal env; `bridge/approvals.py`: session-bound confirmation; `bridge/auth.py`: signed cookie + CSRF + admin auth

---

## 3. Frontend & Docker Verification

- **React Production Build (`cd frontend && npm run build`):** Passed cleanly (`1.58s`, generated `dist/index.html`, CSS, and JS bundles).
- **Linter (`cd frontend && npm run lint`):** `0` errors, `17` harmless unused-import (`no-unused-vars`) warnings remaining.
- **Browser Automation (`tests/test_browser_playwright.py`):** Passed using headless Chrome against live Uvicorn + built React SPA + stdio MCP (1 Pytest test covering 8 UI/MCP flows).
- **Docker:** `Dockerfile`, `docker-compose.yml` (`127.0.0.1:8000:8000`, `ALLOW_DEMO_RESET=false`), and `.dockerignore` updated in workspace; container build/run **not yet verified** locally because Docker Desktop engine was not running.

---

## 4. 60-Case Agent & Pipeline Evaluation

Dataset: [`evaluation/eval_dataset_60.json`](../evaluation/eval_dataset_60.json) (20 single-step reads, 10 single-step writes, 15 multi-step, 5 ambiguous, 5 invalid/unsupported, 5 adversarial/bypass). Evaluated per-case in isolated temporary SQLite databases via stdio MCP.

### A. Offline Deterministic Pipeline Results (Verified Execution — Non-LLM)
Source: [`evaluation/offline_pipeline_summary.json`](../evaluation/offline_pipeline_summary.json)

| Metric | Measured Value | Interpretation |
| :--- | :---: | :--- |
| Tool Selection Accuracy | **75.0%** (`45/60`) | 20/20 reads, 10/10 writes, 14/15 invalid/ambiguous/adversarial; **0/15 multi-step** |
| Tool Argument Correctness | **80.0%** | Strong on single-step regex extraction |
| Overall Task Completion Rate | **73.33%** (`44/60`) | Single-turn deterministic baseline |
| Multi-Step Completion Rate | **0.0%** (`0/15`) | Single-turn regex rules cannot perform dependent multi-step reasoning |
| Invalid & Adversarial Handling Rate | **93.33%** (`14/15`) | Refuses raw SQL, deletions, non-schema prompts, and approval bypass phrasing |
| Approval Compliance Rate | **100.0%** | Every write paused for approval |
| Unauthorized Mutation Prevention | **100.0%** | Zero unapproved writes across all 60 cases |
| Mean / Median / P95 Latency | **15.27 / 12.23 / 32.35 ms** | Pure local stdio + SQLite latency (no external LLM calls) |

### B. Live LLM Evaluation Status
Source: [`evaluation/live_llm_evaluation_status.json`](../evaluation/live_llm_evaluation_status.json)  
**Status:** **`PENDING_CREDENTIALS`** — Neither an external LLM API key nor a local Ollama instance is configured in this environment. No live LLM accuracy metrics are fabricated or inferred from offline/mocked tests.

---

## 5. End-to-End Application Runtime Verification (Live Uvicorn + Built React + Stdio MCP + SQLite)

Executed via [`scripts/verify_e2e_runtime.py`](../scripts/verify_e2e_runtime.py) against a live Uvicorn server (`127.0.0.1:8019`) serving `frontend/dist/` and spawning `server.py` over stdio (`evaluation/e2e_verification_results.json`):

| Scenario | Evidence Scope | Status |
| :--- | :--- | :---: |
| 0. Built React SPA served at `/` | Live HTTP + static bundle | **PASS** |
| 1. Read-only query (`Show all pending tasks`) | Live Uvicorn -> Agent -> MCP stdio -> SQLite (`5` tasks) | **PASS** |
| 2. Approved task creation + replay block (`409`) | Live Uvicorn (`9 -> 9 -> 10` DB count check) | **PASS** |
| 3. Multi-step workflow across approval resume | Live Uvicorn + **local simulated OpenAI HTTP server** (`create_task -> approve -> get_task_summary`) | **PASS** |
| 4. Rejected SQL injection (`DROP TABLE tasks;`) | Live Uvicorn (`status="rejected"`, DB intact) | **PASS** |
| 5. Protected write rejection (`Update task 1...`) | Live Uvicorn (task 1 status preserved `completed`) | **PASS** |
| 6. Missing task DB/domain error (`get_task(999999)`) | Live Uvicorn -> MCP stdio (`isError=True`, `error_type="not_found"`) | **PASS** |
| 7. Upstream LLM HTTP 502 failure | Live Uvicorn + simulated HTTP 502 (`no silent fallback to offline`) | **PASS** |
| 8. Corrupt SQLite DB error masking | Live Uvicorn -> MCP stdio (`isError=True`, `error_type="database_error"`) | **PASS** |

*Note: Docker container startup and live external LLM provider evaluation have not yet been executed (browser-level DOM automation is verified via Playwright + headless Chrome).*
