from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from event_trigger.monitor import EventMonitor


class AdvancingClock:
    def __init__(self):
        self.value = datetime(2026, 7, 18, 4, 0, tzinfo=timezone.utc)

    def __call__(self):
        self.value += timedelta(seconds=1)
        return self.value


def test_event_report_cache_is_keyed_and_bounded_to_ten(tmp_path):
    monitor = EventMonitor(
        [],
        analyzer=lambda event, progress: f"报告：{event.title}",
        poll_interval=60,
        state_file=tmp_path / "state.json",
        clock=AdvancingClock(),
    )
    monitor.start()
    event_ids = [monitor.inject_test_event(f"突发：第 {index} 次降息").event_id for index in range(12)]

    deadline = time.time() + 5
    while time.time() < deadline:
        # Queue.empty() can be true between dequeue and the worker's state update.
        cached = monitor.get_event_report(event_ids[-1])
        if cached and cached["status"] == "complete":
            break
        time.sleep(0.02)
    monitor.stop()

    reports = monitor.event_report_snapshot()
    assert len(reports) == 10
    assert monitor.get_event_report(event_ids[0]) is None
    assert monitor.get_event_report(event_ids[-1])["status"] == "complete"
    assert monitor.get_event_report(event_ids[-1])["report"] == "报告：突发：第 11 次降息"


def test_failed_analysis_is_cached_without_internal_error_details(tmp_path):
    def fail(_event, _progress):
        raise RuntimeError("secret backend detail")

    monitor = EventMonitor(
        [],
        analyzer=fail,
        poll_interval=60,
        state_file=tmp_path / "state.json",
    )
    monitor.start()
    event = monitor.inject_test_event()
    deadline = time.time() + 3
    while time.time() < deadline:
        cached = monitor.get_event_report(event.event_id)
        if cached and cached["status"] == "failed":
            break
        time.sleep(0.02)
    monitor.stop()

    cached = monitor.get_event_report(event.event_id)
    assert cached["status"] == "failed"
    assert "本次解读暂未完成" in cached["report"]
    assert "secret backend detail" not in cached["report"]


def test_failed_analysis_does_not_publish_unvalidated_draft(tmp_path):
    evidence = "### 1. 核心结论\n已有书籍与历史依据。"

    def fail(_event, progress):
        progress("形成结论", evidence)
        raise ConnectionError("private upstream detail")

    monitor = EventMonitor(
        [],
        analyzer=fail,
        poll_interval=60,
        state_file=tmp_path / "state.json",
    )
    monitor.start()
    event = monitor.inject_test_event()
    deadline = time.time() + 3
    while time.time() < deadline:
        cached = monitor.get_event_report(event.event_id)
        if cached and cached["status"] == "failed":
            break
        time.sleep(0.02)
    monitor.stop()

    report = monitor.get_event_report(event.event_id)["report"]
    assert "已有书籍与历史依据" not in report
    assert "本次解读暂未完成" in report
    assert "private upstream detail" not in report
