"""Comprehensive tests for Mandatory Write Approval Gate, Session Auth, and Strict Pydantic Validation."""

import asyncio
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError as PydanticValidationError

import bridge.config as bridge_config
from bridge.agent.orchestrator import orchestrator
from bridge.approvals import ApprovalManager
from bridge.main import app
from bridge.mcp_client import MCPClientManager
import bridge.mcp_client as mcp_client_mod
import bridge.routes.database as db_route
from scripts.seed_db import seed_db
from src.database import list_tasks
from src.models import TaskCreateInput, TaskFilterInput, TaskStatusUpdateInput


@pytest.fixture
async def approval_bridge(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "approval_test.db"
    seed_db(test_db)

    monkeypatch.setattr(db_route, "DB_PATH", test_db)
    monkeypatch.setattr(bridge_config, "DB_PATH", test_db)

    manager = MCPClientManager(db_path=test_db)
    await manager.start()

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

    orchestrator.update_settings(mode="offline")

    try:
        yield test_db, fresh_approvals
    finally:
        await manager.stop()


class TestPydanticStrictModels:
    """Verify Pydantic v2 input models reject bad types, bools, extra fields, and bad enums."""

    def test_reject_extra_fields_and_booleans(self):
        with pytest.raises(PydanticValidationError):
            TaskCreateInput(title="Valid", unexpected_field="malicious")

        with pytest.raises(PydanticValidationError):
            TaskFilterInput(limit=True)

        with pytest.raises(PydanticValidationError):
            TaskStatusUpdateInput(task_id=True, status="completed")

        with pytest.raises(PydanticValidationError):
            TaskCreateInput(title="   ", priority="high")

        with pytest.raises(PydanticValidationError):
            TaskCreateInput(title="Valid", priority="critical")


class TestWriteConfirmationEnforcement:
    """Verify server-signed session binding, CSRF protection, replay defense, and write confirmation."""

    @pytest.mark.asyncio
    async def test_manual_api_cannot_bypass_confirmation_or_cross_session_approve(self, approval_bridge):
        """Calling /api/tools/execute with create_task requires signed session + approval and isolates sessions."""
        test_db, _ = approval_bridge
        before_count = len(list_tasks(limit=100, database_path=test_db))

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client_a, \
                   AsyncClient(transport=transport, base_url="http://test") as client_b:

            # Unauthenticated request rejected cleanly
            unauth = await client_a.post(
                "/api/tools/execute",
                json={"tool_name": "create_task", "arguments": {"title": "No Auth"}},
            )
            assert unauth.status_code == 401

            # Establish Session A and Session B with separate HttpOnly cookies
            sess_a = await client_a.post("/api/system/session")
            csrf_a = {"X-CSRF-Token": sess_a.json()["csrf_token"]}
            sess_b = await client_b.post("/api/system/session")
            csrf_b = {"X-CSRF-Token": sess_b.json()["csrf_token"]}

            # Missing CSRF header rejected even with valid cookie
            no_csrf = await client_a.post(
                "/api/tools/execute",
                json={"tool_name": "create_task", "arguments": {"title": "No CSRF"}},
            )
            assert no_csrf.status_code == 403

            # Disallowed Origin rejected
            bad_origin = await client_a.post(
                "/api/tools/execute",
                headers={**csrf_a, "Origin": "https://attacker.example"},
                json={"tool_name": "create_task", "arguments": {"title": "Bad Origin"}},
            )
            assert bad_origin.status_code == 403

            # Stage protected write under Session A
            res = await client_a.post(
                "/api/tools/execute",
                headers=csrf_a,
                json={"tool_name": "create_task", "arguments": {"title": "Gated Task", "priority": "high"}},
            )
            assert res.status_code == 200
            data = res.json()
            assert data["status"] == "awaiting_approval"
            approval = data["pending_approval"]
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count

            # Cross-session isolation: Session B CANNOT see Session A's approval_id in /api/approvals
            list_b = await client_b.get("/api/approvals")
            assert list_b.status_code == 200
            assert list_b.json()["count"] == 0

            # Cross-session approval attack MUST fail with 403 Forbidden
            cross_approve = await client_b.post(
                f"/api/approvals/{approval['approval_id']}/approve",
                headers=csrf_b,
                json={},
            )
            assert cross_approve.status_code == 403
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count

            # Tampered digest fails with 400
            bad_digest = await client_a.post(
                f"/api/approvals/{approval['approval_id']}/approve",
                headers=csrf_a,
                json={"expected_args_digest": "0" * 64},
            )
            assert bad_digest.status_code == 400

            # Session A approves with matching digest -> creates task ONCE
            ok = await client_a.post(
                f"/api/approvals/{approval['approval_id']}/approve",
                headers=csrf_a,
                json={"expected_args_digest": approval["args_digest"]},
            )
            assert ok.status_code == 200
            assert ok.json()["status"] == "completed"
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count + 1

            # Replay attempt returns 409 Conflict
            replay = await client_a.post(
                f"/api/approvals/{approval['approval_id']}/approve",
                headers=csrf_a,
                json={},
            )
            assert replay.status_code == 409
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count + 1

    @pytest.mark.asyncio
    async def test_concurrent_duplicate_approvals_execute_only_once(self, approval_bridge):
        """Concurrent identical approve calls allow only one execution."""
        test_db, _ = approval_bridge
        before_count = len(list_tasks(limit=100, database_path=test_db))

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            sess = await client.post("/api/system/session")
            csrf = {"X-CSRF-Token": sess.json()["csrf_token"]}

            res = await client.post(
                "/api/chat",
                headers=csrf,
                json={"message": "Create task 'Concurrent Approval Check' priority urgent", "mode": "offline"},
            )
            assert res.status_code == 200
            approval_id = res.json()["pending_approval"]["approval_id"]

            r1, r2 = await asyncio.gather(
                client.post(f"/api/approvals/{approval_id}/approve", headers=csrf, json={}),
                client.post(f"/api/approvals/{approval_id}/approve", headers=csrf, json={}),
            )
            assert sorted([r1.status_code, r2.status_code]) == [200, 409]
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count + 1

    @pytest.mark.asyncio
    async def test_rejection_and_expiration_prevent_execution(self, approval_bridge):
        """Rejected and expired approvals never modify SQLite."""
        test_db, fresh_approvals = approval_bridge
        before_count = len(list_tasks(limit=100, database_path=test_db))

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            sess = await client.post("/api/system/session")
            sess_id = sess.json()["session_id"]
            csrf = {"X-CSRF-Token": sess.json()["csrf_token"]}

            chat_upd = await client.post(
                "/api/chat",
                headers=csrf,
                json={"message": "Update task 1 status to completed", "mode": "offline"},
            )
            assert chat_upd.status_code == 200
            apr_id = chat_upd.json()["pending_approval"]["approval_id"]

            rej_resp = await client.post(
                f"/api/approvals/{apr_id}/reject",
                headers=csrf,
                json={"reason": "Not ready yet"},
            )
            assert rej_resp.status_code == 200
            assert rej_resp.json()["status"] == "rejected"

            after_rej = await client.post(
                f"/api/approvals/{apr_id}/approve",
                headers=csrf,
                json={},
            )
            assert after_rej.status_code == 409

            exp_rec = await fresh_approvals.create_pending(
                session_id=sess_id,
                tool_name="create_task",
                arguments={"title": "Expired Task", "priority": "low"},
                mode="offline",
                user_request="Create task Expired Task",
                intent="MUTATE_CREATE_TASK",
                ttl_seconds=-1.0,
            )
            exp_resp = await client.post(
                f"/api/approvals/{exp_rec.approval_id}/approve",
                headers=csrf,
                json={},
            )
            assert exp_resp.status_code == 410
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count
