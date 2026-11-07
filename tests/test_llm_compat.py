import sys
from pathlib import Path
from types import SimpleNamespace

import openai

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.core import _is_native_tooling_error
from agent.streaming import StreamingTradingAgent
from config.runtime import LLMConfig


class _FakeCompletions:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if "tools" in kwargs:
            raise openai.BadRequestError(
                "Unsupported parameter: 'tools'",
                response=SimpleNamespace(status_code=400, headers={}, request=None),
                body={},
            )
        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(content="文本模式回复", tool_calls=None),
                )
            ],
            usage=SimpleNamespace(total_tokens=7),
        )


class _FakeClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_FakeCompletions())


class _CompatAgent(StreamingTradingAgent):
    def __init__(self):
        super().__init__(llm_config=LLMConfig("https://example.test", "test-only", "compat-model"))
        self.client = _FakeClient()
        self.model = "compat-model"
        self.max_steps = 3


def test_native_tooling_error_detector_covers_unsupported_tools():
    assert _is_native_tooling_error("Unsupported parameter: 'tools'")
    assert _is_native_tooling_error("function calling is not supported")
    assert _is_native_tooling_error("No matching tool call found for tool_call_id")


def test_streaming_agent_falls_back_to_text_mode_when_tools_are_unsupported():
    agent = _CompatAgent()

    events = list(agent.chat_stream("你好"))

    assert any(event["type"] == "mode_switch" for event in events)
    assert events[-1]["type"] == "final"
    assert events[-1]["content"] == "文本模式回复"
    assert "tools" in agent.client.chat.completions.calls[0]
    assert "tools" not in agent.client.chat.completions.calls[1]
    trace_types = [event.event_type for event in agent.trace.events]
    assert trace_types[0] == "start"
    assert "mode_switch" in trace_types
    assert trace_types[-1] == "final"
