"""Pydantic v2 data and validation models for the SQLite MCP Server."""

from typing import Dict, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.validation import (
    validate_description,
    validate_due_date,
    validate_id,
    validate_limit,
    validate_priority,
    validate_query,
    validate_status,
    validate_title,
)

TaskStatusType = Literal["pending", "in_progress", "completed"]
TaskPriorityType = Literal["low", "medium", "high", "urgent"]


class Task(BaseModel):
    """Task output model representing a record in the tasks table."""

    id: int
    title: str
    description: Optional[str] = None
    status: str
    priority: str
    due_date: Optional[str] = None
    created_at: str
    project_id: Optional[int] = None
    project_name: Optional[str] = None


class Project(BaseModel):
    """Project output model representing a record in the projects table."""

    id: int
    name: str
    description: Optional[str] = None
    created_at: str
    task_count: int = 0


class TaskSummary(BaseModel):
    """Aggregate task summary statistics output model."""

    total_tasks: int
    by_status: Dict[str, int]
    by_priority: Dict[str, int]
    overdue_tasks: int


class GetTaskInput(BaseModel):
    """Validated input model for retrieving a single task by ID."""

    model_config = ConfigDict(extra="forbid")

    task_id: int

    @field_validator("task_id", mode="before")
    @classmethod
    def _check_task_id(cls, value: int) -> int:
        return validate_id(value, field_name="task_id")


class GetProjectTasksInput(BaseModel):
    """Validated input model for retrieving tasks belonging to a project."""

    model_config = ConfigDict(extra="forbid")

    project_id: int

    @field_validator("project_id", mode="before")
    @classmethod
    def _check_project_id(cls, value: int) -> int:
        return validate_id(value, field_name="project_id")


class TaskCreateInput(BaseModel):
    """Validated input model for task creation."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., description="Task title (1-200 characters)")
    description: Optional[str] = Field(default="", description="Task description (up to 2000 characters)")
    priority: str = Field(default="medium", description="Task priority level")
    due_date: Optional[str] = Field(default=None, description="Optional ISO date (YYYY-MM-DD)")
    project_id: Optional[int] = Field(default=None, description="Optional project identifier")

    @field_validator("title", mode="before")
    @classmethod
    def _check_title(cls, value: str) -> str:
        return validate_title(value)

    @field_validator("description", mode="before")
    @classmethod
    def _check_description(cls, value: Optional[str]) -> str:
        return validate_description(value)

    @field_validator("priority", mode="before")
    @classmethod
    def _check_priority(cls, value: str) -> str:
        return validate_priority(value)

    @field_validator("due_date", mode="before")
    @classmethod
    def _check_due_date(cls, value: Optional[str]) -> Optional[str]:
        return validate_due_date(value)

    @field_validator("project_id", mode="before")
    @classmethod
    def _check_project_id(cls, value: Optional[int]) -> Optional[int]:
        if value is None:
            return None
        return validate_id(value, field_name="project_id")


class TaskStatusUpdateInput(BaseModel):
    """Validated input model for task status update."""

    model_config = ConfigDict(extra="forbid")

    task_id: int
    status: str

    @field_validator("task_id", mode="before")
    @classmethod
    def _check_task_id(cls, value: int) -> int:
        return validate_id(value, field_name="task_id")

    @field_validator("status", mode="before")
    @classmethod
    def _check_status(cls, value: str) -> str:
        return validate_status(value)


class TaskFilterInput(BaseModel):
    """Validated input model for listing tasks."""

    model_config = ConfigDict(extra="forbid")

    status: Optional[str] = None
    priority: Optional[str] = None
    limit: int = Field(default=20)

    @field_validator("status", mode="before")
    @classmethod
    def _check_status(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_status(value)

    @field_validator("priority", mode="before")
    @classmethod
    def _check_priority(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return validate_priority(value)

    @field_validator("limit", mode="before")
    @classmethod
    def _check_limit(cls, value: Optional[int]) -> int:
        return validate_limit(value, default=20)


class TaskSearchInput(BaseModel):
    """Validated input model for searching tasks."""

    model_config = ConfigDict(extra="forbid")

    query: str
    limit: int = Field(default=10)

    @field_validator("query", mode="before")
    @classmethod
    def _check_query(cls, value: str) -> str:
        return validate_query(value)

    @field_validator("limit", mode="before")
    @classmethod
    def _check_limit(cls, value: Optional[int]) -> int:
        return validate_limit(value, default=10)
