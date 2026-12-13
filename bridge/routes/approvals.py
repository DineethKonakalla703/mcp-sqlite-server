"""Approval endpoints strictly bound to authenticated server sessions."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from bridge.agent.orchestrator import orchestrator
from bridge.approvals import ApprovalError, approval_manager
from bridge.auth import AuthenticatedSession, require_authenticated_session, require_csrf_session

router = APIRouter(prefix="/api/approvals", tags=["approvals"])


class ApprovalApproveRequest(BaseModel):
    expected_args_digest: Optional[str] = None


class ApprovalRejectRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


@router.get("")
async def list_approvals(
    status: Optional[str] = Query(default=None),
    session: AuthenticatedSession = Depends(require_authenticated_session),
):
    """List pending/resolved approvals strictly for the caller's authenticated session."""
    items = await approval_manager.list_approvals(
        session_id=session.session_id, status=status
    )
    return {"approvals": items, "count": len(items)}


@router.post("/{approval_id}/approve")
async def approve_pending_write(
    approval_id: str,
    payload: ApprovalApproveRequest,
    session: AuthenticatedSession = Depends(require_csrf_session),
):
    """Approve and execute a pending write strictly bound to the initiating session."""
    try:
        return await orchestrator.resolve_approval(
            approval_id=approval_id,
            session_id=session.session_id,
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
    session: AuthenticatedSession = Depends(require_csrf_session),
):
    """Reject a pending write strictly bound to the initiating session without mutating SQLite."""
    try:
        return await orchestrator.resolve_approval(
            approval_id=approval_id,
            session_id=session.session_id,
            approve=False,
            reason=payload.reason,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Approval rejection error: {exc}")
