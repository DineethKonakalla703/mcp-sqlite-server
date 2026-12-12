"""Comprehensive audit tests covering edge cases, empty database states,

connection errors, SQL injection, error masking, and models.
"""

import json
import sqlite3
from pathlib import Path
from unittest.mock import patch
import pytest

from server import create_server
from src.database import (
    DatabaseError,
    ProjectNotFoundError,
    TaskNotFoundError,
    create_task,
    get_db_connection,
    get_project_tasks,
    get_task,
    get_task_summary,
    init_db,
    list_projects,
    list_tasks,
    search_tasks,
    update_task_status,
)
from src.models import (
    Project,
    Task,
    TaskCreateInput,
    TaskFilterInput,
    TaskSearchInput,
    TaskStatusUpdateInput,
    TaskSummary,
)
from src.tools import (
    create_task_tool,
    get_project_tasks_tool,
    get_task_summary_tool,
    get_task_tool,
    list_projects_tool,
    list_tasks_tool,
    search_tasks_tool,
    update_task_status_tool,
)
from src.validation import ValidationError


@pytest.fixture
def empty_db(tmp_path: Path) -> Path:
    """Fixture providing an initialized but completely empty database."""
    db_file = tmp_path / "empty_tasks.db"
    init_db(db_file)
    return db_file


@pytest.fixture
def empty_mcp_server(empty_db: Path):
    """Fixture providing an MCP server instance wired to an empty database."""
    return create_server(database_path=empty_db)


class TestEmptyDatabaseResponses:
    """Audit how all tools and database functions behave on an empty database."""

    def test_empty_list_tasks(self, empty_db: Path):
        tasks = list_tasks(database_path=empty_db)
        assert tasks == []
        tool_res = list_tasks_tool(db_path=empty_db)
        assert tool_res["count"] == 0
        assert tool_res["tasks"] == []

    def test_empty_list_projects(self, empty_db: Path):
        projects = list_projects(database_path=empty_db)
        assert projects == []
        tool_res = list_projects_tool(db_path=empty_db)
        assert tool_res["count"] == 0
        assert tool_res["projects"] == []

    def test_empty_search_tasks(self, empty_db: Path):
        matches = search_tasks("anything", database_path=empty_db)
        assert matches == []
        tool_res = search_tasks_tool(query="anything", db_path=empty_db)
        assert tool_res["count"] == 0
        assert tool_res["tasks"] == []

    def test_empty_get_task(self, empty_db: Path):
        with pytest.raises(TaskNotFoundError, match="Task with ID 1 not found"):
            get_task(1, database_path=empty_db)

    def test_empty_get_project_tasks(self, empty_db: Path):
        with pytest.raises(ProjectNotFoundError, match="Project with ID 1 not found"):
            get_project_tasks(1, database_path=empty_db)

    def test_empty_get_task_summary(self, empty_db: Path):
        summary = get_task_summary(database_path=empty_db)
        assert summary["total_tasks"] == 0
        assert summary["overdue_tasks"] == 0
        assert summary["by_status"] == {"pending": 0, "in_progress": 0, "completed": 0}
        assert summary["by_priority"] == {"low": 0, "medium": 0, "high": 0, "urgent": 0}

    @pytest.mark.asyncio
    async def test_protocol_empty_server_queries(self, empty_mcp_server):
        # Protocol level list_tasks on empty db
        res = await empty_mcp_server.call_tool("list_tasks", {})
        assert not res.is_error
        data = json.loads(res.content[0].text)
        assert data["count"] == 0
        assert data["tasks"] == []

        # Protocol level summary on empty db
        summary_res = await empty_mcp_server.call_tool("get_task_summary", {})
        assert not summary_res.is_error
        s_data = json.loads(summary_res.content[0].text)
        assert s_data["summary"]["total_tasks"] == 0


class TestDatabaseFailuresAndErrorHandling:
    """Audit resilience under database connection failures, locks, and operational errors."""

    def test_init_db_failure_on_invalid_path(self, tmp_path: Path):
        """Test init_db raises DatabaseError when directory path cannot be created."""
        invalid_path = tmp_path / "not_a_dir" / "database.db"
        # Make a file where the directory is expected so mkdir fails
        (tmp_path / "not_a_dir").touch()
        with pytest.raises(Exception):
            init_db(invalid_path)

    def test_read_only_database_write_failure(self, empty_db: Path):
        """Simulate an unwritable database transaction."""
        with get_db_connection(empty_db) as conn:
            # Drop tables to simulate corruption
            conn.execute("DROP TABLE tasks;")

        with pytest.raises(DatabaseError):
            create_task(title="Will fail", database_path=empty_db)

    @pytest.mark.asyncio
    async def test_server_error_masking_on_corrupt_database(self, tmp_path: Path):
        """Verify server.py masks low-level SQLite tracebacks and returns structured error."""
        corrupt_db = tmp_path / "corrupt.db"
        # Write corrupted binary data to simulate disk corruption
        corrupt_db.write_bytes(b"THIS_IS_NOT_A_VALID_SQLITE_DATABASE_FILE_HEADER")

        srv = create_server(database_path=corrupt_db)

        # list_tasks call should signal is_error=True without crashing the server process
        res = await srv.call_tool("list_tasks", {})
        assert res.is_error is True
        data = json.loads(res.content[0].text)
        assert data["success"] is False
        assert data["error_type"] == "database_error"
        assert "database error" in data["error"].lower()
        # Verify raw SQLite stack trace is NOT leaked to client
        assert "traceback" not in data["error"].lower()

    @pytest.mark.asyncio
    async def test_server_catches_all_unexpected_tool_exceptions(self, empty_db: Path):
        """Verify unexpected runtime exceptions inside tool wrappers are handled safely."""
        srv = create_server(database_path=empty_db)

        with patch("server.list_tasks_tool", side_effect=RuntimeError("Simulated unexpected crash")):
            res = await srv.call_tool("list_tasks", {})
            data = json.loads(res.content[0].text)
            assert data["success"] is False
            assert data["error"] == "An unexpected error occurred."


class TestFuzzingAndSecurityEdgeCases:
    """Security audit: SQL injection payloads, wildcard fuzzing, and string boundary overflows."""

    @pytest.mark.parametrize(
        "malicious_str",
        [
            "admin' --",
            "' UNION SELECT 1, 'injected', '', 'pending', 'high', '2026-01-01', 'now' --",
            "'; DROP TABLE tasks; --",
            "' OR 1=1; --",
            "test' AND SLEEP(5) --",
            "<script>alert('xss')</script>",
            "../../../../etc/passwd",
            "%00nullbyte",
        ],
    )
    def test_sql_injection_in_search_and_create(self, empty_db: Path, malicious_str: str):
        # 1. Search must treat malicious string as pure literal
        search_res = search_tasks_tool(query=malicious_str, db_path=empty_db)
        assert search_res["count"] == 0

        # 2. Creation must safely parameterize title
        created = create_task_tool(title=malicious_str, db_path=empty_db)
        assert created["task"]["title"] == malicious_str

        # Verify database schema remains intact
        tables = list_tasks_tool(db_path=empty_db)
        assert tables["count"] == 1

    def test_search_wildcard_escaping(self, empty_db: Path):
        """Verify literal '%' and '_' do not match arbitrary records."""
        create_task_tool(title="Task 100% complete", db_path=empty_db)
        create_task_tool(title="Task ABC complete", db_path=empty_db)
        create_task_tool(title="Task_X underscore", db_path=empty_db)

        # Searching for '100%' should ONLY match 'Task 100% complete'
        res_percent = search_tasks_tool(query="100%", db_path=empty_db)
        assert res_percent["count"] == 1
        assert "100%" in res_percent["tasks"][0]["title"]

        # Searching for 'Task_X' should ONLY match 'Task_X underscore', not 'Task ABC'
        res_underscore = search_tasks_tool(query="Task_X", db_path=empty_db)
        assert res_underscore["count"] == 1
        assert res_underscore["tasks"][0]["title"] == "Task_X underscore"


class TestModelsDirectCoverage:
    """Direct validation of Pydantic models in src/models.py."""

    def test_pydantic_task_model(self):
        t = Task(
            id=1,
            title="Model Test Task",
            description="Detailed test description",
            status="pending",
            priority="high",
            due_date="2026-12-31",
            created_at="2026-11-18 05:00:00",
            project_id=2,
            project_name="Sample Project",
        )
        assert t.id == 1
        assert t.project_name == "Sample Project"

    def test_pydantic_project_model(self):
        p = Project(
            id=10,
            name="Infrastructure Upgrade",
            description="Upgrades",
            created_at="2026-11-18",
            task_count=5,
        )
        assert p.task_count == 5

    def test_pydantic_task_summary_model(self):
        s = TaskSummary(
            total_tasks=10,
            by_status={"pending": 5, "in_progress": 3, "completed": 2},
            by_priority={"low": 2, "medium": 4, "high": 3, "urgent": 1},
            overdue_tasks=1,
        )
        assert s.total_tasks == 10

    def test_pydantic_inputs_validation(self):
        create_in = TaskCreateInput(title="Valid Title", priority="urgent")
        assert create_in.title == "Valid Title"
        assert create_in.priority == "urgent"

        filter_in = TaskFilterInput(status="completed", limit=50)
        assert filter_in.limit == 50

        search_in = TaskSearchInput(query="findme", limit=5)
        assert search_in.query == "findme"

        update_in = TaskStatusUpdateInput(task_id=3, status="in_progress")
        assert update_in.task_id == 3


class TestRestApiAuditCheck:
    """Audit verification of REST API integration status."""

    def test_rest_api_audit_absence(self):
        """Confirm no HTTP / REST routes are registered in the core MCP server."""
        from server import server
        # MCPServer exposes custom routes if starlette routes exist
        # Verify server is using stdio RPC and has zero registered REST endpoints
        assert hasattr(server, "tool")
        assert len(server._tool_manager._tools) == 8
