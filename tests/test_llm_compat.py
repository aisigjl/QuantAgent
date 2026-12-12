import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import openai
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent.core import _is_native_tooling_error
from agent.streaming import StreamingTradingAgent, _answer_deltas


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
        super().__init__(llm_config={"llm_api_key": "offline-test"})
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


@pytest.mark.parametrize("tag", ["<tool_call>", "<｜tool▁calls▁begin｜>", "<|tool_calls_begin|>"])
def test_partial_tool_tags_are_not_displayed(tag):
    for i in range(1, len(tag)):
        chunks = ["正文" + tag[:i], tag[i:] + '{"name":"tool"', ',"arguments":{}}']
        stream = (SimpleNamespace(type="content.delta", delta=text) for text in chunks)
        assert "".join(e["content"] for e in _answer_deltas(stream)) == "正文"


@pytest.mark.parametrize("mode", ["native", "text", "summary"])
def test_markdown_is_visible_before_model_finishes(mode):
    agent = _CompatAgent()
    agent.stream_answer = True
    if mode == "text":
        agent._mode = "text"
    if mode == "summary":
        agent.max_steps = 0
    parts = ["`is_demo", " = true`", " [B1]", " < 3", " {\"ok\":true}", "\n|项目|数值|", "\n|---|---|"]
    consumed = []

    class Stream:
        def __iter__(self):
            yield SimpleNamespace(type="tool_calls.function.arguments.delta", delta="private")
            for part in parts:
                consumed.append(part)
                yield SimpleNamespace(type="content.delta", delta=part)

        def get_final_completion(self):
            return SimpleNamespace(usage=None, choices=[SimpleNamespace(
                finish_reason="stop", message=SimpleNamespace(content="".join(parts))
            )])

    @contextmanager
    def stream(**kwargs):
        assert ("tools" in kwargs) == (mode == "native")
        yield Stream()

    agent.client.chat.completions.stream = stream
    events = agent.chat_stream("测试")
    for index, part in enumerate(parts, 1):
        delta = next(e for e in events if e["type"] == "assistant_delta")
        assert delta["content"] == part
        assert len(consumed) == index
    assert list(events)[-1]["content"] == "".join(parts)
