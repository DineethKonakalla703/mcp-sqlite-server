"""Session-isolated Execution Inspector and Telemetry history endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Query

from bridge.auth import AuthenticatedSession, require_authenticated_session
from bridge.mcp_client import mcp_manager

router = APIRouter(prefix="/api/inspector", tags=["inspector"])


@router.get("/executions")
async def get_execution_history(
    limit: int = Query(default=50, ge=1, le=200),
    session: AuthenticatedSession = Depends(require_authenticated_session),
):
    """Retrieve recorded execution traces strictly owned by the authenticated session."""
    executions = mcp_manager.get_executions(limit=limit, session_id=session.session_id)
    return {"executions": executions, "count": len(executions)}


@router.get("/executions/{execution_id}")
async def get_execution_details(
    execution_id: str,
    session: AuthenticatedSession = Depends(require_authenticated_session),
):
    """Retrieve a single execution trace owned by the authenticated session."""
    record = mcp_manager.get_execution_by_id(
        execution_id, session_id=session.session_id
    )
    if not record:
        raise HTTPException(
            status_code=404, detail=f"Execution '{execution_id}' not found."
        )
    return {"execution": record}
