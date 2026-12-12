"""Comprehensive in-process protocol tests for server.py tools and error handlers."""

import json
from pathlib import Path
from unittest.mock import patch
import pytest

from server import create_server
from src.database import DatabaseError, init_db
from src.validation import ValidationError


@pytest.fixture
def mcp_server_fixture(tmp_path: Path):
    """Fixture providing an initialized server and database."""
    db_file = tmp_path / "server_test.db"
    init_db(db_file)
    # Seed one project and one task
    from src.database import create_task, get_db_connection
    with get_db_connection(db_file) as conn:
        with conn:
            conn.execute("INSERT INTO projects (name, description) VALUES ('Server Project', 'Desc')")
    create_task(
        title="Initial Server Task",
        priority="high",
        project_id=1,
        database_path=db_file,
    )
    server = create_server(database_path=db_file)
    return server, db_file


class TestServerToolsAndHandlers:
    """Exercise all 8 tools and all exception branches in server.py directly."""

    @pytest.mark.asyncio
    async def test_server_list_tasks_success_and_errors(self, mcp_server_fixture):
        server, _ = mcp_server_fixture
        # Success
        res = await server.call_tool("list_tasks", {"status": "pending", "limit": 10})
        assert not res.is_error
        data = json.loads(res.content[0].text)
        assert data["count"] >= 1

        # Validation error branch
        res_val = await server.call_tool("list_tasks", {"limit": 999})
        assert res_val.is_error is True
        val_data = json.loads(res_val.content[0].text)
        assert val_data["success"] is False
        assert val_data["error_type"] == "validation_error"

        # Database error branch
        with patch("server.list_tasks_tool", side_effect=DatabaseError("DB Fail")):
            res_db = await server.call_tool("list_tasks", {})
            assert res_db.is_error is True
            db_data = json.loads(res_db.content[0].text)
            assert db_data["success"] is False
            assert db_data["error_type"] == "database_error"
            assert "Database error" in db_data["error"]

        # Unexpected exception branch
        with patch("server.list_tasks_tool", side_effect=ZeroDivisionError("Boom")):
            res_err = await server.call_tool("list_tasks", {})
            assert res_err.is_error is True
            err_data = json.loads(res_err.content[0].text)
            assert err_data["success"] is False
            assert err_data["error_type"] == "internal_error"
            assert "unexpected error" in err_data["error"].lower()

    @pytest.mark.asyncio
    async def test_server_get_task_success_and_errors(self, mcp_server_fixture):
        server, _ = mcp_server_fixture
        # Success
        res = await server.call_tool("get_task", {"task_id": 1})
        assert not res.is_error
        data = json.loads(res.content[0].text)
        assert data["task"]["id"] == 1

        # TaskNotFoundError branch
        res_nf = await server.call_tool("get_task", {"task_id": 99999})
        nf_data = json.loads(res_nf.content[0].text)
        assert nf_data["success"] is False
        assert "not found" in nf_data["error"].lower()

        # Database error branch
        with patch("server.get_task_tool", side_effect=DatabaseError("DB Fail")):
            res_db = await server.call_tool("get_task", {"task_id": 1})
            db_data = json.loads(res_db.content[0].text)
            assert db_data["success"] is False

        # Unexpected exception branch
        with patch("server.get_task_tool", side_effect=RuntimeError("Crash")):
            res_err = await server.call_tool("get_task", {"task_id": 1})
            err_data = json.loads(res_err.content[0].text)
            assert err_data["success"] is False

    @pytest.mark.asyncio
    async def test_server_search_tasks_success_and_errors(self, mcp_server_fixture):
        server, _ = mcp_server_fixture
        # Success
        res = await server.call_tool("search_tasks", {"query": "Initial"})
        assert not res.is_error
        data = json.loads(res.content[0].text)
        assert data["count"] >= 1

        # Validation error branch
        res_val = await server.call_tool("search_tasks", {"query": ""})
        val_data = json.loads(res_val.content[0].text)
        assert val_data["success"] is False

        # Database error branch
        with patch("server.search_tasks_tool", side_effect=DatabaseError("DB Fail")):
            res_db = await server.call_tool("search_tasks", {"query": "test"})
            db_data = json.loads(res_db.content[0].text)
            assert db_data["success"] is False

        # Unexpected exception branch
        with patch("server.search_tasks_tool", side_effect=RuntimeError("Crash")):
            res_err = await server.call_tool("search_tasks", {"query": "test"})
            err_data = json.loads(res_err.content[0].text)
            assert err_data["success"] is False

    @pytest.mark.asyncio
    async def test_server_list_projects_success_and_errors(self, mcp_server_fixture):
        server, _ = mcp_server_fixture
        # Success
        res = await server.call_tool("list_projects", {})
        assert not res.is_error
        data = json.loads(res.content[0].text)
        assert data["count"] >= 1

        # Database error branch
        with patch("server.list_projects_tool", side_effect=DatabaseError("DB Fail")):
            res_db = await server.call_tool("list_projects", {})
            db_data = json.loads(res_db.content[0].text)
            assert db_data["success"] is False

        # Unexpected exception branch
        with patch("server.list_projects_tool", side_effect=RuntimeError("Crash")):
            res_err = await server.call_tool("list_projects", {})
            err_data = json.loads(res_err.content[0].text)
            assert err_data["success"] is False

    @pytest.mark.asyncio
    async def test_server_get_project_tasks_success_and_errors(self, mcp_server_fixture):
        server, _ = mcp_server_fixture
        # Success
        res = await server.call_tool("get_project_tasks", {"project_id": 1})
        assert not res.is_error
        data = json.loads(res.content[0].text)
        assert data["count"] >= 1

        # ProjectNotFoundError branch
        res_nf = await server.call_tool("get_project_tasks", {"project_id": 99999})
        nf_data = json.loads(res_nf.content[0].text)
        assert nf_data["success"] is False
        assert "not found" in nf_data["error"].lower()

        # Database error branch
        with patch("server.get_project_tasks_tool", side_effect=DatabaseError("DB Fail")):
            res_db = await server.call_tool("get_project_tasks", {"project_id": 1})
            db_data = json.loads(res_db.content[0].text)
            assert db_data["success"] is False

        # Unexpected exception branch
        with patch("server.get_project_tasks_tool", side_effect=RuntimeError("Crash")):
            res_err = await server.call_tool("get_project_tasks", {"project_id": 1})
            err_data = json.loads(res_err.content[0].text)
            assert err_data["success"] is False

    @pytest.mark.asyncio
    async def test_server_create_task_success_and_errors(self, mcp_server_fixture):
        server, _ = mcp_server_fixture
        # Success
        res = await server.call_tool(
            "create_task",
            {"title": "New Tool Task", "priority": "urgent", "project_id": 1},
        )
        assert not res.is_error
        data = json.loads(res.content[0].text)
        assert data["task"]["title"] == "New Tool Task"

        # Validation error branch (e.g. empty title)
        res_val = await server.call_tool("create_task", {"title": ""})
        val_data = json.loads(res_val.content[0].text)
        assert val_data["success"] is False

        # ProjectNotFoundError branch
        res_pnf = await server.call_tool("create_task", {"title": "Valid", "project_id": 88888})
        pnf_data = json.loads(res_pnf.content[0].text)
        assert pnf_data["success"] is False
        assert "not found" in pnf_data["error"].lower()

        # Database error branch
        with patch("server.create_task_tool", side_effect=DatabaseError("DB Fail")):
            res_db = await server.call_tool("create_task", {"title": "Valid Title"})
            db_data = json.loads(res_db.content[0].text)
            assert db_data["success"] is False

        # Unexpected exception branch
        with patch("server.create_task_tool", side_effect=RuntimeError("Crash")):
            res_err = await server.call_tool("create_task", {"title": "Valid Title"})
            err_data = json.loads(res_err.content[0].text)
            assert err_data["success"] is False

    @pytest.mark.asyncio
    async def test_server_update_task_status_success_and_errors(self, mcp_server_fixture):
        server, _ = mcp_server_fixture
        # Success
        res = await server.call_tool(
            "update_task_status",
            {"task_id": 1, "status": "completed"},
        )
        assert not res.is_error
        data = json.loads(res.content[0].text)
        assert data["task"]["status"] == "completed"

        # Validation error branch
        res_val = await server.call_tool(
            "update_task_status",
            {"task_id": 1, "status": "invalid_status"},
        )
        val_data = json.loads(res_val.content[0].text)
        assert val_data["success"] is False

        # TaskNotFoundError branch
        res_nf = await server.call_tool(
            "update_task_status",
            {"task_id": 99999, "status": "pending"},
        )
        nf_data = json.loads(res_nf.content[0].text)
        assert nf_data["success"] is False

        # Database error branch
        with patch("server.update_task_status_tool", side_effect=DatabaseError("DB Fail")):
            res_db = await server.call_tool("update_task_status", {"task_id": 1, "status": "pending"})
            db_data = json.loads(res_db.content[0].text)
            assert db_data["success"] is False

        # Unexpected exception branch
        with patch("server.update_task_status_tool", side_effect=RuntimeError("Crash")):
            res_err = await server.call_tool("update_task_status", {"task_id": 1, "status": "pending"})
            err_data = json.loads(res_err.content[0].text)
            assert err_data["success"] is False

    @pytest.mark.asyncio
    async def test_server_get_task_summary_success_and_errors(self, mcp_server_fixture):
        server, _ = mcp_server_fixture
        # Success
        res = await server.call_tool("get_task_summary", {})
        assert not res.is_error
        data = json.loads(res.content[0].text)
        assert "summary" in data
        assert data["summary"]["total_tasks"] >= 1

        # Database error branch
        with patch("server.get_task_summary_tool", side_effect=DatabaseError("DB Fail")):
            res_db = await server.call_tool("get_task_summary", {})
            db_data = json.loads(res_db.content[0].text)
            assert db_data["success"] is False

        # Unexpected exception branch
        with patch("server.get_task_summary_tool", side_effect=RuntimeError("Crash")):
            res_err = await server.call_tool("get_task_summary", {})
            err_data = json.loads(res_err.content[0].text)
            assert err_data["success"] is False
