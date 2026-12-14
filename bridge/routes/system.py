"""System health, session issuance, protected settings, and guarded demo reset endpoints."""

import os
import sqlite3
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

import bridge.config as bridge_config
from bridge.agent.llm_provider import LLMConfigurationError, validate_endpoint_url
from bridge.agent.orchestrator import orchestrator
from bridge.auth import (
    decode_and_verify_session,
    issue_session_cookie,
    require_admin_auth,
    verify_request_origin,
)
from bridge.mcp_client import mcp_manager
from src.database import get_db_connection

router = APIRouter(prefix="/api/system", tags=["system"])


class SettingsUpdateRequest(BaseModel):
    mode: Optional[Literal["offline", "live_ai"]] = None
    llm_provider: Optional[Literal["openai", "anthropic", "groq", "ollama", "custom"]] = None
    llm_api_key: Optional[str] = Field(default=None, max_length=512)
    llm_base_url: Optional[str] = Field(default=None, max_length=512)
    llm_model: Optional[str] = Field(default=None, min_length=1, max_length=128)


class ResetDemoRequest(BaseModel):
    confirm: bool = Field(
        default=False,
        description="Must be explicitly true to execute destructive demo database reset.",
    )


@router.post("/session")
async def create_or_refresh_session(request: Request, response: Response):
    """Issue a server-signed HttpOnly session cookie and return bound CSRF token."""
    verify_request_origin(request)
    existing = decode_and_verify_session(request.cookies.get("mcp_session"))
    if existing is not None:
        return {
            "session_id": existing.session_id,
            "csrf_token": existing.csrf_token,
            "authenticated": True,
        }
    session = issue_session_cookie(response)
    return {
        "session_id": session.session_id,
        "csrf_token": session.csrf_token,
        "authenticated": True,
    }


@router.get("/health")
async def get_system_health():
    """Return active liveness/readiness status without leaking filesystem paths or secrets."""
    mcp_alive = await mcp_manager.check_health()
    return {
        "status": "healthy" if mcp_alive else "degraded",
        "bridge_status": "healthy",
        "mcp_status": "connected" if mcp_alive else "degraded",
        "mcp_server_connected": mcp_alive,
        "mcp_server_pid": mcp_manager.server_pid,
        "mcp_server_pid_status": mcp_manager.server_pid_status,
        "last_error_recorded": bool(mcp_manager.last_connection_error),
        "reconnect_count": mcp_manager.reconnect_count,
        "uptime_seconds": mcp_manager.uptime_seconds,
        "database_exists": bridge_config.DB_PATH.exists(),
        "allow_demo_reset": _is_demo_reset_enabled(),
        "security_scope": "local_single_user",
    }


def _is_demo_reset_enabled() -> bool:
    return os.getenv("ALLOW_DEMO_RESET", "false").strip().lower() == "true"


@router.get("/metrics", dependencies=[Depends(require_admin_auth)])
async def get_dashboard_metrics():
    """Return live dashboard statistics gathered from the database and MCP telemetry."""
    mcp_alive = await mcp_manager.check_health()
    mcp_metrics = mcp_manager.get_metrics()
    mcp_metrics["server_connected"] = mcp_alive

    db_counts = {
        "total_tasks": 0,
        "completed_tasks": 0,
        "pending_tasks": 0,
        "total_projects": 0,
    }
    if bridge_config.DB_PATH.exists():
        conn: Optional[sqlite3.Connection] = None
        try:
            db_uri = f"{bridge_config.DB_PATH.resolve().as_uri()}?mode=ro"
            conn = sqlite3.connect(db_uri, uri=True, timeout=5.0)
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM tasks")
            db_counts["total_tasks"] = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM tasks WHERE status = 'completed'")
            db_counts["completed_tasks"] = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM tasks WHERE status = 'pending'")
            db_counts["pending_tasks"] = cursor.fetchone()[0]

            cursor.execute("SELECT COUNT(*) FROM projects")
            db_counts["total_projects"] = cursor.fetchone()[0]
        except Exception:
            pass
        finally:
            if conn is not None:
                conn.close()

    return {
        **mcp_metrics,
        **db_counts,
        "active_mode": orchestrator.current_mode,
        "llm_provider": orchestrator.live_provider.provider,
        "llm_configured": orchestrator.live_provider.is_configured,
        "llm_api_key_set": orchestrator.live_provider.has_api_key,
        "llm_model": orchestrator.live_provider.model,
        "allow_demo_reset": _is_demo_reset_enabled(),
    }


@router.get("/settings", dependencies=[Depends(require_admin_auth)])
async def get_settings():
    """Return non-sensitive runtime configuration indicators without exposing any key characters."""
    has_key = orchestrator.live_provider.has_api_key
    return {
        "mode": orchestrator.current_mode,
        "llm_provider": orchestrator.live_provider.provider,
        "llm_model": orchestrator.live_provider.model,
        "llm_base_url": orchestrator.live_provider.base_url,
        "llm_api_key_set": has_key,
        "llm_endpoint_configured": orchestrator.live_provider.is_configured,
        "credential_status": "configured" if has_key else "not_set",
        "allow_demo_reset": _is_demo_reset_enabled(),
        "admin_auth_required_for_mutations": True,
    }


@router.post("/settings", dependencies=[Depends(require_admin_auth)])
async def update_settings(payload: SettingsUpdateRequest):
    """Update validated runtime configuration (requires MCP_ADMIN_TOKEN)."""
    target_provider = payload.llm_provider or orchestrator.live_provider.provider
    if payload.llm_base_url is not None:
        try:
            validate_endpoint_url(payload.llm_base_url, target_provider)
        except LLMConfigurationError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    try:
        orchestrator.update_settings(
            mode=payload.mode,
            provider=payload.llm_provider,
            api_key=payload.llm_api_key,
            base_url=payload.llm_base_url,
            model=payload.llm_model,
        )
    except (LLMConfigurationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    return {
        "message": "Settings updated successfully.",
        "active_mode": orchestrator.current_mode,
        "llm_provider": orchestrator.live_provider.provider,
        "llm_model": orchestrator.live_provider.model,
        "llm_base_url": orchestrator.live_provider.base_url,
        "llm_endpoint_configured": orchestrator.live_provider.is_configured,
        "llm_api_key_set": orchestrator.live_provider.has_api_key,
    }


@router.post("/reset-demo-data", dependencies=[Depends(require_admin_auth)])
async def reset_demo_database(payload: ResetDemoRequest):
    """Reset and re-seed SQLite only when explicitly enabled, authorized, and confirmed."""
    if not _is_demo_reset_enabled():
        raise HTTPException(
            status_code=403,
            detail="Demo database reset is disabled (ALLOW_DEMO_RESET=false).",
        )

    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirmation required: pass {'confirm': true} to reset demo data.",
        )

    from scripts.seed_db import seed_db

    try:
        if bridge_config.DB_PATH.exists():
            with get_db_connection(bridge_config.DB_PATH) as conn:
                with conn:
                    conn.execute("DELETE FROM task_projects")
                    conn.execute("DELETE FROM tasks")
                    conn.execute("DELETE FROM projects")
        seed_db(bridge_config.DB_PATH)
        return {"success": True, "message": "Demo database re-seeded cleanly."}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to reset database: {exc}")
