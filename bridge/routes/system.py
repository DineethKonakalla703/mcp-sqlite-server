"""System health, runtime metrics, validated settings, and guarded demo data reset endpoints."""

import os
import sqlite3
from typing import Literal, Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from bridge.agent.orchestrator import orchestrator
from bridge.config import DB_PATH
from bridge.mcp_client import mcp_manager
from src.database import get_db_connection

router = APIRouter(prefix="/api/system", tags=["system"])


class SettingsUpdateRequest(BaseModel):
    mode: Optional[Literal["offline", "live_ai"]] = None
    llm_provider: Optional[Literal["openai", "anthropic", "groq", "ollama", "custom"]] = None
    llm_api_key: Optional[str] = Field(default=None, max_length=512)
    llm_base_url: Optional[str] = Field(default=None, max_length=512)
    llm_model: Optional[str] = Field(default=None, min_length=1, max_length=128)

    @field_validator("llm_base_url")
    @classmethod
    def _validate_base_url(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not (cleaned.startswith("http://") or cleaned.startswith("https://")):
            raise ValueError("llm_base_url must begin with 'http://' or 'https://'.")
        return cleaned.rstrip("/")


class ResetDemoRequest(BaseModel):
    confirm: bool = Field(
        default=False,
        description="Must be explicitly true to execute destructive demo database reset.",
    )


@router.get("/health")
async def get_system_health():
    """Return health status of the bridge and the underlying MCP server subprocess."""
    return {
        "status": "healthy" if mcp_manager.is_connected else "degraded",
        "mcp_server_connected": mcp_manager.is_connected,
        "mcp_server_pid": mcp_manager.server_pid,
        "mcp_server_pid_status": mcp_manager.server_pid_status,
        "last_connection_error": mcp_manager.last_connection_error,
        "uptime_seconds": mcp_manager.uptime_seconds,
        "database_exists": DB_PATH.exists(),
        "database_path": str(DB_PATH),
        "security_scope": "local_single_user",
    }


@router.get("/metrics")
async def get_dashboard_metrics():
    """Return live dashboard statistics gathered from the database and MCP telemetry."""
    mcp_metrics = mcp_manager.get_metrics()

    db_counts = {
        "total_tasks": 0,
        "completed_tasks": 0,
        "pending_tasks": 0,
        "total_projects": 0,
    }
    if DB_PATH.exists():
        conn: Optional[sqlite3.Connection] = None
        try:
            db_uri = f"{DB_PATH.resolve().as_uri()}?mode=ro"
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
    }


@router.get("/settings")
async def get_settings():
    """Return current configuration (strictly masking any API keys)."""
    has_key = orchestrator.live_provider.has_api_key
    masked_key = ""
    if has_key:
        raw = orchestrator.live_provider.api_key
        masked_key = f"{raw[:4]}...{raw[-4:]}" if len(raw) > 8 else "[SET]"

    return {
        "mode": orchestrator.current_mode,
        "llm_provider": orchestrator.live_provider.provider,
        "llm_model": orchestrator.live_provider.model,
        "llm_base_url": orchestrator.live_provider.base_url,
        "llm_api_key_set": has_key,
        "llm_endpoint_configured": orchestrator.live_provider.is_configured,
        "masked_api_key": masked_key,
    }


@router.post("/settings")
async def update_settings(payload: SettingsUpdateRequest):
    """Update validated runtime configuration without exposing credentials."""
    orchestrator.update_settings(
        mode=payload.mode,
        provider=payload.llm_provider,
        api_key=payload.llm_api_key,
        base_url=payload.llm_base_url,
        model=payload.llm_model,
    )
    return {
        "message": "Settings updated successfully.",
        "active_mode": orchestrator.current_mode,
        "llm_provider": orchestrator.live_provider.provider,
        "llm_model": orchestrator.live_provider.model,
        "llm_endpoint_configured": orchestrator.live_provider.is_configured,
        "llm_api_key_set": orchestrator.live_provider.has_api_key,
    }


@router.post("/reset-demo-data")
async def reset_demo_database(payload: ResetDemoRequest):
    """Reset and re-seed the SQLite database only when explicitly confirmed."""
    if os.getenv("ALLOW_DEMO_RESET", "true").lower() != "true":
        raise HTTPException(
            status_code=403,
            detail="Demo database reset is disabled by ALLOW_DEMO_RESET configuration.",
        )

    if not payload.confirm:
        raise HTTPException(
            status_code=400,
            detail="Confirmation required: pass {'confirm': true} to reset demo data.",
        )

    from scripts.seed_db import seed_db

    try:
        if DB_PATH.exists():
            with get_db_connection(DB_PATH) as conn:
                with conn:
                    conn.execute("DELETE FROM task_projects")
                    conn.execute("DELETE FROM tasks")
                    conn.execute("DELETE FROM projects")
        seed_db(DB_PATH)
        return {"success": True, "message": "Demo database re-seeded cleanly."}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to reset database: {exc}")
