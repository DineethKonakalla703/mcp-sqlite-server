"""Official Python MCP Client Manager for stdio-based MCP Server."""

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
from typing import Any, Dict, List, Optional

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
    ):
        self.execution_id = execution_id
        self.request_id = request_id
        self.tool_name = tool_name
        self.arguments = redact_sensitive_data(copy.deepcopy(arguments))
        self.user_request = redact_sensitive_data(user_request)
        self.intent = intent
        self.mode = mode  # "manual", "offline", "live_ai"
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
    """Manages lifecycle, health probing, bounded recovery, and execution of the stdio MCP server."""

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
        self._lock = asyncio.Lock()
        self._reconnect_lock = asyncio.Lock()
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
    def uptime_seconds(self) -> float:
        if not self._start_timestamp or not self.is_connected:
            return 0.0
        return round(time.time() - self._start_timestamp, 1)

    async def _cleanup_dead_session_locked(self, reason: str) -> None:
        """Close broken stdio transport/session safely and reset readiness state."""
        self._is_ready = False
        self._last_connection_error = reason
        self._start_timestamp = 0.0
        self.session = None
        stack = self._exit_stack
        self._exit_stack = None
        if stack is not None:
            try:
                await stack.aclose()
            except Exception as exc:
                logger.warning(f"Cleanup after dead MCP session raised: {exc}")

    async def _start_locked(self) -> None:
        """Internal start routine executed while holding self._lock."""
        if self._is_ready and self.session is not None:
            return

        logger.info("Starting stdio MCP client manager...")
        exit_stack = AsyncExitStack()
        try:
            env = {
                **os.environ,
                "PYTHONUNBUFFERED": "1",
                "DB_PATH": str(self.db_path),
                "PYTHONPATH": str(PROJECT_ROOT),
            }

            server_params = StdioServerParameters(
                command=MCP_PYTHON_EXE,
                args=[str(MCP_SERVER_SCRIPT)],
                env=env,
                cwd=str(PROJECT_ROOT),
            )

            read_stream, write_stream = await asyncio.wait_for(
                exit_stack.enter_async_context(stdio_client(server_params, errlog=sys.stderr)),
                timeout=self.init_timeout,
            )

            session = await asyncio.wait_for(
                exit_stack.enter_async_context(ClientSession(read_stream, write_stream)),
                timeout=self.init_timeout,
            )

            init_result = await asyncio.wait_for(
                session.initialize(),
                timeout=self.init_timeout,
            )
            logger.info(f"MCP Session initialized: {init_result}")

            tools_result = await asyncio.wait_for(
                session.list_tools(),
                timeout=self.init_timeout,
            )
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
            self._last_connection_error = str(exc)
            self._is_ready = False
            self.session = None
            self._start_timestamp = 0.0
            try:
                await exit_stack.aclose()
            except Exception:
                pass
            logger.error(f"Failed to start/initialize MCP session: {exc}")
            raise RuntimeError(f"MCP server connection failed: {exc}") from exc

    async def start(self) -> None:
        """Spawn the MCP server child process and establish an MCP client session."""
        async with self._lock:
            await self._start_locked()

    async def ensure_connected(self, force_restart: bool = False) -> None:
        """Ensure an active MCP session with serialized bounded reconnection recovery."""
        if not force_restart and self.is_connected:
            return

        async with self._reconnect_lock:
            if not force_restart and self.is_connected:
                return

            last_exc: Optional[Exception] = None
            for attempt in range(1, self.max_reconnect_attempts + 1):
                try:
                    async with self._lock:
                        if force_restart or not self.is_connected:
                            is_recovery = (
                                attempt > 1
                                or force_restart
                                or self._last_connection_error is not None
                                or self._exit_stack is not None
                            )
                            if self._exit_stack is not None or self.session is not None:
                                await self._cleanup_dead_session_locked(
                                    self._last_connection_error or "Reconnecting dead session"
                                )
                            await self._start_locked()
                            if is_recovery:
                                self._reconnect_count += 1
                    return
                except Exception as exc:
                    last_exc = exc
                    logger.warning(f"MCP reconnect attempt {attempt}/{self.max_reconnect_attempts} failed: {exc}")
                    await asyncio.sleep(0.1)

            raise RuntimeError(
                f"MCP server unavailable after {self.max_reconnect_attempts} connection attempt(s): {last_exc}"
            )

    async def check_health(self) -> bool:
        """Actively probe the MCP child session; detects unexpected subprocess exits immediately."""
        if not self._is_ready or self.session is None:
            return False

        async with self._lock:
            if not self._is_ready or self.session is None:
                return False
            try:
                await asyncio.wait_for(self.session.send_ping(), timeout=self.ping_timeout)
                return True
            except Exception as exc:
                logger.error(f"MCP server health ping failed: {exc}")
                await self._cleanup_dead_session_locked(f"MCP subprocess disconnected: {exc}")
                return False

    async def recover(self) -> List[Dict[str, Any]]:
        """Explicitly clean up any failed session and restart the MCP subprocess + tool catalog."""
        await self.ensure_connected(force_restart=True)
        return copy.deepcopy(self._discovered_tools)

    async def list_tools(self) -> List[Dict[str, Any]]:
        """Retrieve all registered MCP tools dynamically, recovering cleanly if session died."""
        await self.ensure_connected()

        async with self._lock:
            assert self.session is not None
            try:
                tools_result = await asyncio.wait_for(
                    self.session.list_tools(),
                    timeout=self.tool_timeout,
                )
                self._discovered_tools = [
                    extract_tool_definition(t) for t in tools_result.tools
                ]
                return copy.deepcopy(self._discovered_tools)
            except ValueError:
                raise
            except Exception as exc:
                logger.error(f"Error refreshing tools from MCP server: {exc}")
                await self._cleanup_dead_session_locked(f"list_tools connection error: {exc}")

        # Single bounded reconnect + refresh attempt if transport died unexpectedly
        await self.ensure_connected(force_restart=True)
        return copy.deepcopy(self._discovered_tools)

    async def call_tool(
        self,
        tool_name: str,
        arguments: Dict[str, Any],
        user_request: str = "",
        intent: str = "",
        mode: str = "manual",
        timeout_seconds: Optional[float] = None,
    ) -> MCPExecutionRecord:
        """Execute a tool via MCP stdio with telemetry capture.

        Timed-out or mid-flight failed calls are NEVER automatically retried so
        uncertain mutations cannot execute twice.
        """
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
        dispatched = False

        try:
            await self.ensure_connected()

            async with self._lock:
                assert self.session is not None
                dispatched = True
                result = await asyncio.wait_for(
                    self.session.call_tool(tool_name, arguments),
                    timeout=effective_timeout,
                )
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
                    "id": req_id,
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

        except asyncio.TimeoutError:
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
                "id": req_id,
                "error": {"code": -32001, "message": record.error_message},
            }
            record.add_step("Execution Timeout", record.error_message, record.jsonrpc_response)
            logger.error(record.error_message)
            # Clean up potentially wedged pipe after timeout
            async with self._lock:
                await self._cleanup_dead_session_locked(record.error_message)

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
                "id": req_id,
                "error": {"code": -32603, "message": record.error_message},
            }
            record.add_step(
                "Protocol Exception",
                f"Exception communicating with MCP Server: {record.error_message}",
                {"error": record.error_message},
            )
            logger.error(f"Error calling MCP tool {tool_name}: {record.error_message}")
            if dispatched:
                async with self._lock:
                    await self._cleanup_dead_session_locked(f"MCP transport failure: {exc}")

        self._record_execution(record)
        return record

    def _record_execution(self, record: MCPExecutionRecord) -> None:
        self._executions.append(record)
        if len(self._executions) > EXECUTION_HISTORY_LIMIT:
            self._executions.pop(0)

    def get_executions(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Retrieve recent execution history."""
        records = reversed(self._executions[-limit:])
        return [r.to_dict() for r in records]

    def get_execution_by_id(self, execution_id: str) -> Optional[Dict[str, Any]]:
        """Find a single execution trace by its unique ID."""
        for rec in reversed(self._executions):
            if rec.execution_id == execution_id:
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
        """Gracefully close client session and terminate server process."""
        async with self._lock:
            if self._exit_stack:
                logger.info("Stopping stdio MCP client manager...")
                try:
                    await self._exit_stack.aclose()
                except Exception as exc:
                    logger.warning(f"Error closing MCP client exit stack: {exc}")
                finally:
                    self._exit_stack = None
                    self.session = None
                    self._is_ready = False
                    self._start_timestamp = 0.0
                    logger.info("MCP Client manager stopped successfully.")


# Global singleton client manager
mcp_manager = MCPClientManager()
