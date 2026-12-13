# Architecture and Execution Workflows

This document describes the verified architecture and runtime execution flows of the **Natural Language SQLite MCP Server & AI Agent Playground**.

## 1. Overall System Architecture

```mermaid
flowchart TB
    subgraph ClientUI["Frontend (React 19 + TypeScript + Vite)"]
        Chat["ChatView"]
        Tools["ToolExplorerView"]
        Inspector["ExecutionInspectorView"]
        DBView["DatabaseExplorerView"]
    end

    subgraph FastAPIBridge["FastAPI Bridge (bridge/main.py — 16 /api/* Operations across 15 Paths)"]
        Routers["Routers: chat, tools, approvals, inspector, database, system"]
        Auth["Session Cookie + CSRF + MCP_ADMIN_TOKEN (bridge/auth.py)"]
        Approvals["ApprovalManager (bridge/approvals.py)"]
        Security["Security & Validation (bridge/security.py)"]
        Orchestrator["AgentOrchestrator (bridge/agent/orchestrator.py)"]
        LiveLLM["LiveAIProvider (OpenAI / Anthropic)"]
        OfflineRules["Deterministic Rule Matcher (intent_matcher.py)"]
        MCPClient["MCPClientManager (bridge/mcp_client.py)"]
    end

    subgraph MCPBoundary["Process & Protocol Boundary (JSON-RPC 2.0 over stdio)"]
        StdioPipes["stdin / stdout (JSON-RPC) | stderr (logs)"]
    end

    subgraph CoreServer["Standalone MCP Server (server.py + src/)"]
        SDK["Official Python MCP SDK (MCPServer)"]
        Pydantic["Pydantic v2 Models (src/models.py + src/validation.py)"]
        ToolLogic["8 Domain Tools (src/tools.py)"]
        DAO["SQLite DAO (src/database.py)"]
        SQLite[("SQLite DB (data/tasks.db)")]
    end

    Chat --> Routers
    Tools --> Routers
    Inspector --> Routers
    DBView -->|"Read-only URI mode=ro"| SQLite
    Routers --> Orchestrator
    Routers --> Approvals
    Orchestrator --> LiveLLM
    Orchestrator --> OfflineRules
    Orchestrator --> Security
    Orchestrator --> Approvals
    Orchestrator --> MCPClient
    MCPClient <--> StdioPipes
    StdioPipes <--> SDK
    SDK --> Pydantic --> ToolLogic --> DAO --> SQLite
```

---

## 2. MCP Client-Server Handshake & Lifecycle

```mermaid
sequenceDiagram
    participant Bridge as FastAPI Lifespan
    participant Mgr as MCPClientManager
    participant Sub as server.py (stdio subprocess)

    Bridge->>Mgr: await mcp_manager.start()
    Mgr->>Sub: Spawn python server.py via stdio_client()
    Sub->>Sub: init_db(DB_PATH) + bind stdout JSON-RPC / stderr logs
    Mgr->>Sub: JSON-RPC initialize
    Sub-->>Mgr: ServerCapabilities + instructions
    Mgr->>Sub: notifications/initialized
    Mgr->>Sub: JSON-RPC tools/list
    Sub-->>Mgr: 8 discovered tool schemas
    Note over Mgr: Caches catalog & accepts asyncio.Lock-serialized calls
    Bridge->>Mgr: On shutdown -> await mcp_manager.stop()
    Mgr->>Sub: Close AsyncExitStack & terminate subprocess
```

---

## 3. Single-Step Read Execution (Live AI or Offline Mode)

```mermaid
sequenceDiagram
    participant UI as React ChatView
    participant API as POST /api/chat
    participant Orch as AgentOrchestrator
    participant Sec as bridge/security.py
    participant MCP as MCPClientManager -> server.py
    participant DB as SQLite

    UI->>API: {"message": "Show pending tasks", "session_id": "..."}
    API->>Orch: process_chat(...)
    Orch->>MCP: list_tools()
    Orch->>Orch: Select tool via LiveAIProvider OR Offline Rules
    Orch->>Sec: validate_tool_invocation("list_tasks", {"status": "pending"}, catalog)
    Orch->>MCP: call_tool("list_tasks", {"status": "pending"})
    MCP->>DB: SELECT ... WHERE status = ? (parameterized)
    DB-->>MCP: Rows
    MCP-->>Orch: MCPExecutionRecord (JSON-RPC req/resp + latency)
    Orch-->>UI: status="completed", all_executions=[...], response
```

---

## 4. Protected Write Approval & Multi-Step Orchestration Resume

```mermaid
sequenceDiagram
    participant UI as React Frontend
    participant API as FastAPI Bridge
    participant Orch as AgentOrchestrator
    participant Apr as ApprovalManager
    participant MCP as MCP Server (stdio)
    participant LLM as Live LLM Provider

    UI->>API: POST /api/chat ("Create task X and show summary", session_id)
    API->>Orch: process_chat()
    Orch->>LLM: generate_step(messages, tools)
    LLM-->>Orch: ToolCall(id="c1", name="create_task", args={...})
    Orch->>Orch: Validate args via JSON Schema + Pydantic
    Orch->>Apr: create_pending(session_id, args_digest, resume_context)
    Note over MCP: SQLite NOT modified yet
    Orch-->>UI: status="awaiting_approval", approval_id, pending_approval

    alt User Approves
        UI->>API: POST /api/approvals/{id}/approve (matching session_id + digest)
        API->>Apr: claim_for_execution() [atomic lock, checks TTL & single-use]
        Orch->>MCP: call_tool("create_task", args)
        MCP-->>Orch: Created task record (isError=False)
        Orch->>Apr: finalize_execution(success=True)
        Orch->>LLM: Resume loop with tool_result (untrusted_tool_data)
        LLM-->>Orch: ToolCall(id="c2", name="get_task_summary")
        Orch->>MCP: call_tool("get_task_summary", {})
        MCP-->>Orch: Summary metrics
        Orch->>LLM: Final summary synthesis
        LLM-->>UI: status="completed", all_executions=[create_task, get_task_summary]
    else User Rejects / Expired / Wrong Session
        UI->>API: POST /api/approvals/{id}/reject (or invalid session -> 403 / expired -> 410)
        Apr-->>API: Mark "rejected" (zero SQLite mutation)
        Orch-->>UI: status="rejected" (multi-step loop cleanly aborted)
    end
```

---

## 5. Error Signalling Architecture

- **MCP Validation Errors (`ValidationError`):** Pydantic v2 validation in [src/models.py](../src/models.py) catches bad enums, invalid dates, negative/boolean IDs, or length violations -> [server.py](../server.py) returns `CallToolResult(is_error=True)` with `{"success": false, "error_type": "validation_error", "error": "..."}`.
- **Missing Records (`TaskNotFoundError`, `ProjectNotFoundError`):** Returns `CallToolResult(is_error=True)` with `"error_type": "not_found"`.
- **Database Failures (`DatabaseError`):** Full SQLite exception logged to `stderr`; sanitized message returned with `is_error=True`, `"error_type": "database_error"`.
- **SDK Type Failures:** Handled automatically by `MCPServer` returning `is_error=True` plain text; detected accurately by [bridge/mcp_client.py](../bridge/mcp_client.py) via `getattr(result, "is_error", False)`.
