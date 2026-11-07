from __future__ import annotations

import threading
import time
from datetime import datetime, timezone

from event_trigger.models import build_market_event, classify_event
from event_trigger.monitor import EventMonitor
from event_trigger.sources import StaticEventSource, cls_signature


FIXED_NOW = datetime(2026, 7, 17, 4, 0, 0, tzinfo=timezone.utc)


def test_pause_blocks_automatic_fetch_but_allows_manual_poll(tmp_path):
    source = StaticEventSource("test", [[]])
    monitor = EventMonitor([source], state_file=tmp_path / "state.json")
    monitor.set_auto_update(False)
    assert monitor.poll_once(automatic=True)["fetched"] == 0
    assert monitor.snapshot()["last_poll_at"] is None
    monitor.poll_once()
    assert monitor.snapshot()["last_poll_at"] is not None
    assert monitor.snapshot()["auto_update"] is False


def test_pause_discards_inflight_automatic_results(tmp_path):
    entered, release = threading.Event(), threading.Event()
    class Source:
        name = "test"
        def fetch(self):
            entered.set()
            assert release.wait(3)
            return [_event("美联储宣布降息", "inflight")]
    monitor = EventMonitor([Source()], state_file=tmp_path / "state.json", clock=lambda: FIXED_NOW)
    monitor._baseline_complete = True
    thread = threading.Thread(target=lambda: monitor.poll_once(automatic=True))
    thread.start()
    try:
        assert entered.wait(2)
        monitor.set_auto_update(False)
    finally:
        release.set()
        thread.join(3)
    assert not thread.is_alive()
    assert monitor.snapshot()["queue_size"] == 0
    assert monitor.snapshot()["recent_events"] == []


def test_pause_finishes_active_analysis_and_defers_queued_work(tmp_path, monkeypatch):
    entered, release, second = threading.Event(), threading.Event(), threading.Event()
    first = _event("美联储宣布降息", "first")
    later = _event("美联储再次降息", "second")
    def analyze(event, progress):
        if event.event_id == first.event_id:
            entered.set()
            assert release.wait(3)
        else:
            second.set()
        return "完成"
    monitor = EventMonitor([], analyzer=analyze, state_file=tmp_path / "state.json", cooldown_seconds=0,
                           auto_analyze=True, clock=lambda: FIXED_NOW)
    monkeypatch.setattr(monitor, "start", lambda: None)
    with monitor._lock:
        for event in [first, later]:
            monitor._enqueue(event)
            monitor._automatic_events.add(event.event_id)
    worker = threading.Thread(target=monitor._worker_loop)
    worker.start()
    try:
        assert entered.wait(2)
        monitor.set_auto_analyze(False)
        release.set()
        assert not second.wait(.35)
        assert monitor.get_event_report(first.event_id)["status"] == "complete"
        monitor.set_auto_analyze(True)
        assert second.wait(2)
    finally:
        release.set()
        monitor.stop()
        worker.join(3)


def _event(title: str, source_id: str):
    return build_market_event(
        source="财联社",
        source_id=source_id,
        title=title,
        summary=title,
        url=f"https://www.cls.cn/detail/{source_id}",
        published_at=FIXED_NOW.isoformat(),
        fetched_at=FIXED_NOW.isoformat(),
    )


def test_cls_signature_is_deterministic_and_sorted():
    params = {
        "app": "CailianpressWeb",
        "category": "",
        "last_time": 1700000000,
        "os": "web",
        "refresh_type": 1,
        "rn": 20,
        "sv": "8.4.6",
    }
    assert cls_signature(params) == "41509161771fae1234e752e93afd4f71"
    assert cls_signature(dict(reversed(list(params.items())))) == cls_signature(params)


def test_event_classification_and_target_routing():
    fed = classify_event("突发：美联储宣布降息25个基点", source="财联社")
    assert fed["category"] == "fed_rate_cut"
    assert fed["severity"] == "HIGH"
    assert fed["benchmark"] == "^GSPC"

    restructuring = classify_event("600519 公告筹划重大资产重组", source="新浪财经")
    assert restructuring["category"] == "corporate_restructuring"
    assert restructuring["tickers"] == ["600519"]
    assert restructuring["severity"] == "HIGH"

    geopolitical = classify_event(
        "美股齐跌，霍尔木兹海峡再度完全关闭，油价大涨",
        source="新浪财经",
    )
    assert geopolitical["category"] == "geopolitical"
    assert geopolitical["severity"] == "HIGH"


def test_stable_source_id_deduplicates_missing_publish_times():
    first = build_market_event(
        source="新浪财经", source_id="https://finance.sina.com.cn/a.html",
        title="某公司筹划重大重组", published_at="2026-07-17T04:00:00+00:00",
    )
    second = build_market_event(
        source="新浪财经", source_id="https://finance.sina.com.cn/a.html",
        title="某公司筹划重大重组", published_at="2026-07-17T04:01:00+00:00",
    )
    assert first.event_id == second.event_id


def test_first_poll_is_baseline_then_new_high_event_enqueues_once(tmp_path):
    old = _event("市场普通快讯", "old")
    high = _event("突发：美联储宣布降息25个基点", "high")
    low = _event("市场交投保持平稳", "low")
    source = StaticEventSource("fixture", [[old], [old, high, low], [old, high, low]])
    monitor = EventMonitor(
        [source],
        auto_analyze=True,
        state_file=tmp_path / "state.json",
        clock=lambda: FIXED_NOW,
    )

    assert monitor.poll_once()["enqueued"] == 0
    second = monitor.poll_once()
    assert second["enqueued"] == 1
    assert monitor.snapshot()["queue_size"] == 1
    assert monitor.get_event_report(high.event_id)["status"] == "analyzing"
    third = monitor.poll_once()
    assert third["enqueued"] == 0
    assert monitor.snapshot()["queue_size"] == 1


def test_one_source_failure_does_not_hide_healthy_source(tmp_path):
    class BrokenSource:
        name = "broken"

        def fetch(self):
            raise TimeoutError("boom")

    healthy = StaticEventSource("healthy", [[_event("普通基线", "baseline")]])
    monitor = EventMonitor(
        [BrokenSource(), healthy],
        state_file=tmp_path / "state.json",
        clock=lambda: FIXED_NOW,
    )
    result = monitor.poll_once()
    snapshot = monitor.snapshot()
    assert result["fetched"] == 1
    assert snapshot["source_health"]["broken"]["ok"] is False
    assert snapshot["source_health"]["healthy"]["ok"] is True
    assert snapshot["last_error"] is None


def test_analysis_worker_serializes_two_events(tmp_path):
    active = 0
    max_active = 0
    completed: list[str] = []
    lock = threading.Lock()

    def analyzer(event, progress):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
        progress("Agent 分析", event.title)
        time.sleep(0.08)
        with lock:
            active -= 1
            completed.append(event.event_id)
        return event.title

    monitor = EventMonitor(
        [],
        analyzer=analyzer,
        poll_interval=60,
        state_file=tmp_path / "state.json",
        clock=lambda: FIXED_NOW,
    )
    monitor.start()
    monitor.inject_test_event("突发：美联储宣布降息25个基点")
    monitor.inject_test_event("突发：美联储宣布加息25个基点")
    deadline = time.time() + 3
    while len(completed) < 2 and time.time() < deadline:
        time.sleep(0.02)
    monitor.stop()

    assert len(completed) == 2
    assert max_active == 1


def test_persisted_seen_ids_survive_monitor_rebuild(tmp_path):
    event = _event("突发：美联储宣布降息25个基点", "persist")
    state_path = tmp_path / "state.json"
    first = EventMonitor(
        [StaticEventSource("fixture", [[], [event]])],
        auto_analyze=True,
        state_file=state_path,
        clock=lambda: FIXED_NOW,
    )
    first.poll_once()
    assert first.poll_once()["enqueued"] == 1

    second = EventMonitor(
        [StaticEventSource("fixture", [[event], [event]])],
        state_file=state_path,
        clock=lambda: FIXED_NOW,
    )
    assert second.poll_once()["enqueued"] == 0
    assert second.poll_once()["enqueued"] == 0
