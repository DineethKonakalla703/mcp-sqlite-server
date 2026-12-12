"""Tool discovery and manual execution endpoints with protected-write confirmation."""

import uuid
from typing import Any, Dict, Optional
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from bridge.approvals import MUTATION_TOOLS, approval_manager
from bridge.mcp_client import mcp_manager
from bridge.security import redact_sensitive_data, validate_tool_invocation

router = APIRouter(prefix="/api/tools", tags=["tools"])


class ToolExecuteRequest(BaseModel):
    tool_name: str = Field(..., min_length=1, max_length=100)
    arguments: Dict[str, Any] = Field(default_factory=dict)
    session_id: Optional[str] = Field(default=None, max_length=128)


@router.get("")
async def list_tools():
    """Discover all registered MCP tools dynamically from the running server."""
    try:
        tools = await mcp_manager.list_tools()
        return {"tools": tools, "count": len(tools)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to discover tools: {exc}")


@router.post("/execute")
async def execute_tool(
    payload: ToolExecuteRequest,
    x_session_id: Optional[str] = Header(default=None, alias="X-Session-Id"),
):
    """Execute a read tool immediately or stage a pending approval for protected writes."""
    session_id = (payload.session_id or x_session_id or f"sess_{uuid.uuid4().hex[:12]}").strip()

    try:
        available_tools = await mcp_manager.list_tools()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"MCP server unavailable: {exc}")

    catalog_names = {t["name"] for t in available_tools}
    if payload.tool_name not in catalog_names:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown MCP tool '{payload.tool_name}'. Only discovered registered tools may be invoked.",
        )

    # Mandatory confirmation gate for protected write tools (prevents direct API bypass)
    if payload.tool_name in MUTATION_TOOLS:
        is_valid, err_msg, cleaned_args = validate_tool_invocation(
            payload.tool_name, payload.arguments, available_tools
        )
        if not is_valid:
            raise HTTPException(status_code=422, detail=err_msg or "Invalid write arguments.")

        approval = await approval_manager.create_pending(
            session_id=session_id,
            tool_name=payload.tool_name,
            arguments=cleaned_args,
            mode="manual",
            user_request=f"Manual execution of {payload.tool_name}",
            intent="MANUAL_MUTATION_REQUEST",
            reasoning=f"Manual invocation of protected write '{payload.tool_name}' staged for confirmation.",
        )
        return {
            "status": "awaiting_approval",
            "session_id": session_id,
            "is_mutation": True,
            "pending_approval": approval.to_public_dict(),
            "execution": None,
            "result": None,
            "duration_ms": 0.0,
            "arguments": redact_sensitive_data(cleaned_args),
        }

    # Read-only tools pass to MCP server so protocol & server validation can be exercised cleanly
    try:
        record = await mcp_manager.call_tool(
            tool_name=payload.tool_name,
            arguments=payload.arguments,
            user_request=f"Manual execution of {payload.tool_name}",
            intent="MANUAL_EXECUTION",
            mode="manual",
        )
        return {
            "execution": record.to_dict(),
            "result": record.parsed_result,
            "status": record.status,
            "duration_ms": record.duration_ms,
            "session_id": session_id,
            "is_mutation": False,
            "pending_approval": None,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Tool execution failed: {exc}")
