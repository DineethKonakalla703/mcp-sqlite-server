"""Real browser E2E verification using Playwright + Chromium against live FastAPI & built React SPA."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import httpx
import pytest

from scripts.seed_db import seed_db
from src.database import list_tasks

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist" / "index.html"


def _find_chromium_executable() -> Optional[str]:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def _get_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.mark.skipif(not FRONTEND_DIST.exists(), reason="Built React frontend dist/index.html missing")
def test_browser_end_to_end_ui_and_mcp_workflows(tmp_path):
    """Drive the built React frontend in headless Chromium across all critical UI/MCP flows."""
    playwright_sync = pytest.importorskip("playwright.sync_api")

    db_file = tmp_path / "browser_e2e.db"
    seed_db(db_file)
    port = _get_free_port()
    base_url = f"http://127.0.0.1:{port}"
    admin_token = "browser-test-admin-token"

    env = {
        **os.environ,
        "PYTHONUNBUFFERED": "1",
        "DB_PATH": str(db_file),
        "PYTHONPATH": str(PROJECT_ROOT),
        "DEFAULT_EXECUTION_MODE": "offline",
        "MCP_ADMIN_TOKEN": admin_token,
        "ALLOW_DEMO_RESET": "false",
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

    try:
        ready = False
        with httpx.Client(timeout=5.0) as client:
            for _ in range(40):
                try:
                    r = client.get(f"{base_url}/api/system/health")
                    if r.status_code == 200 and r.json().get("mcp_server_connected"):
                        ready = True
                        break
                except Exception:
                    pass
                time.sleep(0.3)
        assert ready, "FastAPI + MCP bridge failed to become healthy for browser test"

        chrome_exe = _find_chromium_executable()
        launch_kwargs = {"headless": True, "args": ["--no-sandbox", "--disable-dev-shm-usage"]}
        if chrome_exe:
            launch_kwargs["executable_path"] = chrome_exe

        with playwright_sync.sync_playwright() as p:
            browser = p.chromium.launch(**launch_kwargs)
            context = browser.new_context()
            page = context.new_page()

            try:
                # 1. App loads & renders Overview with 8 discovered tools
                page.goto(base_url, wait_until="domcontentloaded", timeout=30000)
                page.get_by_text("MCP Playground").wait_for(timeout=15000)
                page.get_by_role("button", name="Tool Explorer").wait_for(timeout=15000)

                # 2. Navigate to Tool Explorer and verify all 8 tools + dynamic JSON schema forms
                page.get_by_role("button", name="Tool Explorer").click()
                for tool_name in (
                    "list_tasks",
                    "get_task",
                    "search_tasks",
                    "list_projects",
                    "get_project_tasks",
                    "create_task",
                    "update_task_status",
                    "get_task_summary",
                ):
                    page.get_by_role("button", name=tool_name).first.wait_for(timeout=5000)

                # 3. Inspect create_task renders required title input and priority/status selects
                page.get_by_role("button", name="create_task").first.click()
                page.locator("#param-create_task-title").wait_for(timeout=5000)
                priority_options = page.locator("#param-create_task-priority option").all_text_contents()
                for opt in ("low", "medium", "high", "urgent"):
                    assert opt in priority_options

                # Inspect update_task_status renders status enum select
                page.get_by_role("button", name="update_task_status").first.click()
                status_options = page.locator("#param-update_task_status-status option").all_text_contents()
                for opt in ("pending", "in_progress", "completed"):
                    assert opt in status_options

                # 4. Execute read tool get_task(1)
                page.get_by_role("button", name="get_task").first.click()
                page.locator("#param-get_task-task_id").fill("1")
                page.get_by_role("button", name="Execute Tool").click()
                page.get_by_text("Execution Result").wait_for(timeout=10000)

                # 5. Stage create_task -> verify SQLite unchanged before Approve -> Approve executes once
                before_count = len(list_tasks(limit=100, database_path=db_file))
                page.get_by_role("button", name="create_task").first.click()
                page.locator("#param-create_task-title").fill("Playwright Approved Task")
                page.locator("#param-create_task-priority").select_option("urgent")
                page.get_by_role("button", name="Execute Tool").click()
                page.get_by_text("Protected Write Confirmation Required").wait_for(timeout=10000)

                mid_count = len(list_tasks(limit=100, database_path=db_file))
                assert mid_count == before_count, "DB mutated before approval confirmation"

                page.get_by_role("button", name="Approve & Execute Write").click()
                page.get_by_text("Execution Result").wait_for(timeout=10000)
                after_count = len(list_tasks(limit=100, database_path=db_file))
                assert after_count == before_count + 1

                # 6. Stage another create_task -> Reject -> verify DB unchanged
                page.get_by_role("button", name="create_task").first.click()
                page.locator("#param-create_task-title").fill("Playwright Rejected Task")
                page.get_by_role("button", name="Execute Tool").click()
                page.get_by_text("Protected Write Confirmation Required").wait_for(timeout=10000)
                page.get_by_role("button", name="Reject").click()
                page.get_by_text("No database changes were made").wait_for(timeout=10000)
                assert len(list_tasks(limit=100, database_path=db_file)) == after_count

                # 7. Chat view sends natural-language request and shows result
                page.get_by_role("button", name="AI Chat").click()
                page.get_by_placeholder("Type natural-language instruction").fill("Show pending tasks")
                page.get_by_role("button", name="Send").click()
                page.get_by_text("list_tasks").first.wait_for(timeout=10000)

                # 8. Settings & Database Explorer require MCP_ADMIN_TOKEN before exposing data
                page.get_by_role("button", name="Database Explorer").click()
                page.get_by_text("Protected Database Explorer").wait_for(timeout=5000)

                page.get_by_role("button", name="Settings").click()
                page.get_by_text("Locked (ALLOW_DEMO_RESET=false default)").wait_for(timeout=5000)
                page.get_by_role("button", name="Save Configuration").click()
                page.get_by_text("Admin token (MCP_ADMIN_TOKEN) is required").wait_for(timeout=5000)

                # Unlock Settings with valid MCP_ADMIN_TOKEN and verify Database Explorer works
                page.get_by_placeholder("Paste MCP_ADMIN_TOKEN").fill(admin_token)
                page.get_by_role("button", name="Unlock Settings").click()
                page.get_by_text("Disabled (ALLOW_DEMO_RESET=false)").wait_for(timeout=10000)
                page.get_by_role("button", name="Database Explorer").click()
                page.get_by_text("Provision staging Kubernetes cluster").wait_for(timeout=10000)
            finally:
                browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except Exception:
            proc.kill()
