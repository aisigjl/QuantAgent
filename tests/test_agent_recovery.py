"""Offline protocol regression tests; no real credentials or network requests."""
from copy import deepcopy
from types import SimpleNamespace as NS

import openai
import pytest

from agent.base_agent import AgentRunError, BaseAgent, _compact_history, _text_history
from config.runtime import LLMConfig


def response(reason="stop", text="完整结论", calls=None):
    return NS(choices=[NS(finish_reason=reason, message=NS(content=text, tool_calls=calls))],
              usage=NS(total_tokens=10))


def tool_response(ticker="AAPL", call_id="c1", extra=None):
    import json
    args = {"ticker": ticker, **(extra or {})}
    return response("tool_calls", "", [NS(id=call_id, function=NS(
        name="fetch_historical_data", arguments=json.dumps(args)))])


def bad_request(message):
    return openai.BadRequestError(message, response=NS(status_code=400, headers={}, request=None), body={})


class Registry:
    def __init__(self):
        self.calls = []
        self.fail_first = False

    def get_tools_by_names(self, names):
        return [{"type": "function", "function": {"name": names[0], "parameters": {
            "type": "object", "properties": {"ticker": {"type": "string"}},
            "required": ["ticker"]}}}]

    def execute(self, name, args):
        self.calls.append(deepcopy(args))
        return {"success": not (self.fail_first and len(self.calls) == 1),
                "data": [{"close": 123}], "metadata": {"ticker": args["ticker"]},
                "detail": "行情" * 2400}


class Completions:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def create(self, **kwargs):
        self.requests.append(deepcopy(kwargs))
        result = self.outcomes.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def agent_for(outcomes, steps=5):
    registry = Registry()
    config = LLMConfig(api_key="test-only", base_url="https://example.invalid/v1",
                       model="test-model", max_steps=steps)
    agent = BaseAgent("RiskManager", "测试角色", ["fetch_historical_data"], registry,
                      max_steps=steps, llm_config=config)
    completions = Completions(outcomes)
    agent.client = NS(chat=NS(completions=completions))
    return agent, completions, registry


def assert_paired(messages):
    pending = set()
    for msg in messages:
        if msg["role"] == "tool":
            assert msg["tool_call_id"] in pending
            pending.remove(msg["tool_call_id"])
        else:
            assert not pending
            pending.update(tc["id"] for tc in msg.get("tool_calls", []))
    assert not pending


def assert_text_only(request):
    assert "tools" not in request and "tool_choice" not in request
    assert all(m["role"] != "tool" and "tool_calls" not in m and "tool_call_id" not in m
               for m in request["messages"])


def test_three_calls_then_length_keeps_original_task_and_all_tool_pairs():
    agent, api, _ = agent_for([tool_response(call_id=f"c{i}") for i in range(3)]
                              + [response("length", "不能发布的草稿"), response()])
    assert agent.run("核对这条新闻及风险") == "完整结论"
    last = api.requests[-1]["messages"]
    assert last[1] == {"role": "user", "content": "核对这条新闻及风险"}
    assert_paired(last)
    assert sum(m["role"] == "tool" for m in last) == 3
    assert "不能发布的草稿" not in str(last)
    assert not any(e.event_type == "mode_switch" for e in agent.trace.events)


def test_compression_preserves_parallel_calls_and_does_not_mutate():
    messages = [{"role": "system", "content": "角色"}, {"role": "user", "content": "原始任务"},
                {"role": "assistant", "tool_calls": [
                    {"id": "a", "function": {"name": "f", "arguments": "{}"}},
                    {"id": "b", "function": {"name": "f", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "a", "content": "a" * 5000},
                {"role": "tool", "tool_call_id": "b", "content": "b" * 5000}]
    original = deepcopy(messages)
    compressed = _compact_history(messages)
    assert_paired(compressed)
    assert messages == original
    assert compressed == messages  # No more lossy substring "compression".
    text = _text_history(compressed)
    assert text[1]["content"] == "原始任务"
    assert sum("参考数据" in m.get("content", "") for m in text) == 2


@pytest.mark.parametrize("error,reason", [
    ("Unsupported parameter: tools", "unsupported_tools"),
    ("tool_call_id does not match tool_calls", "invalid_tool_history"),
])
def test_fallback_converts_history_and_stays_text_after_length(error, reason):
    agent, api, _ = agent_for([tool_response(), bad_request(error), response("length"), response()])
    assert agent.run("原始新闻") == "完整结论"
    for request in api.requests[2:]:
        assert_text_only(request)
        assert "123" in str(request["messages"])
        assert request["messages"][1]["content"] == "原始新闻"
    switched = next(e for e in agent.trace.events if e.event_type == "mode_switch")
    assert switched.metadata["reason"] == reason


def test_identical_successful_queries_are_reused_only_within_one_run():
    agent, api, registry = agent_for([tool_response(), tool_response(call_id="c2"), response(),
                                     tool_response(), response()])
    agent.run("第一条新闻")
    assert len(registry.calls) == 1
    assert agent.stats["tool_calls"] == 1
    assert any(e.metadata.get("cache_hit") for e in agent.trace.events)
    agent.run("第二条新闻")
    assert len(registry.calls) == 2


@pytest.mark.parametrize("different", [False, True])
def test_failed_queries_retry_and_different_queries_do_not_hit_cache(different):
    agent, _, registry = agent_for([tool_response(), tool_response(
        ticker="MSFT" if different else "AAPL", call_id="c2"), response()])
    registry.fail_first = not different
    agent.run("查询")
    assert len(registry.calls) == 2


def test_new_run_clears_working_memory():
    agent, _, _ = agent_for([response()])
    agent._raw_data = [{"stale": True}]
    agent.run("新任务")
    assert agent._raw_data is None


def test_step_limit_summary_converts_tool_messages_and_records_success():
    agent, api, _ = agent_for([tool_response(), response()], steps=1)
    assert agent.run("新闻") == "完整结论"
    assert_text_only(api.requests[-1])
    assert agent.trace.events[-1].success is True
    assert agent.trace.events[-1].metadata["forced_summary"] is True
    assert agent.stats["total_tokens"] == 20


@pytest.mark.parametrize("bad_summary", [response("length"), response(text=""),
    response("content_filter"), bad_request("invalid request")])
def test_failed_summary_raises_instead_of_returning_error_as_evidence(bad_summary):
    outcomes = [tool_response(), bad_summary]
    if not isinstance(bad_summary, Exception) and bad_summary.choices[0].finish_reason == "length":
        outcomes.append(bad_summary)  # One bounded output-budget recovery.
    agent, _, _ = agent_for(outcomes, steps=1)
    with pytest.raises(AgentRunError):
        agent.run("新闻")
    assert agent.trace.events[-1].success is False
    assert agent.trace.events[-1].metadata["has_content"] is False


@pytest.mark.parametrize("outcomes", [
    [bad_request("invalid model private-detail")],
    [bad_request("Unsupported parameter: tools"), bad_request("private-detail")],
    [response(text="")],
    [response("content_filter")],
])
def test_errors_are_not_successful_reports_or_sensitive_output(outcomes):
    agent, _, _ = agent_for(outcomes)
    with pytest.raises(AgentRunError) as exc:
        agent.run("新闻")
    assert "private-detail" not in str(exc.value)
    assert agent.trace.events[-1].success is False


def test_risk_failure_stops_chief_from_synthesizing_a_successful_report():
    from agent.chief_strategist import ChiefStrategist
    chief = object.__new__(ChiefStrategist)
    chief.news_analyst = NS(run=lambda _: "新闻证据")
    chief.tech_analyst = NS(run=lambda _: "技术证据")
    chief.risk_manager, _, _ = agent_for([response(text="")])
    chief.run = lambda *a, **kw: pytest.fail("Failed risk report must not reach synthesis")
    with pytest.raises(RuntimeError, match="综合研判暂时不可用"):
        list(chief.process_event_stream(ticker="^GSPC", event="新闻", output_mode="report"))
