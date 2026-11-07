import gradio as gr

import skills.web_sources as web_sources
import web.services.market_service as market_service
from web.pages.dashboard import build_dashboard_page, _render_hot_stocks
from web.services.market_service import (
    _market_breadth,
    _sector_statistics,
    _serialize_market_data,
)


def _stock(name, sector, change, amount):
    return {
        "name": name,
        "code": "000001",
        "sector": sector,
        "price": 10.5,
        "open": 10.0,
        "prev_close": 9.8,
        "high": 10.8,
        "low": 9.9,
        "change_pct": change,
        "from_open_pct": 5.0,
        "amplitude_pct": 9.18,
        "range_position_pct": 66.67,
        "volume": 123456,
        "amount": amount,
    }


def _sina_line(code, name, open_price, previous, price, high, low, volume, amount):
    fields = [""] * 32
    fields[0] = name
    fields[1] = str(open_price)
    fields[2] = str(previous)
    fields[3] = str(price)
    fields[4] = str(high)
    fields[5] = str(low)
    fields[8] = str(volume)
    fields[9] = str(amount)
    fields[30] = "2026-09-10"
    fields[31] = "10:30:00"
    return f'var hq_str_{code}="{",".join(fields)}";'


def test_fetch_market_data_builds_rich_fields_and_both_market_sides(monkeypatch):
    monkeypatch.setattr(market_service, "INDEX_CODES", {"sh000001": "上证指数"})
    monkeypatch.setattr(market_service, "WATCHLIST", [
        ("sz000001", "上涨股", "银行"),
        ("sz000002", "下跌股", "地产"),
    ])

    quote_rows = {
        "sh000001": _sina_line("sh000001", "上证指数", 3180, 3190, 3200, 3220, 3170, 1e9, 4e11),
        "sz000001": _sina_line("sz000001", "上涨股", 10, 10, 11, 11.2, 9.9, 1000, 2e8),
        "sz000002": _sina_line("sz000002", "下跌股", 10, 10, 9, 10.1, 8.8, 800, 1e8),
    }
    monkeypatch.setattr(
        market_service,
        "_fetch_quotes",
        lambda codes: "\n".join(quote_rows[code] for code in codes),
    )
    monkeypatch.setattr(
        web_sources,
        "search_financial_web",
        lambda *_args, **_kwargs: {"success": True, "results": []},
    )

    result = market_service.fetch_market_data()
    index = result["indices"][0]
    assert index["open"] == 3180
    assert index["high"] == 3220
    assert index["amplitude_pct"] == 1.57
    assert result["market_breadth"]["advancers"] == 1
    assert result["market_breadth"]["decliners"] == 1
    assert result["hot_stocks"][0]["name"] == "上涨股"
    assert result["laggard_stocks"][0]["name"] == "下跌股"


def test_dashboard_llm_context_contains_richer_snapshot_and_scope_limits():
    stocks = [
        _stock("上涨股", "芯片", 3.0, 2e8),
        _stock("下跌股", "芯片", -1.0, 1e8),
    ]
    md = {
        "fetched_at": "2026-09-10T10:30:00",
        "indices": [{
            "name": "上证指数", "code": "sh000001", "price": 3200.0,
            "open": 3180.0, "prev_close": 3190.0, "high": 3220.0,
            "low": 3170.0, "change_pct": 0.31, "from_open_pct": 0.63,
            "amplitude_pct": 1.57, "range_position_pct": 60.0,
            "volume": 1e9, "amount": 4e11,
        }],
        "hot_stocks": [stocks[0]],
        "laggard_stocks": [stocks[1]],
        "market_breadth": _market_breadth(stocks),
        "sector_stats": _sector_statistics(stocks),
        "news_headlines": [{"source": "测试源", "title": "测试标题"}],
    }

    prompt = _serialize_market_data(md)
    for expected in [
        "采集时间：2026-09-10T10:30:00",
        "昨收 3190.00",
        "今开 3180.00",
        "最高/最低 3220.00/3170.00",
        "振幅 1.57%",
        "日内区间位置 60.0%",
        "成交量 123456",
        "上涨 1、下跌 1",
        "关注列表板块表现",
        "关注列表跌幅居前个股",
        "不能当作资金净流入",
        "不代表A股全市场",
    ]:
        assert expected in prompt


def test_dashboard_uses_observation_language_instead_of_technical_or_recommendation():
    with gr.Blocks() as app:
        build_dashboard_page(gr.State())
    markdown_values = {
        component.get("props", {}).get("value")
        for component in app.config["components"]
        if component.get("type") == "markdown"
    }
    assert "### 今日市场解读" in markdown_values
    assert "### 关注列表行情" in markdown_values
    assert "### 活跃个股观察" in markdown_values
    assert "## 今日智能盘面概览" in markdown_values
    assert "## 决策仪表盘" not in markdown_values
    assert "### 指数技术点评" not in markdown_values
    assert "### 热门个股推荐" not in markdown_values

    rendered = _render_hot_stocks([{
        "name": "样本股", "ticker": "000001", "reason": "成交活跃", "risk": "波动较大"
    }])
    assert "入选原因" in rendered
    assert "推荐理由" not in rendered
