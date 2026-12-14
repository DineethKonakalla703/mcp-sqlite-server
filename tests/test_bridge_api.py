"""Automated test suite for FastAPI MCP Bridge, Auth/CORS/Host Security, Explorer, Settings, and Approvals."""

from pathlib import Path
from unittest.mock import AsyncMock, patch
import pytest
from httpx import ASGITransport, AsyncClient

import bridge.config as bridge_config
from bridge.agent.orchestrator import orchestrator
from bridge.approvals import ApprovalManager
from bridge.main import app
from bridge.mcp_client import MCPClientManager
import bridge.mcp_client as mcp_client_mod
import bridge.routes.database as db_route
from scripts.seed_db import seed_db


@pytest.fixture
async def isolated_bridge(tmp_path: Path, monkeypatch):
    """Provide an isolated temporary SQLite database and clean MCP manager for bridge tests."""
    test_db = tmp_path / "bridge_test.db"
    seed_db(test_db)

    monkeypatch.setattr(db_route, "DB_PATH", test_db)
    monkeypatch.setattr(bridge_config, "DB_PATH", test_db)
    monkeypatch.setattr(bridge_config, "MCP_ADMIN_TOKEN", "test_admin_secret_token_xyz")

    manager = MCPClientManager(db_path=test_db)
    await manager.start()

    fresh_approvals = ApprovalManager(ttl_seconds=60.0)

    monkeypatch.setattr(mcp_client_mod, "mcp_manager", manager)
    monkeypatch.setattr("bridge.routes.tools.mcp_manager", manager)
    monkeypatch.setattr("bridge.routes.inspector.mcp_manager", manager)
    monkeypatch.setattr("bridge.routes.system.mcp_manager", manager)
    monkeypatch.setattr("bridge.agent.orchestrator.mcp_manager", manager)

    monkeypatch.setattr("bridge.approvals.approval_manager", fresh_approvals)
    monkeypatch.setattr("bridge.routes.approvals.approval_manager", fresh_approvals)
    monkeypatch.setattr("bridge.routes.tools.approval_manager", fresh_approvals)
    monkeypatch.setattr("bridge.agent.orchestrator.approval_manager", fresh_approvals)

    orchestrator.update_settings(mode="offline", provider="openai", api_key="", base_url="https://api.openai.com/v1")

    try:
        yield test_db, manager
    finally:
        await manager.stop()


@pytest.mark.asyncio
async def test_bridge_lifecycle_and_endpoints(isolated_bridge, monkeypatch):
    """Test full FastAPI Bridge lifecycle, session auth, tool discovery, explorer pagination, and settings."""
    _, manager = isolated_bridge
    assert manager.is_connected is True

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Establish server-signed session + CSRF token
        sess_res = await client.post("/api/system/session")
        assert sess_res.status_code == 200
        csrf_token = sess_res.json()["csrf_token"]
        csrf_headers = {"X-CSRF-Token": csrf_token}
        admin_headers = {"X-Admin-Token": "test_admin_secret_token_xyz"}

        # 1. Health check (active ping + PID unavailability + default demo reset false)
        res = await client.get("/api/system/health")
        assert res.status_code == 200
        health = res.json()
        assert health["status"] == "healthy"
        assert health["bridge_status"] == "healthy"
        assert health["mcp_status"] == "connected"
        assert health["mcp_server_connected"] is True
        assert health["mcp_server_pid"] is None
        assert "unavailable" in health["mcp_server_pid_status"]
        assert health["allow_demo_reset"] is False
        assert health["security_scope"] == "local_single_user"

        # 2. Tool discovery returns full non-empty inputSchema on MCP SDK 2.3.0
        res = await client.get("/api/tools")
        assert res.status_code == 200
        tools_data = res.json()
        assert tools_data["count"] == 8
        tool_map = {t["name"]: t for t in tools_data["tools"]}
        assert "title" in tool_map["create_task"]["inputSchema"]["required"]
        assert tool_map["update_task_status"]["inputSchema"]["properties"]["status"]["enum"] == [
            "pending",
            "in_progress",
            "completed",
        ]

        # 3. Unknown tool rejected
        res_unknown = await client.post(
            "/api/tools/execute",
            headers=csrf_headers,
            json={"tool_name": "nonexistent_tool", "arguments": {}},
        )
        assert res_unknown.status_code == 400

        # 4. Manual read tool execution
        res = await client.post(
            "/api/tools/execute",
            headers=csrf_headers,
            json={"tool_name": "get_task_summary", "arguments": {}},
        )
        assert res.status_code == 200
        exec_data = res.json()
        assert exec_data["status"] == "success"
        assert "total_tasks" in exec_data["result"]["summary"]

        # 5. AI Chat (Offline deterministic mode)
        res = await client.post(
            "/api/chat",
            headers=csrf_headers,
            json={"message": "Show all tasks", "mode": "offline"},
        )
        assert res.status_code == 200
        chat_data = res.json()
        assert chat_data["tool_name"] == "list_tasks"
        assert chat_data["mode"] == "offline"
        assert chat_data["execution"]["status"] == "success"

        # 6. Execution Inspector & Telemetry (Session-isolated)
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

        # 7. Database Overview & Filtered Pagination Counts (Requires MCP_ADMIN_TOKEN; session cookie insufficient)
        assert (await client.get("/api/database/overview")).status_code == 401
        assert (await client.get("/api/database/tables/tasks")).status_code == 401

        res = await client.get("/api/database/overview", headers=admin_headers)
        assert res.status_code == 200
        db_data = res.json()
        assert "tasks" in db_data["tables"]
        assert "projects" in db_data["tables"]

        res_tasks = await client.get("/api/database/tables/tasks?limit=5", headers=admin_headers)
        assert res_tasks.status_code == 200
        assert len(res_tasks.json()["rows"]) <= 5

        res_proj_filtered = await client.get("/api/database/tables/projects?search=Cloud", headers=admin_headers)
        assert res_proj_filtered.status_code == 200
        proj_json = res_proj_filtered.json()
        assert proj_json["total"] == 1
        assert len(proj_json["rows"]) == 1

        res_bad_table = await client.get("/api/database/tables/sqlite_master", headers=admin_headers)
        assert res_bad_table.status_code == 400

        res_tp = await client.get("/api/database/tables/task_projects?search=Cloud", headers=admin_headers)
        assert res_tp.status_code == 200
        assert res_tp.json()["total"] == len(res_tp.json()["rows"])

        # 8. Settings GET & POST require admin auth; read exposes no partial key characters
        assert (await client.get("/api/system/settings")).status_code == 401
        res_unauth_set = await client.post(
            "/api/system/settings",
            json={"mode": "live_ai", "llm_base_url": "http://localhost:11434/v1"},
        )
        assert res_unauth_set.status_code == 401

        res_set = await client.post(
            "/api/system/settings",
            headers=admin_headers,
            json={
                "mode": "live_ai",
                "llm_provider": "ollama",
                "llm_base_url": "http://localhost:11434/v1",
                "llm_model": "llama3.1",
            },
        )
        assert res_set.status_code == 200
        cur_settings = (await client.get("/api/system/settings", headers=admin_headers)).json()
        assert "masked_api_key" not in cur_settings
        assert cur_settings["llm_endpoint_configured"] is True
        assert cur_settings["llm_api_key_set"] is False
        assert cur_settings["credential_status"] == "not_set"

        # Invalid settings rejected cleanly
        res_bad_set = await client.post(
            "/api/system/settings",
            headers=admin_headers,
            json={"mode": "invalid_mode", "llm_base_url": "ftp://invalid"},
        )
        assert res_bad_set.status_code == 422

        # 9. Demo reset disabled by default (even with admin auth + confirm=true)
        res_reset_disabled = await client.post(
            "/api/system/reset-demo-data",
            headers=admin_headers,
            json={"confirm": True},
        )
        assert res_reset_disabled.status_code == 403

        # When explicitly enabled, requires confirm=true
        monkeypatch.setenv("ALLOW_DEMO_RESET", "true")
        res_reset_no = await client.post(
            "/api/system/reset-demo-data",
            headers=admin_headers,
            json={"confirm": False},
        )
        assert res_reset_no.status_code == 400
        res_reset_yes = await client.post(
            "/api/system/reset-demo-data",
            headers=admin_headers,
            json={"confirm": True},
        )
        assert res_reset_yes.status_code == 200
        assert res_reset_yes.json()["success"] is True

        # 10. Chat request validation & admin-protected metrics
        res_empty = await client.post("/api/chat", headers=csrf_headers, json={"message": "   "})
        assert res_empty.status_code == 400

        assert (await client.get("/api/system/metrics")).status_code == 401
        res_metrics = await client.get("/api/system/metrics", headers=admin_headers)
        assert res_metrics.status_code == 200
        assert res_metrics.json()["registered_tools_count"] == 8

        res_aprs = await client.get("/api/approvals")
        assert res_aprs.status_code == 200
        assert "approvals" in res_aprs.json()

        # 11. CORS preflight & Host header validation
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

        res_bad_host = await client.get(
            "/api/system/health",
            headers={"Host": "evil.example.com"},
        )
        assert res_bad_host.status_code == 400


@pytest.mark.asyncio
async def test_bridge_provider_and_connection_failure_handling():
    """Verify FastAPI returns structured errors when MCP or session auth fails."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        sess_res = await client.post("/api/system/session")
        csrf_headers = {"X-CSRF-Token": sess_res.json()["csrf_token"]}

        with patch("bridge.routes.tools.mcp_manager.list_tools", new_callable=AsyncMock, side_effect=RuntimeError("Pipe closed")):
            res = await client.get("/api/tools")
            assert res.status_code == 503
            assert "Pipe closed" in res.json()["detail"]

            res_exec = await client.post(
                "/api/tools/execute",
                headers=csrf_headers,
                json={"tool_name": "list_tasks", "arguments": {}},
            )
            assert res_exec.status_code == 503
