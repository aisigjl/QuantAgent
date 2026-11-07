"""Deterministic feed/time/dedup regressions; never contact a news or LLM API."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone

import gradio as gr
import pytest

from event_trigger.models import build_market_event
from event_trigger.monitor import EventMonitor
from event_trigger.news import CHINA_TZ, article_url, display_publication, is_feed_article
from event_trigger.sources import ClsTelegraphSource, SinaRollSource, StaticEventSource
import web.pages.home as home

NOW = datetime(2026, 9, 8, 19, 0, tzinfo=CHINA_TZ)


def event(title="新闻内容", source_id="1", published="2026-09-08T10:58:00Z", **kwargs):
    return build_market_event(source="财联社", source_id=source_id,
                              url=f"https://www.cls.cn/detail/{source_id}",
                              title=title, published_at=published, **kwargs)


@pytest.mark.parametrize("value,expected", [
    ("2026-09-08T10:58:00Z", "18:58:00"),
    ("2026-09-08T18:58:00+08:00", "18:58:00"),
    ("2026-09-08 18:58:00", "18:58:00"),
    ("2026-09-07T23:59:00+08:00", "09-07 23:59"),
    ("2025-09-07T23:59:00+08:00", "2025-09-07 23:59"),
    ("2026-09-07T20:00:00Z", "04:00:00"),
    ("", "时间未知"), ("invalid", "时间未知"), ("2026-09-08", "时间未知"),
])
def test_publication_display_is_beijing_time_and_preserves_day(value, expected):
    assert display_publication(value, NOW) == expected


def test_missing_publication_never_inherits_fetch_time_or_bare_clock():
    missing = event(published="", fetched_at=NOW.isoformat())
    assert missing.published_at == ""
    item = home._normalize_news_item({"title": "某公司最新公告", "source": "财联社",
                                      "url": missing.url, "time": "18:49:37"})
    assert item["published_at"] == ""
    assert item["time"] == "时间未知"


def test_stable_identity_survives_title_edit_and_tracking_parameters():
    first = event("原始标题")
    changed = build_market_event(source="财联社", title="补充后的标题",
                                 url="http://www.cls.cn/detail/1?utm_source=app#fragment")
    assert first.event_id == changed.event_id
    assert article_url("https://finance.sina.com.cn/a.html?id=1&utm_source=app") != article_url(
        "https://finance.sina.com.cn/a.html?id=2&utm_source=app")


def test_merge_uses_url_even_when_legacy_ids_differ_but_not_similar_titles():
    newer = event("公告更新").to_dict()
    legacy = {**newer, "event_id": "old-format-id", "title": "公告原文",
              "url": newer["url"] + "?from=app"}
    separate = event("公告更新：另一家公司", "2").to_dict()
    assert home._merge_news([newer, separate], [legacy]) == [newer, separate]


def test_sort_uses_actual_instants_and_unknown_is_last():
    old = event("昨日新闻", "1", "2026-09-07T23:59:00+08:00").to_dict()
    new = event("今日新闻", "2", "2026-09-08T00:10:00+08:00").to_dict()
    unknown = event("时间未知的文章", "3", "").to_dict()
    assert home._merge_news([unknown, old, new], []) == [new, old, unknown]


@pytest.mark.parametrize("title,url", [
    ("今日A股市场重要快讯汇总｜2026年9月7日", "https://finance.sina.com.cn/a.html"),
    ("今日财经要闻一览", "https://finance.sina.com.cn/a.html"),
    ("半导体芯片", "https://www.cls.cn/subject/1"),
    ("财经首页", "https://finance.sina.com.cn/"),
    ("新浪滚动", "https://finance.sina.com.cn/roll/"),
])
def test_digests_and_navigation_are_not_feed_items(title, url):
    assert not is_feed_article(title, url)


def test_sina_unknown_time_and_filtering():
    source = SinaRollSource(searcher=lambda *a, **kw: {"success": True, "results": [
        {"title": "今日A股市场重要快讯汇总", "url": "https://finance.sina.com.cn/digest.html"},
        {"title": "某公司宣布重大重组", "url": "https://finance.sina.com.cn/article.html"},
    ]})
    result = source.fetch()
    assert len(result) == 1
    assert result[0].published_at == ""
    assert result[0].fetched_at


def test_sina_source_failure_is_not_reported_as_healthy():
    with pytest.raises(RuntimeError):
        SinaRollSource(searcher=lambda *a, **kw: {"success": False}).fetch()


def test_cls_seconds_milliseconds_and_absent_timestamp(monkeypatch):
    stamp = int(NOW.timestamp())
    source = ClsTelegraphSource()
    monkeypatch.setattr(source, "_request_payload", lambda: {"data": {"roll_data": [
        {"id": "1", "content": "第一条新闻", "ctime": stamp},
        {"id": "2", "content": "第二条新闻", "ctime": stamp * 1000},
        {"id": "3", "content": "第三条新闻"},
    ]}})
    first, second, unknown = source.fetch()
    assert first.published_at == second.published_at
    assert display_publication(first.published_at, NOW) == "19:00:00"
    assert unknown.published_at == ""


def test_monitor_updates_same_article_without_duplicate_analysis(tmp_path):
    first = event("美联储宣布降息", "1")
    changed = event("美联储宣布降息：补充说明", "1")
    monitor = EventMonitor([StaticEventSource("test", [[], [first], [changed]])],
                           state_file=tmp_path / "state.json", clock=lambda: NOW, auto_analyze=True)
    monitor.poll_once()
    assert monitor.poll_once()["enqueued"] == 1
    assert monitor.poll_once()["enqueued"] == 0
    assert monitor.snapshot()["recent_events"] == [changed.to_dict()]


def test_same_source_exact_body_and_timestamp_deduplicates_across_urls(tmp_path):
    title = "美联储宣布降息25个基点，同时发布最新政策声明全文"
    first, duplicate = event(title, "1"), event(title, "2")
    changed = event(title + "：补充后续发布会安排", "3")
    assert len(home._merge_news([first.to_dict(), duplicate.to_dict(), changed.to_dict()], [])) == 2
    monitor = EventMonitor([StaticEventSource("test", [[], [first], [duplicate]])],
                           state_file=tmp_path / "state.json", clock=lambda: NOW, auto_analyze=True)
    monitor.poll_once()
    assert monitor.poll_once()["enqueued"] == 1
    assert monitor.poll_once()["enqueued"] == 0
    recent = monitor.snapshot()["recent_events"]
    assert len(recent) == 1
    assert recent[0]["event_id"] == first.event_id
    assert monitor.get_event_report(recent[0]["event_id"])["status"] == "analyzing"


def test_unknown_old_and_future_items_do_not_auto_analyze(tmp_path):
    unknown = event("美联储宣布降息", "1", "")
    old = event("某公司并购", "2", "2026-09-07T10:00:00Z")
    future = event("突发加息", "3", "2027-01-01T00:00:00Z")
    monitor = EventMonitor([StaticEventSource("test", [[], [unknown, old, future]])],
                           state_file=tmp_path / "state.json", clock=lambda: NOW)
    monitor.poll_once()
    assert monitor.poll_once()["enqueued"] == 0
    assert monitor.snapshot()["queue_size"] == 0


def test_baseline_sorted_and_latest_twenty_preserved(tmp_path):
    rows = [event(f"新闻{i}", str(i), f"2026-09-08T10:{i:02}:00Z") for i in range(30)]
    monitor = EventMonitor([StaticEventSource("test", [list(reversed(rows))])],
                           state_file=tmp_path / "state.json", clock=lambda: NOW)
    monitor.poll_once()
    assert [r["title"] for r in monitor.snapshot()["recent_events"]] == [f"新闻{i}" for i in range(29, 9, -1)]


class Monitor:
    def __init__(self):
        self.events = [event().to_dict()]
        self.count = 0

    def snapshot(self):
        self.count += 1
        return {"running": True, "auto_update": False, "recent_events": deepcopy(self.events),
                "source_health": {"财联社": {"ok": True}}, "last_poll_at": NOW.isoformat()}


def test_every_load_reads_one_live_snapshot_and_tick_never_resurrects_stale_rows(monkeypatch):
    monkeypatch.setattr(home, "_load_live_news", lambda: pytest.fail("No startup search"))
    monitor = Monitor()
    initial = home._home_load_outputs(monitor)
    assert monitor.count == 1
    assert len(initial[0]) == 1
    monitor.events = [event("下一条快讯", "2").to_dict()]
    reloaded = home._home_load_outputs(monitor)
    assert reloaded[0][0][-1] == "下一条快讯"
    assert reloaded[4]["value"] is False
    tick = home._monitor_ui_tick(monitor, initial[1])
    assert tick[0] == reloaded[0]
    monitor.events = []
    assert home._monitor_ui_tick(monitor, initial[1])[0] == []


def test_empty_click_and_failed_standalone_fetch_never_use_demo_news(monkeypatch):
    monkeypatch.setattr(home, "search_financial_web", lambda *a, **kw: {"success": False})
    assert home._load_live_news() == []
    assert "暂无可解读" in list(home._on_select_news([], False, False, False, False, None))[0][2]


def test_gradio_load_binding_hydrates_rows_and_enables_timer_without_startup_data(monkeypatch):
    monkeypatch.setattr(home, "_load_live_news", lambda: pytest.fail("No build-time fetch"))
    monitor = Monitor()
    with gr.Blocks() as app:
        load, outputs = home.build_home_page(gr.State(), monitor)
        app.load(load, outputs=outputs, queue=False, show_progress="hidden")
    assert monitor.count == 0
    assert outputs[0].value["data"] == []
    assert outputs[-1].active is False
    dependency = next(d for d in app.config["dependencies"] if d["targets"][0][1] == "load")
    assert dependency["queue"] is False
    async def check():
        result = await app.process_api(dependency["id"], [])
        assert result["data"][0]["data"][0][-1] == "新闻内容"
        assert result["data"][-1]["active"] is True
        monitor.events = [event("刷新后的快讯", "2").to_dict()]
        result = await app.process_api(dependency["id"], [])
        assert result["data"][0]["data"][0][-1] == "刷新后的快讯"
    asyncio.run(check())
