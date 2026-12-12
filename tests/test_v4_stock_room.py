from datetime import date, timedelta
from platform_app.api import create_app
from platform_app.finance import fact_pack as fp, stock_room as room, dashboard as desk
from platform_app.finance.live_events import selected_companies
import pytest


@pytest.fixture
def store(tmp_path):
    return create_app(tmp_path / "test.db").state.store


def test_news_filter():
    d = date(2026, 12, 11)

    def row(t, stamp):
        return dict(title=t, url="https://example.org/a", published_at=stamp, snippet=t)

    items = [
        row("紫金矿业回购", "2026-12-10"),
        row("紫金矿业回购", "2026-12-09"),
        row("无关公告", "2026-12-10"),
        row("紫金矿业旧闻", "2026-10-01"),
    ]
    assert [v["id"] for v in fp.select_news("601899", "紫金矿业", items, d)] == ["N1"]
    assert (
        fp.anchor_list("有色金属")[0][0] == "518880"
        and fp.anchor_list("非银行金融-证券")[0][0] == "512880"
    )


def test_history_maturity():
    day = date(2026, 1, 1)
    bars = [
        dict(date=str(day + timedelta(days=i)), close=10, low=9, high=11)
        for i in range(80)
    ]
    assert (
        fp.analogues(bars, [dict(roe=10, available_date="2027-01-01")])["sample_count"]
        == 0
    )
    r = fp.analogues(bars, [dict(roe=10, available_date="2025-01-01")])
    assert (
        r["sample_count"] == 5 and r["win_rate_10d"] == 0 and r["max_drawdown_10d"] < 0
    )


def test_plan_limits():
    p = dict(
        symbol="601899",
        quote={"price": 25},
        technical={"ma20": 24, "low_20d": 23, "high_20d": 26},
    )
    a = dict(
        equity=100000,
        account={"cash": 20000},
        holdings=[],
        max_single_position_pct=0.25,
        max_total_position_pct=0.8,
        max_single_trade_risk=1000,
    )
    r = room.size(p, a, room.Sizing(mode="343"))
    assert r["stop"] == 23 and r["loss"] <= 1000 and r["capital"] <= 20000
    assert sum(t["shares"] for t in r["tranches"]) == r["shares"] and all(
        t["shares"] % 100 == 0 for t in r["tranches"]
    )
    with pytest.raises(ValueError):
        room.size(p, a, room.Sizing(stop=25))


def test_scoped_news_and_alerts(store):
    assert list(
        selected_companies(
            store, [{"title": "紫金矿业回购", "snippet": "紫金矿业拟回购股份"}]
        )
    ) == ["601899"]
    holdings = [
        dict(
            symbol="601899", name="紫金矿业", ledger_id="book", avg_cost=10, shares=100
        )
    ]
    quotes = {"601899": dict(price=11, change_pct=2, as_of="2026-12-10")}
    alerts, pnl = desk.inspect_positions(store, holdings, quotes)
    assert alerts[0]["level"] == "protect" and pnl[0]["amount"] > 0
    with store.db() as db:
        db.execute("UPDATE position_protection SET stop=10.5")
    quotes["601899"]["price"] = 10
    assert desk.inspect_positions(store, holdings, quotes)[0][0]["level"] == "danger"


def test_pack_cached_offline(store, monkeypatch):
    from platform_app.finance import deep_market, sentiment
    monkeypatch.setattr(sentiment, "supplement", lambda *a: dict(
        items=[], status="unreachable", heat=None, heat_status="unavailable", social_status="unavailable"
    ))
    monkeypatch.setattr(deep_market, "adjusted", lambda *args: [])
    monkeypatch.setattr(deep_market, "ak_rows", lambda *args: [])
    monkeypatch.setattr(fp, "industry_source", lambda *_: None)
    count = []
    monkeypatch.setattr(
        fp,
        "quotes",
        lambda syms: count.append(1)
        or {
            "601899": dict(
                price=25, name="紫金矿业", as_of=str(date.today()), change_pct=1
            )
        },
    )
    monkeypatch.setattr(fp, "history", lambda *a: [])
    monkeypatch.setattr(fp, "announcements", lambda *a: None)
    monkeypatch.setattr(fp.event_sources, "search_public", lambda *a: None)
    v = fp.get_pack(store, "601899")
    assert (
        v["news_status"] == "unreachable"
        and v == fp.get_pack(store, "601899")
        and len(count) == 1
    )
    fp.get_pack(store, "601899", True)
    assert len(count) == 2
    monkeypatch.setattr(room, "generate", lambda *a: None)
    assert room.report(store, v)["mode"] == "facts"


def test_sessions(store, monkeypatch):
    monkeypatch.setattr(desk.deep_market, "ak_rows", lambda *args: [])
    monkeypatch.setattr(
        desk.market,
        "refresh_overview",
        lambda *_: {k: {"items": []} for k in ("US_INDEX", "HK_CN_ADR")},
    )
    monkeypatch.setattr(desk, "news", lambda *a: {"items": []})
    monkeypatch.setattr(desk.fp, "quotes", lambda *_: {})
    monkeypatch.setattr(desk, "generate", lambda *a: None)
    heads = [
        set(v["title"] for v in desk.build(store, s)["sections"].values())
        for s in ("pre_market", "intraday", "post_market")
    ]
    assert len(set.union(*heads)) == 9
