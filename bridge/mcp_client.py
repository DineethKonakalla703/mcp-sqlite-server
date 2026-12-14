"""Official Python MCP Client Manager with single-owner stdio session lifecycle."""

import asyncio
import copy
import json
import logging
import os
import sys
import time
import uuid
from contextlib import AsyncExitStack
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from bridge.approvals import MUTATION_TOOLS
from bridge.config import (
    DB_PATH,
    EXECUTION_HISTORY_LIMIT,
    MCP_INIT_TIMEOUT_SECONDS,
    MCP_PING_TIMEOUT_SECONDS,
    MCP_PYTHON_EXE,
    MCP_SERVER_SCRIPT,
    MCP_TOOL_TIMEOUT_SECONDS,
    PROJECT_ROOT,
)
from bridge.security import redact_sensitive_data

logger = logging.getLogger("mcp_bridge.client")

# Only pass runtime OS variables needed by Python/SQLite; exclude LLM/admin/session secrets
ALLOWED_CHILD_ENV_VARS = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
    "LANG",
    "LC_ALL",
    "PYTHONIOENCODING",
    "VIRTUAL_ENV",
    "PYTEST_CURRENT_TEST",
)


def build_mcp_subprocess_env(db_path: Path) -> Dict[str, str]:
    """Construct a minimal allowlisted environment for the MCP stdio child process."""
    child_env: Dict[str, str] = {}
    for var in ALLOWED_CHILD_ENV_VARS:
        val = os.environ.get(var)
        if val is not None:
            child_env[var] = val

    child_env["PYTHONUNBUFFERED"] = "1"
    child_env["DB_PATH"] = str(db_path)
    child_env["PYTHONPATH"] = str(PROJECT_ROOT)
    child_env["LOG_LEVEL"] = os.getenv("LOG_LEVEL", "INFO")
    return child_env


def extract_tool_definition(tool_obj: Any) -> Dict[str, Any]:
    """Extract and validate MCP tool schema reliably across MCP SDK v1 (inputSchema) and v2 (input_schema)."""
    name = getattr(tool_obj, "name", None)
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Discovered MCP tool is missing a valid 'name'.")

    description = getattr(tool_obj, "description", None) or ""
    raw_schema = getattr(tool_obj, "input_schema", None)
    if raw_schema is None:
        raw_schema = getattr(tool_obj, "inputSchema", None)

    if not isinstance(raw_schema, dict):
        raise ValueError(
            f"Discovered MCP tool '{name}' returned missing or malformed input schema (expected dict)."
        )

    schema_copy = copy.deepcopy(raw_schema)
    if schema_copy.get("type") != "object" or not isinstance(schema_copy.get("properties"), dict):
        raise ValueError(
            f"Discovered MCP tool '{name}' has invalid JSON schema: must declare type='object' and dict 'properties'."
        )

    return {
        "name": name,
        "description": description,
        "inputSchema": schema_copy,
    }


class MCPExecutionRecord:
    """Detailed telemetry record for an MCP tool invocation."""

    def __init__(
        self,
        execution_id: str,
        request_id: int,
        tool_name: str,
        arguments: Dict[str, Any],
        user_request: str = "",
        intent: str = "",
        mode: str = "manual",
        session_id: Optional[str] = None,
    ):
        self.execution_id = execution_id
        self.request_id = request_id
        self.tool_name = tool_name
        self.arguments = redact_sensitive_data(copy.deepcopy(arguments))
        self.user_request = redact_sensitive_data(user_request)
        self.intent = intent
        self.mode = mode  # "manual", "offline", "live_ai"
        self.session_id = session_id
        self.timestamp = datetime.now(timezone.utc).isoformat()
        self.start_time: float = 0.0
        self.end_time: float = 0.0
        self.duration_ms: float = 0.0
        self.jsonrpc_request: Dict[str, Any] = {}
        self.jsonrpc_response: Dict[str, Any] = {}
        self.parsed_result: Any = None
        self.status: str = "pending"  # "success", "error", "pending"
        self.error_type: Optional[str] = None
        self.error_message: Optional[str] = None
        self.steps: List[Dict[str, Any]] = []

    def add_step(self, step_name: str, description: str, data: Any = None) -> None:
        """Append an observable execution event to this trace."""
        self.steps.append(
            {
                "step": len(self.steps) + 1,
                "name": step_name,
                "description": redact_sensitive_data(description),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "data": redact_sensitive_data(data),
            }
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "execution_id": self.execution_id,
            "request_id": self.request_id,
            "tool_name": self.tool_name,
            "arguments": self.arguments,
            "user_request": self.user_request,
            "intent": self.intent,
            "mode": self.mode,
            "timestamp": self.timestamp,
            "duration_ms": round(self.duration_ms, 2),
            "status": self.status,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "jsonrpc_request": self.jsonrpc_request,
            "jsonrpc_response": self.jsonrpc_response,
            "parsed_result": self.parsed_result,
            "steps": self.steps,
        }


class MCPClientManager:
    """Manages a single-owner background task for stdio MCP subprocess lifecycle and RPC calls."""

    def __init__(
        self,
        db_path: Optional[Path] = None,
        init_timeout: float = MCP_INIT_TIMEOUT_SECONDS,
        tool_timeout: float = MCP_TOOL_TIMEOUT_SECONDS,
        ping_timeout: float = MCP_PING_TIMEOUT_SECONDS,
        max_reconnect_attempts: int = 2,
    ):
        self.db_path = db_path or DB_PATH
        self.init_timeout = init_timeout
        self.tool_timeout = tool_timeout
        self.ping_timeout = ping_timeout
        self.max_reconnect_attempts = max_reconnect_attempts
        self.session: Optional[ClientSession] = None
        self._exit_stack: Optional[AsyncExitStack] = None
        self._owner_task: Optional[asyncio.Task] = None
        self._owner_loop: Optional[asyncio.AbstractEventLoop] = None
        self._cmd_queue: Optional[asyncio.Queue] = None
        self._request_counter = 100
        self._executions: List[MCPExecutionRecord] = []
        self._start_timestamp = 0.0
        self._is_ready = False
        self._discovered_tools: List[Dict[str, Any]] = []
        self._last_connection_error: Optional[str] = None
        self._reconnect_count = 0

    @property
    def is_connected(self) -> bool:
        return self._is_ready and self.session is not None

    @property
    def server_pid(self) -> Optional[int]:
        """Return server PID only if exposed through a supported SDK interface."""
        return None

    @property
    def server_pid_status(self) -> str:
        if not self.is_connected:
            return "disconnected"
        return "unavailable (hidden by MCP SDK stdio_client)"

    @property
    def last_connection_error(self) -> Optional[str]:
        return self._last_connection_error

    @property
    def reconnect_count(self) -> int:
        return self._reconnect_count

    @property
    def owner_task(self) -> Optional[asyncio.Task]:
        return self._owner_task

    @property
    def uptime_seconds(self) -> float:
        if not self._start_timestamp or not self.is_connected:
            return 0.0
        return round(time.time() - self._start_timestamp, 1)

    def _ensure_owner_running(self) -> None:
        """Start the single session-owning background task on the active running event loop."""
        loop = asyncio.get_running_loop()
        if (
            self._owner_task is not None
            and not self._owner_task.done()
            and self._owner_loop is loop
            and self._cmd_queue is not None
        ):
            return

        # Reset stale loop references safely (fresh queue bound to current loop)
        self._cmd_queue = asyncio.Queue()
        self._owner_loop = loop
        self._owner_task = loop.create_task(
            self._session_owner_loop(),
            name="mcp-stdio-session-owner",
        )

    async def _submit_command(
        self,
        op: str,
        payload: Any = None,
        wait_timeout: Optional[float] = None,
    ) -> Any:
        """Submit a serialized command to the single MCP session-owning task."""
        self._ensure_owner_running()
        assert self._cmd_queue is not None
        assert self._owner_loop is not None

        fut: asyncio.Future = self._owner_loop.create_future()
        await self._cmd_queue.put((op, payload, fut))
        if wait_timeout is not None:
            async with asyncio.timeout(wait_timeout):
                return await fut
        return await fut

    async def _cleanup_dead_session_in_owner(
        self,
        reason: str,
        clear_error: bool = False,
    ) -> None:
        """Close the stdio transport/session strictly inside the owning background task."""
        self._is_ready = False
        self._last_connection_error = None if clear_error else reason
        self._start_timestamp = 0.0
        self.session = None
        stack = self._exit_stack
        self._exit_stack = None
        if stack is not None:
            try:
                async with asyncio.timeout(5.0):
                    await stack.aclose()
            except Exception as exc:
                logger.warning(f"Cleanup after MCP session termination raised: {exc}")

    async def _start_in_owner(self) -> None:
        """Enter stdio_client and ClientSession exclusively inside the owning task."""
        if self._is_ready and self.session is not None:
            return

        logger.info("Starting stdio MCP client manager in dedicated owner task...")
        exit_stack = AsyncExitStack()
        try:
            env = build_mcp_subprocess_env(self.db_path)
            server_params = StdioServerParameters(
                command=MCP_PYTHON_EXE,
                args=[str(MCP_SERVER_SCRIPT)],
                env=env,
                cwd=str(PROJECT_ROOT),
            )

            async with asyncio.timeout(self.init_timeout):
                read_stream, write_stream = await exit_stack.enter_async_context(
                    stdio_client(server_params, errlog=sys.stderr)
                )
                session = await exit_stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
                init_result = await session.initialize()
                logger.info(f"MCP Session initialized: {init_result}")

                tools_result = await session.list_tools()
                self._discovered_tools = [
                    extract_tool_definition(t) for t in tools_result.tools
                ]

            self._exit_stack = exit_stack
            self.session = session
            self._start_timestamp = time.time()
            self._is_ready = True
            self._last_connection_error = None
            logger.info(
                f"MCP Client ready. Discovered {len(self._discovered_tools)} tools."
            )
        except Exception as exc:
            self._last_connection_error = str(exc) or type(exc).__name__
            self._is_ready = False
            self.session = None
            self._start_timestamp = 0.0
            try:
                async with asyncio.timeout(5.0):
                    await exit_stack.aclose()
            except Exception:
                pass
            logger.error(f"Failed to start/initialize MCP session: {exc}")
            raise RuntimeError(f"MCP server connection failed: {exc}") from exc

    async def _ensure_connected_in_owner(self, force_restart: bool = False) -> None:
        """Bounded serialized startup/reconnection executed strictly inside the owner task."""
        if not force_restart and self.is_connected:
            return

        is_recovery = (
            force_restart
            or self._last_connection_error is not None
            or self._exit_stack is not None
        )
        last_exc: Optional[Exception] = None

        for attempt in range(1, self.max_reconnect_attempts + 1):
            try:
                if self._exit_stack is not None or self.session is not None:
                    await self._cleanup_dead_session_in_owner(
                        self._last_connection_error or "Reconnecting dead session"
                    )
                await self._start_in_owner()
                if is_recovery or attempt > 1:
                    self._reconnect_count += 1
                return
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    f"MCP reconnect attempt {attempt}/{self.max_reconnect_attempts} failed: {exc}"
                )
                if attempt < self.max_reconnect_attempts:
                    await asyncio.sleep(0.1)

        raise RuntimeError(
            f"MCP server connection failed after {self.max_reconnect_attempts} attempt(s): {last_exc}"
        )

    async def _check_health_in_owner(self) -> bool:
        """Actively ping the stdio MCP child inside the owner task."""
        if not self._is_ready or self.session is None:
            return False
        try:
            async with asyncio.timeout(self.ping_timeout):
                await self.session.send_ping()
            return True
        except Exception as exc:
            logger.error(f"MCP server health ping failed: {exc}")
            await self._cleanup_dead_session_in_owner(f"MCP subprocess disconnected: {exc}")
            return False

    async def _list_tools_in_owner(self) -> List[Dict[str, Any]]:
        """Discover all MCP tools dynamically; recover once in-owner if subprocess exited."""
        await self._ensure_connected_in_owner(force_restart=False)
        assert self.session is not None
        try:
            async with asyncio.timeout(self.tool_timeout):
                tools_result = await self.session.list_tools()
            self._discovered_tools = [
                extract_tool_definition(t) for t in tools_result.tools
            ]
            return copy.deepcopy(self._discovered_tools)
        except ValueError:
            raise
        except Exception as exc:
            logger.error(f"Error refreshing tools from MCP server: {exc}")
            await self._cleanup_dead_session_in_owner(f"list_tools connection error: {exc}")

        await self._ensure_connected_in_owner(force_restart=True)
        return copy.deepcopy(self._discovered_tools)

    async def _call_tool_in_owner(self, payload: Dict[str, Any]) -> MCPExecutionRecord:
        """Execute a tool inside the owner task, never auto-retrying uncertain mutations."""
        record: MCPExecutionRecord = payload["record"]
        tool_name: str = payload["tool_name"]
        arguments: Dict[str, Any] = payload["arguments"]
        effective_timeout: float = payload["effective_timeout"]
        dispatched = False

        try:
            await self._ensure_connected_in_owner(force_restart=False)
            assert self.session is not None
            dispatched = True
            async with asyncio.timeout(effective_timeout):
                result = await self.session.call_tool(tool_name, arguments)

            record.end_time = time.perf_counter()
            record.duration_ms = (record.end_time - record.start_time) * 1000.0

            raw_text = ""
            if getattr(result, "content", None):
                raw_text = "\n".join(
                    getattr(item, "text", str(item)) for item in result.content
                )

            try:
                parsed_data: Any = json.loads(raw_text) if raw_text else {}
            except Exception:
                parsed_data = raw_text

            sdk_is_error = bool(getattr(result, "is_error", False))
            app_is_error = (
                isinstance(parsed_data, dict) and parsed_data.get("success") is False
            )
            is_error = sdk_is_error or app_is_error

            jsonrpc_resp = {
                "jsonrpc": "2.0",
                "id": record.request_id,
                "result": {
                    "content": [{"type": "text", "text": raw_text}],
                    "isError": is_error,
                },
            }
            record.jsonrpc_response = redact_sensitive_data(jsonrpc_resp)
            record.parsed_result = redact_sensitive_data(parsed_data)

            if is_error:
                record.status = "error"
                if isinstance(parsed_data, dict):
                    record.error_type = parsed_data.get("error_type", "tool_error")
                    record.error_message = parsed_data.get("error") or raw_text
                else:
                    record.error_type = "protocol_validation_error"
                    record.error_message = raw_text or "MCP tool returned is_error=True"
                record.add_step(
                    "MCP Server Error Response",
                    f"Server signalled error ({record.error_type}): {record.error_message}",
                    record.jsonrpc_response,
                )
            else:
                record.status = "success"
                record.add_step(
                    "MCP Server Execution & Response",
                    f"Tool '{tool_name}' executed in {round(record.duration_ms, 2)}ms",
                    record.jsonrpc_response,
                )

        except TimeoutError:
            record.end_time = time.perf_counter()
            record.duration_ms = (record.end_time - record.start_time) * 1000.0
            record.status = "error"
            record.error_type = "timeout_error"
            record.error_message = (
                f"Tool '{tool_name}' timed out after {effective_timeout}s. "
                "Execution outcome is uncertain; not automatically retried."
            )
            record.jsonrpc_response = {
                "jsonrpc": "2.0",
                "id": record.request_id,
                "error": {"code": -32001, "message": record.error_message},
            }
            record.add_step("Execution Timeout", record.error_message, record.jsonrpc_response)
            logger.error(record.error_message)
            await self._cleanup_dead_session_in_owner(record.error_message)

        except Exception as exc:
            record.end_time = time.perf_counter()
            record.duration_ms = (record.end_time - record.start_time) * 1000.0
            record.status = "error"
            record.error_type = "connection_or_protocol_error"
            note = (
                " Execution outcome uncertain; not automatically retried."
                if dispatched and tool_name in MUTATION_TOOLS
                else ""
            )
            record.error_message = f"{exc}{note}"
            record.jsonrpc_response = {
                "jsonrpc": "2.0",
                "id": record.request_id,
                "error": {"code": -32603, "message": record.error_message},
            }
            record.add_step(
                "Protocol Exception",
                f"Exception communicating with MCP Server: {record.error_message}",
                {"error": record.error_message},
            )
            logger.error(f"Error calling MCP tool {tool_name}: {record.error_message}")
            if dispatched:
                await self._cleanup_dead_session_in_owner(f"MCP transport failure: {exc}")

        self._record_execution(record)
        return record

    async def _session_owner_loop(self) -> None:
        """Dedicated long-lived task that owns all AsyncExitStack / AnyIO MCP operations."""
        assert self._cmd_queue is not None
        try:
            while True:
                op, payload, fut = await self._cmd_queue.get()
                try:
                    if op == "STOP":
                        await self._cleanup_dead_session_in_owner(
                            "Stopped cleanly", clear_error=True
                        )
                        if not fut.done():
                            fut.set_result(None)
                        self._cmd_queue.task_done()
                        break

                    if fut.cancelled() or fut.done():
                        logger.info(f"Skipping cancelled MCP command '{op}' before execution.")
                        self._cmd_queue.task_done()
                        continue

                    if op == "START":
                        force = bool(payload)
                        try:
                            await self._ensure_connected_in_owner(force_restart=force)
                            if not fut.done():
                                fut.set_result(None)
                        except Exception as exc:
                            if not fut.done():
                                fut.set_exception(exc)
                            # Avoid leaving an idle orphaned task if initial connection failed
                            if self._exit_stack is None and not self._is_ready and self._cmd_queue.empty():
                                self._cmd_queue.task_done()
                                break
                        self._cmd_queue.task_done()
                        continue

                    if op == "CHECK_HEALTH":
                        res = await self._check_health_in_owner()
                        if not fut.done():
                            fut.set_result(res)
                        self._cmd_queue.task_done()
                        continue

                    if op == "LIST_TOOLS":
                        try:
                            tools = await self._list_tools_in_owner()
                            if not fut.done():
                                fut.set_result(tools)
                        except Exception as exc:
                            if not fut.done():
                                fut.set_exception(exc)
                        self._cmd_queue.task_done()
                        continue

                    if op == "CALL_TOOL":
                        rec = await self._call_tool_in_owner(payload)
                        if not fut.done():
                            fut.set_result(rec)
                        # Clean exit if injected unit-test fake_session failed with no real stack
                        if self._exit_stack is None and not self._is_ready and self._cmd_queue.empty():
                            self._cmd_queue.task_done()
                            break
                        self._cmd_queue.task_done()
                        continue

                    if not fut.done():
                        fut.set_exception(ValueError(f"Unknown MCP owner op '{op}'"))
                    self._cmd_queue.task_done()

                except Exception as exc:
                    if not fut.done():
                        fut.set_exception(exc)
                    try:
                        self._cmd_queue.task_done()
                    except ValueError:
                        pass
        finally:
            while not self._cmd_queue.empty():
                try:
                    _, _, leftover_fut = self._cmd_queue.get_nowait()
                    if not leftover_fut.done():
                        leftover_fut.set_exception(RuntimeError("MCP session owner shut down."))
                    self._cmd_queue.task_done()
                except Exception:
                    break
            if self._exit_stack is not None or self.session is not None:
                await self._cleanup_dead_session_in_owner("Owner loop exited")

    async def start(self) -> None:
        """Spawn the MCP server child process inside the dedicated owner task."""
        await self._submit_command("START", payload=False)

    async def ensure_connected(self, force_restart: bool = False) -> None:
        """Ensure an active MCP session via the serialized owner task."""
        if not force_restart and self.is_connected:
            return
        await self._submit_command("START", payload=force_restart)

    async def check_health(self) -> bool:
        """Actively probe the MCP child session via the owning task."""
        if not self._is_ready or self.session is None:
            return False
        if self._owner_task is None or self._owner_task.done():
            # Support mocked unit tests that assign .session without launching the owner loop
            if self._exit_stack is None:
                try:
                    async with asyncio.timeout(self.ping_timeout):
                        await self.session.send_ping()
                    return True
                except Exception as exc:
                    self._is_ready = False
                    self._last_connection_error = f"MCP subprocess disconnected: {exc}"
                    self.session = None
                    return False
        return bool(await self._submit_command("CHECK_HEALTH"))

    async def recover(self) -> List[Dict[str, Any]]:
        """Force recovery of the MCP subprocess + refresh tool catalog safely."""
        await self._submit_command("START", payload=True)
        return copy.deepcopy(self._discovered_tools)

    async def list_tools(self) -> List[Dict[str, Any]]:
        """Retrieve all registered MCP tools dynamically, recovering safely via owner task."""
        return await self._submit_command("LIST_TOOLS")

    async def call_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        user_request: str = "",
        intent: str = "",
        mode: str = "manual",
        timeout_seconds: Optional[float] = None,
        session_id: Optional[str] = None,
    ) -> MCPExecutionRecord:
        """Execute a tool via the dedicated MCP session owner with full telemetry capture."""
        execution_id = f"exec_{uuid.uuid4().hex[:12]}"
        self._request_counter += 1
        req_id = self._request_counter

        record = MCPExecutionRecord(
            execution_id=execution_id,
            request_id=req_id,
            tool_name=tool_name,
            arguments=arguments,
            user_request=user_request or f"Manual call to {tool_name}",
            intent=intent or f"EXECUTE_{tool_name.upper()}",
            mode=mode,
            session_id=session_id,
        )

        record.add_step(
            "User Request",
            f"Prompt: {record.user_request}",
            {"mode": mode, "intent": record.intent},
        )
        record.add_step(
            "Tool Selection",
            f"Selected MCP tool '{tool_name}' with arguments: {json.dumps(record.arguments)}",
            {"tool": tool_name, "arguments": record.arguments},
        )

        jsonrpc_req = {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": record.arguments,
            },
        }
        record.jsonrpc_request = jsonrpc_req
        record.add_step(
            "JSON-RPC Request Construction",
            f"Framed JSON-RPC 2.0 message id={req_id} for stdio transmission",
            jsonrpc_req,
        )

        record.start_time = time.perf_counter()
        record.add_step(
            "Stdio Pipe Transmission",
            "Dispatched JSON-RPC request over stdio pipe",
            {"transport": "stdio", "channel": "stdin"},
        )

        effective_timeout = timeout_seconds if timeout_seconds is not None else self.tool_timeout
        payload = {
            "record": record,
            "tool_name": tool_name,
            "arguments": arguments,
            "effective_timeout": effective_timeout,
        }
        return await self._submit_command("CALL_TOOL", payload=payload)

    def _record_execution(self, record: MCPExecutionRecord) -> None:
        self._executions.append(record)
        if len(self._executions) > EXECUTION_HISTORY_LIMIT:
            self._executions.pop(0)

    def get_executions(
        self,
        limit: int = 50,
        session_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve recent execution history filtered strictly to a caller's session when provided."""
        if session_id is not None:
            filtered = [r for r in self._executions if r.session_id == session_id]
        else:
            filtered = list(self._executions)
        return [r.to_dict() for r in reversed(filtered[-limit:])]

    def get_execution_by_id(
        self,
        execution_id: str,
        session_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Find a single execution trace by ID, enforcing session ownership when supplied."""
        for rec in reversed(self._executions):
            if rec.execution_id == execution_id:
                if session_id is not None and rec.session_id != session_id:
                    return None
                return rec.to_dict()
        return None

    def get_metrics(self) -> Dict[str, Any]:
        """Calculate live execution metrics across all recorded calls."""
        total = len(self._executions)
        successful = sum(1 for e in self._executions if e.status == "success")
        failed = sum(1 for e in self._executions if e.status == "error")
        avg_latency = (
            sum(e.duration_ms for e in self._executions) / total if total > 0 else 0.0
        )

        return {
            "total_executions": total,
            "successful_executions": successful,
            "failed_executions": failed,
            "avg_latency_ms": round(avg_latency, 2),
            "registered_tools_count": len(self._discovered_tools),
            "server_connected": self.is_connected,
            "server_pid_status": self.server_pid_status,
            "reconnect_count": self._reconnect_count,
            "uptime_seconds": self.uptime_seconds,
        }

    async def stop(self) -> None:
        """Gracefully signal the dedicated owner task to close stdio transport and exit."""
        task = self._owner_task
        queue = self._cmd_queue
        loop = self._owner_loop
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        if task is not None and not task.done() and queue is not None and loop is running_loop:
            fut = loop.create_future()
            await queue.put(("STOP", None, fut))
            try:
                async with asyncio.timeout(10.0):
                    await fut
                    await task
            except Exception as exc:
                logger.warning(f"MCP owner task shutdown exceeded timeout or failed: {exc}")
                task.cancel()
                try:
                    await task
                except BaseException:
                    pass
        else:
            self._is_ready = False
            self.session = None
            self._exit_stack = None
            self._start_timestamp = 0.0

        self._owner_task = None
        self._owner_loop = None
        self._cmd_queue = None


# Global singleton client manager
mcp_manager = MCPClientManager()
