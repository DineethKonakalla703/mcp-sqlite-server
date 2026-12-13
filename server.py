"""Natural Language SQLite MCP Server.

Provides Model Context Protocol (MCP) tools for an AI client to manage tasks
and projects stored in a local SQLite database.

Trust boundary: This standalone stdio MCP server executes domain operations on
behalf of a trusted local MCP host/client. Application-level confirmation for
write operations is enforced by the FastAPI Bridge layer rather than the raw
stdio server process.
"""

import json
import os
import sys
from pathlib import Path
from typing import Annotated, Any, Callable, Dict, Optional
from pydantic import Field

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Supported MCP SDK imports across v1 and v2
try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

from mcp.types import CallToolResult, TextContent

from config import DB_PATH, logger
from src.database import (
    DatabaseError,
    ProjectNotFoundError,
    TaskNotFoundError,
    init_db,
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


def _success_result(payload: Dict[str, Any]) -> CallToolResult:
    """Build a standardized MCP success CallToolResult with structured JSON text."""
    data = {"success": True, **payload}
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(data, indent=2))],
        is_error=False,
    )


def _error_result(error_type: str, message: str) -> CallToolResult:
    """Build a standardized MCP error CallToolResult with is_error=True."""
    data = {
        "success": False,
        "error_type": error_type,
        "error": message,
    }
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(data, indent=2))],
        is_error=True,
    )


def _execute_tool(
    tool_name: str,
    handler: Callable[[], Dict[str, Any]],
    db_error_message: str,
) -> CallToolResult:
    """Execute a tool handler and map exceptions to MCP error envelopes."""
    try:
        return _success_result(handler())
    except ValidationError as exc:
        return _error_result("validation_error", str(exc))
    except (TaskNotFoundError, ProjectNotFoundError) as exc:
        return _error_result("not_found", str(exc))
    except DatabaseError as exc:
        logger.error(f"Database error in {tool_name}: {exc}")
        return _error_result("database_error", db_error_message)
    except Exception as exc:
        logger.exception(f"Unexpected error in {tool_name}: {exc}")
        return _error_result("internal_error", "An unexpected error occurred.")


def create_server(database_path: Optional[Path] = None) -> MCPServer:
    """Create and configure the MCP server instance with all 8 tools registered."""
    target_db = database_path or DB_PATH

    server = MCPServer(
        name="mcp-sqlite-server",
        instructions=(
            "MCP server providing 8 structured tools to query and manage tasks and projects "
            "in a local SQLite database using Pydantic validation and parameterized SQL."
        ),
    )

    @server.tool(
        name="list_tasks",
        description=(
            "List tasks from the database with optional filtering by status and priority. "
            "Returns task IDs, titles, descriptions, statuses, priorities, due dates, and associated projects."
        ),
    )
    def list_tasks(
        status: Annotated[
            Optional[str],
            Field(
                default=None,
                description="Filter by status ('pending', 'in_progress', 'completed').",
                json_schema_extra={"enum": ["pending", "in_progress", "completed"]},
            ),
        ] = None,
        priority: Annotated[
            Optional[str],
            Field(
                default=None,
                description="Filter by priority ('low', 'medium', 'high', 'urgent').",
                json_schema_extra={"enum": ["low", "medium", "high", "urgent"]},
            ),
        ] = None,
        limit: Annotated[
            int,
            Field(default=20, description="Maximum tasks to return (1-100, default 20)."),
        ] = 20,
    ) -> CallToolResult:
        """List tasks with optional status and priority filtering."""
        return _execute_tool(
            "list_tasks",
            lambda: list_tasks_tool(
                status=status,
                priority=priority,
                limit=limit,
                db_path=target_db,
            ),
            "Database error retrieving tasks.",
        )

    @server.tool(
        name="get_task",
        description="Retrieve complete details for a specific task using its unique integer ID.",
    )
    def get_task(
        task_id: Annotated[
            int,
            Field(description="Positive integer ID of the task.", json_schema_extra={"minimum": 1}),
        ],
    ) -> CallToolResult:
        """Get task by ID."""
        return _execute_tool(
            "get_task",
            lambda: get_task_tool(task_id=task_id, db_path=target_db),
            "Database error retrieving task.",
        )

    @server.tool(
        name="search_tasks",
        description=(
            "Search for tasks by matching text against titles and descriptions using parameterized queries. "
            "Safe against SQL injection."
        ),
    )
    def search_tasks(
        query: Annotated[
            str,
            Field(
                description="Non-empty search string (1-100 characters).",
                json_schema_extra={"minLength": 1, "maxLength": 100},
            ),
        ],
        limit: Annotated[
            int,
            Field(default=10, description="Maximum results to return (1-100, default 10)."),
        ] = 10,
    ) -> CallToolResult:
        """Search tasks by title and description."""
        return _execute_tool(
            "search_tasks",
            lambda: search_tasks_tool(query=query, limit=limit, db_path=target_db),
            "Database error searching tasks.",
        )

    @server.tool(
        name="list_projects",
        description="List all available projects along with their description, creation date, and number of associated tasks.",
    )
    def list_projects() -> CallToolResult:
        """List all projects with task counts."""
        return _execute_tool(
            "list_projects",
            lambda: list_projects_tool(db_path=target_db),
            "Database error retrieving projects.",
        )

    @server.tool(
        name="get_project_tasks",
        description="Retrieve all tasks assigned to a specific project by project ID.",
    )
    def get_project_tasks(
        project_id: Annotated[
            int,
            Field(description="Positive integer ID of the project.", json_schema_extra={"minimum": 1}),
        ],
    ) -> CallToolResult:
        """Get tasks for a specific project."""
        return _execute_tool(
            "get_project_tasks",
            lambda: get_project_tasks_tool(project_id=project_id, db_path=target_db),
            "Database error retrieving project tasks.",
        )

    @server.tool(
        name="create_task",
        description=(
            "Create a new task in the database with title, optional description, priority, optional due date, "
            "and optional project assignment. Executed within an ACID transaction."
        ),
    )
    def create_task(
        title: Annotated[
            str,
            Field(
                description="Title of the task (1-200 characters).",
                json_schema_extra={"minLength": 1, "maxLength": 200},
            ),
        ],
        description: Annotated[
            str,
            Field(
                default="",
                description="Detailed description (up to 2000 characters).",
                json_schema_extra={"maxLength": 2000},
            ),
        ] = "",
        priority: Annotated[
            str,
            Field(
                default="medium",
                description="Priority level ('low', 'medium', 'high', 'urgent'). Default is 'medium'.",
                json_schema_extra={"enum": ["low", "medium", "high", "urgent"]},
            ),
        ] = "medium",
        due_date: Annotated[
            Optional[str],
            Field(default=None, description="Optional due date in YYYY-MM-DD or ISO 8601 format."),
        ] = None,
        project_id: Annotated[
            Optional[int],
            Field(
                default=None,
                description="Optional positive integer project ID to link to this task.",
                json_schema_extra={"minimum": 1},
            ),
        ] = None,
    ) -> CallToolResult:
        """Create a new task."""
        return _execute_tool(
            "create_task",
            lambda: create_task_tool(
                title=title,
                description=description,
                priority=priority,
                due_date=due_date,
                project_id=project_id,
                db_path=target_db,
            ),
            "Database error creating task.",
        )

    @server.tool(
        name="update_task_status",
        description="Update the status of an existing task to 'pending', 'in_progress', or 'completed'.",
    )
    def update_task_status(
        task_id: Annotated[
            int,
            Field(description="Positive integer ID of the task.", json_schema_extra={"minimum": 1}),
        ],
        status: Annotated[
            str,
            Field(
                description="New status ('pending', 'in_progress', 'completed').",
                json_schema_extra={"enum": ["pending", "in_progress", "completed"]},
            ),
        ],
    ) -> CallToolResult:
        """Update a task's status."""
        return _execute_tool(
            "update_task_status",
            lambda: update_task_status_tool(
                task_id=task_id,
                status=status,
                db_path=target_db,
            ),
            "Database error updating task status.",
        )

    @server.tool(
        name="get_task_summary",
        description=(
            "Calculate aggregate task metrics from the database including total tasks, "
            "breakdown by status, breakdown by priority, and overdue task count."
        ),
    )
    def get_task_summary() -> CallToolResult:
        """Retrieve task summary metrics."""
        return _execute_tool(
            "get_task_summary",
            lambda: get_task_summary_tool(db_path=target_db),
            "Database error computing task summary.",
        )

    return server


# Global server instance for direct execution / entrypoint
server = create_server()


def main() -> None:
    """Initialize database and start MCP server using stdio transport."""
    logger.info("Initializing SQLite database if not present...")
    init_db(DB_PATH)
    logger.info(f"Starting MCP SQLite Server over stdio (PID={os.getpid()}, Database: {DB_PATH})")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
