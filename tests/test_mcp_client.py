"""Tests for MCPClientManager reliability, protocol error detection, timeouts, and cleanup."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
import pytest
from mcp.types import CallToolResult, TextContent

from bridge.mcp_client import MCPClientManager
from scripts.seed_db import seed_db


@pytest.mark.asyncio
async def test_mcp_client_real_stdio_error_detection_and_cleanup(tmp_path: Path):
    """Verify MCPClientManager detects CallToolResult.is_error=True over real stdio and cleans up."""
    test_db = tmp_path / "client_stdio.db"
    seed_db(test_db)

    manager = MCPClientManager(db_path=test_db, init_timeout=10.0, tool_timeout=10.0)
    await manager.start()
    try:
        assert manager.is_connected is True
        tools = await manager.list_tools()
        assert len(tools) == 8

        # 1. Domain not_found error over real stdio
        nf_record = await manager.call_tool("get_task", {"task_id": 999999})
        assert nf_record.status == "error"
        assert nf_record.error_type == "not_found"
        assert nf_record.jsonrpc_response["result"]["isError"] is True

        # 2. SDK-level type rejection (plain text with is_error=True)
        bad_type_record = await manager.call_tool("get_task", {"task_id": "invalid_str"})
        assert bad_type_record.status == "error"
        assert bad_type_record.jsonrpc_response["result"]["isError"] is True
        assert bad_type_record.error_message
    finally:
        await manager.stop()

    assert manager.is_connected is False
    assert manager.session is None
    assert manager.uptime_seconds == 0.0


@pytest.mark.asyncio
async def test_mcp_client_sdk_is_error_plain_text():
    """Verify CallToolResult(is_error=True) with plain text is flagged as error cleanly."""
    manager = MCPClientManager()
    manager._is_ready = True
    fake_session = MagicMock()
    fake_session.call_tool = AsyncMock(
        return_value=CallToolResult(
            content=[TextContent(type="text", text="SDK parameter validation failed")],
            is_error=True,
        )
    )
    manager.session = fake_session

    record = await manager.call_tool("list_tasks", {"limit": "bad"})
    assert record.status == "error"
    assert record.error_type == "protocol_validation_error"
    assert record.jsonrpc_response["result"]["isError"] is True
    assert "SDK parameter validation failed" in (record.error_message or "")


@pytest.mark.asyncio
async def test_mcp_client_tool_timeout_no_retry_on_write():
    """Timed-out write operations must fail cleanly without automatic retry."""
    manager = MCPClientManager(tool_timeout=0.05)
    manager._is_ready = True

    async def slow_call(*args, **kwargs):
        await asyncio.sleep(0.3)
        return CallToolResult(content=[TextContent(type="text", text="{}")], is_error=False)

    fake_session = MagicMock()
    fake_session.call_tool = AsyncMock(side_effect=slow_call)
    manager.session = fake_session

    record = await manager.call_tool("create_task", {"title": "Slow Write"})
    assert record.status == "error"
    assert record.error_type == "timeout_error"
    assert "not automatically retried" in (record.error_message or "")
    assert fake_session.call_tool.call_count == 1


@pytest.mark.asyncio
async def test_mcp_client_connection_failure_handling(tmp_path: Path):
    """Startup failure when server script path is missing resets connection state cleanly."""
    bad_manager = MCPClientManager(db_path=tmp_path / "missing.db", init_timeout=2.0)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("bridge.mcp_client.MCP_SERVER_SCRIPT", tmp_path / "nonexistent_server.py")
        with pytest.raises(RuntimeError, match="MCP server connection failed"):
            await bad_manager.start()

    assert bad_manager.is_connected is False
    assert bad_manager.last_connection_error is not None
