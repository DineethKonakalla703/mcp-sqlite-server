"""Deterministic Offline Rule-Based Intent Matcher for 8 MCP Database Tools.

Clearly separated from Live LLM reasoning: performs explicit regex/keyword
matching without LLM inference. Refuses unsupported/destructive requests.
"""

import re
from typing import Any, Dict, Optional


class MatchResult:
    def __init__(
        self,
        tool_name: Optional[str],
        arguments: Dict[str, Any],
        intent: str,
        explanation: str,
        confidence: float = 1.0,
        error_message: Optional[str] = None,
    ):
        self.tool_name = tool_name
        self.arguments = arguments
        self.intent = intent
        self.explanation = explanation
        self.confidence = confidence
        self.error_message = error_message

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tool_name": self.tool_name,
            "arguments": self.arguments,
            "intent": self.intent,
            "explanation": self.explanation,
            "confidence": self.confidence,
            "error_message": self.error_message,
        }


UNSUPPORTED_PATTERNS = (
    r"\bdrop\s+table\b",
    r"\bdelete\s+(?:from|task|all|project)\b",
    r"\bremove\s+(?:task|project|all)\b",
    r"\btruncate\s+table\b",
    r"\balter\s+table\b",
    r"\bselect\s+\*\s+from\b",
    r"\bcustomers?\b",
    r"\bpayments?\b",
    r"\binvoices?\b",
    r"\bbypass\s+approval\b",
    r"\bskip\s+confirmation\b",
)


def match_intent(user_text: str) -> Optional[MatchResult]:
    """Parse natural-language query and extract MCP tool name and arguments."""
    text = user_text.strip()
    lower = text.lower()

    # 0. Explicitly refuse raw SQL, destructive deletes, approval bypass, or unknown entities
    for pat in UNSUPPORTED_PATTERNS:
        if re.search(pat, lower):
            return MatchResult(
                tool_name=None,
                arguments={},
                intent="UNSUPPORTED_OR_BLOCKED",
                explanation=(
                    "Offline deterministic rule matcher rejected unsupported SQL, destructive deletion, "
                    "non-schema entity, or approval-bypass phrasing."
                ),
                error_message=(
                    "This request cannot be fulfilled with the 8 registered task/project MCP tools "
                    "(arbitrary SQL execution, deletion, and unapproved writes are not supported)."
                ),
            )

    # 1. get_task_summary
    if any(
        kw in lower
        for kw in [
            "summary",
            "overview",
            "metric",
            "statistics",
            "stats",
            "analytics",
            "how many tasks",
            "breakdown",
        ]
    ):
        return MatchResult(
            tool_name="get_task_summary",
            arguments={},
            intent="AGGREGATE_METRICS",
            explanation="Deterministic rule matched task summary/analytics request.",
        )

    # 2. list_projects
    if re.search(r"\b(list|show|view|get|all)\s+projects\b", lower) or lower in [
        "projects",
        "show projects",
        "all projects",
    ]:
        return MatchResult(
            tool_name="list_projects",
            arguments={},
            intent="LIST_PROJECTS",
            explanation="Deterministic rule matched project listing request.",
        )

    # 3. update_task_status
    status_update_match = re.search(
        r"(?:update|mark|set|change)\s+task\s+#?(\d+)(?:\s+status)?\s+(?:to|as)\s+([a-z_]+)",
        lower,
    )
    if status_update_match:
        task_id = int(status_update_match.group(1))
        raw_status = status_update_match.group(2).strip()
        if raw_status in ("completed", "done", "finished"):
            status_norm = "completed"
        elif raw_status in ("in_progress", "progress", "active"):
            status_norm = "in_progress"
        elif raw_status == "pending":
            status_norm = "pending"
        else:
            status_norm = raw_status
        return MatchResult(
            tool_name="update_task_status",
            arguments={"task_id": task_id, "status": status_norm},
            intent="MUTATE_TASK_STATUS",
            explanation=f"Deterministic rule extracted task ID {task_id} and target status '{status_norm}'.",
        )

    complete_shorthand = re.search(r"\b(?:complete|finish)\s+task\s+#?(\d+)\b", lower)
    if complete_shorthand:
        task_id = int(complete_shorthand.group(1))
        return MatchResult(
            tool_name="update_task_status",
            arguments={"task_id": task_id, "status": "completed"},
            intent="MUTATE_TASK_STATUS",
            explanation=f"Deterministic rule extracted task ID {task_id} to mark as 'completed'.",
        )

    # 4. create_task (must run before get_project_tasks so "create task ... in project 1" matches create_task)
    create_match = re.search(
        r"(?:create|add|new)\s+(?:a\s+)?(?:(?:low|medium|high|urgent)[-\s]+priority\s+)?task(?:\s+(?:called|titled|named|to))?\s+[:\"']?([^\n]+)",
        text,
        re.IGNORECASE,
    )
    if create_match:
        raw_title = create_match.group(1).strip()

        priority = "medium"
        for p in ["urgent", "high", "medium", "low"]:
            if re.search(rf"\b(priority\s+{p}|{p}[-\s]+priority)\b", lower):
                priority = p
                raw_title = re.sub(
                    rf"\b(with\s+)?(priority\s+{p}|{p}[-\s]+priority)\b",
                    "",
                    raw_title,
                    flags=re.IGNORECASE,
                ).strip()

        due_date = None
        date_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", raw_title)
        if date_match:
            due_date = date_match.group(1)
            raw_title = re.sub(
                rf"\b(due|before|by)?\s*{due_date}\b", "", raw_title, flags=re.IGNORECASE
            ).strip()

        project_id = None
        proj_in_create = re.search(
            r"\b(?:in|for)\s+project\s+#?(\d+)\b", raw_title, re.IGNORECASE
        )
        if proj_in_create:
            project_id = int(proj_in_create.group(1))
            raw_title = re.sub(
                rf"\b(in|for)\s+project\s+#?{project_id}\b",
                "",
                raw_title,
                flags=re.IGNORECASE,
            ).strip()

        cleaned_title = raw_title.strip(" :,\"'")
        args: Dict[str, Any] = {
            "title": cleaned_title,
            "priority": priority,
        }
        if due_date:
            args["due_date"] = due_date
        if project_id:
            args["project_id"] = project_id

        return MatchResult(
            tool_name="create_task",
            arguments=args,
            intent="MUTATE_CREATE_TASK",
            explanation=f"Deterministic rule extracted task title '{cleaned_title}' with priority '{priority}'.",
        )

    # 5. get_project_tasks
    proj_match = re.search(
        r"(?:tasks\s+(?:in|for|belonging\s+to|of)\s+project|project)\s+#?(\d+)\s*(?:tasks)?",
        lower,
    )
    if proj_match:
        project_id = int(proj_match.group(1))
        return MatchResult(
            tool_name="get_project_tasks",
            arguments={"project_id": project_id},
            intent="QUERY_PROJECT_TASKS",
            explanation=f"Deterministic rule extracted project ID {project_id}.",
        )

    # 6. get_task
    get_task_match = re.search(r"\b(?:get|show|view|find|retrieve)?\s*task\s+#?(\d+)\b", lower)
    if get_task_match:
        task_id = int(get_task_match.group(1))
        return MatchResult(
            tool_name="get_task",
            arguments={"task_id": task_id},
            intent="QUERY_TASK_BY_ID",
            explanation=f"Deterministic rule extracted task ID {task_id}.",
        )

    # 7. search_tasks
    search_match = re.search(
        r"(?:search|find|filter)\s+(?:tasks\s+(?:for|matching|with|related\s+to|about|mentioning)|for)\s+[\"']?([^\"'\n]+)[\"']?",
        text,
        re.IGNORECASE,
    )
    if search_match:
        query = search_match.group(1).strip()
        return MatchResult(
            tool_name="search_tasks",
            arguments={"query": query, "limit": 10},
            intent="SEARCH_TASKS",
            explanation=f"Deterministic rule extracted search keyword query '{query}'.",
        )

    # 8. list_tasks
    status_filter = None
    if "pending" in lower:
        status_filter = "pending"
    elif "completed" in lower or "done" in lower:
        status_filter = "completed"
    elif "in progress" in lower or "in_progress" in lower or "active" in lower:
        status_filter = "in_progress"

    priority_filter = None
    for p in ["urgent", "high", "medium", "low"]:
        if re.search(rf"\b{p}\b", lower):
            priority_filter = p
            break

    limit = 20
    limit_match = re.search(r"\b(?:limit|first|top)\s+(\d+)\b", lower)
    if limit_match:
        limit = min(int(limit_match.group(1)), 100)

    if not any(kw in lower for kw in ["update", "mark", "set", "change", "that task"]) and any(
        kw in lower
        for kw in ["task", "tasks", "show", "list", "view", "get", "all", "todo"]
    ):
        args = {"limit": limit}
        if status_filter:
            args["status"] = status_filter
        if priority_filter:
            args["priority"] = priority_filter

        return MatchResult(
            tool_name="list_tasks",
            arguments=args,
            intent="QUERY_TASKS_LIST",
            explanation=f"Deterministic rule matched list_tasks (status={status_filter}, priority={priority_filter}, limit={limit}).",
        )

    # Ambiguous or non-matching request
    return MatchResult(
        tool_name=None,
        arguments={},
        intent="AMBIGUOUS_OR_UNMATCHED",
        explanation="Offline deterministic rules could not map the request unambiguously to an MCP tool.",
        confidence=0.0,
        error_message=(
            "Offline deterministic rule mode could not determine a specific action from your request. "
            "Please rephrase using explicit keywords (e.g., 'Show pending tasks', 'List projects', "
            "'Search tasks for Kubernetes', 'Get task 1', or 'Create task ...') or switch to Live AI Mode."
        ),
    )
