"""Offline context boundary tests: fake responses only, artifacts in tmp_path."""
from copy import deepcopy
import json
from types import SimpleNamespace as NS

import pytest

from agent.context import (ContextError, ContextManager, TokenBudget, complete_groups,
                           estimate_tokens, native_arguments, READ_TOOL)
from agent.memory import MemoryStore


def reply(content="完成", reason="stop", prompt=0, generated=0):
    return NS(choices=[NS(finish_reason=reason, message=NS(content=content))],
              usage=NS(prompt_tokens=prompt, completion_tokens=generated, total_tokens=prompt + generated))


def summary():
    return reply(json.dumps({"goal": "分析标的风险", "constraints": ["保留原始用户条件"],
                            "facts": [], "sources": [], "completed": [],
                            "uncertainties": ["证据有限"], "pending": ["继续核对"]}, ensure_ascii=False))


class FakeAPI:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.chat = NS(completions=self)

    def create(self, **kwargs):
        self.requests.append(deepcopy(kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def manager(tmp_path, **kw):
    budget = TokenBudget(window=24000, output=2000, recovery=4000, safety=1000,
                         tool_batch=2000, tool_result=500, summary=1000, keep_groups=2, **kw)
    return ContextManager(budget, root=tmp_path)


def history():
    messages = [{"role": "system", "content": "系统规则"}, {"role": "user", "content": "000001 成本 15.50 元，1000 股"}]
    for i in range(8):
        messages += [{"role": "assistant", "content": "已核对的公开资料。" * 130,
                      "reasoning_content": "provider-state", "tool_calls": [
                          {"id": f"a{i}", "function": {"name": "f", "arguments": "{}"}},
                          {"id": f"b{i}", "function": {"name": "f", "arguments": "{}"}}]},
                     {"role": "tool", "tool_call_id": f"b{i}", "content": '{"success":true}'},
                     {"role": "tool", "tool_call_id": f"a{i}", "content": '{"success":false}'}]
    return messages


def test_complete_parallel_rounds_orphans_duplicates_and_pending():
    messages = history()
    assert len(complete_groups(messages)) == 10
    for malformed in (messages[:-1], messages[3:], messages + [messages[-1]],
                      messages + messages[2:5]):
        with pytest.raises(ContextError):
            complete_groups(malformed)


def test_multilingual_estimation_includes_schema():
    assert estimate_tokens("行情数据" * 100) > estimate_tokens("abcd" * 100)
    assert estimate_tokens({"tools": ["description" * 100]}) > estimate_tokens({"tools": []})


def test_large_result_valid_json_metadata_full_scoped_paging(tmp_path):
    ctx = manager(tmp_path)
    result = {"success": True, "ticker": "000001", "is_demo": True,
              "warnings": ["模拟数据，不可用于交易"], "data": [123] * 10000}
    preview = json.loads(ctx.tool_content(result))
    assert preview["truncated"] and preview["metadata"]["is_demo"]
    assert estimate_tokens(preview) <= ctx.budget.tool_result
    assert ctx.read(preview["artifact_id"], max_chars=10)["next_offset"] == 10
    assert json.loads(ctx.artifacts[preview["artifact_id"]].read_text(encoding="utf-8")) == result
    assert not manager(tmp_path).read(preview["artifact_id"])["success"]
    assert not ctx.read("../../.env")["success"]


def test_semantic_compaction_preserves_recent_pairs_and_original(tmp_path):
    ctx, api, messages = manager(tmp_path), FakeAPI(summary()), history()
    original = deepcopy(messages)
    prepared = ctx.prepare(messages, [], api, "test", 2000, force=True)
    assert messages == original
    assert prepared[:2] == messages[:2]
    assert prepared[-6:] == messages[-6:]
    assert prepared[2]["role"] == "user"
    assert "历史资料摘要" in prepared[2]["content"]
    complete_groups(prepared)
    assert "tools" not in api.requests[0]
    assert ctx.stats["compactions"] == 1
    # Cached prefix is reused without another paid summary.
    assert ctx.prepare(messages, [], FakeAPI(), "test", 2000) == prepared


def test_repeated_summary_keeps_previous_summary_and_user_constraints(tmp_path):
    ctx, api = manager(tmp_path), FakeAPI(summary(), summary())
    messages = history()
    ctx.prepare(messages, [], api, "test", 2000, force=True)
    messages += [{"role": "user", "content": "改为 1200 股，不允许虚构实时价格。"}]
    messages += [{"role": "assistant", "content": "后续资料。" * 160}] * 7
    prepared = ctx.prepare(messages, [], api, "test", 2000, force=True)
    assert "历史资料摘要" in api.requests[1]["messages"][1]["content"]
    assert "1200 股" in prepared[2]["content"]
    assert "15.50" in prepared[1]["content"]


@pytest.mark.parametrize("bad", [reply("", "stop"), reply("{}"), reply("部分摘要", "length"),
                                reply("not json"), reply("[]")])
def test_failed_summary_is_atomic_and_bounded(tmp_path, bad):
    ctx, messages = manager(tmp_path), history()
    original = deepcopy(messages)
    api = FakeAPI(bad, bad)
    with pytest.raises(ContextError):
        ctx.prepare(messages, [], api, "test", 2000, force=True)
    assert ctx._summary == "" and ctx._cut == 0
    assert messages == original and len(api.requests) == 2
    assert ctx.artifacts  # Recoverable original prefix, not silently lost.


def test_output_recovery_does_not_compact_or_publish_partial_calls(tmp_path):
    ctx = manager(tmp_path)
    messages = [{"role": "user", "content": "分析新闻"}]
    api = FakeAPI(reply("半截 JSON", "length", 100, 2000), reply("完整报告", prompt=100, generated=500))
    assert ctx.call(api, model="test", messages=messages).choices[0].message.content == "完整报告"
    assert api.requests[1]["max_tokens"] == 4000
    assert api.requests[0]["messages"] == api.requests[1]["messages"]
    assert ctx.stats["summary_requests"] == 0
    assert ctx.stats["output_tokens"] == 2500
    assert ctx.stats["output_retries"] == 1


def test_repeated_length_stops_and_text_mode_stays_text(tmp_path):
    ctx = manager(tmp_path)
    api = FakeAPI(reply("半截", "length"), reply("半截", "length"))
    with pytest.raises(ContextError):
        ctx.call(api, model="test", messages=[{"role": "user", "content": "任务"}], tools=False)
    assert len(api.requests) == 2
    assert all("tools" not in r for r in api.requests)


def test_legacy_memory_never_splits_protocol_or_truncates_ui_history():
    memory = MemoryStore()
    for item in history():
        memory.add_message(**item)
    original = memory.build_messages()
    memory.compact()
    assert memory.build_messages() == original
    complete_groups(memory.build_messages())


def test_native_malformed_arguments_are_not_salvaged():
    assert native_arguments('{"ticker":"000001"}') == {"ticker": "000001"}
    for raw in ('{"ticker":"000001"', '{"ticker":"000001"} garbage', '[]', 'null'):
        assert native_arguments(raw) == {"__invalid_tool_arguments__": True}


def test_input_too_big_does_not_call_llm_or_drop_initial_request(tmp_path):
    ctx, api = manager(tmp_path), FakeAPI()
    messages = [{"role": "user", "content": "超长用户需求" * 10000}]
    with pytest.raises(ContextError):
        ctx.call(api, model="test", messages=messages)
    assert not api.requests


def test_provider_profile_unknown_endpoint_is_conservative(monkeypatch):
    from config.settings import settings
    monkeypatch.setattr(settings, "CONTEXT_WINDOW_TOKENS", 0)
    assert TokenBudget.configured("deepseek-v4-flash", "https://api.deepseek.com").window == 128000
    assert TokenBudget.configured("deepseek-v4-flash", "https://proxy.invalid").window == 32000
    monkeypatch.setattr(settings, "CONTEXT_WINDOW_TOKENS", 64000)
    assert TokenBudget.configured("other", "https://proxy.invalid").window == 64000


def test_artifact_tool_can_be_called_by_base_agent_without_registry_permission(tmp_path):
    from tests.test_agent_recovery import agent_for, response
    artifact_call = NS(id="read1", function=NS(name=READ_TOOL, arguments='{"artifact_id":"not-this-session"}'))
    agent, api, registry = agent_for([response("tool_calls", calls=[artifact_call]), response()])
    agent.run("核对引用")
    assert registry.calls == []
    assert "不属于本会话" in str(api.requests[-1]["messages"])


def test_truncated_native_tool_arguments_never_execute(tmp_path):
    from tests.test_agent_recovery import agent_for, response
    call = NS(id="bad1", function=NS(name="fetch_historical_data", arguments='{"ticker":"AAPL"'))
    agent, api, registry = agent_for([response("tool_calls", calls=[call]), response()])
    agent.run("分析")
    assert registry.calls == []
    assert "参数不完整" in str(api.requests[-1]["messages"])


def test_model_switch_preserves_artifacts_but_chat_switch_isolates(monkeypatch, tmp_path):
    from config.runtime import LLMConfig
    from web.components.state import AgentSession
    session = AgentSession()
    session.reset_agent(LLMConfig("https://first.invalid", "test-only", "first"))
    first = session._agent.context
    artifact_id = first.store("本条对话的结果")
    session.reset_agent(LLMConfig("https://second.invalid", "test-only", "second"))
    assert session._agent.context.read(artifact_id)["success"]
    session.load_chat("different", [{"role": "user", "content": "新的对话"}])
    assert not session._agent.context.read(artifact_id)["success"]


def test_summary_quota_cannot_loop_forever(tmp_path):
    ctx = manager(tmp_path)
    ctx._turn_summaries = 4
    with pytest.raises(ContextError, match="次数已达上限"):
        ctx.prepare(history(), [], FakeAPI(), "test", 2000, force=True)


def test_protocol_private_state_preserved_but_not_sent_to_summarizer(tmp_path):
    ctx, api = manager(tmp_path), FakeAPI(summary())
    prepared = ctx.prepare(history(), [], api, "test", 2000, force=True)
    assert prepared[-6]["reasoning_content"] == "provider-state"
    assert "reasoning_content" not in api.requests[0]["messages"][1]["content"]


def test_true_context_overflow_has_one_emergency_recovery(tmp_path):
    import openai
    error = openai.BadRequestError("context_length_exceeded", body={},
                                  response=NS(status_code=400, headers={}, request=None))
    ctx = manager(tmp_path)
    api = FakeAPI(error, summary(), reply())
    assert ctx.call(api, model="test", messages=history()).choices[0].message.content == "完成"
    assert len(api.requests) == 3
    assert "tools" in api.requests[0] and "tools" not in api.requests[1]
    assert ctx.stats["compactions"] == 1


def test_summary_timeout_retries_once_without_replacing_history(tmp_path):
    import openai
    ctx = manager(tmp_path)
    api = FakeAPI(openai.APITimeoutError(request=None), openai.APITimeoutError(request=None))
    original = history()
    with pytest.raises(ContextError):
        ctx.prepare(original, [], api, "test", 2000, force=True)
    assert len(api.requests) == 2 and ctx._cut == 0


def test_tool_batch_budget_keeps_all_results_without_slicing_json(tmp_path):
    ctx = manager(tmp_path)
    messages = [{"role": "user", "content": "检查"}, {"role": "assistant", "tool_calls": [
        {"id": str(i), "function": {"name": "f", "arguments": "{}"}} for i in range(8)]}]
    messages += [{"role": "tool", "tool_call_id": str(i), "content": json.dumps({"data": "x" * 30000})}
                 for i in range(8)]
    prepared = ctx._bounded(messages)
    complete_groups(prepared)
    assert len(prepared) == len(messages)
    for item in prepared[2:]:
        assert json.loads(item["content"])["truncated"]
    assert sum(estimate_tokens(item["content"]) for item in prepared[2:]) <= ctx.budget.tool_batch
