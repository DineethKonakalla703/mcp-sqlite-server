"""Automated test suite for FastAPI MCP Bridge, CORS, Explorer, Settings, and Approvals."""

from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest
from httpx import ASGITransport, AsyncClient

from bridge.agent.orchestrator import orchestrator
from bridge.main import app
from bridge.mcp_client import MCPClientManager
import bridge.mcp_client as mcp_client_mod
import bridge.routes.database as db_route
import bridge.routes.system as sys_route
from scripts.seed_db import seed_db


@pytest.fixture
async def isolated_bridge(tmp_path: Path, monkeypatch):
    """Provide an isolated temporary SQLite database and clean MCP manager for bridge tests."""
    test_db = tmp_path / "bridge_test.db"
    seed_db(test_db)

    monkeypatch.setattr(db_route, "DB_PATH", test_db)
    monkeypatch.setattr(sys_route, "DB_PATH", test_db)

    manager = MCPClientManager(db_path=test_db)
    await manager.start()

    monkeypatch.setattr(mcp_client_mod, "mcp_manager", manager)
    monkeypatch.setattr("bridge.routes.tools.mcp_manager", manager)
    monkeypatch.setattr("bridge.routes.inspector.mcp_manager", manager)
    monkeypatch.setattr("bridge.routes.system.mcp_manager", manager)
    monkeypatch.setattr("bridge.agent.orchestrator.mcp_manager", manager)

    # Reset orchestrator mode cleanly
    orchestrator.update_settings(mode="offline", provider="openai", api_key="", base_url="https://api.openai.com/v1")

    try:
        yield test_db, manager
    finally:
        await manager.stop()


@pytest.mark.asyncio
async def test_bridge_lifecycle_and_endpoints(isolated_bridge):
    """Test full FastAPI Bridge lifecycle, tool discovery, execution, explorer pagination, and settings."""
    _, manager = isolated_bridge
    assert manager.is_connected is True

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Health check (verifies PID is cleanly reported as unavailable rather than broken/private)
        res = await client.get("/api/system/health")
        assert res.status_code == 200
        health = res.json()
        assert health["status"] == "healthy"
        assert health["mcp_server_connected"] is True
        assert health["mcp_server_pid"] is None
        assert "unavailable" in health["mcp_server_pid_status"]
        assert health["security_scope"] == "local_single_user"

        # 2. Tool discovery
        res = await client.get("/api/tools")
        assert res.status_code == 200
        tools_data = res.json()
        assert tools_data["count"] == 8
        tool_names = {t["name"] for t in tools_data["tools"]}
        assert {"list_tasks", "create_task", "get_task_summary"}.issubset(tool_names)

        # 3. Unknown tool rejected
        res_unknown = await client.post(
            "/api/tools/execute",
            json={"tool_name": "nonexistent_tool", "arguments": {}},
        )
        assert res_unknown.status_code == 400

        # 4. Manual read tool execution
        res = await client.post(
            "/api/tools/execute",
            json={"tool_name": "get_task_summary", "arguments": {}},
        )
        assert res.status_code == 200
        exec_data = res.json()
        assert exec_data["status"] == "success"
        assert "total_tasks" in exec_data["result"]["summary"]

        # 5. AI Chat (Offline deterministic mode)
        res = await client.post(
            "/api/chat",
            json={"message": "Show all tasks", "mode": "offline", "session_id": "sess_bridge_1"},
        )
        assert res.status_code == 200
        chat_data = res.json()
        assert chat_data["tool_name"] == "list_tasks"
        assert chat_data["mode"] == "offline"
        assert chat_data["execution"]["status"] == "success"

        # 6. Execution Inspector & Telemetry
        res = await client.get("/api/inspector/executions")
        assert res.status_code == 200
        insp_data = res.json()
        assert insp_data["count"] >= 2
        first_exec = insp_data["executions"][0]
        assert "jsonrpc_request" in first_exec
        assert "jsonrpc_response" in first_exec
        assert len(first_exec["steps"]) > 0

        exec_detail = await client.get(f"/api/inspector/executions/{first_exec['execution_id']}")
        assert exec_detail.status_code == 200
        missing_detail = await client.get("/api/inspector/executions/exec_does_not_exist")
        assert missing_detail.status_code == 404

        # 7. Database Overview & Filtered Pagination Counts
        res = await client.get("/api/database/overview")
        assert res.status_code == 200
        db_data = res.json()
        assert "tasks" in db_data["tables"]
        assert "projects" in db_data["tables"]

        res_tasks = await client.get("/api/database/tables/tasks?limit=5")
        assert res_tasks.status_code == 200
        assert len(res_tasks.json()["rows"]) <= 5

        # Filtered projects count must match filtered rows, not total projects!
        res_proj_filtered = await client.get("/api/database/tables/projects?search=Cloud")
        assert res_proj_filtered.status_code == 200
        proj_json = res_proj_filtered.json()
        assert proj_json["total"] == 1
        assert len(proj_json["rows"]) == 1

        res_bad_table = await client.get("/api/database/tables/sqlite_master")
        assert res_bad_table.status_code == 400

        res_tp = await client.get("/api/database/tables/task_projects?search=Cloud")
        assert res_tp.status_code == 200
        assert res_tp.json()["table"] == "task_projects"
        assert res_tp.json()["total"] == len(res_tp.json()["rows"])

        # Metrics & Approvals list endpoints
        res_metrics = await client.get("/api/system/metrics")
        assert res_metrics.status_code == 200
        assert res_metrics.json()["registered_tools_count"] == 8
        assert res_metrics.json()["total_tasks"] > 0

        res_aprs = await client.get("/api/approvals")
        assert res_aprs.status_code == 200
        assert "approvals" in res_aprs.json()

        # 8. Settings validation & API key status indicator
        res_set = await client.post(
            "/api/system/settings",
            json={
                "mode": "live_ai",
                "llm_provider": "ollama",
                "llm_base_url": "http://localhost:11434/v1",
                "llm_model": "llama3.1",
            },
        )
        assert res_set.status_code == 200
        cur_settings = (await client.get("/api/system/settings")).json()
        assert cur_settings["llm_endpoint_configured"] is True
        assert cur_settings["llm_api_key_set"] is False
        assert cur_settings["masked_api_key"] == ""

        # Invalid settings rejected cleanly
        res_bad_set = await client.post(
            "/api/system/settings",
            json={"mode": "invalid_mode", "llm_base_url": "ftp://invalid"},
        )
        assert res_bad_set.status_code == 422

        # 9. Demo reset requires explicit confirm=true
        res_reset_no = await client.post("/api/system/reset-demo-data", json={"confirm": False})
        assert res_reset_no.status_code == 400
        res_reset_yes = await client.post("/api/system/reset-demo-data", json={"confirm": True})
        assert res_reset_yes.status_code == 200
        assert res_reset_yes.json()["success"] is True

        # 10. Chat request validation
        res_empty = await client.post("/api/chat", json={"message": "   "})
        assert res_empty.status_code == 400

        # 11. CORS preflight check restricts disallowed origins
        res_cors_ok = await client.options(
            "/api/system/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert res_cors_ok.headers.get("access-control-allow-origin") == "http://localhost:3000"

        res_cors_blocked = await client.options(
            "/api/system/health",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert res_cors_blocked.headers.get("access-control-allow-origin") is None


@pytest.mark.asyncio
async def test_bridge_provider_and_connection_failure_handling():
    """Verify FastAPI returns structured errors when MCP or LLM fails."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        with patch("bridge.routes.tools.mcp_manager.list_tools", new_callable=AsyncMock, side_effect=RuntimeError("Pipe closed")):
            res = await client.get("/api/tools")
            assert res.status_code == 500
            assert "Pipe closed" in res.json()["detail"]

            res_exec = await client.post(
                "/api/tools/execute",
                json={"tool_name": "list_tasks", "arguments": {}},
            )
            assert res_exec.status_code == 503
