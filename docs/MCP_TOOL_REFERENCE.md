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

## 2. FastAPI Bridge Endpoints (16 `/api/*` HTTP Operations across 15 Unique Paths)

*Counting methodology: 16 distinct `(HTTP method, path)` operations across 15 `/api/*` paths reported by `app.openapi()["paths"]` (`GET` and `POST` on `/api/system/settings` share one path, plus `POST /api/system/session`), excluding FastAPI built-ins (`/openapi.json`, `/docs`, `/docs/oauth2-redirect`, `/redoc`), the static `/assets` mount, and the SPA `GET /{full_path:path}` catch-all.*

| Method | Path | Purpose | Security / Validation |
| :--- | :--- | :--- | :--- |
| `GET` | `/api/tools` | List 8 tools discovered via MCP `tools/list` | Dynamic discovery over stdio |
| `POST` | `/api/tools/execute` | Execute read tool manually or stage approval for write tool | Cookie+CSRF session, catalog allowlist; mutations cannot bypass confirmation |
| `POST` | `/api/chat` | Process natural language chat (`offline` or `live_ai`) | Cookie+CSRF session, max length, mode Literal check, pauses on writes |
| `GET` | `/api/approvals` | Inspect pending/resolved approvals for caller's session | Authenticated session cookie; omits internal `resume_context` |
| `POST` | `/api/approvals/{approval_id}/approve` | Approve & execute pending write (+ resume multi-step LLM) | Cookie+CSRF + session binding (`403`), TTL (`410`), single-use lock (`409`), digest (`400`) |
| `POST` | `/api/approvals/{approval_id}/reject` | Reject pending write without mutating SQLite | Cookie+CSRF + session binding (`403`), single-use lock (`409`) |
| `GET` | `/api/inspector/executions` | Recent telemetry traces | Authenticated `mcp_session` cookie required (`401` anon); strictly filtered to caller's session |
| `GET` | `/api/inspector/executions/{execution_id}` | Single trace (`jsonrpc_request`, `jsonrpc_response`, `steps`) | Authenticated `mcp_session` cookie required; `404` if missing or owned by another session |
| `GET` | `/api/database/overview` | Read-only schema metadata & row counts | Requires `X-Admin-Token` (`MCP_ADMIN_TOKEN`); `401` without admin auth; SQLite `?mode=ro` URI |
| `GET` | `/api/database/tables/{table_name}` | Paginated records with search for allowed tables | Requires `X-Admin-Token` (`MCP_ADMIN_TOKEN`); table allowlist (`tasks`, `projects`, `task_projects`), escaped `LIKE` |
| `POST` | `/api/system/session` | Issue server-signed `HttpOnly; SameSite=Strict` cookie + CSRF token | `Origin` header validation (session ownership only; does not grant admin identity) |
| `GET` | `/api/system/health` | Active bridge + single-owner `send_ping()` MCP subprocess health | Reports `"degraded"` if child exited + `reconnect_count`; omits host filesystem `database_path` |
| `GET` | `/api/system/metrics` | Live tool execution counts, DB task counts & LLM mode metadata | Requires `X-Admin-Token` (`MCP_ADMIN_TOKEN`); `401` anonymous/session-only |
| `GET` | `/api/system/settings` | Current mode & boolean key/endpoint indicators | Requires `X-Admin-Token` (`MCP_ADMIN_TOKEN`); never returns raw or partial API key characters (`sk-...`) |
| `POST` | `/api/system/settings` | Update runtime mode/provider/model/base URL/key | Requires `X-Admin-Token` (`MCP_ADMIN_TOKEN`), validated `http(s)://` URL; clears stored key if provider/endpoint changes |
| `POST` | `/api/system/reset-demo-data` | Re-seed initial SQLite demo dataset | Requires `X-Admin-Token`, explicit `{"confirm": true}`, AND `ALLOW_DEMO_RESET=true` (default `false`) |
