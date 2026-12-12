"""Approval endpoints for confirming or rejecting protected MCP write operations."""

from typing import Optional
from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

from bridge.agent.orchestrator import orchestrator
from bridge.approvals import ApprovalError, approval_manager

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


class ApprovalApproveRequest(BaseModel):
    session_id: Optional[str] = None
    expected_args_digest: Optional[str] = None


class ApprovalRejectRequest(BaseModel):
    session_id: Optional[str] = None
    reason: Optional[str] = Field(default=None, max_length=500)


def _resolve_session_id(body_session: Optional[str], header_session: Optional[str]) -> str:
    session_id = (body_session or header_session or "").strip()
    if not session_id:
        raise HTTPException(
            status_code=400,
            detail="Missing session_id: approvals are strictly bound to the initiating session.",
        )
    return session_id


@router.get("")
async def list_approvals(
    session_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
):
    """List tracked write approvals (redacted arguments, no internal execution context)."""
    items = await approval_manager.list_approvals(session_id=session_id, status=status)
    return {"approvals": items, "count": len(items)}


@router.post("/{approval_id}/approve")
async def approve_pending_write(
    approval_id: str,
    payload: ApprovalApproveRequest,
    x_session_id: Optional[str] = Header(default=None, alias="X-Session-Id"),
):
    """Approve and execute a pending protected write operation bound to the initiating session."""
    session_id = _resolve_session_id(payload.session_id, x_session_id)
    try:
        return await orchestrator.resolve_approval(
            approval_id=approval_id,
            session_id=session_id,
            approve=True,
            expected_args_digest=payload.expected_args_digest,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Approval execution error: {exc}")


@router.post("/{approval_id}/reject")
async def reject_pending_write(
    approval_id: str,
    payload: ApprovalRejectRequest,
    x_session_id: Optional[str] = Header(default=None, alias="X-Session-Id"),
):
    """Reject and cancel a pending protected write operation without mutating SQLite."""
    session_id = _resolve_session_id(payload.session_id, x_session_id)
    try:
        return await orchestrator.resolve_approval(
            approval_id=approval_id,
            session_id=session_id,
            approve=False,
            reason=payload.reason,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Approval rejection error: {exc}")
