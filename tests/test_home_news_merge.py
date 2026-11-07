from datetime import datetime, timezone
import time

from event_trigger.monitor import EventMonitor
import web.pages.home as home
import gradio as gr
from web.pages.home import (
    _merge_news,
    _monitor_status_html,
    _monitor_ui_tick,
    _on_select_news,
    _normalize_news_item,
    _relative_update_text,
)


def test_auto_refresh_copy_and_toggle_share_the_same_state():
    class Monitor:
        enabled = True
        def snapshot(self):
            return {"running": True, "auto_update": self.enabled, "recent_events": []}
        def set_auto_update(self, enabled):
            self.enabled = enabled
    monitor = Monitor()
    for enabled in [False, True, False]:
        _, help_text = home._set_auto_update(monitor, enabled)
        assert help_text == home._auto_refresh_help(monitor.snapshot())
        assert "排队" not in help_text
        assert ("每 30 秒" in help_text) is enabled
        if not enabled:
            assert "一键检查新快讯" in help_text
        delta = home._monitor_ui_delta(monitor, [], {"mode": "manual"},
                                      "", "", "", "", "", 10, not enabled, "旧提示")
        assert delta[-2] is enabled
        assert delta[-1] == help_text
    assert home._news_status([{}]) == "共 1 条新闻 · 点击新闻查看解读"


def test_manual_refresh_uses_monitor_sources_without_enabling_auto(monkeypatch):
    class Monitor:
        calls = 0
        def snapshot(self):
            return {"running": True, "auto_update": False,
                    "recent_events": [{"event_id": "new", "title": "新快讯", "source": "测试", "severity": "LOW"}]}
        def poll_once(self):
            self.calls += 1
    monitor = Monitor()
    monkeypatch.setattr(home, "_load_live_news", lambda: (_ for _ in ()).throw(AssertionError("old fetch path")))
    rows, news, status = home._on_refresh_news(monitor, [{"title": "旧快讯"}])
    assert monitor.calls == 1
    assert len(rows) == len(news) == 1  # The monitor is authoritative, not the old browser list.
    assert news[0]["title"] == "新快讯"
    assert "点击新闻查看解读" in status
    assert monitor.snapshot()["auto_update"] is False


def test_importance_label_and_pause_status_are_explicit():
    for level, label in [("LOW", "低"), ("MED", "中"), ("HIGH", "高")]:
        item = {"title": "新闻", "impact": level}
        assert f"新闻重要性：{label}" in home._event_header_html(item)
        assert home._news_rows([item])[0][2] == level
    assert "自动刷新已暂停" not in home._monitor_status_html({"running": True, "auto_update": False})


def test_delta_skips_unchanged_values_and_adapts_interval():
    class Monitor:
        busy = False
        report = "完成的报告"

        def snapshot(self):
            return {"running": True, "analyzing": self.busy,
                    "recent_events": [], "source_health": {}}

        def get_event_report(self, event_id):
            return {"status": "complete", "report": self.report}

    monitor = Monitor()
    news = [{"title": "新闻", "source": "测试", "impact": "LOW", "time": "10:00"}]
    view = {"mode": "auto", "event_id": "selected"}
    displayed = home._monitor_ui_tick(monitor, news, view)
    news = displayed[1]
    delta = home._monitor_ui_delta(monitor, news, view, *displayed[2:], 10.0)
    assert all(value == gr.skip() for value in delta)
    monitor.busy = True
    delta = home._monitor_ui_delta(monitor, news, view, *displayed[2:], 10.0)
    assert delta[-1] == 2.0
    assert delta[0:3] == (gr.skip(), gr.skip(), gr.skip())
    monitor.report = "更新后的报告"
    delta = home._monitor_ui_delta(monitor, news, view, *displayed[2:], 2.0)
    assert delta[6] == "更新后的报告"
    monitor.busy = False
    delta = home._monitor_ui_delta(monitor, news, {"mode": "manual"},
                                  *displayed[2:4], "手动标题", "手动过程", "手动报告", 2.0)
    assert delta[4:7] == (gr.skip(), gr.skip(), gr.skip())
    assert delta[-1] == 10.0


def test_delta_compares_against_each_browser_not_a_global_cache():
    class Monitor:
        def snapshot(self):
            return {"running": True, "recent_events": []}

    news = [{"title": "新闻", "source": "测试"}]
    monitor = Monitor()
    displayed = home._monitor_ui_tick(monitor, news, {"mode": "manual"})
    first = home._monitor_ui_delta(monitor, news, {"mode": "manual"},
                                   *displayed[2:], 10.0)
    second = home._monitor_ui_delta(monitor, news, {"mode": "manual"},
                                    "旧的数量", *displayed[3:], 10.0)
    assert first[2] == gr.skip()
    assert second[2] == displayed[2]


def test_monitored_event_is_pinned_without_hiding_regular_news():
    monitored = [
        {
            "event_id": "event-1",
            "source": "测试事件",
            "title": "美联储降息",
            "url": "",
        }
    ]
    regular = [
        {
            "source": "财联社",
            "title": "A股市场快讯",
            "url": "https://www.cls.cn/detail/1",
        },
        {
            "source": "新浪财经",
            "title": "海外市场快讯",
            "url": "https://finance.sina.com.cn/2",
        },
    ]

    merged = _merge_news(monitored, regular)

    assert [item["title"] for item in merged] == [
        "美联储降息",
        "A股市场快讯",
        "海外市场快讯",
    ]


def test_news_merge_deduplicates_same_event_across_monitor_and_refresh():
    duplicate = {
        "source": "财联社",
        "title": "同一条快讯",
        "url": "https://www.cls.cn/detail/1",
    }

    assert _merge_news([duplicate], [duplicate]) == [duplicate]


def test_timer_does_not_overwrite_manually_selected_report():
    class FakeMonitor:
        def snapshot(self):
            return {
                "running": True,
                "phase": "监听中",
                "queue_size": 0,
                "source_health": {},
                "recent_events": [],
                "latest_report": "自动监控报告",
                "trace": [],
            }

    outputs = _monitor_ui_tick(FakeMonitor(), [], view_mode="manual")

    for output in outputs[-3:]:
        assert isinstance(output, dict)
        assert output.get("__type__") == "update"


def test_monitor_status_uses_friendly_badges_and_hides_empty_queue():
    now = datetime(2026, 7, 18, 10, 5, tzinfo=timezone.utc)
    html = _monitor_status_html(
        {
            "running": True,
            "analyzing": False,
            "queue_size": 0,
            "last_poll_at": "2026-07-18T10:04:45+00:00",
            "source_health": {
                "财联社": {"ok": True},
                "新浪财经": {"ok": False},
            },
        },
        now=now,
    )

    assert "部分新闻源暂不可用" in html
    assert "财联社已连接" in html
    assert "新浪财经暂不可用" in html
    assert "15 秒前更新" in html
    assert "待分析" not in html
    assert "2026-07-18T" not in html


def test_monitor_status_shows_analysis_queue_and_all_sources_failure():
    analyzing = _monitor_status_html(
        {
            "running": True,
            "analyzing": True,
            "queue_size": 2,
            "source_health": {"财联社": {"ok": True}, "新浪财经": {"ok": True}},
        }
    )
    unavailable = _monitor_status_html(
        {
            "running": True,
            "queue_size": 0,
            "source_health": {"财联社": {"ok": False}, "新浪财经": {"ok": False}},
        }
    )

    assert "正在分析" not in analyzing
    assert "待分析" not in analyzing
    assert "自动刷新正常" in analyzing
    assert "刷新暂不可用" in unavailable


def test_refresh_badge_only_appears_when_enabled_and_has_honest_startup_state():
    for health in [{}, {"财联社": {"ok": True}}, {"财联社": {"ok": False}}]:
        html = _monitor_status_html({"running": True, "auto_update": False, "source_health": health})
        assert "自动刷新" not in html
        assert "刷新暂不可用" not in html
        assert "尚未更新" in html
        assert "新浪财经等待连接" in html
    connecting = _monitor_status_html({"running": True, "auto_update": True})
    assert "正在连接新闻源" in connecting
    assert "自动刷新正常" not in connecting
    stopped = _monitor_status_html({"running": False, "auto_update": True})
    assert "正在连接新闻源" not in stopped


def test_relative_update_text_covers_minute_today_and_yesterday():
    now = datetime(2026, 7, 18, 10, 5, tzinfo=timezone.utc)

    assert _relative_update_text(None, now) == "尚未更新"
    assert _relative_update_text("invalid", now) == "尚未更新"
    assert _relative_update_text("2026-07-18T10:05:00Z", now) == "0 秒前更新"
    assert _relative_update_text("2026-07-18T10:04:01Z", now) == "59 秒前更新"
    assert _relative_update_text("2026-07-18T10:04:00Z", now) == "1 分钟前更新"
    assert _relative_update_text("2026-07-18T10:06:00Z", now) == "0 秒前更新"

    assert _relative_update_text("2026-07-18T10:02:00+00:00", now) == "3 分钟前更新"
    assert _relative_update_text("2026-07-18T08:20:00+00:00", now) == "今天 08:20 更新"
    assert _relative_update_text("2026-07-17T18:20:00+00:00", now) == "昨天 18:20 更新"


def test_clicking_monitored_event_opens_its_cached_report():
    event = {
        "event_id": "event-1",
        "time": "10:00:00",
        "source": "财联社",
        "title": "美联储宣布降息",
        "impact": "HIGH",
    }

    class FakeMonitor:
        def get_event_report(self, event_id):
            assert event_id == "event-1"
            return {"status": "complete", "report": "深度报告"}

        def snapshot(self):
            return {"phase": "形成结论", "recent_events": []}

    class Event:
        index = (0, 0)

    outputs = list(
        _on_select_news([event], True, True, True, True, Event(), monitor=FakeMonitor())
    )

    assert len(outputs) == 1
    assert outputs[0][2] == "深度报告"
    assert outputs[0][3] == {"mode": "auto", "event_id": "event-1"}


def test_timer_updates_only_the_selected_auto_event_report():
    class FakeMonitor:
        def snapshot(self):
            return {
                "running": True,
                "phase": "形成结论",
                "queue_size": 0,
                "source_health": {},
                "recent_events": [
                    {
                        "event_id": "selected",
                        "title": "用户正在阅读的事件",
                        "source": "财联社",
                        "severity": "HIGH",
                    },
                    {
                        "event_id": "newer",
                        "title": "后来出现的事件",
                        "source": "新浪财经",
                        "severity": "HIGH",
                    },
                ],
            }

        def get_event_report(self, event_id):
            return {"status": "complete", "report": f"报告 {event_id}"}

    outputs = _monitor_ui_tick(
        FakeMonitor(),
        [],
        view_state={"mode": "auto", "event_id": "selected"},
    )

    assert outputs[-1] == "报告 selected"
    assert "用户正在阅读的事件" in outputs[-3]


def test_important_news_click_runs_deep_report_end_to_end(tmp_path):
    completed_report = "## 重要事件研判\n\n### 1. 核心结论\n深度分析已经完成。"
    calls = []

    def analyzer(event, progress):
        calls.append(event.event_id)
        progress("评估市场影响", "## 正在形成深度报告")
        return completed_report

    monitor = EventMonitor(
        [],
        analyzer=analyzer,
        poll_interval=60,
        state_file=tmp_path / "state.json",
    )
    monitor.start()
    news_item = _normalize_news_item(
        {
            "time": "20:38:39",
            "source": "新浪财经",
            "title": "美股齐跌，霍尔木兹海峡再度完全关闭，油价大涨",
            "summary": "霍尔木兹海峡航运中断，国际油价快速上涨。",
            "url": "https://finance.sina.com.cn/example-important",
        }
    )

    class Event:
        index = (0, 0)

    first_click = list(
        _on_select_news([news_item], True, True, True, True, Event(), monitor=monitor)
    )[-1]
    view_state = first_click[-1]
    assert view_state["mode"] == "auto"
    assert "新闻快读" not in first_click[2]

    deadline = time.time() + 3
    while time.time() < deadline:
        cached = monitor.get_event_report(view_state["event_id"])
        if cached and cached["status"] == "complete":
            break
        time.sleep(0.02)

    timer_outputs = _monitor_ui_tick(monitor, [news_item], view_state=view_state)
    second_click = list(
        _on_select_news([news_item], True, True, True, True, Event(), monitor=monitor)
    )[-1]
    monitor.stop()

    assert timer_outputs[-1] == completed_report
    assert second_click[2] == completed_report
    assert len(calls) == 1


def test_ordinary_news_still_uses_quick_report(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(home.runtime_config, "snapshot", lambda: SimpleNamespace(api_key=""))
    monkeypatch.setattr(home, "search_finance_books", lambda *a, **kw: {"success": False})
    item = _normalize_news_item(
        {
            "time": "10:00:00",
            "source": "财联社",
            "title": "市场交投平稳，主要指数窄幅波动",
            "summary": "市场暂未出现明显方向。",
            "url": "https://www.cls.cn/detail/ordinary",
        }
    )

    class Event:
        index = (0, 0)

    outputs = list(_on_select_news([item], True, True, True, True, Event(), monitor=None))

    assert outputs[-1][3] == {"mode": "manual"}
    assert "## 基础新闻摘要" in outputs[-1][2]
    assert "未连接 AI 服务" in outputs[-1][2]
