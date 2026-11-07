"""Offline archive + dashboard regressions. All writes use pytest temp directories."""
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

import gradio as gr

from event_trigger.archive import NewsArchive
from event_trigger.models import build_market_event
from event_trigger.monitor import EventMonitor
from event_trigger.news import CHINA_TZ
from event_trigger.sources import StaticEventSource
import web.components.recent_news as view
import web.pages.dashboard as dashboard

NOW = datetime(2026, 9, 10, 12, tzinfo=CHINA_TZ)


def event(id="1", at=NOW, title="突发：美联储宣布降息25个基点"):
    return build_market_event(source="财联社", source_id=id, title=title,
                              url=f"https://www.cls.cn/detail/{id}",
                              published_at=at.isoformat(), fetched_at=NOW.isoformat())


def test_five_calendar_days_beijing_time_and_restart(tmp_path):
    archive = NewsArchive(tmp_path)
    events = [event(str(n), NOW - timedelta(days=n)) for n in range(6)]
    midnight = event("midnight", datetime.fromisoformat("2026-09-05T16:00:00+00:00"))
    archive.record(events + [midnight], now=NOW)
    assert (tmp_path / "2026-09-06" / "high_events.json").exists()
    restored, errors = NewsArchive(tmp_path).recent(now=NOW)
    assert not errors and len(restored) == 6
    assert restored[-1]["event_id"] == midnight.event_id
    assert events[-1].event_id not in {row["event_id"] for row in restored}
    assert len(archive.recent(now=NOW + timedelta(days=1))[0]) == 4


def test_invalid_future_low_digest_and_missing_url_are_excluded(tmp_path):
    archive = NewsArchive(tmp_path)
    missing_time, missing_link = event("2"), event("3")
    missing_time.published_at = ""
    missing_link.url = "javascript:alert(1)"
    archive.record([event(), missing_time, missing_link, event("4", NOW + timedelta(seconds=1)),
                    event("5", title="普通资讯"), event("6", title="突发新闻汇总")], now=NOW)
    assert len(archive.recent(now=NOW)[0]) == 1


def test_repeated_ingestion_updates_and_downgrades_without_duplicates(tmp_path):
    archive = NewsArchive(tmp_path)
    original = event()
    archive.record([original, original], now=NOW)
    changed = event(title="突发：美联储宣布降息，补充声明")
    archive.record([changed], now=NOW)
    assert [row["title"] for row in archive.recent(now=NOW)[0]] == [changed.title]
    changed.severity = "MED"
    archive.record([changed], now=NOW)
    assert archive.recent(now=NOW)[0] == []


def test_concurrent_instances_and_corrupt_day_do_not_erase_valid_records(tmp_path):
    def write(n):
        NewsArchive(tmp_path).record([event(str(n))], now=NOW)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(write, range(20)))
    broken = tmp_path / "2026-09-09" / "high_events.json"
    broken.parent.mkdir()
    broken.write_text("broken", encoding="utf-8")
    rows, errors = NewsArchive(tmp_path).recent(now=NOW)
    assert len(rows) == 20 and errors
    assert not list(tmp_path.rglob("*.tmp"))


def test_home_baseline_manual_poll_pause_and_archive_failure(tmp_path, monkeypatch):
    source = StaticEventSource("财联社", [[event()], [event()], [event()]])
    archive = NewsArchive(tmp_path / "news")
    monitor = EventMonitor([source], state_file=tmp_path / "state.json", news_archive=archive, clock=lambda: NOW)
    assert monitor.poll_once()["enqueued"] == 0
    assert archive.recent(now=NOW)[0][0] == monitor.snapshot()["recent_events"][0]
    monitor.set_auto_update(False)
    assert monitor.poll_once(automatic=True)["fetched"] == 0
    monitor.poll_once()  # Manual polling remains available while paused.
    assert len(archive.recent(now=NOW)[0]) == 1
    monkeypatch.setattr(archive, "record", lambda *a, **kw: (_ for _ in ()).throw(OSError("test")))
    assert monitor.poll_once()["fetched"] == 1
    assert len(archive.recent(now=NOW)[0]) == 1


def test_news_render_links_dates_escape_and_no_change_skip(tmp_path, monkeypatch):
    archive = NewsArchive(tmp_path)
    archive.record([event(title='突发：<script>alert("x")</script>')], now=NOW)
    monkeypatch.setattr(view, "NewsArchive", lambda: type("Reader", (), {"recent": lambda self: archive.recent(now=NOW)})())
    html = view.load_recent_news()
    assert 'href="https://www.cls.cn/detail/1"' in html and 'rel="noopener noreferrer"' in html
    assert "2026-09-10" in html and "12:00" in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert view.refresh_recent_news(html) == (gr.skip(), html)
    assert "tabindex=\"0\"" in html


def test_market_cache_never_overwrites_independent_news(monkeypatch):
    monkeypatch.setattr(dashboard, "get_cached_market_analysis", lambda **kw: {
        "market_data": {"news_headlines": [{"title": "旧闻"}]}})
    with gr.Blocks() as app:
        load, outputs = dashboard.build_dashboard_page(gr.State())
    assert load()[7] == gr.skip()
    assert isinstance(outputs[7], gr.HTML)
    labels = [getattr(block, "value", None) for block in app.blocks.values()]
    assert labels.index("### 近日要闻") < labels.index("### 常用财经网站")
    def fail(**kwargs):
        raise ConnectionError("offline")
    monkeypatch.setattr(dashboard, "get_cached_market_analysis", fail)
    assert load()[7] == gr.skip()


def test_market_data_reuses_archive_with_publication_time(monkeypatch):
    import event_trigger.archive as storage
    import web.services.market_service as market
    monkeypatch.setattr(market, "_fetch_quotes", lambda *a: "")
    expected = event().to_dict()
    monkeypatch.setattr(storage.NewsArchive, "recent", lambda self: ([expected], False))
    result = market.fetch_market_data()
    assert result["news_headlines"] == [expected]
    prompt = market._serialize_market_data(result)
    assert expected["published_at"] in prompt and "不代表今日发生" in prompt


def build_preview():
    """Synthetic isolated UI fixture; never touches real archives or APIs."""
    from tempfile import TemporaryDirectory
    from web.components.styles import CUSTOM_CSS, QuantTerminalTheme
    temporary = TemporaryDirectory(prefix="quant-news-preview-")
    archive = NewsArchive(temporary.name)
    now = datetime.now(CHINA_TZ)
    archive.record([event(str(n), now - timedelta(hours=n * 3),
                          title=f"突发预览示例 {n + 1}：重要市场公告与政策动态，点击标题可查看来源页面")
                    for n in range(24)], now=now)
    # Demo labels intentionally don't influence classification used by the fixture.
    for day in range(3):
        archive.record([event(str(100 + day), now - timedelta(days=day))], now=now)
    view.NewsArchive = lambda: archive
    dashboard.get_cached_market_analysis = lambda **kw: {"cached_at": now.isoformat(), "market_data": {},
        "ai_analysis": {"market_summary": "隔离预览：仅用于验证排版，不调用行情或模型。"}}
    with gr.Blocks(css=CUSTOM_CSS, theme=QuantTerminalTheme(),
                   js="() => document.body.classList.add('dark')") as app:
        load, outputs = dashboard.build_dashboard_page(gr.State())
        app.load(load, outputs=outputs)
    app._preview_temp = temporary
    return app
