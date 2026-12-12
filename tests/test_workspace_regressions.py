from types import SimpleNamespace

import pytest

from agent.core import TradingAgent
from agent.memory import MemoryStore
from platform_app.finance.distributions import cash_actions
from platform_app.finance.portfolio import adjustment_break
from skills.analyzer import generate_trading_signal


def test_affine_adjustment_distinguishes_regular_move_and_dividend():
    rows = [
        dict(close=11.26, adjusted_close=1601.83, spread=.10, adjusted_spread=12.50),
        dict(close=11.72, adjusted_close=1659.34, spread=.30, adjusted_spread=37.50),
    ]
    assert not adjustment_break(rows, 1)
    rows[1]["adjusted_close"] += 45
    assert adjustment_break(rows, 1)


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


def test_signal_uses_structured_result_for_the_requested_ticker_only():
    agent = SimpleNamespace(memory=MemoryStore(), _current_task_id="a")
    wm = agent.memory.get_current_working("a")
    wm.indicators = {"ticker": "300750.SZ", "indicators": {"rsi": {"rsi": 36.0}}}
    args = {"ticker": "300750.SZ", "context_data": {"indicators": {"rsi": 36.0}}}
    prepared = TradingAgent._prepare_tool_args(agent, "generate_trading_signal", args)
    assert generate_trading_signal(**prepared)["success"]
    other = TradingAgent._prepare_tool_args(agent, "generate_trading_signal", dict(args, ticker="000001.SZ"))
    result = generate_trading_signal(**other)
    assert not result["success"] and "rsi" in result["error"] and "AttributeError" not in result["error"]
