"""Background polling and hydration must not imply permission to run a model."""
import json
import threading
from datetime import datetime, timezone, timedelta

from event_trigger.monitor import EventMonitor
from event_trigger.models import build_market_event
from event_trigger.sources import StaticEventSource
from web.services import market_service


NOW = datetime(2026, 9, 10, 4, tzinfo=timezone.utc)


def event(suffix, when=NOW):
    return build_market_event(source="fixture", title="美联储宣布降息25个基点" + suffix,
                              source_id=suffix, published_at=when.isoformat())


def test_default_polling_fetches_high_without_automatic_analysis(tmp_path):
    high = event("a")
    monitor = EventMonitor([StaticEventSource("fixture", [[], [high]])],
                           clock=lambda: NOW, state_file=tmp_path / "state.json")
    monitor.poll_once(automatic=True)
    assert monitor.poll_once(automatic=True)["enqueued"] == 0
    assert len(monitor.snapshot()["recent_events"]) == 1
    assert not monitor.snapshot()["auto_analyze"]
    assert monitor.snapshot()["auto_update"]


def test_manual_refresh_is_not_analysis_but_click_is(tmp_path):
    high = event("a")
    monitor = EventMonitor([StaticEventSource("fixture", [[], [high]])],
                           clock=lambda: NOW, state_file=tmp_path / "state.json")
    monitor.poll_once()
    assert monitor.poll_once()["enqueued"] == 0
    monitor._state["running"] = True
    assert monitor.submit_for_analysis(high)["status"] == "analyzing"
    assert monitor.snapshot()["queue_size"] == 1
    assert high.event_id not in monitor._automatic_events


def test_enabling_only_analyzes_new_events_and_refresh_pause_is_independent(tmp_path):
    first, second = event("a"), event("b")
    monitor = EventMonitor([StaticEventSource("fixture", [[], [first], [first, second]])],
                           clock=lambda: NOW, state_file=tmp_path / "state.json")
    monitor.poll_once()
    monitor.poll_once()
    monitor.set_auto_analyze(True)
    assert monitor.poll_once()["enqueued"] == 1
    assert monitor.get_event_report(first.event_id) is None
    assert monitor.get_event_report(second.event_id)
    monitor.set_auto_update(False)
    assert monitor.snapshot()["auto_analyze"]


def test_expired_automatic_queue_never_reaches_analyzer(tmp_path):
    calls = []
    monitor = EventMonitor([], analyzer=lambda *a: calls.append(a), auto_analyze=True,
                           clock=lambda: NOW, state_file=tmp_path / "state.json")
    old = event("old", NOW - timedelta(hours=2))
    with monitor._lock:
        monitor._enqueue(old)
        monitor._automatic_events.add(old.event_id)
    worker = threading.Thread(target=monitor._worker_loop)
    worker.start()
    try:
        monitor._queue.join()
        assert calls == []
        assert monitor.get_event_report(old.event_id) is None
    finally:
        monitor.stop()
        worker.join(2)


def test_manual_click_promotes_deferred_item(tmp_path):
    monitor = EventMonitor([], clock=lambda: NOW, state_file=tmp_path / "state.json")
    high = event("a")
    monitor._state["running"] = True
    monitor._enqueue(high)
    monitor._automatic_events.add(high.event_id)
    monitor.submit_for_analysis(high)
    assert high.event_id not in monitor._automatic_events
    assert monitor.snapshot()["queue_size"] == 1


def test_cold_dashboard_load_never_fetches_or_generates(monkeypatch, tmp_path):
    monkeypatch.setattr(market_service, "CACHE_FILE", tmp_path / "market.json")
    def forbidden(*a, **kw):
        raise AssertionError("A page load must not do network or model work")
    monkeypatch.setattr(market_service, "fetch_market_data", forbidden)
    monkeypatch.setattr(market_service, "generate_ai_analysis", forbidden)
    result = market_service.get_cached_market_analysis(cache_only=True)
    assert not result["cached_at"] and "尚未生成" in result["ai_analysis"]["market_summary"]


def test_old_cache_remains_readable_without_hidden_generation(monkeypatch, tmp_path):
    path = tmp_path / "market.json"
    path.write_text(json.dumps({"schema_version": market_service.MARKET_CACHE_SCHEMA_VERSION,
                               "cached_at": "2020-01-01T10:00:00", "market_data": {},
                               "ai_analysis": {"market_summary": "已有解读"}}), encoding="utf-8")
    monkeypatch.setattr(market_service, "CACHE_FILE", path)
    result = market_service.get_cached_market_analysis(cache_only=True)
    assert result["is_cached"] and result["is_stale"]
    assert result["ai_analysis"]["market_summary"] == "已有解读"
