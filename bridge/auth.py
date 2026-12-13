"""Server-controlled session, CSRF, origin, and local admin authentication helpers."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from typing import Optional
from fastapi import HTTPException, Request, Response

import bridge.config as bridge_config

SESSION_COOKIE_NAME = "mcp_session"


@dataclass(frozen=True)
class AuthenticatedSession:
    """Verified server-issued local session bound by HMAC signature."""

    session_id: str
    csrf_token: str


def _sign(value: str) -> str:
    return hmac.new(
        bridge_config.APP_SESSION_SECRET,
        value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def encode_session_cookie(session_id: str) -> str:
    return f"{session_id}.{_sign(f'sess:{session_id}')}"


def derive_csrf_token(session_id: str) -> str:
    return _sign(f"csrf:{session_id}")


def decode_and_verify_session(cookie_value: Optional[str]) -> Optional[AuthenticatedSession]:
    """Verify HMAC-signed session cookie and derive bound CSRF token."""
    if not cookie_value or "." not in cookie_value:
        return None
    session_id, sig = cookie_value.rsplit(".", 1)
    if not session_id or not sig:
        return None
    expected = _sign(f"sess:{session_id}")
    if not hmac.compare_digest(sig, expected):
        return None
    return AuthenticatedSession(
        session_id=session_id,
        csrf_token=derive_csrf_token(session_id),
    )


def issue_session_cookie(response: Response) -> AuthenticatedSession:
    """Create a fresh server-signed HttpOnly SameSite=Strict session cookie."""
    session_id = f"sess_{secrets.token_urlsafe(16)}"
    cookie_val = encode_session_cookie(session_id)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=cookie_val,
        httponly=True,
        samesite="strict",
        secure=False,  # Local HTTP loopback development; document HTTPS requirement for remote hosting
        path="/",
        max_age=86400,
    )
    return AuthenticatedSession(
        session_id=session_id,
        csrf_token=derive_csrf_token(session_id),
    )


def verify_request_origin(request: Request) -> None:
    """Reject unexpected Origin headers on state-changing browser requests."""
    origin = request.headers.get("origin")
    if origin:
        normalized = origin.strip().rstrip("/")
        if normalized not in bridge_config.CORS_ORIGINS:
            raise HTTPException(
                status_code=403,
                detail=f"Origin '{normalized}' is not permitted for state-changing operations.",
            )


def require_authenticated_session(request: Request) -> AuthenticatedSession:
    """Require a valid HMAC-signed server session cookie."""
    cookie_val = request.cookies.get(SESSION_COOKIE_NAME)
    session = decode_and_verify_session(cookie_val)
    if session is None:
        raise HTTPException(
            status_code=401,
            detail="Authentication required: missing or invalid server session cookie. Call POST /api/system/session first.",
        )
    return session


def require_csrf_session(request: Request) -> AuthenticatedSession:
    """Require valid signed session cookie, matching X-CSRF-Token header, and allowed Origin."""
    verify_request_origin(request)
    session = require_authenticated_session(request)
    provided_csrf = (request.headers.get("x-csrf-token") or "").strip()
    if not provided_csrf or not hmac.compare_digest(provided_csrf, session.csrf_token):
        raise HTTPException(
            status_code=403,
            detail="Invalid or missing X-CSRF-Token for the active session.",
        )
    return session


def require_admin_auth(request: Request) -> None:
    """Require valid local MCP_ADMIN_TOKEN for sensitive settings and reset operations."""
    verify_request_origin(request)
    expected_token = (bridge_config.MCP_ADMIN_TOKEN or "").strip()
    if not expected_token:
        raise HTTPException(
            status_code=503,
            detail="Admin operations disabled: MCP_ADMIN_TOKEN is missing or empty.",
        )

    token = (request.headers.get("x-admin-token") or "").strip()
    if not token:
        auth_header = (request.headers.get("authorization") or "").strip()
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Admin authentication required: provide X-Admin-Token or Authorization Bearer token.",
        )
    if not hmac.compare_digest(token, expected_token):
        raise HTTPException(
            status_code=403,
            detail="Invalid admin credentials.",
        )
