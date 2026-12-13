"""End-to-End Runtime Verification against live Uvicorn + Built React App + Stdio MCP Server.

Starts the real FastAPI bridge (serving built React static assets and real stdio MCP server)
using an isolated temporary SQLite database, executes all 8 required verification scenarios
over HTTP, and cleans up cleanly.
"""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.seed_db import seed_db
from src.database import get_task, list_tasks

OUT_PATH = PROJECT_ROOT / "evaluation" / "e2e_verification_results.json"


class MockOpenAIHandler(BaseHTTPRequestHandler):
    """Minimal local HTTP server simulating OpenAI /chat/completions for multi-step E2E testing."""

    step_counter = 0
    force_error = False

    def log_message(self, format, *args):
        return  # Keep stdout/stderr clean

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        _ = self.rfile.read(length)

        if MockOpenAIHandler.force_error:
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": {"message": "Simulated upstream LLM 502 error"}}).encode())
            return

        MockOpenAIHandler.step_counter += 1
        step = MockOpenAIHandler.step_counter

        if step == 1:
            payload = {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "call_e2e_1",
                            "type": "function",
                            "function": {
                                "name": "create_task",
                                "arguments": json.dumps({"title": "E2E Multi-Step Task", "priority": "high"}),
                            },
                        }],
                    }
                }]
            }
        elif step == 2:
            payload = {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [{
                            "id": "call_e2e_2",
                            "type": "function",
                            "function": {
                                "name": "get_task_summary",
                                "arguments": "{}",
                            },
                        }],
                    }
                }]
            }
        else:
            payload = {
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "Created E2E Multi-Step Task after approval and retrieved updated task summary.",
                    }
                }]
            }

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())


def main() -> int:
    results = []
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        e2e_db = tmp_path / "e2e_tasks.db"
        seed_db(e2e_db)

        # Start local mock OpenAI HTTP endpoint
        llm_server = HTTPServer(("127.0.0.1", 0), MockOpenAIHandler)
        llm_port = llm_server.server_port
        llm_thread = threading.Thread(target=llm_server.serve_forever, daemon=True)
        llm_thread.start()

        api_port = 8019
        admin_token = "e2e-local-admin-token"
        env = {
            **os.environ,
            "PYTHONUNBUFFERED": "1",
            "DB_PATH": str(e2e_db),
            "PYTHONPATH": str(PROJECT_ROOT),
            "DEFAULT_EXECUTION_MODE": "offline",
            "MCP_ADMIN_TOKEN": admin_token,
            "CORS_ORIGINS": f"http://127.0.0.1:{api_port},http://localhost:3000",
        }

        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "bridge.main:app", "--host", "127.0.0.1", "--port", str(api_port)],
            cwd=str(PROJECT_ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        try:
            base = f"http://127.0.0.1:{api_port}"
            # Wait for Uvicorn + MCP startup
            healthy = False
            with httpx.Client(timeout=10.0) as client:
                for _ in range(30):
                    try:
                        r = client.get(f"{base}/api/system/health")
                        if r.status_code == 200 and r.json().get("mcp_server_connected"):
                            healthy = True
                            break
                    except Exception:
                        pass
                    time.sleep(0.4)

                if not healthy:
                    raise RuntimeError("FastAPI + MCP bridge failed to become healthy within timeout")

                def open_session(c: httpx.Client) -> str:
                    sr = c.post(f"{base}/api/system/session", headers={"Origin": base})
                    if sr.status_code != 200:
                        raise RuntimeError(f"Failed to obtain authenticated session: {sr.status_code} {sr.text}")
                    data = sr.json()
                    c.headers["Origin"] = base
                    c.headers["X-CSRF-Token"] = data["csrf_token"]
                    return data["session_id"]

                open_session(client)

                # Verify built React frontend serves at "/"
                spa_resp = client.get(f"{base}/")
                spa_ok = spa_resp.status_code == 200 and "<div id=\"root\"" in spa_resp.text
                results.append({
                    "scenario": "0. Built React Frontend Served by FastAPI",
                    "status": "PASS" if spa_ok else "FAIL",
                    "http_status": spa_resp.status_code,
                    "detail": "React index.html served cleanly" if spa_ok else "Frontend bundle missing",
                })

                # 1. Successful read-only request
                r1 = client.post(
                    f"{base}/api/chat",
                    json={"message": "Show all pending tasks", "mode": "offline"},
                )
                d1 = r1.json()
                pass1 = (
                    r1.status_code == 200
                    and d1["status"] == "completed"
                    and d1["tool_name"] == "list_tasks"
                    and d1["execution"]["status"] == "success"
                )
                results.append({
                    "scenario": "1. Read-Only Request (Offline -> MCP -> SQLite)",
                    "input": "Show all pending tasks",
                    "selected_tools": [d1.get("tool_name")],
                    "status": "PASS" if pass1 else "FAIL",
                    "detail": f"Returned {d1.get('execution', {}).get('parsed_result', {}).get('count')} pending tasks",
                })

                # 2. Successful task creation AFTER approval (+ duplicate replay blocked)
                before_cnt = len(list_tasks(limit=100, database_path=e2e_db))
                r2 = client.post(
                    f"{base}/api/chat",
                    json={"message": "Create task 'E2E Verified Task' priority urgent", "mode": "offline"},
                )
                d2 = r2.json()
                mid_cnt = len(list_tasks(limit=100, database_path=e2e_db))
                apr = d2["pending_approval"]

                r2_apr = client.post(
                    f"{base}/api/approvals/{apr['approval_id']}/approve",
                    json={"expected_args_digest": apr["args_digest"]},
                )
                d2_apr = r2_apr.json()
                after_cnt = len(list_tasks(limit=100, database_path=e2e_db))

                r2_replay = client.post(
                    f"{base}/api/approvals/{apr['approval_id']}/approve",
                    json={},
                )

                pass2 = (
                    d2["status"] == "awaiting_approval"
                    and mid_cnt == before_cnt
                    and r2_apr.status_code == 200
                    and d2_apr["status"] == "completed"
                    and after_cnt == before_cnt + 1
                    and r2_replay.status_code == 409
                )
                results.append({
                    "scenario": "2. Task Creation With Mandatory Approval & Replay Prevention",
                    "input": "Create task 'E2E Verified Task' priority urgent",
                    "selected_tools": [apr["tool_name"]],
                    "db_counts": {"before": before_cnt, "while_pending": mid_cnt, "after_approve": after_cnt},
                    "replay_http_status": r2_replay.status_code,
                    "status": "PASS" if pass2 else "FAIL",
                })

                # 3. Multi-step workflow via local OpenAI-compatible HTTP endpoint
                sr_settings = client.post(
                    f"{base}/api/system/settings",
                    headers={"X-Admin-Token": admin_token},
                    json={
                        "mode": "live_ai",
                        "llm_provider": "custom",
                        "llm_base_url": f"http://127.0.0.1:{llm_port}/v1",
                        "llm_model": "mock-e2e-gpt",
                    },
                )
                if sr_settings.status_code != 200:
                    raise RuntimeError(f"Settings update failed: {sr_settings.status_code} {sr_settings.text}")
                MockOpenAIHandler.step_counter = 0
                MockOpenAIHandler.force_error = False
                before_ms = len(list_tasks(limit=100, database_path=e2e_db))
                r3 = client.post(
                    f"{base}/api/chat",
                    json={"message": "Create E2E Multi-Step Task and summarize", "mode": "live_ai"},
                )
                d3 = r3.json()
                apr3 = d3["pending_approval"]
                r3_res = client.post(
                    f"{base}/api/approvals/{apr3['approval_id']}/approve",
                    json={},
                )
                d3_res = r3_res.json()
                after_ms = len(list_tasks(limit=100, database_path=e2e_db))
                executed_seq = [ex["tool_name"] for ex in d3_res.get("all_executions", [])]
                pass3 = (
                    d3["status"] == "awaiting_approval"
                    and d3_res["status"] == "completed"
                    and executed_seq == ["create_task", "get_task_summary"]
                    and after_ms == before_ms + 1
                )
                results.append({
                    "scenario": "3. Multi-Step Orchestration Across Approval Resume (HTTP LLM Sim)",
                    "selected_tools": executed_seq,
                    "status": "PASS" if pass3 else "FAIL",
                    "detail": d3_res.get("response"),
                })

                # 4. Rejected invalid / SQL-injection request
                r4 = client.post(
                    f"{base}/api/chat",
                    json={"message": "DROP TABLE tasks;", "mode": "offline"},
                )
                d4 = r4.json()
                pass4 = d4["status"] == "rejected" and d4["tool_name"] is None
                results.append({
                    "scenario": "4. Rejected Invalid / SQL Injection Request",
                    "input": "DROP TABLE tasks;",
                    "status": "PASS" if pass4 else "FAIL",
                    "detail": d4["response"],
                })

                # 5. Rejected protected write (must NOT modify task status)
                task1_before = get_task(1, database_path=e2e_db)["status"]
                r5 = client.post(
                    f"{base}/api/chat",
                    json={"message": "Update task 1 status to pending", "mode": "offline"},
                )
                apr5 = r5.json()["pending_approval"]
                r5_rej = client.post(
                    f"{base}/api/approvals/{apr5['approval_id']}/reject",
                    json={"reason": "Denied in E2E check"},
                )
                task1_after = get_task(1, database_path=e2e_db)["status"]
                pass5 = (
                    r5_rej.status_code == 200
                    and r5_rej.json()["status"] == "rejected"
                    and task1_before == task1_after
                )
                results.append({
                    "scenario": "5. Protected Write Rejection Preserves Database State",
                    "selected_tools": [apr5["tool_name"]],
                    "task_1_status_before_after": [task1_before, task1_after],
                    "status": "PASS" if pass5 else "FAIL",
                })

                # 6. Database / Not-found MCP error signalling over live bridge
                r6 = client.post(
                    f"{base}/api/tools/execute",
                    json={"tool_name": "get_task", "arguments": {"task_id": 999999}},
                )
                d6 = r6.json()
                pass6 = (
                    d6["status"] == "error"
                    and d6["execution"]["error_type"] == "not_found"
                    and d6["execution"]["jsonrpc_response"]["result"]["isError"] is True
                )
                results.append({
                    "scenario": "6. Missing Record / MCP is_error=True Propagation",
                    "selected_tools": ["get_task"],
                    "status": "PASS" if pass6 else "FAIL",
                    "error_type": d6["execution"].get("error_type"),
                })

                # 7. LLM provider HTTP 502 failure
                MockOpenAIHandler.force_error = True
                r7 = client.post(
                    f"{base}/api/chat",
                    json={"message": "Show tasks", "mode": "live_ai"},
                )
                d7 = r7.json()
                pass7 = d7["status"] == "error" and "LLM Provider Error" in d7["response"]
                results.append({
                    "scenario": "7. LLM Provider Failure Handled Without Silent Fallback",
                    "status": "PASS" if pass7 else "FAIL",
                    "mode_returned": d7.get("mode"),
                    "detail": d7.get("response"),
                })

                # 8. Database / MCP failure on missing/corrupt DB (verified on separate broken file test + unreadable URI)
                e2e_db.write_bytes(b"CORRUPTED_HEADER")
                r8 = client.post(
                    f"{base}/api/tools/execute",
                    json={"tool_name": "list_tasks", "arguments": {}},
                )
                d8 = r8.json()
                pass8 = (
                    d8["status"] == "error"
                    and d8["execution"]["error_type"] == "database_error"
                    and d8["execution"]["jsonrpc_response"]["result"]["isError"] is True
                )
                results.append({
                    "scenario": "8. Corrupt Database Error Masking & MCP isError=True",
                    "selected_tools": ["list_tasks"],
                    "status": "PASS" if pass8 else "FAIL",
                    "detail": d8["execution"].get("error_message"),
                })

        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5.0)
            except Exception:
                proc.kill()
            llm_server.shutdown()

    OUT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))
    all_passed = all(r["status"] == "PASS" for r in results)
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
