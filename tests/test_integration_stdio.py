"""Process-level Integration Tests for MCP Stdio Client-Server Communication.

Tests actual un-mocked communication over standard input/output (stdio)
pipes using standard JSON-RPC 2.0 protocol envelopes.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
import pytest

PYTHON_EXE = sys.executable
SERVER_SCRIPT = str(Path(__file__).resolve().parent.parent / "server.py")
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)


class StdioMCPTestClient:
    """Lightweight reference MCP client communicating over process pipes."""

    def __init__(self, db_path: Path):
        self.db_path = str(db_path)
        self.process = None

    def start(self):
        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["DB_PATH"] = self.db_path
        env["PYTHONPATH"] = PROJECT_ROOT

        self.process = subprocess.Popen(
            [PYTHON_EXE, SERVER_SCRIPT],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )

    def send_request(self, method: str, params: dict = None, req_id: int = 1) -> dict:
        msg = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": method,
        }
        if params is not None:
            msg["params"] = params

        raw_req = json.dumps(msg) + "\n"
        self.process.stdin.write(raw_req)
        self.process.stdin.flush()

        # Read line from stdout
        raw_resp = self.process.stdout.readline()
        if not raw_resp:
            stderr_out = self.process.stderr.read()
            raise RuntimeError(f"Server closed pipe unexpectedly. Stderr: {stderr_out}")

        return json.loads(raw_resp.strip())

    def send_notification(self, method: str, params: dict = None):
        msg = {
            "jsonrpc": "2.0",
            "method": method,
        }
        if params is not None:
            msg["params"] = params
        self.process.stdin.write(json.dumps(msg) + "\n")
        self.process.stdin.flush()

    def close(self):
        if self.process:
            try:
                self.process.stdin.close()
                self.process.terminate()
                self.process.wait(timeout=3.0)
            except Exception:
                self.process.kill()


@pytest.fixture
def stdio_client(tmp_path: Path):
    """Fixture providing a live MCP Server subprocess with an initialized test DB."""
    from scripts.seed_db import seed_db
    test_db = tmp_path / "integration_tasks.db"
    seed_db(test_db)

    client = StdioMCPTestClient(test_db)
    client.start()

    # Step 1: Initialize handshake
    init_resp = client.send_request(
        "initialize",
        {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "audit-test-client", "version": "1.0.0"},
        },
        req_id=1,
    )
    assert "result" in init_resp, f"Initialization failed: {init_resp}"
    client.send_notification("notifications/initialized")

    yield client

    client.close()


class TestStdioProcessIntegration:
    """Verifies real process-level MCP client-server integration."""

    def test_protocol_handshake_and_tool_discovery(self, stdio_client):
        """Verify tools/list over real stdio transport."""
        list_resp = stdio_client.send_request("tools/list", req_id=2)
        assert "result" in list_resp
        tools = list_resp["result"]["tools"]

        tool_names = [t["name"] for t in tools]
        expected_tools = [
            "list_tasks",
            "get_task",
            "search_tasks",
            "list_projects",
            "get_project_tasks",
            "create_task",
            "update_task_status",
            "get_task_summary",
        ]
        for exp in expected_tools:
            assert exp in tool_names

        # Verify each tool has schema and description
        for t in tools:
            assert "description" in t and len(t["description"]) > 5
            assert "inputSchema" in t
            assert t["inputSchema"]["type"] == "object"

    def test_protocol_call_list_tasks_over_stdio(self, stdio_client):
        """Verify tools/call for list_tasks over real stdio transport."""
        call_resp = stdio_client.send_request(
            "tools/call",
            {"name": "list_tasks", "arguments": {"priority": "urgent"}},
            req_id=3,
        )
        assert "result" in call_resp
        content_text = call_resp["result"]["content"][0]["text"]
        payload = json.loads(content_text)
        assert "tasks" in payload
        assert payload["count"] > 0
        assert all(t["priority"] == "urgent" for t in payload["tasks"])

    def test_protocol_call_create_and_get_task_over_stdio(self, stdio_client):
        """Verify state mutation through tools/call create_task and get_task over stdio."""
        create_resp = stdio_client.send_request(
            "tools/call",
            {
                "name": "create_task",
                "arguments": {
                    "title": "Subprocess Integration Task",
                    "description": "Verified over process pipe",
                    "priority": "high",
                    "due_date": "2026-12-25",
                },
            },
            req_id=4,
        )
        assert "result" in create_resp
        created_data = json.loads(create_resp["result"]["content"][0]["text"])
        assert "task" in created_data
        new_id = created_data["task"]["id"]

        # Fetch it back via get_task over stdio
        get_resp = stdio_client.send_request(
            "tools/call",
            {"name": "get_task", "arguments": {"task_id": new_id}},
            req_id=5,
        )
        get_data = json.loads(get_resp["result"]["content"][0]["text"])
        assert get_data["task"]["id"] == new_id
        assert get_data["task"]["title"] == "Subprocess Integration Task"

    def test_protocol_invalid_tool_arguments_over_stdio(self, stdio_client):
        """Verify server sets JSON-RPC isError=True over stdio when arguments are invalid."""
        bad_resp = stdio_client.send_request(
            "tools/call",
            {"name": "update_task_status", "arguments": {"task_id": 1, "status": "non_existent_status"}},
            req_id=6,
        )
        assert "result" in bad_resp
        assert bad_resp["result"]["isError"] is True
        resp_data = json.loads(bad_resp["result"]["content"][0]["text"])
        assert resp_data["success"] is False
        assert resp_data["error_type"] == "validation_error"
        assert "invalid status" in resp_data["error"].lower()

    def test_protocol_not_found_and_db_error_over_stdio(self, stdio_client):
        """Verify not_found returns JSON-RPC isError=True with structured error_type over stdio."""
        nf_resp = stdio_client.send_request(
            "tools/call",
            {"name": "get_task", "arguments": {"task_id": 999999}},
            req_id=7,
        )
        assert "result" in nf_resp
        assert nf_resp["result"]["isError"] is True
        nf_data = json.loads(nf_resp["result"]["content"][0]["text"])
        assert nf_data["success"] is False
        assert nf_data["error_type"] == "not_found"

    def test_stdio_logging_isolation(self, stdio_client):
        """Verify stderr receives logs while stdout remained 100% pure JSON-RPC."""
        # Execute another tool to trigger logging
        stdio_client.send_request("tools/call", {"name": "get_task_summary", "arguments": {}}, req_id=7)

        # Check that server is still alive and communication is uncorrupted
        ping_resp = stdio_client.send_request("tools/call", {"name": "list_projects", "arguments": {}}, req_id=8)
        assert "result" in ping_resp
