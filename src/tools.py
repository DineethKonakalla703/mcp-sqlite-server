"""Implementation of the 8 MCP task-management tools.

This module uses Pydantic v2 schemas for input/output validation and
encapsulates business logic for all tools exposed by the MCP server.
"""

from pathlib import Path
from typing import Any, Dict, Optional, Type, TypeVar
from pydantic import BaseModel, ValidationError as PydanticValidationError

from src.database import (
    create_task as db_create_task,
    get_project_tasks as db_get_project_tasks,
    get_task as db_get_task,
    get_task_summary as db_get_task_summary,
    list_projects as db_list_projects,
    list_tasks as db_list_tasks,
    search_tasks as db_search_tasks,
    update_task_status as db_update_task_status,
)
from src.models import (
    GetProjectTasksInput,
    GetTaskInput,
    Project,
    Task,
    TaskCreateInput,
    TaskFilterInput,
    TaskSearchInput,
    TaskStatusUpdateInput,
    TaskSummary,
)
from src.validation import ValidationError

ModelT = TypeVar("ModelT", bound=BaseModel)


def _validate_with_model(model_cls: Type[ModelT], **kwargs: Any) -> ModelT:
    """Validate tool parameters via Pydantic v2 and surface domain ValidationError."""
    try:
        return model_cls(**kwargs)
    except PydanticValidationError as exc:
        messages = []
        for err in exc.errors():
            msg = err.get("msg", "Invalid input")
            # Strip Pydantic's 'Value error, ' prefix so messages remain concise
            if msg.startswith("Value error, "):
                msg = msg[len("Value error, "):]
            loc = ".".join(str(part) for part in err.get("loc", ()))
            messages.append(f"{loc}: {msg}" if loc and loc not in msg.lower() else msg)
        raise ValidationError("; ".join(messages)) from exc


def list_tasks_tool(
    status: Optional[str] = None,
    priority: Optional[str] = None,
    limit: int = 20,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Retrieve tasks with optional status and priority filtering."""
    params = _validate_with_model(
        TaskFilterInput, status=status, priority=priority, limit=limit
    )

    rows = db_list_tasks(
        status=params.status,
        priority=params.priority,
        limit=params.limit,
        database_path=db_path,
    )
    tasks = [Task(**row).model_dump() for row in rows]
    return {
        "count": len(tasks),
        "limit": params.limit,
        "tasks": tasks,
    }


def get_task_tool(
    task_id: int,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Retrieve details for a specific task by ID."""
    params = _validate_with_model(GetTaskInput, task_id=task_id)
    row = db_get_task(task_id=params.task_id, database_path=db_path)
    return {"task": Task(**row).model_dump()}


def search_tasks_tool(
    query: str,
    limit: int = 10,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Search tasks by keywords in their title or description."""
    params = _validate_with_model(TaskSearchInput, query=query, limit=limit)

    rows = db_search_tasks(
        query_text=params.query,
        limit=params.limit,
        database_path=db_path,
    )
    matches = [Task(**row).model_dump() for row in rows]
    return {
        "query": params.query,
        "count": len(matches),
        "limit": params.limit,
        "tasks": matches,
    }


def list_projects_tool(
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """List all projects and their count of associated tasks."""
    rows = db_list_projects(database_path=db_path)
    projects = [Project(**row).model_dump() for row in rows]
    return {
        "count": len(projects),
        "projects": projects,
    }


def get_project_tasks_tool(
    project_id: int,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Retrieve all tasks associated with a specific project."""
    params = _validate_with_model(GetProjectTasksInput, project_id=project_id)
    rows = db_get_project_tasks(project_id=params.project_id, database_path=db_path)
    tasks = [Task(**row).model_dump() for row in rows]
    return {
        "project_id": params.project_id,
        "count": len(tasks),
        "tasks": tasks,
    }


def create_task_tool(
    title: str,
    description: str = "",
    priority: str = "medium",
    due_date: Optional[str] = None,
    project_id: Optional[int] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Create a new task with optional project assignment."""
    params = _validate_with_model(
        TaskCreateInput,
        title=title,
        description=description,
        priority=priority,
        due_date=due_date,
        project_id=project_id,
    )

    row = db_create_task(
        title=params.title,
        description=params.description or "",
        priority=params.priority,
        due_date=params.due_date,
        project_id=params.project_id,
        database_path=db_path,
    )
    return {
        "message": "Task created successfully.",
        "task": Task(**row).model_dump(),
    }


def update_task_status_tool(
    task_id: int,
    status: str,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Update the status of an existing task."""
    params = _validate_with_model(
        TaskStatusUpdateInput,
        task_id=task_id,
        status=status,
    )

    row = db_update_task_status(
        task_id=params.task_id,
        status=params.status,
        database_path=db_path,
    )
    return {
        "message": f"Task {params.task_id} status updated to '{params.status}'.",
        "task": Task(**row).model_dump(),
    }


def get_task_summary_tool(
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Retrieve aggregate statistics about tasks in the database."""
    summary_raw = db_get_task_summary(database_path=db_path)
    summary = TaskSummary(**summary_raw).model_dump()
    return {"summary": summary}
