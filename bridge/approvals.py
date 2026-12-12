"""Server-side Approval Manager enforcing confirmation on protected MCP write tools."""

import asyncio
import copy
import hashlib
import json
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from bridge.config import APPROVAL_TTL_SECONDS
from bridge.security import redact_sensitive_data

MUTATION_TOOLS = frozenset({"create_task", "update_task_status"})


class ApprovalError(Exception):
    """Base error for approval workflow violations."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


class ApprovalNotFoundError(ApprovalError):
    def __init__(self, message: str):
        super().__init__(message, status_code=404)


class ApprovalSessionMismatchError(ApprovalError):
    def __init__(self, message: str):
        super().__init__(message, status_code=403)


class ApprovalExpiredError(ApprovalError):
    def __init__(self, message: str):
        super().__init__(message, status_code=410)


class ApprovalAlreadyProcessedError(ApprovalError):
    def __init__(self, message: str):
        super().__init__(message, status_code=409)


class ApprovalIntegrityError(ApprovalError):
    def __init__(self, message: str):
        super().__init__(message, status_code=400)


def compute_args_digest(tool_name: str, arguments: Dict[str, Any]) -> str:
    """Compute canonical SHA-256 digest binding an approval to exact tool + arguments."""
    canonical = json.dumps(
        {"tool_name": tool_name, "arguments": arguments},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class PendingApproval:
    """Server-side record for a protected write tool awaiting user confirmation."""

    approval_id: str
    session_id: str
    tool_name: str
    arguments: Dict[str, Any]
    args_digest: str
    mode: str
    user_request: str
    intent: str
    reasoning: str
    created_at: float
    expires_at: float
    status: str = "pending"  # pending, executing, executed, failed, rejected, expired
    decision_reason: Optional[str] = None
    execution_record: Optional[Dict[str, Any]] = None
    resume_context: Optional[Dict[str, Any]] = field(default=None, repr=False)

    def is_expired(self, now: Optional[float] = None) -> bool:
        return (now if now is not None else time.time()) > self.expires_at

    def to_public_dict(self) -> Dict[str, Any]:
        """Return safe client-facing representation (omits private resume_context)."""
        return {
            "approval_id": self.approval_id,
            "session_id": self.session_id,
            "tool_name": self.tool_name,
            "arguments": redact_sensitive_data(self.arguments),
            "args_digest": self.args_digest,
            "mode": self.mode,
            "user_request": redact_sensitive_data(self.user_request),
            "intent": self.intent,
            "reasoning": self.reasoning,
            "status": self.status,
            "decision_reason": self.decision_reason,
            "created_at": datetime.fromtimestamp(self.created_at, tz=timezone.utc).isoformat(),
            "expires_at": datetime.fromtimestamp(self.expires_at, tz=timezone.utc).isoformat(),
            "execution": self.execution_record,
        }


class ApprovalManager:
    """Thread/coroutine-safe pending write approval store preventing replay and tampering."""

    def __init__(self, ttl_seconds: float = APPROVAL_TTL_SECONDS):
        self.ttl_seconds = ttl_seconds
        self._approvals: Dict[str, PendingApproval] = {}
        self._lock = asyncio.Lock()

    def _sweep_expired_locked(self, now: Optional[float] = None) -> None:
        current = now if now is not None else time.time()
        for record in self._approvals.values():
            if record.status == "pending" and record.is_expired(current):
                record.status = "expired"
                record.decision_reason = "Approval expired before user decision."

    async def create_pending(
        self,
        session_id: str,
        tool_name: str,
        arguments: Dict[str, Any],
        mode: str,
        user_request: str,
        intent: str,
        reasoning: str = "",
        resume_context: Optional[Dict[str, Any]] = None,
        ttl_seconds: Optional[float] = None,
    ) -> PendingApproval:
        """Create and persist a pending approval without executing the write."""
        if tool_name not in MUTATION_TOOLS:
            raise ApprovalError(f"Tool '{tool_name}' does not require write approval.")
        if not session_id or not session_id.strip():
            raise ApprovalError("A valid session_id is required for write approvals.")

        frozen_args = copy.deepcopy(arguments)
        digest = compute_args_digest(tool_name, frozen_args)
        now = time.time()
        ttl = ttl_seconds if ttl_seconds is not None else self.ttl_seconds

        record = PendingApproval(
            approval_id=f"apr_{secrets.token_urlsafe(12)}",
            session_id=session_id.strip(),
            tool_name=tool_name,
            arguments=frozen_args,
            args_digest=digest,
            mode=mode,
            user_request=user_request,
            intent=intent,
            reasoning=reasoning,
            created_at=now,
            expires_at=now + ttl,
            resume_context=copy.deepcopy(resume_context) if resume_context else None,
        )

        async with self._lock:
            self._sweep_expired_locked(now)
            self._approvals[record.approval_id] = record
            # Cap stored approvals to prevent unbounded memory growth
            if len(self._approvals) > 500:
                oldest_key = next(iter(self._approvals))
                del self._approvals[oldest_key]

        return record

    async def claim_for_execution(
        self,
        approval_id: str,
        session_id: str,
        expected_args_digest: Optional[str] = None,
    ) -> PendingApproval:
        """Atomically verify session, TTL, and argument integrity and claim for single execution."""
        async with self._lock:
            now = time.time()
            self._sweep_expired_locked(now)

            record = self._approvals.get(approval_id)
            if not record:
                raise ApprovalNotFoundError(f"Approval '{approval_id}' not found.")

            if record.session_id != (session_id or "").strip():
                raise ApprovalSessionMismatchError(
                    "Session mismatch: approvals are strictly bound to the initiating session."
                )

            if record.status == "expired" or record.is_expired(now):
                record.status = "expired"
                raise ApprovalExpiredError(f"Approval '{approval_id}' has expired.")

            if record.status != "pending":
                raise ApprovalAlreadyProcessedError(
                    f"Approval '{approval_id}' was already processed (status: '{record.status}')."
                )

            current_digest = compute_args_digest(record.tool_name, record.arguments)
            if current_digest != record.args_digest:
                raise ApprovalIntegrityError(
                    "Stored arguments failed integrity verification."
                )

            if expected_args_digest is not None and expected_args_digest != record.args_digest:
                raise ApprovalIntegrityError(
                    "Provided argument digest does not match the proposed write operation."
                )

            # Atomic state transition prevents concurrent duplicate execution
            record.status = "executing"
            return record

    async def finalize_execution(
        self,
        approval_id: str,
        success: bool,
        execution_record: Optional[Dict[str, Any]] = None,
        reason: Optional[str] = None,
    ) -> PendingApproval:
        """Finalize approval state after MCP write completion."""
        async with self._lock:
            record = self._approvals.get(approval_id)
            if not record:
                raise ApprovalNotFoundError(f"Approval '{approval_id}' not found.")
            record.status = "executed" if success else "failed"
            record.execution_record = execution_record
            record.decision_reason = reason or ("Approved and executed." if success else "Approved execution failed.")
            return record

    async def reject(
        self,
        approval_id: str,
        session_id: str,
        reason: Optional[str] = None,
    ) -> PendingApproval:
        """Atomically reject a pending write operation without touching SQLite."""
        async with self._lock:
            now = time.time()
            self._sweep_expired_locked(now)

            record = self._approvals.get(approval_id)
            if not record:
                raise ApprovalNotFoundError(f"Approval '{approval_id}' not found.")

            if record.session_id != (session_id or "").strip():
                raise ApprovalSessionMismatchError(
                    "Session mismatch: approvals are strictly bound to the initiating session."
                )

            if record.status == "expired" or record.is_expired(now):
                record.status = "expired"
                raise ApprovalExpiredError(f"Approval '{approval_id}' has expired.")

            if record.status != "pending":
                raise ApprovalAlreadyProcessedError(
                    f"Approval '{approval_id}' was already processed (status: '{record.status}')."
                )

            record.status = "rejected"
            record.decision_reason = reason or "Write operation rejected by user."
            return record

    async def get(self, approval_id: str) -> Optional[PendingApproval]:
        async with self._lock:
            self._sweep_expired_locked()
            return self._approvals.get(approval_id)

    async def list_approvals(
        self,
        session_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        async with self._lock:
            self._sweep_expired_locked()
            results = []
            for rec in reversed(list(self._approvals.values())):
                if session_id and rec.session_id != session_id:
                    continue
                if status and rec.status != status:
                    continue
                results.append(rec.to_public_dict())
            return results


approval_manager = ApprovalManager()
