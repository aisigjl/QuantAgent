from datetime import date, timedelta
from types import SimpleNamespace
import sys
import pandas as pd
import pytest
from platform_app.api import create_app
from platform_app.finance import deep_market as dm, stock_room as room, personal


@pytest.fixture
def store(tmp_path):
    return create_app(tmp_path / "offline.db").state.store


def test_akshare_history_cache(store, monkeypatch):
    dates = pd.bdate_range(end=date.today(), periods=800)
    frame = pd.DataFrame(
        {
            "日期": dates,
            "开盘": 20,
            "最高": 22,
            "最低": 18,
            "收盘": 21,
            "成交量": 50,
            "成交额": 105000,
            "换手率": 1,
        }
    )
    calls = []

    def fetch(**kw):
        calls.append(kw["adjust"])
        return frame

    monkeypatch.setitem(
        sys.modules, "akshare", SimpleNamespace(stock_zh_a_hist_em=fetch)
    )
    monkeypatch.setattr(dm, "ak_rows", dm.collect)
    days = (date.today() - dates[0].date()).days
    for adj in ("qfq", "hfq"):
        rows = dm.adjusted(store, "601899", adj, days)
        assert len(rows) == 800 and rows[0]["adjust_type"] == adj
        assert dm.adjusted(store, "601899", adj, days) == rows
    assert calls == ["qfq", "hfq"]


def test_breadth_and_futures(store, monkeypatch):
    def spot():
        return pd.DataFrame({"代码": ["1", "2", "3", "1"], "涨跌幅": [1, -1, 0, 1]})

    def contract(symbol):
        assert symbol in {"AU0", "CU0", "SC0"}
        return pd.DataFrame(
            {"date": pd.bdate_range("2025-01-01", periods=25), "close": range(100, 125)}
        )

    monkeypatch.setitem(
        sys.modules,
        "akshare",
        SimpleNamespace(stock_zh_a_spot_em=spot, futures_zh_daily_sina=contract),
    )
    monkeypatch.setattr(dm, "ak_rows", dm.collect)
    result = dm.breadth(store, [])
    assert [result[k] for k in ("up", "down", "flat", "total")] == [1, 1, 1, 3]
    assert [
        r["symbol"] for r in dm.futures(store, "有色金属") + dm.futures(store, "石油")
    ] == ["AU0", "CU0", "SC0"]
    monkeypatch.setattr(dm, "ak_rows", lambda *_: [])
    with store.db() as db:
        db.execute("UPDATE market_source_snapshots SET fetched=0")
    assert dm.breadth(store, [])["scope"] == "全 A 股最近快照"
    assert all(r["cached"] for r in dm.futures(store, "金属"))
    with store.db() as db:
        db.execute("DELETE FROM market_source_snapshots")
    assert dm.breadth(store, [1, -1])["scope"] == "本地已覆盖报价"


@pytest.mark.parametrize(
    "ma,side", [(27.91, "breakouts"), (24, "redlines"), (25.16, None)]
)
def test_role_inputs_and_ma_direction(monkeypatch, ma, side):
    pack = dict(
        name="紫金矿业",
        quote={"price": 25.16},
        technical={"ma60": ma, "low_20d": 22.56},
        anchors=[],
        news=[{"id": "N1", "title": "公告"}],
        facts=[{"id": f"F{i}"} for i in range(1, 7)],
    )
    contexts = {}

    def generate(store, role, evidence, prompt):
        contexts[role] = set(evidence)

    monkeypatch.setattr(room, "generate", generate)
    r = room.report(None, pack)
    for key in ["breakouts", "redlines"]:
        assert any(x["field"] == "ma60" for x in r[key]) == (key == side)
    assert list(map(lambda x: contexts[x["role"]], r["sections"])) == [
        {"N1", "F3"},
        {"F2", "F4", "F5"},
        {"F2", "F5", "F6"},
    ]


def test_holdings_valuation(store):
    with store.db() as db:
        db.execute(
            "INSERT INTO user_positions VALUES('p','test','601899','紫金矿业',100,20,'2026-01-01')"
        )
        db.execute("UPDATE user_risk_profile SET total_cash=7500")
        db.execute(
            "INSERT OR REPLACE INTO security_master(symbol,name,exchange,latest_price,price_updated_at,updated_at) VALUES('601899','紫金矿业','SH',25,'2026-12-11','2026-12-11')"
        )
    h = personal.health(store)
    assert (
        h["max_position_pct"] == 0.25
        and h["unrealized_pnl"] == 500
        and h["market_value"] == 2500
    )
    assert next(c for c in h["cards"] if c["symbol"] == "601899")["latest_price"] == 25


def test_builtin_performance(monkeypatch):
    monkeypatch.setitem(sys.modules, "quantstats", None)
    p = dm.performance(
        [{"date": "2025-01-02", "equity": 105}, {"date": "2025-01-03", "equity": 100}],
        100,
    )
    assert p["win_rate"] == 0.5 and p["cvar95"] < 0 and p["payoff"] > 1
