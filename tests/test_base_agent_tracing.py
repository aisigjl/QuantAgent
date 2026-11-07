from types import SimpleNamespace

import openai

from agent.base_agent import BaseAgent


TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "fetch",
        "description": "test tool",
        "parameters": {
            "type": "object",
            "properties": {"ticker": {"type": "string"}},
            "required": ["ticker"],
        },
    },
}


class _Registry:
    def get_tools_by_names(self, names):
        return [TOOL_SCHEMA] if "fetch" in names else []

    def execute(self, name, arguments):
        if name != "fetch":
            raise ValueError("unknown")
        return {"success": True, "ticker": arguments["ticker"], "data": []}


def _tool_response(name="fetch", arguments='{"ticker":"AAPL"}'):
    call = SimpleNamespace(
        id="call-1",
        function=SimpleNamespace(name=name, arguments=arguments),
    )
    return SimpleNamespace(
        choices=[SimpleNamespace(
            finish_reason="tool_calls",
            message=SimpleNamespace(content="", tool_calls=[call]),
        )],
        usage=SimpleNamespace(total_tokens=10),
    )


def _final_response(text="完成"):
    return SimpleNamespace(
        choices=[SimpleNamespace(
            finish_reason="stop",
            message=SimpleNamespace(content=text, tool_calls=None),
        )],
        usage=SimpleNamespace(total_tokens=5),
    )


class _QueueCompletions:
    def __init__(self, responses):
        self.responses = list(responses)

    def create(self, **_kwargs):
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _agent(responses, allowed=None):
    agent = BaseAgent(
        name="TestAgent",
        system_prompt="test",
        allowed_skills=allowed if allowed is not None else ["fetch"],
        registry=_Registry(),
        max_steps=3,
    )
    agent.client = SimpleNamespace(
        chat=SimpleNamespace(completions=_QueueCompletions(responses))
    )
    return agent


def test_base_agent_records_llm_tool_and_final_trace():
    agent = _agent([_tool_response(), _final_response()])

    assert agent.run("分析 AAPL") == "完成"

    types = [event.event_type for event in agent.trace.events]
    assert types == [
        "start",
        "llm_result",
        "tool_call",
        "tool_result",
        "llm_result",
        "final",
    ]
    tool_call = next(event for event in agent.trace.events if event.event_type == "tool_call")
    assert tool_call.metadata["arguments_valid"] is True


def test_per_request_prompt_override_does_not_change_saved_agent_role():
    agent = _agent([_final_response(), _final_response()])
    prompts = []
    original_create = agent.client.chat.completions.create
    def create(**kwargs):
        prompts.append(kwargs["messages"][0]["content"])
        return original_create(**kwargs)
    agent.client.chat.completions.create = create
    agent.run("新闻", system_prompt="新闻编辑角色")
    agent.run("分析")
    assert prompts[0].startswith("新闻编辑角色")
    assert prompts[1].startswith("test")
    assert agent.system_prompt == "test"


def test_base_agent_records_unauthorized_tool_without_executing_it():
    agent = _agent([_tool_response(name="dangerous"), _final_response()], allowed=[])

    agent.run("调用危险工具")

    result = next(event for event in agent.trace.events if event.event_type == "tool_result")
    assert result.success is False
    assert result.error_type == "UnauthorizedTool"


def test_base_agent_records_native_to_text_fallback():
    unsupported = openai.BadRequestError(
        "Unsupported parameter: tools",
        response=SimpleNamespace(status_code=400, headers={}, request=None),
        body={},
    )
    agent = _agent([unsupported, _final_response("文本降级完成")])

    assert agent.run("兼容性测试") == "文本降级完成"
    assert any(event.event_type == "mode_switch" for event in agent.trace.events)
