"""Execution Inspector and Telemetry history endpoints."""

from fastapi import APIRouter, HTTPException, Query

from bridge.mcp_client import mcp_manager

router = APIRouter(prefix="/api/inspector", tags=["inspector"])


@router.get("/executions")
async def get_execution_history(limit: int = Query(default=50, ge=1, le=200)):
    """Retrieve recorded execution history traces."""
    executions = mcp_manager.get_executions(limit=limit)
    return {"executions": executions, "count": len(executions)}


@router.get("/executions/{execution_id}")
async def get_execution_details(execution_id: str):
    """Retrieve detailed execution trace for the JSON-RPC execution inspector."""
    record = mcp_manager.get_execution_by_id(execution_id)
    if not record:
        raise HTTPException(
            status_code=404, detail=f"Execution '{execution_id}' not found."
        )
    return {"execution": record}
