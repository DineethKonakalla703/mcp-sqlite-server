# MCP Tool & API Reference

## 1. Registered MCP Tools (8 Total)

All 8 tools are registered in [server.py](../server.py), implemented in [src/tools.py](../src/tools.py), validated using Pydantic v2 models in [src/models.py](../src/models.py), and backed by parameterized SQLite queries in [src/database.py](../src/database.py).

| # | Tool Name | Write Protection | Input Schema / Required Params | Database Operation | Error Types (`is_error=True`) |
| :---: | :--- | :--- | :--- | :--- | :--- |
| 1 | `list_tasks` | Read-only | `status` (opt: `pending\|in_progress\|completed`), `priority` (opt: `low\|medium\|high\|urgent`), `limit` (1–100, def 20) | Parameterized `SELECT` with `LEFT JOIN projects` | `validation_error`, `database_error` |
| 2 | `get_task` | Read-only | `task_id` (**req**, int > 0) | Parameterized `SELECT ... WHERE t.id = ?` | `validation_error`, `not_found`, `database_error` |
| 3 | `search_tasks` | Read-only | `query` (**req**, str 1–100), `limit` (1–100, def 10) | `LIKE ? ESCAPE '\'` across title & description | `validation_error`, `database_error` |
| 4 | `list_projects` | Read-only | None | `SELECT` projects with `COUNT(tp.task_id)` | `database_error` |
| 5 | `get_project_tasks` | Read-only | `project_id` (**req**, int > 0) | Existence check + `JOIN task_projects WHERE project_id = ?` | `validation_error`, `not_found`, `database_error` |
| 6 | `create_task` | **Approval Required** | `title` (**req**, 1–200), `description` (0–2000), `priority` (def `medium`), `due_date` (ISO date), `project_id` (opt int > 0) | ACID transaction: verifies `project_id` FK, `INSERT INTO tasks` + optional `task_projects` | `validation_error`, `not_found`, `database_error` |
| 7 | `update_task_status` | **Approval Required** | `task_id` (**req**, int > 0), `status` (**req**, `pending\|in_progress\|completed`) | ACID transaction: verifies task existence + `UPDATE tasks SET status = ? WHERE id = ?` | `validation_error`, `not_found`, `database_error` |
| 8 | `get_task_summary` | Read-only | None | Aggregate `COUNT(*)`, `GROUP BY status`, `GROUP BY priority`, overdue date count | `database_error` |

---

## 2. FastAPI Bridge Endpoints (15 Unique `/api/*` Method+Path Routes)

*Counting methodology: 15 distinct `(HTTP method, path)` operations under `/api/*` reported by `app.openapi()["paths"]`, excluding FastAPI built-ins (`/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`), the static `/assets` mount, and the SPA `GET /{full_path:path}` catch-all.*

| Method | Path | Purpose | Security / Validation |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/tools` | List 8 tools discovered via MCP `tools/list` | Dynamic discovery over stdio |
| `POST` | `/api/tools/execute` | Execute read tool manually or stage approval for write tool | Catalog allowlist; `create_task`/`update_task_status` cannot bypass confirmation |
| `POST` | `/api/chat` | Process natural language chat (`offline` or `live_ai`) | Max length, mode Literal check, pauses on writes |
| `GET` | `/api/approvals` | Inspect pending/resolved approvals (safe summary) | Redacted args; omits internal `resume_context` |
| `POST` | `/api/approvals/{approval_id}/approve` | Approve & execute pending write (+ resume multi-step LLM) | Session binding (`403`), TTL (`410`), single-use lock (`409`), digest (`400`) |
| `POST` | `/api/approvals/{approval_id}/reject` | Reject pending write without mutating SQLite | Session binding (`403`), single-use lock (`409`) |
| `GET` | `/api/inspector/executions` | Recent telemetry traces | Sensitive tokens/keys redacted |
| `GET` | `/api/inspector/executions/{execution_id}` | Single trace (`jsonrpc_request`, `jsonrpc_response`, `steps`) | Returns `404` if missing |
| `GET` | `/api/database/overview` | Read-only schema metadata & row counts | SQLite `?mode=ro` URI |
| `GET` | `/api/database/tables/{table_name}` | Paginated records with search for allowed tables | Table allowlist (`tasks`, `projects`, `task_projects`), escaped `LIKE` |
| `GET` | `/api/system/health` | Bridge + MCP connectivity & DB status | Reports `mcp_server_pid_status` accurately without private SDK hacks |
| `GET` | `/api/system/metrics` | Live tool execution counts & DB task counts | Read-only SQLite + in-memory metrics |
| `GET` | `/api/system/settings` | Current mode & masked LLM configuration | Distinguishes `llm_api_key_set` vs `llm_endpoint_configured`; never returns raw keys |
| `POST` | `/api/system/settings` | Update runtime mode/provider/model/base URL/key | Pydantic Literal + `http(s)://` URL validation |
| `POST` | `/api/system/reset-demo-data` | Re-seed initial SQLite demo dataset | Requires explicit `{"confirm": true}` + `ALLOW_DEMO_RESET=true` |
