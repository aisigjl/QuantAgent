import json
from types import SimpleNamespace

import pytest

from agent.core import TradingAgent
from agent.memory import MemoryStore
from platform_app.finance.distributions import cash_actions
from platform_app.finance import distributions
from platform_app.finance.corporate_actions import adjustment_breaks
from skills.analyzer import generate_trading_signal


def test_affine_adjustment_distinguishes_regular_move_and_dividend():
    rows = [dict(date="2023-07-24", open=11.20, high=11.28, low=11.18, close=11.26),
            dict(date="2023-07-25", open=11.52, high=11.75, low=11.45, close=11.72)]
    adjusted = {r["date"]: {k: r[k] * 125 + 194.33 for k in ("open","high","low","close")} for r in rows}
    assert not adjustment_breaks(rows, adjusted)
    for key in adjusted["2023-07-25"]:
        adjusted["2023-07-25"][key] += 45
    assert adjustment_breaks(rows, adjusted)


def plan(**kw):
    return dict({
        "ASSIGN_PROGRESS": "实施方案", "NOTICE_DATE": "2026-06-05 00:00:00",
        "EX_DIVIDEND_DATE": "2026-06-12 00:00:00", "PAY_CASH_DATE": "2026-06-15 00:00:00",
        "IMPL_PLAN_PROFILE": "10派3.6元",
    }, **kw)


def test_distributions_are_dated_deduplicated_and_preserve_reviewed_actions():
    rows = [plan(), plan(), plan(ASSIGN_PROGRESS="预案"), plan(EX_DIVIDEND_DATE="2027-01-01")]
    args = ("000001", rows, "2026-06-01", "2026-07-01")
    action, = cash_actions(*args, set())
    assert action["cash_per_share"] == .36
    assert action["effective_date"] == "2026-06-12"
    assert action["pay_date"] == "2026-06-15"
    assert cash_actions(*args, {("000001", "2026-06-12")}) == []


@pytest.mark.parametrize("row", [
    plan(PAY_CASH_DATE=None), plan(PAY_CASH_DATE="2026-06-11"),
    plan(IMPL_PLAN_PROFILE="10送2派3.6元"), plan(EX_DIVIDEND_DATE=None),
])
def test_unverified_distributions_block_the_run(row):
    with pytest.raises(ValueError):
        cash_actions("000001", [row], "2026-06-01", "2026-07-01", set())


def test_payment_date_requires_matching_amount_and_day(monkeypatch):
    monkeypatch.setattr(distributions, "load_plans", lambda *args: [plan()])
    row = dict(ticker="000001", effective_date="2026-06-12", cash_per_share=.36, share_multiplier=1, pay_date=None)
    rows = [row, dict(row, cash_per_share=.4), dict(row, effective_date="2026-06-13"), dict(row, share_multiplier=2)]
    distributions.attach_payment_dates(None, "000001", rows)
    assert [a["pay_date"] for a in rows] == ["2026-06-15", None, None, None]


def test_signal_uses_structured_result_for_the_requested_ticker_only():
    agent = SimpleNamespace(memory=MemoryStore(), _current_task_id="a")
    wm = agent.memory.ticker_memory("a", "300750.SZ", activate=True)
    wm.indicators = {"ticker": "300750.SZ", "indicators": {"rsi": {"rsi": 36.0}}}
    args = {"ticker": "300750.SZ", "context_data": {"indicators": {"rsi": 36.0}}}
    prepared = TradingAgent._prepare_tool_args(agent, "generate_trading_signal", args)
    assert generate_trading_signal(**prepared)["success"]
    other = TradingAgent._prepare_tool_args(agent, "generate_trading_signal", dict(args, ticker="000001.SZ"))
    assert not other["context_data"]
    result = generate_trading_signal(**args)
    assert not result["success"] and "rsi" in result["error"] and "AttributeError" not in result["error"]


def test_interleaved_tickers_are_isolated_and_failed_refresh_invalidates_only_one():
    agent = TradingAgent.__new__(TradingAgent)
    agent.memory, agent._current_task_id = MemoryStore(), "first"
    agent.verbose, agent._mode, agent.stats = False, "text", {"tool_calls": 0}
    agent.registry = SimpleNamespace(execute=lambda *args: {"success": False, "error": "offline"})
    for symbol, price in (("000001.SZ", 12.10), ("600036.SS", 42.51)):
        agent._auto_update_working_memory("fetch_historical_data", {
            "success": True, "ticker": symbol, "data": [{"close": price}]
        })
        agent._auto_update_working_memory("calculate_technical_indicators", {
            "success": True, "ticker": symbol, "indicators": {"ma": price}
        })
    for tool in ("calculate_technical_indicators", "analyze_price_action"):
        args = agent._prepare_tool_args(tool, {"ticker": "000001.sz", "data_json": [{"close": 42.51}]})
        assert args["data_json"] == [{"close": 12.10}]
        for missing in ("000001.SS", ""):
            assert "fetch_historical_data" in agent._execute_and_record_tool(tool, {"ticker": missing})["error"]
    signal = agent._prepare_tool_args("generate_trading_signal", {"ticker": "000001.SZ"})
    assert signal["context_data"]["indicators"]["indicators"]["ma"] == 12.10
    agent._execute_and_record_tool("fetch_historical_data", {"ticker": "000001.SZ"})
    assert not agent._prepare_tool_args("generate_trading_signal", signal)["context_data"]
    assert "data_json" not in agent._prepare_tool_args(tool, args)
    assert agent._prepare_tool_args(tool, {"ticker": "600036.SS"})["data_json"] == [{"close": 42.51}]
    agent._current_task_id = "second"
    assert "data_json" not in agent._prepare_tool_args(tool, {"ticker": "600036.SS"})


def test_chat_respects_book_switch_across_requests(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from agent.core import _build_native_system_prompt, _build_text_mode_system_prompt
    from agent.skill_registry import SkillRegistry
    from agent import streaming
    from platform_app.api import create_app
    from web.services import news
    from web.utils import persistence

    monkeypatch.setattr(persistence, "DATA_DIR", tmp_path)
    monkeypatch.setattr(persistence, "CHAT_SESSIONS_FILE", tmp_path / "chats.json")
    calls = []
    observed = []

    def search(query, top_k):
        calls.append(query)
        return {"results": [{"book": "测试来源", "excerpt": "技术形态"}]}

    class Agent:
        def __init__(self, llm_config):
            self.registry = SkillRegistry()

        def chat_stream(self, question):
            name = "search_finance_books"
            enabled = name in self.registry.tool_names
            observed.append((
                enabled, name in _build_native_system_prompt(self.registry),
                name in _build_text_mode_system_prompt(self.registry),
                bool(self.registry.get_tools_by_names([name])),
                "测试来源" in self.attached_context,
            ))
            if not enabled:
                with pytest.raises(ValueError, match="未知工具"):
                    self.registry.execute(name, {"query": question})
            yield {"type": "tool_result", "tool_name": "检查", "success": False}
            yield {"type": "final", "content": "已核对"}

    monkeypatch.setattr(news, "search_finance_books", search)
    monkeypatch.setattr(streaming, "StreamingTradingAgent", Agent)
    c = TestClient(create_app(tmp_path / "qa.sqlite"))
    for enabled in (False, True):
        assert c.put("/api/v1/skills/mounted", json=["RAG 知识库"] if enabled else []).is_success
        sid = c.post("/api/v1/chat/sessions").json()["id"]
        answer = c.post(f"/api/v1/chat/sessions/{sid}/messages", json={"content": "反抽"}).text
        assert ("已关闭本地书籍检索" in answer) == (not enabled)
        assert ("[B1]" in answer) == enabled
        assert "未成功" in answer and "已核对" in answer
    assert calls == ["反抽"]
    assert observed == [(False,) * 5, (True,) * 5]


def test_chat_replaces_tool_preamble_and_reconciles_saved_text(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from agent.streaming import StreamingTradingAgent
    from platform_app.api import create_app
    from web.utils import persistence

    def generate(self, question):
        yield {"type": "assistant_delta", "content": "正在查询"}
        yield {"type": "tool_call", "tool_name": "行情"}
        yield {"type": "tool_result", "success": True}
        yield {"type": "assistant_delta", "content": "[B1] "}
        yield {"type": "assistant_delta", "content": "`is_demo`\n"}
        yield {"type": "final", "content": "[B1] `is_demo`"}

    monkeypatch.setattr(persistence, "DATA_DIR", tmp_path)
    monkeypatch.setattr(persistence, "CHAT_SESSIONS_FILE", tmp_path / "chats.json")
    monkeypatch.setattr(persistence, "load_settings", lambda: {"llm_api_key": "test"})
    monkeypatch.setattr(StreamingTradingAgent, "chat_stream", generate)
    c = TestClient(create_app(tmp_path / "qa.sqlite"))
    c.put("/api/v1/skills/mounted", json=[]).raise_for_status()
    sid = c.post("/api/v1/chat/sessions").json()["id"]
    response = c.post(f"/api/v1/chat/sessions/{sid}/messages", json={"content": "测试"})
    events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
    assert events[-1]["type"] == "done"
    assert [(e["type"], e["text"]) for e in events if e["type"].startswith("assistant_")] == [
        ("assistant_delta", "正在查询"), ("assistant_replace", ""),
        ("assistant_delta", "[B1] "), ("assistant_delta", "`is_demo`\n"),
        ("assistant_replace", "[B1] `is_demo`"),
    ]
    saved = c.get("/api/v1/chat/sessions").json()[0]["messages"]
    assert saved[-1]["content"] == "[B1] `is_demo`"
