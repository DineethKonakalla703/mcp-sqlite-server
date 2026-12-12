# Testing and Evaluation Report

**Verification Date:** 12 December 2026  
**Environment:** Windows (Python 3.12.10, `mcp==2.2.0`, `pydantic==2.13.5`, `fastapi==0.165.0`, `pytest==9.1.1`, React `19.3.1` / Vite `8.3.8`)

---

## 1. Automated Test Suite Summary (122 Passed, 0 Failed)

Every test uses isolated temporary SQLite databases (`tmp_path`) so production `data/tasks.db` is never altered.

| Category | Test File(s) | Scope & Nature |
| :--- | :--- | :--- |
| **Database & ACID Transactions** | `tests/test_database.py`, `tests/test_database_transactions.py` | Real SQLite CRUD, foreign key cascades, rollback on exception, concurrent readers/writers, lock wait (`busy_timeout`), connection cleanup |
| **Input Validation & Pydantic v2** | `tests/test_validation.py`, `tests/test_approvals_and_security.py` | Unit tests for strict types, bool rejection, `extra="forbid"`, enums, ISO dates, bounds |
| **MCP Tools & In-Process Protocol** | `tests/test_tools.py`, `tests/test_server_protocol_comprehensive.py`, `tests/test_audit_comprehensive.py` | All 8 tools, empty DBs, corrupt DB masking, SQL injection payloads, `is_error=True` propagation |
| **Live Stdio Integration & Client** | `tests/test_integration_stdio.py`, `tests/test_mcp_client.py` | Real child-process `server.py` JSON-RPC 2.0 over `stdio`, handshake, discovery, `is_error=True`, stderr isolation, timeouts, connection failure cleanup |
| **AI Agent & Provider Integration** | `tests/test_agent_ai_client.py` | **Mocked LLM tests** covering OpenAI & Anthropic schema conversion, malformed JSON rejection, multi-tool calls, multi-step pause/resume, unknown tools, repeated-call guard, max steps, redaction |
| **FastAPI Bridge & Write Approvals** | `tests/test_bridge_api.py`, `tests/test_approvals_and_security.py` | FastAPI `ASGITransport` integration + live stdio MCP: 15 `/api/*` endpoints, CORS, pagination counts, settings validation, bypass prevention, 403/409/410/concurrent replay checks |

---

## 2. Measured Code Coverage (Tests & Archive Scripts Excluded)

| Coverage Scope | Command | Statements | Statement % | Branches | Branch % | Combined (`pytest-cov`) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Core MCP Server (`server.py`, `src/`)** | `pytest -q --cov=server --cov=src --cov-branch` | 442 / 476 | **92.86%** | 71 / 80 | **88.75%** | **92%** |
| **Full Production Code (`server.py`, `src/`, `bridge/`, `config.py`)** | `pytest -q --cov=server --cov=src --cov=bridge --cov=config --cov-branch` | 1,556 / 1,824 | **85.31%** | 361 / 470 | **76.81%** | **82%** |

### Per-Module Breakdown
- `src/tools.py`: 54 stmts (`100.0%` stmts, `75%` branch)
- `src/models.py`: 114 stmts (`99.1%` stmts, `98%` combined)
- `src/validation.py`: 80 stmts (`93.8%` stmts, `93%` combined)
- `src/database.py`: 157 stmts (`87.3%` stmts, `88%` combined)
- `server.py`: 71 stmts (`88.7%` stmts, `87%` combined)
- `bridge/mcp_client.py`: 212 stmts (`89%`), `bridge/approvals.py`: 146 stmts (`85%`), `bridge/security.py`: 59 stmts (`87%`)
- `bridge/agent/`: `intent_matcher.py` (`68%`), `llm_provider.py` (`68%`), `orchestrator.py` (`70%`)
- `bridge/routes/`: `inspector.py` (`100%`), `tools.py` (`91%`), `database.py` (`84%`), `system.py` (`84%`), `chat.py` (`83%`), `approvals.py` (`80%`)

---

## 3. Frontend & Docker Verification

- **React Production Build (`cd frontend && npm run build`):** Passed cleanly (`1.77s`, generated `dist/index.html`, CSS, and JS bundles).
- **Linter (`cd frontend && npm run lint`):** `0` errors, `17` harmless unused-import (`no-unused-vars`) warnings remaining (3 React hook/effect/purity correctness issues in `App.tsx`, `ChatView.tsx`, and `DatabaseExplorerView.tsx` were fixed).
- **Docker:** `Dockerfile`, `docker-compose.yml`, and `.dockerignore` verified in workspace; container build/run **not yet verified** locally because Docker Desktop engine was not running.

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
| Mean / Median / P95 Latency | **16.29 / 11.94 / 46.18 ms** | Pure local stdio + SQLite latency (no external LLM calls) |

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

*Note: Docker container startup, browser-level DOM click automation (Playwright/Selenium), and live external LLM provider evaluation have not yet been executed.*
