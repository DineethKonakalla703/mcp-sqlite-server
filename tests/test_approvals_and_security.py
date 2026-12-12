"""Comprehensive tests for Mandatory Write Approval Gate and Strict Pydantic Validation."""

import asyncio
from pathlib import Path
import pytest
from httpx import ASGITransport, AsyncClient

from bridge.agent.orchestrator import orchestrator
from bridge.approvals import ApprovalManager
from bridge.main import app
from bridge.mcp_client import MCPClientManager
import bridge.mcp_client as mcp_client_mod
import bridge.routes.database as db_route
import bridge.routes.system as sys_route
from scripts.seed_db import seed_db
from src.database import list_tasks
from src.models import TaskCreateInput, TaskFilterInput, TaskStatusUpdateInput
from pydantic import ValidationError as PydanticValidationError


@pytest.fixture
async def approval_bridge(tmp_path: Path, monkeypatch):
    test_db = tmp_path / "approval_test.db"
    seed_db(test_db)

    monkeypatch.setattr(db_route, "DB_PATH", test_db)
    monkeypatch.setattr(sys_route, "DB_PATH", test_db)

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
            TaskFilterInput(limit=True)  # bool is subclass of int in Python; must fail

        with pytest.raises(PydanticValidationError):
            TaskStatusUpdateInput(task_id=True, status="completed")

        with pytest.raises(PydanticValidationError):
            TaskCreateInput(title="   ", priority="high")

        with pytest.raises(PydanticValidationError):
            TaskCreateInput(title="Valid", priority="critical")


class TestWriteConfirmationEnforcement:
    """Verify server-side confirmation prevents premature writes, replays, and bypasses."""

    @pytest.mark.asyncio
    async def test_manual_api_cannot_bypass_confirmation(self, approval_bridge):
        """Calling /api/tools/execute with create_task must stage approval and NOT write to DB."""
        test_db, _ = approval_bridge
        before_count = len(list_tasks(limit=100, database_path=test_db))

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.post(
                "/api/tools/execute",
                json={
                    "tool_name": "create_task",
                    "arguments": {"title": "Gated Task", "priority": "high"},
                    "session_id": "sess_manual_1",
                },
            )
            assert res.status_code == 200
            data = res.json()
            assert data["status"] == "awaiting_approval"
            approval = data["pending_approval"]
            assert approval["tool_name"] == "create_task"
            assert approval["session_id"] == "sess_manual_1"

            # Verify ZERO DB mutation occurred before approval
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count

            # Wrong session_id must fail with 403 Forbidden
            wrong_sess = await client.post(
                f"/api/approvals/{approval['approval_id']}/approve",
                json={"session_id": "sess_attacker"},
            )
            assert wrong_sess.status_code == 403
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count

            # Tampered digest must fail with 400
            bad_digest = await client.post(
                f"/api/approvals/{approval['approval_id']}/approve",
                json={"session_id": "sess_manual_1", "expected_args_digest": "0" * 64},
            )
            assert bad_digest.status_code == 400
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count

            # Valid session + matching digest approves and writes ONCE
            ok = await client.post(
                f"/api/approvals/{approval['approval_id']}/approve",
                json={
                    "session_id": "sess_manual_1",
                    "expected_args_digest": approval["args_digest"],
                },
            )
            assert ok.status_code == 200
            ok_data = ok.json()
            assert ok_data["status"] == "completed"
            assert ok_data["execution"]["status"] == "success"
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count + 1

            # Replay attempt must return 409 Conflict without creating a duplicate task
            replay = await client.post(
                f"/api/approvals/{approval['approval_id']}/approve",
                json={"session_id": "sess_manual_1"},
            )
            assert replay.status_code == 409
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count + 1

    @pytest.mark.asyncio
    async def test_concurrent_duplicate_approvals_execute_only_once(self, approval_bridge):
        """Concurrent identical approve calls must allow only one execution."""
        test_db, _ = approval_bridge
        before_count = len(list_tasks(limit=100, database_path=test_db))

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.post(
                "/api/chat",
                json={
                    "message": "Create task 'Concurrent Approval Check' priority urgent",
                    "mode": "offline",
                    "session_id": "sess_conc",
                },
            )
            assert res.status_code == 200
            approval_id = res.json()["pending_approval"]["approval_id"]

            r1, r2 = await asyncio.gather(
                client.post(f"/api/approvals/{approval_id}/approve", json={"session_id": "sess_conc"}),
                client.post(f"/api/approvals/{approval_id}/approve", json={"session_id": "sess_conc"}),
            )
            statuses = sorted([r1.status_code, r2.status_code])
            assert statuses == [200, 409]
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count + 1

    @pytest.mark.asyncio
    async def test_rejection_and_expiration_prevent_execution(self, approval_bridge):
        """Rejected and expired approvals must never modify SQLite."""
        test_db, fresh_approvals = approval_bridge
        before_count = len(list_tasks(limit=100, database_path=test_db))

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Rejection on update_task_status
            chat_upd = await client.post(
                "/api/chat",
                json={
                    "message": "Update task 1 status to completed",
                    "mode": "offline",
                    "session_id": "sess_rej",
                },
            )
            assert chat_upd.status_code == 200
            apr_id = chat_upd.json()["pending_approval"]["approval_id"]

            rej_resp = await client.post(
                f"/api/approvals/{apr_id}/reject",
                json={"session_id": "sess_rej", "reason": "Not ready yet"},
            )
            assert rej_resp.status_code == 200
            assert rej_resp.json()["status"] == "rejected"

            # Approving after rejection returns 409
            after_rej = await client.post(
                f"/api/approvals/{apr_id}/approve",
                json={"session_id": "sess_rej"},
            )
            assert after_rej.status_code == 409

            # 2. Expiration enforcement
            exp_rec = await fresh_approvals.create_pending(
                session_id="sess_exp",
                tool_name="create_task",
                arguments={"title": "Expired Task", "priority": "low"},
                mode="offline",
                user_request="Create task Expired Task",
                intent="MUTATE_CREATE_TASK",
                ttl_seconds=-1.0,
            )
            exp_resp = await client.post(
                f"/api/approvals/{exp_rec.approval_id}/approve",
                json={"session_id": "sess_exp"},
            )
            assert exp_resp.status_code == 410
            assert len(list_tasks(limit=100, database_path=test_db)) == before_count
