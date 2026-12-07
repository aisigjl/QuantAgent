"""离线可靠性回归：不访问行情或模型 API。"""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.backtester import Backtester, SimpleMACrossoverStrategy
from web.utils.adapters import convert_backtest_to_plot_data
from agent.base_agent import BaseAgent
from agent.core import _compact_result_for_llm


def bars(closes, opens=None):
    opens = opens or closes
    return [dict(date=f"2026-01-{i+1:02}", open=o, close=c)
            for i, (o, c) in enumerate(zip(opens, closes))]


class BacktestReliability(unittest.TestCase):
    def test_next_open_execution_and_fee_budget(self):
        r = Backtester(1000, .01, 0).run("X", bars([20, 30], [10, 30]), [1, 0])
        buy = r.trades[0]
        self.assertEqual((buy.date, buy.price, buy.shares), ("2026-01-02", 30, 33))
        self.assertGreaterEqual(buy.cash_after, 0)
        self.assertEqual(r.final_value, r.equity_values[-1])
        self.assertEqual(r.final_value, 980.2)

    def test_last_signal_has_no_execution_bar(self):
        r = Backtester().run("X", bars([10, 11]), [0, 1])
        self.assertEqual(r.trades, [])
        self.assertEqual(len(convert_backtest_to_plot_data(r)["dates"]), 2)

    def test_daily_drawdown_includes_non_trade_days(self):
        r = Backtester(1000, 0, 0).run("X", bars([10, 10, 5, 10]), [1, 0, 0, 0])
        self.assertEqual(r.max_drawdown_pct, -50)
        chart = convert_backtest_to_plot_data(r)
        self.assertEqual(chart["drawdowns"], [0, 0, -50, 0])
        self.assertEqual(chart["equity_values"][-1], r.final_value)

    def test_reject_invalid_or_misaligned_data(self):
        for data, signals in [([], []), (bars([10]), []), (bars([10]), [2]),
                              (bars([float('nan')]), [0]), (bars([0]), [0]),
                              (list(reversed(bars([10, 11]))), [0, 0])]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                Backtester().run("X", data, signals)

    def test_strategy_keeps_non_default_index(self):
        df = pd.DataFrame(bars([4, 3, 2, 3, 4]), index=[10, 11, 12, 13, 14])
        result = SimpleMACrossoverStrategy(1, 2).generate_signals(df)
        self.assertEqual(result["signal"].tolist(), [0, 0, 0, 1, 0])

    def test_open_sell_and_terminal_cost(self):
        r = Backtester(1000, 0, 0).run("X", bars([10, 10, 20], [10, 10, 15]), [1, -1, 0])
        self.assertEqual(r.trades[-1].price, 15)
        self.assertEqual(r.final_value, 1500)
        loss = Backtester(1000, .01, 0).run("X", bars([10, 10]), [1, 0])
        self.assertEqual(loss.max_drawdown_pct, -1.98)


class AgentReliability(unittest.TestCase):
    def agent(self):
        # 构造无网络测试替身，避免创建真实客户端。
        a = BaseAgent.__new__(BaseAgent)
        a._raw_data = [{"close": 10}]
        a._raw_ticker = "OLD"
        a.used_demo_data = False
        a.name, a.model, a.tools = "test", "mock", []
        a.allowed_skills = ["fetch_historical_data"]
        a.max_steps, a.temperature, a._on_step = 1, 0, None
        a._build_runtime_prompt = lambda: "test"
        return a

    def test_ticker_bound_cache_and_failed_fetch(self):
        a = self.agent()
        self.assertNotIn("data_json", a._prepare_tool_args("analyze_price_action", {"ticker": "NEW"}))
        a._update_working_memory("fetch_historical_data", {"success": False})
        self.assertIsNone(a._raw_data)

    def test_run_clears_old_memory(self):
        a = self.agent()
        response = SimpleNamespace(choices=[SimpleNamespace(finish_reason="stop", message=SimpleNamespace(content="ok"))], usage=None)
        a.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(return_value=response))))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(a.run("new task"), "ok")
        self.assertIsNone(a._raw_data)
        self.assertIsNone(a._raw_ticker)

    def test_compact_observation_preserves_latest_and_demo(self):
        raw = {"success": True, "ticker": "X", "data": [{"close": i} for i in range(200)],
               "metadata": {"is_demo": True, "last_close": 199, "source": "demo"}, "_demo": True}
        observation = json.loads(json.dumps(_compact_result_for_llm("fetch_historical_data", raw)))
        self.assertTrue(observation["metadata"]["is_demo"])
        self.assertEqual(observation["recent_data"][-1]["close"], 199)
        self.assertLess(len(observation["recent_data"]), 200)

    def test_demo_tool_result_stops_agent(self):
        a = self.agent()
        tc = SimpleNamespace(id="1", function=SimpleNamespace(name="fetch_historical_data", arguments='{}'))
        response = SimpleNamespace(choices=[SimpleNamespace(finish_reason="tool_calls", message=SimpleNamespace(content="", tool_calls=[tc]))], usage=None)
        a.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=Mock(return_value=response))))
        a.registry = SimpleNamespace(execute=Mock(return_value={"success": True, "metadata": {"is_demo": True}}))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertIn("停止", a.run("analyze"))
        self.assertTrue(a.used_demo_data)
        self.assertIsNone(a._raw_data)


if __name__ == "__main__":
    unittest.main()
