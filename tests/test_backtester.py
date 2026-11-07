import math

import pandas as pd
import pytest

from engine.backtester import Backtester, SimpleMACrossoverStrategy


def _rows(opens=(100, 110, 120, 130), closes=(105, 115, 125, 135)):
    return [
        {
            "date": f"2026-01-0{index + 1}",
            "open": float(open_price),
            "high": float(max(open_price, close_price) + 1),
            "low": float(min(open_price, close_price) - 1),
            "close": float(close_price),
            "volume": 1000,
        }
        for index, (open_price, close_price) in enumerate(zip(opens, closes))
    ]


def test_signal_executes_at_next_open_without_lookahead():
    result = Backtester(
        initial_capital=10_000,
        commission_rate=0,
        slippage=0,
    ).run("TEST", _rows(), [1, 0, -1, 0])

    assert [trade.action for trade in result.trades] == ["BUY", "SELL"]
    assert result.trades[0].signal_date == "2026-01-01"
    assert result.trades[0].date == "2026-01-02"
    assert result.trades[0].price == 110
    assert result.trades[1].signal_date == "2026-01-03"
    assert result.trades[1].date == "2026-01-04"
    assert result.trades[1].price == 130


def test_no_signal_keeps_initial_capital_and_zero_sharpe():
    result = Backtester(initial_capital=10_000).run("TEST", _rows(), [0, 0, 0, 0])
    assert result.trades == []
    assert result.final_value == 10_000
    assert result.total_return_pct == 0
    assert result.sharpe_ratio == 0


def test_open_position_is_forced_closed_at_last_close():
    result = Backtester(
        initial_capital=10_000,
        commission_rate=0,
        slippage=0,
    ).run("TEST", _rows(), [1, 0, 0, 0])
    assert result.trades[-1].action == "SELL (强制平仓)"
    assert result.trades[-1].date == "2026-01-04"
    assert result.trades[-1].price == 135
    assert result.trades[-1].signal_date is None


def test_commission_and_slippage_reduce_result_and_never_overdraw_cash():
    baseline = Backtester(
        initial_capital=10_000,
        commission_rate=0,
        slippage=0,
    ).run("TEST", _rows(), [1, 0, -1, 0])
    costly = Backtester(
        initial_capital=10_000,
        commission_rate=0.001,
        slippage=0.01,
    ).run("TEST", _rows(), [1, 0, -1, 0])
    assert costly.final_value < baseline.final_value
    assert all(trade.cash_after >= 0 for trade in costly.trades)


def test_signal_length_mismatch_is_rejected_instead_of_truncated():
    with pytest.raises(ValueError, match="信号长度"):
        Backtester().run("TEST", _rows(), [1, 0])


@pytest.mark.parametrize("rows, message", [([], "不能为空"), ([{"close": 1}], "缺少字段")])
def test_invalid_market_data_is_rejected(rows, message):
    with pytest.raises(ValueError, match=message):
        Backtester().run("TEST", rows, [])


def test_invalid_cost_configuration_is_rejected():
    with pytest.raises(ValueError, match="initial_capital"):
        Backtester(initial_capital=0)
    with pytest.raises(ValueError, match="commission_rate"):
        Backtester(commission_rate=-0.1)
    with pytest.raises(ValueError, match="slippage"):
        Backtester(slippage=-0.1)


def test_short_history_generates_no_ma_cross_signal():
    frame = pd.DataFrame(_rows(opens=(100, 101, 102), closes=(101, 102, 103)))
    signals = SimpleMACrossoverStrategy(short_window=2, long_window=5).generate_signals(frame)
    assert signals["signal"].tolist() == [0, 0, 0]
    assert math.isnan(signals["long_ma"].iloc[-1])
