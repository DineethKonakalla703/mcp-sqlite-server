# Implementation Changelog

Summary of all architectural, protocol, security, and UI rectifications applied after auditing GitHub commit `651c41f` and the local codebase.

## 1. Core MCP Server & Validation (`server.py`, `src/`)
- **Consistent MCP Error Signalling (`server.py`):** Replaced plain-dict error returns (`is_error=False`) with `mcp.types.CallToolResult(..., is_error=True)` carrying structured `error_type` (`validation_error`, `not_found`, `database_error`, `internal_error`) across all 8 tools.
- **Pydantic v2 Integration (`src/models.py`, `src/tools.py`, `src/validation.py`):** Upgraded input models with `ConfigDict(extra="forbid")`, boolean-as-integer rejection, whitespace trimming, enum checks, ISO date parsing, and input bounds, and wired both input and output Pydantic models into `src/tools.py`.
- **SQLite Lock Resilience (`src/database.py`):** Added `PRAGMA busy_timeout = 5000;` alongside foreign-key enforcement.

## 2. MCP Client & Approval Workflow (`bridge/`)
- **Fixed SDK `is_error` Bug (`bridge/mcp_client.py`):** Replaced broken `getattr(result, "isError", False)` with `getattr(result, "is_error", False)` matching `mcp-types 2.2.0` `CallToolResult`, added `asyncio.wait_for` timeouts (without unsafe automatic retries on writes), added secret redaction (`bridge/security.py`), and documented `mcp_server_pid` unavailability instead of probing private SDK internals.
- **Server-Side Write Confirmation (`bridge/approvals.py`, `bridge/routes/approvals.py`):** Added `ApprovalManager` enforcing user confirmation before `create_task` and `update_task_status` execute across Live AI chat, Offline chat, and manual `POST /api/tools/execute`. Includes unique `apr_*` IDs, session binding (`403`), SHA-256 argument digest verification (`400`), TTL expiration (`410`), atomic lock preventing duplicate/concurrent replay (`409`), and multi-step Live AI workflow resumption.

## 3. AI Agent Orchestration (`bridge/agent/`)
- **OpenAI & Anthropic Fixes (`bridge/agent/llm_provider.py`):** Rejected malformed JSON arguments explicitly (`MalformedLLMResponseError`) instead of substituting `{}`, preserved multiple tool calls and IDs per model response, preserved Anthropic assistant text alongside `tool_use` blocks, and normalized alternating Anthropic message history.
- **Safeguards (`bridge/agent/orchestrator.py`, `bridge/agent/intent_matcher.py`):** Added dynamic tool catalog allowlist validation, max-step and overall request timeouts, repeated identical tool-call loop detection, `untrusted_tool_data` prompt-injection framing, and rule-precedence/unsupported-SQL refusal improvements in offline mode.

## 4. FastAPI Bridge & React Frontend (`bridge/routes/`, `frontend/`)
- **Backend Hardening:** Restricted `CORSMiddleware` via `CORS_ORIGINS`, validated runtime settings (`SettingsUpdateRequest`), fixed `llm_api_key_set` vs `llm_endpoint_configured`, fixed filtered `total` pagination counts in `database.py`, normalized cross-platform SQLite `as_uri()?mode=ro`, and gated `reset-demo-data` behind `confirm=true`.
- **Frontend Updates:** Updated `ChatView.tsx` and `ToolExplorerView.tsx` with multi-step execution step display and inline server-backed Approve/Reject confirmation panels, updated `api.ts` with session ID propagation, updated `SettingsView.tsx` to remove inaccurate `"zero latency"` wording, and added provider selection + accurate mode status in `Navbar.tsx`.
