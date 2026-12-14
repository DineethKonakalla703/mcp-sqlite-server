"""Focused regression tests for D1 (single-owner MCP recovery), D4 (Anthropic model), and D8 (read security & child env)."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from typing import List

import httpx
import pytest
from fastapi.testclient import TestClient

import bridge.config as bridge_config
import bridge.main as bridge_main
import bridge.mcp_client as mcp_client_mod
import bridge.routes.database as db_route
from bridge.agent.llm_provider import LiveAIProvider
from bridge.approvals import ApprovalManager
from bridge.mcp_client import MCPClientManager, build_mcp_subprocess_env
from scripts.seed_db import seed_db

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return code.value == STILL_ACTIVE
            return False
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# D1: Real Uvicorn HTTP + Real Stdio Subprocess Recovery Under Concurrency
# ---------------------------------------------------------------------------

def test_d1_uvicorn_http_subprocess_crash_recovery_and_concurrency(tmp_path: Path):
    """Reproduce D1 over live Uvicorn HTTP: child kill -> degraded -> single replacement -> healthy -> clean shutdown."""
    db_file = tmp_path / "d1_uvicorn.db"
    seed_db(db_file)
    port = _get_free_port()
    base_url = f"http://127.0.0.1:{port}"
    admin_token = "d1-uvicorn-admin-token"

    env = {
        **os.environ,
        "PYTHONUNBUFFERED": "1",
        "DB_PATH": str(db_file),
        "PYTHONPATH": str(PROJECT_ROOT),
        "DEFAULT_EXECUTION_MODE": "offline",
        "MCP_ADMIN_TOKEN": admin_token,
        "CORS_ORIGINS": base_url,
    }

    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "bridge.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    stderr_lines: List[str] = []
    stdout_lines: List[str] = []

    def _drain(pipe, sink: List[str]) -> None:
        if pipe is None:
            return
        for line in pipe:
            sink.append(line)

    t_err = threading.Thread(target=_drain, args=(proc.stderr, stderr_lines), daemon=True)
    t_out = threading.Thread(target=_drain, args=(proc.stdout, stdout_lines), daemon=True)
    t_err.start()
    t_out.start()

    pids_seen: List[int] = []

    try:
        # 1. Wait for Uvicorn + initial MCP stdio child startup
        healthy = False
        with httpx.Client(timeout=5.0) as client:
            for _ in range(40):
                try:
                    r = client.get(f"{base_url}/api/system/health")
                    if r.status_code == 200 and r.json().get("mcp_server_connected"):
                        healthy = True
                        break
                except Exception:
                    pass
                time.sleep(0.25)
        assert healthy, f"Uvicorn failed to become healthy: {''.join(stderr_lines)}"

        # Identify initial MCP server child PID from captured stderr logs
        for _ in range(20):
            pids_seen = [int(m) for m in re.findall(r"PID=(\d+)", "".join(stderr_lines))]
            if pids_seen:
                break
            time.sleep(0.1)
        assert len(pids_seen) == 1, f"Expected 1 initial child PID, saw {pids_seen}"
        child_pid_1 = pids_seen[0]
        assert child_pid_1 != proc.pid
        assert _pid_alive(child_pid_1)

        # 2. Acquire session + verify initial HTTP tool request succeeds
        with httpx.Client(timeout=10.0) as client:
            sr = client.post(f"{base_url}/api/system/session", headers={"Origin": base_url})
            assert sr.status_code == 200
            csrf = sr.json()["csrf_token"]
            headers = {"Origin": base_url, "X-CSRF-Token": csrf}

            r_init = client.post(
                f"{base_url}/api/tools/execute",
                headers=headers,
                json={"tool_name": "get_task_summary", "arguments": {}},
            )
            assert r_init.status_code == 200
            assert r_init.json()["status"] == "success"

            # 3. Terminate the actual MCP child subprocess cleanly (SIGKILL on POSIX, SIGTERM on Windows)
            kill_sig = getattr(signal, "SIGKILL", signal.SIGTERM)
            os.kill(child_pid_1, kill_sig)

            for _ in range(20):
                if not _pid_alive(child_pid_1):
                    break
                time.sleep(0.1)

            # 4. Health check detects dead child -> reports degraded
            r_deg = client.get(f"{base_url}/api/system/health")
            assert r_deg.status_code == 200
            assert r_deg.json()["status"] == "degraded"
            assert r_deg.json()["mcp_server_connected"] is False

        # 5. Fire 4 concurrent HTTP requests across separate connections to trigger serialized recovery
        def _concurrent_call(idx: int) -> int:
            with httpx.Client(timeout=15.0) as c:
                if idx % 2 == 0:
                    resp = c.get(f"{base_url}/api/tools")
                    assert resp.status_code == 200
                    assert resp.json()["count"] == 8
                    return resp.status_code
                s = c.post(f"{base_url}/api/system/session", headers={"Origin": base_url})
                assert s.status_code == 200
                resp = c.post(
                    f"{base_url}/api/tools/execute",
                    headers={"Origin": base_url, "X-CSRF-Token": s.json()["csrf_token"]},
                    json={"tool_name": "list_tasks", "arguments": {"limit": 3}},
                )
                assert resp.status_code == 200
                assert resp.json()["status"] == "success"
                return resp.status_code

        with ThreadPoolExecutor(max_workers=4) as pool:
            statuses = list(pool.map(_concurrent_call, range(4)))
        assert statuses == [200, 200, 200, 200]

        # Wait briefly and verify ONLY ONE replacement child was spawned and remains alive
        time.sleep(0.5)
        pids_after = [int(m) for m in re.findall(r"PID=(\d+)", "".join(stderr_lines))]
        pids_seen = pids_after
        assert len(pids_after) == 2, f"Expected exactly 1 replacement child (total 2 PIDs), got {pids_after}"
        child_pid_2 = pids_after[1]
        assert child_pid_2 != child_pid_1
        assert _pid_alive(child_pid_2), "Replacement MCP child exited prematurely"

        # 6. Verify health returns to healthy and multiple subsequent HTTP requests succeed
        with httpx.Client(timeout=10.0) as client:
            r_rec_health = client.get(f"{base_url}/api/system/health")
            assert r_rec_health.status_code == 200
            assert r_rec_health.json()["status"] == "healthy"
            assert r_rec_health.json()["mcp_server_connected"] is True
            assert r_rec_health.json()["reconnect_count"] >= 1

            s2 = client.post(f"{base_url}/api/system/session", headers={"Origin": base_url})
            h2 = {"Origin": base_url, "X-CSRF-Token": s2.json()["csrf_token"]}
            for req_payload in (
                {"tool_name": "list_projects", "arguments": {}},
                {"tool_name": "get_task", "arguments": {"task_id": 1}},
                {"tool_name": "get_task_summary", "arguments": {}},
            ):
                r_sub = client.post(f"{base_url}/api/tools/execute", headers=h2, json=req_payload)
                assert r_sub.status_code == 200
                assert r_sub.json()["status"] == "success"

            r_chat = client.post(
                f"{base_url}/api/chat",
                headers=h2,
                json={"message": "Show all pending tasks", "mode": "offline"},
            )
            assert r_chat.status_code == 200
            assert r_chat.json()["status"] == "completed"

        # Confirm replacement child stayed the sole living child across all subsequent calls
        pids_final = [int(m) for m in re.findall(r"PID=(\d+)", "".join(stderr_lines))]
        assert pids_final == [child_pid_1, child_pid_2]
        assert _pid_alive(child_pid_2)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10.0)
        except Exception:
            proc.kill()
            proc.wait(timeout=5.0)
        t_err.join(timeout=2.0)
        t_out.join(timeout=2.0)

    # 7. Graceful shutdown: zero cross-task cancel scope errors and no leaked child subprocess
    full_logs = "".join(stderr_lines + stdout_lines)
    assert "Attempted to exit cancel scope in a different task" not in full_logs
    assert "unhandled exception" not in full_logs.lower()
    if len(pids_seen) >= 2:
        assert not _pid_alive(pids_seen[-1])


# ---------------------------------------------------------------------------
# D4: Current Supported Anthropic Model Configuration
# ---------------------------------------------------------------------------

def test_d4_anthropic_default_model_updated_to_supported_id(monkeypatch):
    """Default Anthropic model uses documented replacement claude-sonnet-5-5 instead of retired model."""
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    assert bridge_config.PROVIDER_DEFAULTS["anthropic"]["model"] == "claude-sonnet-5-5"
    anth = LiveAIProvider(provider="anthropic", api_key="sk-ant-placeholder-12345")
    assert anth.model == "claude-sonnet-5-5"
    assert anth.model != "claude-sonnet-4-20250514"
    assert anth.base_url == "https://api.anthropic.com/v1"

    # Explicit LLM_MODEL configuration still works cleanly
    monkeypatch.setenv("LLM_MODEL", "claude-haiku-5-5")
    anth_custom = LiveAIProvider(provider="anthropic", api_key="sk-ant-placeholder-12345")
    assert anth_custom.model == "claude-haiku-5-5"


# ---------------------------------------------------------------------------
# D8: Read Endpoint Security, Session Isolation & Child Environment Isolation
# ---------------------------------------------------------------------------

def test_d8_read_endpoint_authorization_and_session_isolation(monkeypatch, tmp_path: Path):
    """Anonymous and cross-session callers cannot access telemetry, database rows, metrics, or settings."""
    db_file = tmp_path / "d8_security.db"
    seed_db(db_file)

    monkeypatch.setattr(db_route, "DB_PATH", db_file)
    monkeypatch.setattr(bridge_config, "DB_PATH", db_file)
    monkeypatch.setattr(bridge_config, "MCP_ADMIN_TOKEN", "d8-local-admin-secret")

    manager = MCPClientManager(db_path=db_file)
    fresh_approvals = ApprovalManager(ttl_seconds=60.0)
    monkeypatch.setattr(mcp_client_mod, "mcp_manager", manager)
    monkeypatch.setattr("bridge.routes.tools.mcp_manager", manager)
    monkeypatch.setattr("bridge.routes.inspector.mcp_manager", manager)
    monkeypatch.setattr("bridge.routes.system.mcp_manager", manager)
    monkeypatch.setattr("bridge.agent.orchestrator.mcp_manager", manager)
    monkeypatch.setattr("bridge.approvals.approval_manager", fresh_approvals)
    monkeypatch.setattr("bridge.routes.approvals.approval_manager", fresh_approvals)
    monkeypatch.setattr("bridge.routes.tools.approval_manager", fresh_approvals)
    monkeypatch.setattr("bridge.agent.orchestrator.approval_manager", fresh_approvals)

    admin_headers = {"X-Admin-Token": "d8-local-admin-secret"}
    wrong_admin = {"X-Admin-Token": "wrong-token"}

    with TestClient(bridge_main.app, base_url="http://127.0.0.1:8000") as anon:
        # 1. Anonymous callers blocked (401) from all sensitive read & write endpoints
        for path in (
            "/api/inspector/executions",
            "/api/inspector/executions/exec_missing",
            "/api/database/overview",
            "/api/database/tables/tasks",
            "/api/system/settings",
            "/api/system/metrics",
        ):
            r = anon.get(path)
            assert r.status_code == 401, f"Expected 401 for anonymous GET {path}, got {r.status_code}"

        # Health probe remains functional but does not leak host database filesystem paths
        r_health = anon.get("/api/system/health")
        assert r_health.status_code == 200
        assert "database_path" not in r_health.json()

        # 2. Obtaining a session cookie DOES NOT grant admin/DB/settings/metrics identity
        s_a = TestClient(bridge_main.app, base_url="http://127.0.0.1:8000")
        ra_sess = s_a.post("/api/system/session", headers={"Origin": "http://127.0.0.1:8000"})
        assert ra_sess.status_code == 200
        s_a.headers.update({"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": ra_sess.json()["csrf_token"]})

        for admin_path in (
            "/api/database/overview",
            "/api/database/tables/tasks",
            "/api/system/settings",
            "/api/system/metrics",
        ):
            assert s_a.get(admin_path).status_code == 401
            assert s_a.get(admin_path, headers=wrong_admin).status_code == 403
            assert s_a.get(admin_path, headers=admin_headers).status_code == 200

        # 3. Session-specific execution traces are strictly invisible to other sessions
        exec_a = s_a.post(
            "/api/tools/execute",
            json={"tool_name": "get_task", "arguments": {"task_id": 1}},
        )
        assert exec_a.status_code == 200
        exec_id_a = exec_a.json()["execution"]["execution_id"]

        # Session A sees its trace
        insp_a = s_a.get("/api/inspector/executions")
        assert insp_a.status_code == 200
        assert insp_a.json()["count"] == 1
        assert s_a.get(f"/api/inspector/executions/{exec_id_a}").status_code == 200

        # Session B sees zero traces and gets 404 on Session A's execution ID
        s_b = TestClient(bridge_main.app, base_url="http://127.0.0.1:8000")
        rb_sess = s_b.post("/api/system/session", headers={"Origin": "http://127.0.0.1:8000"})
        assert rb_sess.status_code == 200
        insp_b = s_b.get("/api/inspector/executions")
        assert insp_b.status_code == 200
        assert insp_b.json()["count"] == 0
        assert s_b.get(f"/api/inspector/executions/{exec_id_a}").status_code == 404


def test_d8_mcp_child_env_excludes_external_secrets(monkeypatch, tmp_path: Path):
    """MCP stdio child process receives minimal allowlisted env without external API keys/tokens."""
    secret_vars = {
        "LLM_API_KEY": "sk-parent-llm-secret",
        "OPENAI_API_KEY": "sk-proj-parent-openai-secret",
        "ANTHROPIC_API_KEY": "sk-ant-parent-anthropic-secret",
        "GROQ_API_KEY": "gsk_parent_groq_secret",
        "MCP_ADMIN_TOKEN": "parent-admin-secret-token",
        "APP_SESSION_SECRET": "parent-session-signing-secret",
    }
    for k, v in secret_vars.items():
        monkeypatch.setenv(k, v)

    db_file = tmp_path / "env_test.db"
    child_env = build_mcp_subprocess_env(db_file)

    for k in secret_vars:
        assert k not in child_env, f"Secret env var '{k}' must not leak into MCP child process"
    assert child_env["DB_PATH"] == str(db_file)
    assert child_env["PYTHONUNBUFFERED"] == "1"
    assert "PYTHONPATH" in child_env
