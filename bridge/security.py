"""Security utilities for argument validation, schema checking, and log redaction."""

import copy
import re
from typing import Any, Dict, List, Optional, Tuple
from jsonschema import ValidationError as JSONSchemaError, validate as jsonschema_validate
from pydantic import ValidationError as PydanticValidationError

from src.models import (
    GetProjectTasksInput,
    GetTaskInput,
    TaskCreateInput,
    TaskFilterInput,
    TaskSearchInput,
    TaskStatusUpdateInput,
)

SENSITIVE_KEY_PATTERNS = (
    "api_key",
    "apikey",
    "token",
    "secret",
    "password",
    "passwd",
    "authorization",
    "x-api-key",
    "credential",
)

SECRET_VALUE_REGEX = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]+|AIza[A-Za-z0-9_-]{10,})",
    re.IGNORECASE,
)

TOOL_INPUT_MODELS = {
    "list_tasks": TaskFilterInput,
    "get_task": GetTaskInput,
    "search_tasks": TaskSearchInput,
    "get_project_tasks": GetProjectTasksInput,
    "create_task": TaskCreateInput,
    "update_task_status": TaskStatusUpdateInput,
}


def redact_sensitive_data(value: Any, _depth: int = 0) -> Any:
    """Recursively redact sensitive keys and token strings from execution traces."""
    if _depth > 10:
        return "[REDACTED_DEPTH_LIMIT]"

    if isinstance(value, dict):
        sanitized: Dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(pat in key_lower for pat in SENSITIVE_KEY_PATTERNS):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = redact_sensitive_data(v, _depth + 1)
        return sanitized

    if isinstance(value, list):
        return [redact_sensitive_data(item, _depth + 1) for item in value]

    if isinstance(value, str):
        return SECRET_VALUE_REGEX.sub("[REDACTED_SECRET]", value)

    return value


def validate_tool_invocation(
    tool_name: str,
    arguments: Any,
    discovered_tools: List[Dict[str, Any]],
) -> Tuple[bool, Optional[str], Dict[str, Any]]:
    """Validate tool name and arguments against dynamically discovered MCP schemas and Pydantic models."""
    catalog = {t["name"]: t for t in discovered_tools}
    if tool_name not in catalog:
        available = ", ".join(sorted(catalog.keys()))
        return False, f"Unknown MCP tool '{tool_name}'. Available tools: {available}.", {}

    if arguments is None:
        args_dict: Dict[str, Any] = {}
    elif isinstance(arguments, dict):
        args_dict = copy.deepcopy(arguments)
    else:
        return False, "Tool arguments must be a JSON object.", {}

    # 1. Validate against dynamically discovered MCP JSON Schema
    tool_schema = catalog[tool_name].get("inputSchema") or {}
    if tool_schema:
        try:
            jsonschema_validate(instance=args_dict, schema=tool_schema)
        except JSONSchemaError as exc:
            return False, f"Schema validation error for '{tool_name}': {exc.message}", {}

    # 2. Enforce stricter domain Pydantic validation for parameterized tools
    model_cls = TOOL_INPUT_MODELS.get(tool_name)
    if model_cls is not None:
        try:
            validated = model_cls(**args_dict)
            # Only keep explicitly provided non-None keys or validated defaults cleanly
            cleaned = {
                k: getattr(validated, k)
                for k in args_dict.keys()
                if hasattr(validated, k)
            }
            return True, None, cleaned
        except PydanticValidationError as exc:
            msgs = []
            for err in exc.errors():
                msg = err.get("msg", "Invalid argument")
                if msg.startswith("Value error, "):
                    msg = msg[len("Value error, "):]
                loc = ".".join(str(p) for p in err.get("loc", ()))
                msgs.append(f"{loc}: {msg}" if loc and loc not in msg.lower() else msg)
            return False, "; ".join(msgs), {}
    elif args_dict:
        # Zero-arg tools (list_projects, get_task_summary)
        return False, f"Tool '{tool_name}' does not accept arguments.", {}

    return True, None, args_dict
