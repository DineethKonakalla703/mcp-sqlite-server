"""Automated test suite for AI Agent Client, LLM provider integrations,

multi-tool parsing, safeguards, schema conversion, and multi-step execution.
"""

from unittest.mock import AsyncMock, MagicMock, patch
import httpx
import pytest

from bridge.agent.llm_provider import (
    LLMResponse,
    LiveAIProvider,
    MalformedLLMResponseError,
    ToolCallRequest,
    convert_mcp_tools_to_anthropic_schema,
    convert_mcp_tools_to_openai_schema,
    format_anthropic_messages,
)
from bridge.agent.orchestrator import AgentOrchestrator
from bridge.mcp_client import MCPExecutionRecord
from bridge.security import redact_sensitive_data


SAMPLE_MCP_TOOLS = [
    {
        "name": "list_tasks",
        "description": "List tasks from database",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "priority": {"type": "string"},
                "limit": {"type": "integer", "default": 20},
            },
        },
    },
    {
        "name": "create_task",
        "description": "Create a task in database",
        "inputSchema": {
            "type": "object",
            "required": ["title"],
            "properties": {
                "title": {"type": "string"},
                "priority": {"type": "string", "default": "medium"},
            },
        },
    },
    {
        "name": "get_task",
        "description": "Get task by ID",
        "inputSchema": {
            "type": "object",
            "required": ["task_id"],
            "properties": {
                "task_id": {"type": "integer"},
            },
        },
    },
    {
        "name": "list_projects",
        "description": "List all projects",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "get_task_summary",
        "description": "Get task summary",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def make_dummy_record(tool_name: str, args: dict, result: dict) -> MCPExecutionRecord:
    record = MCPExecutionRecord(
        execution_id=f"test_exec_{tool_name}",
        request_id=1,
        tool_name=tool_name,
        arguments=args,
        user_request="Test prompt",
        intent=f"TEST_{tool_name}",
        mode="test",
    )
    record.status = "success" if result.get("success", True) else "error"
    record.parsed_result = result
    record.duration_ms = 4.2
    return record


class TestAIAgentClient:
    """Test AI Agent LLM providers, safeguards, schema conversion, and multi-step flows."""

    def test_convert_mcp_tools_to_openai_schema(self):
        openai_tools = convert_mcp_tools_to_openai_schema(SAMPLE_MCP_TOOLS)
        assert len(openai_tools) == len(SAMPLE_MCP_TOOLS)
        assert openai_tools[0]["type"] == "function"
        assert openai_tools[0]["function"]["name"] == "list_tasks"
        assert "parameters" in openai_tools[0]["function"]

    def test_convert_mcp_tools_to_anthropic_schema(self):
        anthropic_tools = convert_mcp_tools_to_anthropic_schema(SAMPLE_MCP_TOOLS)
        assert len(anthropic_tools) == len(SAMPLE_MCP_TOOLS)
        assert anthropic_tools[0]["name"] == "list_tasks"
        assert "input_schema" in anthropic_tools[0]

    def test_live_ai_provider_configuration_status(self):
        provider_none = LiveAIProvider(api_key="", base_url="https://api.openai.com/v1")
        assert provider_none.is_configured is False
        assert provider_none.has_api_key is False

        provider_key = LiveAIProvider(api_key="sk-test-key-12345678")
        assert provider_key.is_configured is True
        assert provider_key.has_api_key is True

        provider_local = LiveAIProvider(api_key="", base_url="http://localhost:11434/v1")
        assert provider_local.is_configured is True
        assert provider_local.has_api_key is False

    @pytest.mark.asyncio
    async def test_live_ai_unconfigured_error(self):
        provider = LiveAIProvider(api_key="", base_url="https://api.openai.com/v1")
        with pytest.raises(ValueError, match="Live AI Mode requires an LLM API Key"):
            await provider.select_tool_step(
                messages=[{"role": "user", "content": "Show tasks"}],
                available_tools=SAMPLE_MCP_TOOLS,
            )

    @pytest.mark.asyncio
    async def test_openai_provider_rejects_malformed_json_arguments(self):
        """Malformed JSON tool arguments from LLM must fail explicitly, never substitute {}."""
        provider = LiveAIProvider(provider="openai", api_key="sk-test-key-12345")
        mock_resp = MagicMock(spec=httpx.Response)
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_bad_json",
                                "type": "function",
                                "function": {
                                    "name": "create_task",
                                    "arguments": "{invalid json...",
                                },
                            }
                        ],
                    }
                }
            ]
        }

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp):
            with pytest.raises(MalformedLLMResponseError, match="Malformed JSON arguments"):
                await provider.generate_step(
                    messages=[{"role": "user", "content": "Create task"}],
                    available_tools=SAMPLE_MCP_TOOLS,
                )

    @pytest.mark.asyncio
    async def test_openai_provider_preserves_multiple_tool_calls(self):
        """Single OpenAI response returning multiple tool calls preserves all calls and IDs."""
        provider = LiveAIProvider(provider="openai", api_key="sk-test-key-12345")
        mock_resp = MagicMock(spec=httpx.Response)
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "Checking projects and summary.",
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {"name": "list_projects", "arguments": "{}"},
                            },
                            {
                                "id": "call_2",
                                "type": "function",
                                "function": {"name": "get_task_summary", "arguments": "{}"},
                            },
                        ],
                    }
                }
            ]
        }

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp):
            res = await provider.generate_step(
                messages=[{"role": "user", "content": "Projects and summary"}],
                available_tools=SAMPLE_MCP_TOOLS,
            )
            assert res.assistant_text == "Checking projects and summary."
            assert len(res.tool_calls) == 2
            assert res.tool_calls[0].id == "call_1"
            assert res.tool_calls[0].name == "list_projects"
            assert res.tool_calls[1].id == "call_2"
            assert res.tool_calls[1].name == "get_task_summary"

    @pytest.mark.asyncio
    async def test_anthropic_provider_preserves_text_and_multiple_tool_uses(self):
        """Anthropic provider preserves text blocks alongside all tool_use blocks and formats alternating history."""
        provider = LiveAIProvider(provider="anthropic", api_key="sk-ant-test-12345")
        mock_resp = MagicMock(spec=httpx.Response)
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "content": [
                {"type": "text", "text": "Let me inspect both."},
                {"type": "tool_use", "id": "toolu_1", "name": "list_projects", "input": {}},
                {"type": "tool_use", "id": "toolu_2", "name": "list_tasks", "input": {"status": "pending"}},
            ]
        }

        raw_messages = [
            {"role": "system", "content": "Sys"},
            {"role": "user", "content": "Hello"},
            {"role": "user", "content": "Projects and pending tasks"},
        ]
        sys_p, formatted = format_anthropic_messages(raw_messages, "default")
        assert sys_p == "Sys"
        assert len(formatted) == 1  # consecutive user turns merged
        assert len(formatted[0]["content"]) == 2

        with patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=mock_resp):
            res = await provider.generate_step(messages=raw_messages, available_tools=SAMPLE_MCP_TOOLS)
            assert res.assistant_text == "Let me inspect both."
            assert len(res.tool_calls) == 2
            assert res.tool_calls[0].id == "toolu_1"
            assert res.tool_calls[1].name == "list_tasks"
            assert res.tool_calls[1].arguments == {"status": "pending"}

    @pytest.mark.asyncio
    async def test_orchestrator_live_ai_unconfigured_no_silent_fallback(self):
        orchestrator = AgentOrchestrator()
        orchestrator.update_settings(mode="live_ai", api_key="", base_url="https://api.openai.com/v1")
        with patch("bridge.agent.orchestrator.mcp_manager.list_tools", new_callable=AsyncMock) as mock_list:
            mock_list.return_value = SAMPLE_MCP_TOOLS
            result = await orchestrator.process_chat(
                user_message="Show me high priority tasks",
                requested_mode="live_ai",
            )
            assert "requires an LLM API Key" in result["response"]
            assert result["mode"] == "live_ai (unconfigured)"
            assert result["tool_name"] is None
            assert result["all_executions"] == []

    @pytest.mark.asyncio
    async def test_orchestrator_offline_deterministic_and_refusal(self):
        orchestrator = AgentOrchestrator()
        dummy_record = make_dummy_record(
            "list_tasks",
            {"status": "pending"},
            {"count": 2, "tasks": [{"id": 1, "title": "Test Task", "status": "pending", "priority": "high"}]},
        )

        with patch("bridge.agent.orchestrator.mcp_manager.list_tools", new_callable=AsyncMock) as mock_list, \
             patch("bridge.agent.orchestrator.mcp_manager.call_tool", new_callable=AsyncMock) as mock_call:
            mock_list.return_value = SAMPLE_MCP_TOOLS
            mock_call.return_value = dummy_record

            result = await orchestrator.process_chat(
                user_message="Show all pending tasks",
                requested_mode="offline",
            )
            assert result["mode"] == "offline"
            assert result["status"] == "completed"
            assert result["tool_name"] == "list_tasks"
            assert "Test Task" in result["response"]

            # Destructive SQL prompt must be refused, not fallen back to list_tasks
            refused = await orchestrator.process_chat(
                user_message="DROP TABLE tasks;",
                requested_mode="offline",
            )
            assert refused["status"] == "rejected"
            assert refused["tool_name"] is None

    @pytest.mark.asyncio
    async def test_orchestrator_multi_step_live_ai_with_write_approval_and_resume(self):
        """Multi-step Live AI flow pauses for write approval and resumes to completion upon approval."""
        orchestrator = AgentOrchestrator()
        orchestrator.update_settings(mode="live_ai", api_key="sk-test-mock-key-12345")

        mock_steps = [
            LLMResponse(tool_calls=[ToolCallRequest(id="call_1", name="create_task", arguments={"title": "Multi-step Task", "priority": "high"})]),
            LLMResponse(tool_calls=[ToolCallRequest(id="call_2", name="get_task", arguments={"task_id": 1})]),
            LLMResponse(tool_calls=[], assistant_text="Successfully created task #1 and retrieved its details."),
        ]

        rec1 = make_dummy_record("create_task", {"title": "Multi-step Task", "priority": "high"}, {"success": True, "task": {"id": 1, "title": "Multi-step Task"}})
        rec2 = make_dummy_record("get_task", {"task_id": 1}, {"success": True, "task": {"id": 1, "title": "Multi-step Task", "priority": "high"}})

        with patch("bridge.agent.orchestrator.mcp_manager.list_tools", new_callable=AsyncMock) as mock_list, \
             patch("bridge.agent.orchestrator.mcp_manager.call_tool", new_callable=AsyncMock) as mock_call, \
             patch.object(orchestrator.live_provider, "generate_step", side_effect=mock_steps):
            mock_list.return_value = SAMPLE_MCP_TOOLS
            mock_call.side_effect = [rec1, rec2]

            # Step 1: pauses cleanly at create_task before executing
            paused = await orchestrator.process_chat(
                user_message="Create a task and show me its details",
                requested_mode="live_ai",
                session_id="sess_multistep",
            )
            assert paused["status"] == "awaiting_approval"
            assert paused["pending_approval"]["tool_name"] == "create_task"
            assert mock_call.call_count == 0

            # Step 2: user approves -> create_task runs, loop resumes, get_task runs, final text returned
            final = await orchestrator.resolve_approval(
                approval_id=paused["pending_approval"]["approval_id"],
                session_id="sess_multistep",
                approve=True,
            )
            assert final["status"] == "completed"
            assert final["response"] == "Successfully created task #1 and retrieved its details."
            assert len(final["all_executions"]) == 2
            assert final["all_executions"][0]["tool_name"] == "create_task"
            assert final["all_executions"][1]["tool_name"] == "get_task"

    @pytest.mark.asyncio
    async def test_orchestrator_invalid_args_self_correction_and_rejection_resume(self):
        """Invalid LLM write arguments are rejected cleanly; Live AI resumes cleanly on user rejection."""
        orchestrator = AgentOrchestrator()
        orchestrator.update_settings(mode="live_ai", api_key="sk-test-mock-key-12345")

        steps = [
            LLMResponse(tool_calls=[ToolCallRequest(id="c1", name="create_task", arguments={"title": "   ", "priority": "bad"})]),
            LLMResponse(tool_calls=[ToolCallRequest(id="c2", name="create_task", arguments={"title": "Corrected Task", "priority": "high"})]),
            LLMResponse(tool_calls=[], assistant_text="Understood, cancelled task creation as requested."),
        ]
        with patch("bridge.agent.orchestrator.mcp_manager.list_tools", new_callable=AsyncMock, return_value=SAMPLE_MCP_TOOLS), \
             patch("bridge.agent.orchestrator.mcp_manager.call_tool", new_callable=AsyncMock) as mock_call, \
             patch.object(orchestrator.live_provider, "generate_step", side_effect=steps):
            paused = await orchestrator.process_chat(
                user_message="Create a task with high priority",
                requested_mode="live_ai",
                session_id="sess_rej_live",
            )
            # First step failed validation before approval; second self-corrected step staged approval
            assert paused["status"] == "awaiting_approval"
            assert paused["pending_approval"]["arguments"]["title"] == "Corrected Task"
            assert mock_call.call_count == 0

            rejected = await orchestrator.resolve_approval(
                approval_id=paused["pending_approval"]["approval_id"],
                session_id="sess_rej_live",
                approve=False,
                reason="Skip it",
            )
            assert rejected["status"] == "rejected"
            assert "cancelled" in rejected["response"].lower()
            assert mock_call.call_count == 0

    @pytest.mark.asyncio
    async def test_orchestrator_parallel_batch_with_mutation_resume(self):
        """A single LLM response with read + write + read executes read 1, pauses at write, then executes read 2."""
        orchestrator = AgentOrchestrator()
        orchestrator.update_settings(mode="live_ai", api_key="sk-test-mock-key-12345")

        steps = [
            LLMResponse(
                tool_calls=[
                    ToolCallRequest(id="c1", name="list_projects", arguments={}),
                    ToolCallRequest(id="c2", name="create_task", arguments={"title": "Batch Task", "priority": "medium"}),
                    ToolCallRequest(id="c3", name="get_task_summary", arguments={}),
                ]
            ),
            LLMResponse(tool_calls=[], assistant_text="Listed projects, created task, and checked summary."),
        ]
        r_proj = make_dummy_record("list_projects", {}, {"success": True, "projects": [], "count": 0})
        r_create = make_dummy_record("create_task", {"title": "Batch Task"}, {"success": True, "task": {"id": 99, "title": "Batch Task"}})
        r_sum = make_dummy_record("get_task_summary", {}, {"success": True, "summary": {"total_tasks": 1}})

        with patch("bridge.agent.orchestrator.mcp_manager.list_tools", new_callable=AsyncMock, return_value=SAMPLE_MCP_TOOLS), \
             patch("bridge.agent.orchestrator.mcp_manager.call_tool", new_callable=AsyncMock, side_effect=[r_proj, r_create, r_sum]) as mock_call, \
             patch.object(orchestrator.live_provider, "generate_step", side_effect=steps):
            paused = await orchestrator.process_chat(
                user_message="List projects, create Batch Task, then get summary",
                requested_mode="live_ai",
                session_id="sess_batch",
            )
            assert paused["status"] == "awaiting_approval"
            assert len(paused["all_executions"]) == 1
            assert paused["all_executions"][0]["tool_name"] == "list_projects"
            assert mock_call.call_count == 1

            resumed = await orchestrator.resolve_approval(
                approval_id=paused["pending_approval"]["approval_id"],
                session_id="sess_batch",
                approve=True,
            )
            assert resumed["status"] == "completed"
            assert [e["tool_name"] for e in resumed["all_executions"]] == [
                "list_projects",
                "create_task",
                "get_task_summary",
            ]

    @pytest.mark.asyncio
    async def test_orchestrator_safeguards_unknown_tool_repeated_calls_and_max_steps(self):
        """Verify unknown tools, invalid args, repeated identical calls, and max_steps are bounded."""
        orchestrator = AgentOrchestrator()
        orchestrator.update_settings(mode="live_ai", api_key="sk-test-mock-key-12345")

        # Case 1: Unknown tool followed by valid final text
        with patch("bridge.agent.orchestrator.mcp_manager.list_tools", new_callable=AsyncMock, return_value=SAMPLE_MCP_TOOLS), \
             patch("bridge.agent.orchestrator.mcp_manager.call_tool", new_callable=AsyncMock) as mock_call, \
             patch.object(
                 orchestrator.live_provider,
                 "generate_step",
                 side_effect=[
                     LLMResponse(tool_calls=[ToolCallRequest(id="c1", name="drop_all_tables", arguments={})]),
                     LLMResponse(tool_calls=[], assistant_text="Tool does not exist."),
                 ],
             ):
            res = await orchestrator.process_chat("Drop tables", requested_mode="live_ai")
            assert res["response"] == "Tool does not exist."
            assert mock_call.call_count == 0

        # Case 2: Repeated identical tool calls detected and stopped
        repeated_step = LLMResponse(tool_calls=[ToolCallRequest(id="c_rep", name="list_projects", arguments={})])
        rec_proj = make_dummy_record("list_projects", {}, {"success": True, "projects": [], "count": 0})
        with patch("bridge.agent.orchestrator.mcp_manager.list_tools", new_callable=AsyncMock, return_value=SAMPLE_MCP_TOOLS), \
             patch("bridge.agent.orchestrator.mcp_manager.call_tool", new_callable=AsyncMock, return_value=rec_proj), \
             patch.object(orchestrator.live_provider, "generate_step", return_value=repeated_step):
            res_rep = await orchestrator.process_chat("Loop projects", requested_mode="live_ai", max_steps=6)
            assert "repeated identical tool call" in res_rep["response"].lower()
            assert len(res_rep["all_executions"]) == 2

        # Case 3: Max steps enforcement on distinct tool calls
        distinct_steps = [
            LLMResponse(tool_calls=[ToolCallRequest(id=f"c{i}", name="list_tasks", arguments={"limit": i})])
            for i in range(1, 5)
        ]
        with patch("bridge.agent.orchestrator.mcp_manager.list_tools", new_callable=AsyncMock, return_value=SAMPLE_MCP_TOOLS), \
             patch("bridge.agent.orchestrator.mcp_manager.call_tool", new_callable=AsyncMock, return_value=rec_proj), \
             patch.object(orchestrator.live_provider, "generate_step", side_effect=distinct_steps):
            res_max = await orchestrator.process_chat("Keep running", requested_mode="live_ai", max_steps=2)
            assert "Reached maximum execution steps (2)" in res_max["response"]
            assert len(res_max["all_executions"]) == 2

    @pytest.mark.asyncio
    async def test_orchestrator_live_ai_llm_api_error_handling(self):
        orchestrator = AgentOrchestrator()
        orchestrator.update_settings(mode="live_ai", api_key="sk-test-mock-key-12345")

        with patch("bridge.agent.orchestrator.mcp_manager.list_tools", new_callable=AsyncMock, return_value=SAMPLE_MCP_TOOLS), \
             patch.object(orchestrator.live_provider, "generate_step", side_effect=RuntimeError("Rate limit exceeded")):
            result = await orchestrator.process_chat(
                user_message="Find tasks",
                requested_mode="live_ai",
            )
            assert result["status"] == "error"
            assert "LLM" in result["response"]
            assert "Rate limit exceeded" in result["response"]

    def test_sensitive_data_redaction(self):
        sample = {
            "api_key": "sk-secret-1234567890",
            "nested": {"Authorization": "Bearer supersecrettoken"},
            "note": "Do not leak sk-abcdef1234567890 in traces",
            "title": "Normal task title",
        }
        redacted = redact_sensitive_data(sample)
        assert redacted["api_key"] == "[REDACTED]"
        assert redacted["nested"]["Authorization"] == "[REDACTED]"
        assert "sk-abcdef1234567890" not in redacted["note"]
        assert "[REDACTED_SECRET]" in redacted["note"]
        assert redacted["title"] == "Normal task title"
