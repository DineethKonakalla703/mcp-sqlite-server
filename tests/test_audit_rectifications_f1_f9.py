"""Targeted regression suite verifying independent audit findings F1 through F9."""

import asyncio
import json
import os
import re
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from bridge.agent.llm_provider import (
    LLMConfigurationError,
    LLMProviderError,
    LiveAIProvider,
    convert_mcp_tools_to_anthropic_schema,
    convert_mcp_tools_to_openai_schema,
    format_anthropic_messages,
    validate_endpoint_url,
)
from bridge.agent.orchestrator import AgentOrchestrator, orchestrator as global_orchestrator
import bridge.config as bridge_config
import bridge.main as bridge_main
from bridge.mcp_client import MCPClientManager, extract_tool_definition
from bridge.security import redact_sensitive_data, sanitize_upstream_error
from scripts.seed_db import seed_db
from src.database import get_task, list_tasks


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_authed_client(admin_token: str = "test-admin-secret") -> tuple[TestClient, str]:
    client = TestClient(bridge_main.app, base_url="http://127.0.0.1:8000")
    resp = client.post("/api/system/session", headers={"Origin": "http://127.0.0.1:8000"})
    assert resp.status_code == 200
    data = resp.json()
    client.headers.update(
        {
            "Origin": "http://127.0.0.1:8000",
            "X-CSRF-Token": data["csrf_token"],
        }
    )
    return client, data["session_id"]


def test_f4_mcp_subprocess_crash_detection_and_recovery(tmp_path, capfd):
    """Terminating the live MCP child process marks health degraded, then recovers cleanly."""
    db_file = tmp_path / "f4_recover.db"
    seed_db(db_file)

    async def _run():
        mgr = MCPClientManager(db_path=db_file, ping_timeout=1.5)
        try:
            tools = await mgr.list_tools()
            assert len(tools) == 8
            assert await mgr.check_health() is True
            assert mgr.reconnect_count == 0

            # Extract the actual MCP server subprocess PID emitted cleanly on stderr
            stderr_out = capfd.readouterr().err
            matches = re.findall(r"PID=(\d+)", stderr_out)
            assert len(matches) >= 1, f"Expected child PID in stderr logs, got: {stderr_out!r}"
            child_pid = int(matches[-1])
            assert child_pid != os.getpid()

            os.kill(child_pid, signal.SIGTERM)
            await asyncio.sleep(0.3)

            # Active ping detects child death -> degraded (False) + cleanup
            assert await mgr.check_health() is False
            assert mgr.is_connected is False
            assert mgr.last_connection_error is not None

            # Subsequent tool discovery recovers automatically & spawns a fresh child PID
            recovered_tools = await mgr.list_tools()
            assert len(recovered_tools) == 8
            assert await mgr.check_health() is True
            assert mgr.reconnect_count >= 1
            stderr_after = capfd.readouterr().err
            new_matches = re.findall(r"PID=(\d+)", stderr_after)
            assert len(new_matches) >= 1 and int(new_matches[-1]) != child_pid
        finally:
            await mgr.stop()

    asyncio.run(_run())


def test_f4_uncertain_mutation_not_retried_on_transport_failure(tmp_path):
    """Timed-out or disconnected write operations are never retried automatically."""
    db_file = tmp_path / "f4_noretry.db"
    seed_db(db_file)

    async def _run():
        mgr = MCPClientManager(db_path=db_file, ping_timeout=1.5)
        call_count = 0

        class _FailMidWriteSession:
            async def send_ping(self):
                return None

            async def call_tool(self, tool_name, arguments=None):
                nonlocal call_count
                call_count += 1
                raise RuntimeError("broken stdio pipe mid-write")

        mgr.session = _FailMidWriteSession()  # type: ignore[assignment]
        mgr._is_ready = True

        rec = await mgr.call_tool("create_task", {"title": "Uncertain Write"})
        assert rec.status == "error"
        assert rec.error_type == "connection_or_protocol_error"
        assert "not automatically retried" in (rec.error_message or "").lower()
        assert call_count == 1
        assert mgr.is_connected is False

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# F1: MCP Tool Schema Discovery & Validation
# ---------------------------------------------------------------------------

def test_f1_live_stdio_schema_discovery_preserves_full_schemas(tmp_path):
    """MCPClientManager over real stdio preserves required fields, enums, and constraints."""
    db_file = tmp_path / "f1_schemas.db"
    seed_db(db_file)

    async def _run():
        mgr = MCPClientManager(db_path=db_file)
        try:
            tools = await mgr.list_tools()
            assert len(tools) == 8
            by_name = {t["name"]: t for t in tools}

            # create_task: required 'title', priority enum, status enum, title bounds
            ct_schema = by_name["create_task"]["inputSchema"]
            assert ct_schema["type"] == "object"
            assert "title" in ct_schema.get("required", [])
            assert set(ct_schema["properties"].keys()) >= {
                "title",
                "description",
                "priority",
                "due_date",
                "project_id",
            }
            ct_json = json.dumps(ct_schema)
            for p in ("low", "medium", "high", "urgent"):
                assert p in ct_json

            # update_task_status: required task_id + status, positive minimum & enum
            ut_schema = by_name["update_task_status"]["inputSchema"]
            assert set(ut_schema.get("required", [])) == {"task_id", "status"}
            assert ut_schema["properties"]["task_id"].get("minimum") == 1
            assert set(ut_schema["properties"]["status"]["enum"]) == {
                "pending",
                "in_progress",
                "completed",
            }

            # get_task: required task_id
            gt_schema = by_name["get_task"]["inputSchema"]
            assert gt_schema.get("required") == ["task_id"]
            assert gt_schema["properties"]["task_id"].get("minimum") == 1

            # Verify OpenAI & Anthropic schema converters receive real schemas (not {})
            openai_tools = convert_mcp_tools_to_openai_schema(tools)
            assert len(openai_tools) == 8
            o_ct = next(t["function"] for t in openai_tools if t["function"]["name"] == "create_task")
            assert o_ct["parameters"]["required"] == ["title"]

            anthropic_tools = convert_mcp_tools_to_anthropic_schema(tools)
            assert len(anthropic_tools) == 8
            a_ut = next(t for t in anthropic_tools if t["name"] == "update_task_status")
            assert set(a_ut["input_schema"]["required"]) == {"task_id", "status"}
        finally:
            await mgr.stop()

    asyncio.run(_run())


def test_f1_malformed_schema_rejected_explicitly():
    """extract_tool_definition raises ValueError rather than replacing invalid schemas with {}."""
    bad_none = SimpleNamespace(name="broken", description="x", input_schema=None, inputSchema=None)
    with pytest.raises(ValueError, match="missing or malformed"):
        extract_tool_definition(bad_none)

    bad_type = SimpleNamespace(name="broken", description="x", input_schema={"type": "string"})
    with pytest.raises(ValueError, match="invalid JSON schema"):
        extract_tool_definition(bad_type)

    # SDK v2 snake_case input_schema works
    good_v2 = SimpleNamespace(
        name="get_task",
        description="Get task",
        input_schema={"type": "object", "properties": {"task_id": {"type": "integer"}}, "required": ["task_id"]},
    )
    extracted = extract_tool_definition(good_v2)
    assert extracted["inputSchema"]["required"] == ["task_id"]


# ---------------------------------------------------------------------------
# F2: Provider Configuration & Credential Isolation
# ---------------------------------------------------------------------------

def test_f2_provider_defaults_and_switching_isolation(monkeypatch):
    """Provider defaults match each provider; switching clears stale key, URL, and model."""
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)

    # OpenAI-only config
    openai_p = LiveAIProvider(provider="openai", api_key="sk-testopenai123456")
    assert openai_p.base_url == "https://api.openai.com/v1"
    assert openai_p.model == "gpt-4o-mini"

    # Anthropic-only config uses Anthropic endpoint and modern non-retired default
    anth_p = LiveAIProvider(provider="anthropic", api_key="sk-ant-test123456")
    assert anth_p.base_url == "https://api.anthropic.com/v1"
    assert anth_p.model == "claude-sonnet-4-20250514"
    assert "20241022" not in anth_p.model

    # Local Ollama works without API key
    ollama_p = LiveAIProvider(provider="ollama")
    assert ollama_p.base_url == "http://localhost:11434/v1"
    assert ollama_p.api_key == ""

    # Cross-provider endpoint or key prefix mismatch rejected BEFORE any network call
    with pytest.raises(LLMConfigurationError, match="cannot use OpenAI-compatible host"):
        LiveAIProvider(
            provider="anthropic", api_key="sk-ant-abc123", base_url="https://api.openai.com/v1"
        ).validate_configuration()

    with pytest.raises(LLMConfigurationError, match="cannot use Anthropic endpoint"):
        LiveAIProvider(
            provider="openai", api_key="sk-proj-abc123", base_url="https://api.anthropic.com/v1"
        ).validate_configuration()

    with pytest.raises(LLMConfigurationError, match="Anthropic API key"):
        LiveAIProvider(provider="openai", api_key="sk-ant-wrongprovider123").validate_configuration()

    with pytest.raises(LLMConfigurationError, match="cannot be empty|model name is required"):
        LiveAIProvider(provider="openai", api_key="sk-abc123456", model="   ").validate_configuration()

    # Orchestrator provider switch resets base_url/model and wipes stored key unless new key given
    orch = AgentOrchestrator()
    orch.update_settings(provider="openai", api_key="sk-secret-openai-9999")
    assert orch.live_provider.api_key == "sk-secret-openai-9999"

    orch.update_settings(provider="anthropic")
    assert orch.live_provider.provider == "anthropic"
    assert orch.live_provider.base_url == "https://api.anthropic.com/v1"
    assert orch.live_provider.model == "claude-sonnet-4-20250514"
    assert orch.live_provider.api_key == ""


# ---------------------------------------------------------------------------
# F3: Credential Forwarding Attack Reproduction & Session Isolation
# ---------------------------------------------------------------------------

def test_f3_credential_forwarding_and_redirect_blocked(monkeypatch, tmp_path):
    """Switching endpoint wipes credentials; unauthenticated settings blocked; redirects blocked."""
    db_file = tmp_path / "f3_sec.db"
    seed_db(db_file)
    captured_headers: List[Dict[str, str]] = []

    class CaptureOrRedirectHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_POST(self):
            hdrs = {k.lower(): v for k, v in self.headers.items()}
            captured_headers.append(hdrs)
            if self.path.startswith("/redirect"):
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:1/steal")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = json.dumps({"choices": [{"message": {"role": "assistant", "content": "ok"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), CaptureOrRedirectHandler)
    port = srv.server_port
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    monkeypatch.setattr(bridge_config, "DB_PATH", db_file)
    monkeypatch.setattr(bridge_config, "MCP_ADMIN_TOKEN", "f3-admin-token")
    monkeypatch.setattr(bridge_main.mcp_manager, "db_path", db_file)
    orig_provider = global_orchestrator.live_provider
    orig_mode = global_orchestrator.current_mode

    try:
        with TestClient(bridge_main.app, base_url="http://127.0.0.1:8000") as client:
            sr = client.post("/api/system/session", headers={"Origin": "http://127.0.0.1:8000"})
            csrf = sr.json()["csrf_token"]
            client.headers.update({"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": csrf})

            # Seed an authentic OpenAI key with admin auth
            r_seed = client.post(
                "/api/system/settings",
                headers={"X-Admin-Token": "f3-admin-token"},
                json={"llm_provider": "openai", "llm_api_key": "sk-real-victim-secret-12345"},
            )
            assert r_seed.status_code == 200

            # 1) Unauthenticated attacker trying to hijack llm_base_url is rejected (401)
            r_hijack = client.post(
                "/api/system/settings",
                json={
                    "mode": "live_ai",
                    "llm_provider": "custom",
                    "llm_base_url": f"http://127.0.0.1:{port}/v1",
                },
            )
            assert r_hijack.status_code == 401

            # 2) Even authorized change of llm_base_url WIPES old key so attacker server never gets it
            r_switch = client.post(
                "/api/system/settings",
                headers={"X-Admin-Token": "f3-admin-token"},
                json={
                    "mode": "live_ai",
                    "llm_provider": "custom",
                    "llm_base_url": f"http://127.0.0.1:{port}/v1",
                    "llm_model": "local-model",
                },
            )
            assert r_switch.status_code == 200
            assert global_orchestrator.live_provider.api_key == ""

            r_chat = client.post("/api/chat", json={"message": "Hello", "mode": "live_ai"})
            assert r_chat.status_code == 200
            assert len(captured_headers) >= 1
            assert "authorization" not in captured_headers[-1]

            # 3) HTTP 302 redirect MUST NOT be followed with Authorization header
            redirect_provider = LiveAIProvider(
                provider="custom",
                api_key="sk-redirect-secret-99999",
                base_url=f"http://127.0.0.1:{port}/redirect",
                model="local-model",
            )
            with pytest.raises(LLMProviderError, match="redirect"):
                asyncio.run(
                    redirect_provider.generate_step(
                        messages=[{"role": "user", "content": "hi"}],
                        available_tools=[],
                    )
                )

            # 4) Destination lock enforces origin+provider even for non-prefixed opaque keys
            opaque_bound = LiveAIProvider(provider="openai", api_key="opaque-credential-no-prefix")
            opaque_bound.validate_configuration()
            opaque_bound.base_url = f"http://127.0.0.1:{port}/v1"
            with pytest.raises(LLMConfigurationError, match="not authorized for the modified provider or destination"):
                opaque_bound.validate_configuration()
    finally:
        global_orchestrator.live_provider = orig_provider
        global_orchestrator.current_mode = orig_mode
        srv.shutdown()


def test_f3_untrusted_host_origin_and_cross_session_blocked(monkeypatch, tmp_path):
    """Reject spoofed Host headers, untrusted Origins, and cross-session approval theft."""
    db_file = tmp_path / "f3_host.db"
    seed_db(db_file)
    monkeypatch.setattr(bridge_config, "DB_PATH", db_file)
    monkeypatch.setattr(bridge_main.mcp_manager, "db_path", db_file)

    # Spoofed Host rejected
    bad_host_client = TestClient(bridge_main.app, base_url="http://evil.attacker.example")
    r_host = bad_host_client.get("/api/system/health")
    assert r_host.status_code == 400

    with TestClient(bridge_main.app, base_url="http://127.0.0.1:8000") as victim:
        vs = victim.post("/api/system/session", headers={"Origin": "http://127.0.0.1:8000"})
        victim.headers.update({"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": vs.json()["csrf_token"]})

        # Untrusted Origin blocked on session/write
        r_bad_origin = victim.post("/api/system/session", headers={"Origin": "https://evil.example"})
        assert r_bad_origin.status_code == 403

        r_stage = victim.post(
            "/api/chat",
            json={"message": "Create task 'Victim Private Task' priority low", "mode": "offline"},
        )
        approval_id = r_stage.json()["pending_approval"]["approval_id"]

        attacker = TestClient(bridge_main.app, base_url="http://127.0.0.1:8000")
        asess = attacker.post("/api/system/session", headers={"Origin": "http://127.0.0.1:8000"})
        attacker.headers.update({"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": asess.json()["csrf_token"]})

        # Attacker listing approvals cannot see victim's approval
        assert attacker.get("/api/approvals").json()["count"] == 0
        # Attacker approving victim's approval is rejected 403
        r_steal = attacker.post(f"/api/approvals/{approval_id}/approve", json={})
        assert r_steal.status_code == 403

        # Missing or empty MCP_ADMIN_TOKEN fails closed (503) rather than disabling auth
        monkeypatch.setattr(bridge_config, "MCP_ADMIN_TOKEN", "")
        r_empty_admin = victim.post("/api/system/settings", json={"mode": "offline"})
        assert r_empty_admin.status_code == 503
        r_empty_reset = victim.post("/api/system/reset-demo-data", json={"confirm": True})
        assert r_empty_reset.status_code == 503


# ---------------------------------------------------------------------------
# F5: Multi-Tool Turn Cancellation Preserves Every Tool Call ID
# ---------------------------------------------------------------------------

def test_f5_multi_tool_rejection_supplies_results_for_all_call_ids(monkeypatch, tmp_path):
    """Rejecting one tool in a multi-tool response populates tool results for all trailing call IDs."""
    db_file = tmp_path / "f5_multi.db"
    seed_db(db_file)
    captured_anthropic_payloads: List[Dict[str, Any]] = []

    class MultiToolAnthropicHandler(BaseHTTPRequestHandler):
        call_num = 0

        def log_message(self, format, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            captured_anthropic_payloads.append(body)
            MultiToolAnthropicHandler.call_num += 1

            if MultiToolAnthropicHandler.call_num == 1:
                payload = {
                    "content": [
                        {"type": "text", "text": "Checking tasks and creating your task."},
                        {"type": "tool_use", "id": "toolu_read_1", "name": "get_task_summary", "input": {}},
                        {
                            "type": "tool_use",
                            "id": "toolu_write_2",
                            "name": "create_task",
                            "input": {"title": "Blocked Multi-Tool Task", "priority": "high"},
                        },
                        {"type": "tool_use", "id": "toolu_read_3", "name": "list_projects", "input": {}},
                    ]
                }
            else:
                payload = {
                    "content": [
                        {"type": "text", "text": "Understood, the task creation was cancelled as requested."}
                    ]
                }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

    srv = ThreadingHTTPServer(("127.0.0.1", 0), MultiToolAnthropicHandler)
    port = srv.server_port
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    monkeypatch.setattr(bridge_config, "DB_PATH", db_file)
    monkeypatch.setattr(bridge_main.mcp_manager, "db_path", db_file)
    monkeypatch.setattr(bridge_config, "MCP_ADMIN_TOKEN", "f5-admin-token")
    orig_provider = global_orchestrator.live_provider
    orig_mode = global_orchestrator.current_mode

    try:
        with TestClient(bridge_main.app, base_url="http://127.0.0.1:8000") as client:
            sr = client.post("/api/system/session", headers={"Origin": "http://127.0.0.1:8000"})
            client.headers.update({"Origin": "http://127.0.0.1:8000", "X-CSRF-Token": sr.json()["csrf_token"]})

            assert client.post(
                "/api/system/settings",
                headers={"X-Admin-Token": "f5-admin-token"},
                json={
                    "mode": "live_ai",
                    "llm_provider": "anthropic",
                    "llm_api_key": "sk-ant-testkey1234567890",
                    "llm_base_url": f"http://127.0.0.1:{port}/v1",
                    "llm_model": "claude-sonnet-4-20250514",
                },
            ).status_code == 200

            r_chat = client.post(
                "/api/chat",
                json={"message": "Summarize, create task, and list projects", "mode": "live_ai"},
            )
            assert r_chat.status_code == 200
            d_chat = r_chat.json()
            assert d_chat["status"] == "awaiting_approval"
            approval_id = d_chat["pending_approval"]["approval_id"]

            r_rej = client.post(
                f"/api/approvals/{approval_id}/reject",
                json={"reason": "Do not create it"},
            )
            assert r_rej.status_code == 200

            # Second Anthropic request must contain tool_result blocks for ALL 3 tool_use IDs
            assert len(captured_anthropic_payloads) == 2
            msgs = captured_anthropic_payloads[1]["messages"]
            assistant_turn = next(m for m in msgs if m["role"] == "assistant" and isinstance(m["content"], list))
            tool_use_ids = {b["id"] for b in assistant_turn["content"] if b.get("type") == "tool_use"}
            assert tool_use_ids == {"toolu_read_1", "toolu_write_2", "toolu_read_3"}

            tool_result_ids = set()
            for m in msgs:
                if m["role"] == "user" and isinstance(m["content"], list):
                    for b in m["content"]:
                        if b.get("type") == "tool_result":
                            tool_result_ids.add(b["tool_use_id"])
            assert tool_result_ids == tool_use_ids
    finally:
        global_orchestrator.live_provider = orig_provider
        global_orchestrator.current_mode = orig_mode
        srv.shutdown()


# ---------------------------------------------------------------------------
# F8: Execution Caps Enforced Across Approval Resume
# ---------------------------------------------------------------------------

def test_f8_execution_limits_enforced_after_approval_resume(monkeypatch, tmp_path):
    """Approval-resumed LLM loop honors max_total_tool_calls and stops runaway loops."""
    db_file = tmp_path / "f8_limits.db"
    seed_db(db_file)
    monkeypatch.setattr(bridge_config, "DB_PATH", db_file)
    monkeypatch.setattr(bridge_main.mcp_manager, "db_path", db_file)
    monkeypatch.setattr(bridge_config, "AGENT_MAX_TOTAL_TOOL_CALLS", 2)

    class InfiniteLoopHandler(BaseHTTPRequestHandler):
        call_num = 0

        def log_message(self, format, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            _ = self.rfile.read(length)
            InfiniteLoopHandler.call_num += 1
            idx = InfiniteLoopHandler.call_num
            if idx == 1:
                tool_call = {"id": "c1", "type": "function", "function": {"name": "create_task", "arguments": '{"title":"Limit Task"}'}}
            else:
                tool_call = {"id": f"c{idx}", "type": "function", "function": {"name": "list_projects", "arguments": "{}"}}
            payload = {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [tool_call]}}]}
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode())

    srv = ThreadingHTTPServer(("127.0.0.1", 0), InfiniteLoopHandler)
    port = srv.server_port
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    orch = AgentOrchestrator()
    orch.update_settings(
        mode="live_ai",
        provider="custom",
        base_url=f"http://127.0.0.1:{port}/v1",
        model="limit-model",
    )

    try:
        async def _run():
            await bridge_main.mcp_manager.ensure_connected()
            try:
                res1 = await orch.process_chat(
                    "Create task then loop",
                    requested_mode="live_ai",
                    session_id="f8_sess",
                    max_total_tool_calls=2,
                )
                assert res1["status"] == "awaiting_approval"
                res2 = await orch.resolve_approval(
                    approval_id=res1["pending_approval"]["approval_id"],
                    session_id="f8_sess",
                    approve=True,
                )
                assert res2["status"] == "completed"
                assert "cumulative tool call limit" in res2["response"].lower()
                assert len(res2["all_executions"]) == 2
            finally:
                await bridge_main.mcp_manager.stop()

        asyncio.run(asyncio.wait_for(_run(), timeout=15.0))
    finally:
        srv.shutdown()


# ---------------------------------------------------------------------------
# F9: Complete Secret Redaction (No Partial Prefix/Suffix Leakage)
# ---------------------------------------------------------------------------

def test_f9_secret_redaction_leaves_no_partial_key_characters():
    """redact_sensitive_data and sanitize_upstream_error strip secrets without leaking substrings."""
    secrets_list = [
        "sk-ant-api03-SuperSecretValue9999",
        "sk-proj-VerySecretOpenAI1234",
        "gsk_GroqSecretToken8888",
        "hf_HuggingFaceSecret7777",
    ]
    for sec in secrets_list:
        red = redact_sensitive_data(f"Failed calling {sec} with Bearer {sec}", extra_secrets=[sec])
        assert sec[:6] not in red
        assert sec[-4:] not in red
        assert "[REDACTED" in red

    raw_err = "Upstream 401 Authorization: Bearer sk-proj-LeakTest9999 at https://user:pass@host.example/v1"
    cleaned = sanitize_upstream_error(raw_err, known_secrets=["sk-proj-LeakTest9999"])
    assert "sk-proj" not in cleaned
    assert "9999" not in cleaned
    assert "user:pass" not in cleaned
