"""Threaded event poller with persisted deduplication and serialized analysis."""

from __future__ import annotations

import copy
import json
import logging
import queue
import random
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from event_trigger.models import MarketEvent, build_market_event
from event_trigger.archive import NewsArchive
from event_trigger.news import news_sort_key, news_keys
from event_trigger.sources import EventSource


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATE_FILE = PROJECT_ROOT / "data" / "cache" / "event_trigger_state.json"
ProgressCallback = Callable[[str, str | None], None]
Analyzer = Callable[[MarketEvent, ProgressCallback], str]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_datetime(value: str) -> datetime:
    raw = str(value or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class EventMonitor:
    REPORT_CACHE_LIMIT = 10

    def __init__(
        self,
        sources: list[EventSource],
        analyzer: Analyzer | None = None,
        *,
        poll_interval: float = 30.0,
        max_age_seconds: int = 600,
        cooldown_seconds: int = 600,
        state_file: Path | str = DEFAULT_STATE_FILE,
        clock: Callable[[], datetime] = _utc_now,
        news_archive: NewsArchive | None = None,
        auto_analyze: bool = False,
    ):
        self.sources = sources
        self.analyzer = analyzer or self._default_analyzer
        self.poll_interval = max(1.0, float(poll_interval))
        self.max_age_seconds = max(1, int(max_age_seconds))
        self.cooldown_seconds = max(0, int(cooldown_seconds))
        self.state_file = Path(state_file)
        self.clock = clock
        self.news_archive = news_archive or NewsArchive(self.state_file.parent / "news_archive")

        self._lock = threading.RLock()
        self._poll_lock = threading.Lock()
        self._stop = threading.Event()
        self._poll_wake = threading.Event()
        self._automatic_events: set[str] = set()
        self._auto_generation = 0
        self._queue: queue.Queue[MarketEvent] = queue.Queue()
        self._poll_thread: threading.Thread | None = None
        self._worker_thread: threading.Thread | None = None
        self._baseline_complete = False
        persisted = self._load_persisted_state()
        self._seen: dict[str, str] = dict(persisted.get("seen") or {})
        self._cooldowns: dict[str, str] = dict(persisted.get("cooldowns") or {})
        self._event_reports: dict[str, dict[str, Any]] = {}
        self._state: dict[str, Any] = {
            "running": False,
            "auto_update": True,
            "auto_analyze": bool(auto_analyze),
            "status": "idle",
            "phase": "等待启动",
            "last_poll_at": persisted.get("last_poll_at"),
            "source_health": {},
            "queue_size": 0,
            "latest_event": None,
            "latest_report": "",
            "analyzing": False,
            "analyzing_event_id": None,
            "last_error": None,
            "recent_events": [],
            "trace": [],
            "version": 0,
        }

    @staticmethod
    def _default_analyzer(event: MarketEvent, progress: ProgressCallback) -> str:
        progress("形成结论", None)
        return f"## 重要事件解读\n\n{event.title}\n\n本次解读暂未完成，请稍后再试。"

    def _load_persisted_state(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _persist_state(self) -> None:
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "seen": self._seen,
                "cooldowns": self._cooldowns,
                "last_poll_at": self._state.get("last_poll_at"),
            }
            self.state_file.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:
            pass

    def _bump(self) -> None:
        self._state["version"] = int(self._state.get("version", 0)) + 1
        self._state["queue_size"] = self._queue.qsize()

    def _trace(self, phase: str, body: str, status: str = "thinking") -> None:
        trace = self._state.setdefault("trace", [])
        trace.append({"phase": phase, "body": body, "status": status})
        del trace[:-12]

    def _progress(self, phase: str, partial_report: str | None = None) -> None:
        with self._lock:
            self._state["phase"] = phase
            if partial_report is not None:
                self._state["latest_report"] = partial_report
            self._trace(phase, "分析进展已更新", "thinking" if phase != "形成结论" else "success")
            self._bump()

    def _set_event_report(
        self,
        event_id: str,
        status: str,
        report: str,
    ) -> None:
        """Store one user-facing event report and keep only the newest ten."""
        with self._lock:
            # Reinsert an existing key so recently updated reports stay newest.
            previous = self._event_reports.pop(event_id, None) or {}
            self._event_reports[event_id] = {
                "event_id": event_id,
                "status": status,
                "report": report,
                "phases": previous.get("phases", []),
                "updated_at": self.clock().isoformat(timespec="seconds"),
            }
            while len(self._event_reports) > self.REPORT_CACHE_LIMIT:
                oldest = next(iter(self._event_reports))
                self._event_reports.pop(oldest, None)

    def get_event_report(self, event_id: str | None) -> dict[str, Any] | None:
        """Return a defensive copy of the cached report for one monitored event."""
        if not event_id:
            return None
        with self._lock:
            report = self._event_reports.get(str(event_id))
            return copy.deepcopy(report) if report else None

    def event_report_snapshot(self) -> list[dict[str, Any]]:
        """Expose newest-first cache metadata for tests and UI diagnostics."""
        with self._lock:
            return copy.deepcopy(list(reversed(list(self._event_reports.values()))))

    def start(self) -> None:
        with self._lock:
            if self._poll_thread and self._poll_thread.is_alive():
                return
            self._stop.clear()
            self._state.update({"running": True, "status": "starting", "phase": "建立新闻基线"})
            self._worker_thread = threading.Thread(
                target=self._worker_loop, name="event-analysis-worker", daemon=True
            )
            self._poll_thread = threading.Thread(
                target=self._poll_loop, name="event-source-poller", daemon=True
            )
            self._worker_thread.start()
            self._poll_thread.start()
            self._bump()

    def stop(self) -> None:
        self._stop.set()
        self._poll_wake.set()
        with self._lock:
            self._state.update({"running": False, "status": "stopped", "phase": "监听已停止"})
            self._bump()

    def _poll_loop(self) -> None:
        while not self._stop.is_set():
            self._poll_wake.clear()
            self.poll_once(automatic=True)
            jitter = random.uniform(0, min(3.0, self.poll_interval * 0.1))
            self._poll_wake.wait(self.poll_interval + jitter)

    def set_auto_update(self, enabled: bool) -> None:
        """Pause automatic work without interrupting the active analysis."""
        with self._lock:
            self._state["auto_update"] = bool(enabled)
            self._auto_generation += 1
            self._bump()
        if enabled:
            self.start()
        self._poll_wake.set()

    def poll_now_async(self) -> None:
        thread = threading.Thread(target=self.poll_once, name="event-manual-poll", daemon=True)
        thread.start()

    def set_auto_analyze(self, enabled: bool) -> None:
        """Explicit consent for background model calls; active work may finish."""
        with self._lock:
            self._state["auto_analyze"] = bool(enabled)
            self._bump()

    def _event_is_fresh(self, event: MarketEvent) -> bool:
        try:
            age = (self.clock().astimezone(timezone.utc) - _parse_datetime(event.published_at)).total_seconds()
            return -60 <= age <= self.max_age_seconds
        except Exception:
            return False

    def _cooldown_key(self, event: MarketEvent) -> str:
        return f"{event.category}:{event.target}"

    def _cooldown_ready(self, event: MarketEvent) -> bool:
        previous = self._cooldowns.get(self._cooldown_key(event))
        if not previous:
            return True
        try:
            elapsed = (self.clock().astimezone(timezone.utc) - _parse_datetime(previous)).total_seconds()
            return elapsed >= self.cooldown_seconds
        except Exception:
            return True

    def _remember_event(self, event: MarketEvent) -> None:
        stamp = self.clock().isoformat(timespec="seconds")
        self._seen[event.event_id] = stamp
        for key in news_keys(event.to_dict()):
            if key.startswith("content:"):
                self._seen[key] = stamp
        if len(self._seen) > 1000:
            newest = sorted(self._seen.items(), key=lambda item: item[1], reverse=True)[:800]
            self._seen = dict(newest)

    def _append_recent(self, event: MarketEvent) -> None:
        recent = self._state.setdefault("recent_events", [])
        incoming = event.to_dict()
        keys = news_keys(incoming)
        # Preserve report identity when an exact duplicate arrives under another URL.
        previous = next((item for item in recent if keys.intersection(news_keys(item))), None)
        if previous and previous.get("event_id"):
            event.event_id = previous["event_id"]
            incoming["event_id"] = event.event_id
        recent[:] = [item for item in recent if not keys.intersection(news_keys(item))]
        recent.insert(0, incoming)
        recent.sort(key=news_sort_key, reverse=True)
        del recent[20:]

    def _enqueue(self, event: MarketEvent, *, bypass_cooldown: bool = False) -> bool:
        if not bypass_cooldown and not self._cooldown_ready(event):
            return False
        initial_report = (
            "## 正在分析这条重要快讯\n\n"
            "事件已进入分析队列，正在补充新闻背景、书籍观点和历史表现。"
        )
        self._cooldowns[self._cooldown_key(event)] = self.clock().isoformat(timespec="seconds")
        # Create the report record before queueing. A user can click the row in the
        # short interval before the worker picks it up and must still enter deep mode.
        if event.event_id not in self._event_reports:
            self._set_event_report(event.event_id, "analyzing", initial_report)
        self._queue.put(event)
        self._append_recent(event)
        self._state["latest_event"] = event.to_dict()
        self._state["phase"] = "已捕获"
        self._trace("已捕获", f"{event.source}: {event.title}", "success")
        self._bump()
        return True

    def submit_for_analysis(self, event: MarketEvent) -> dict[str, Any] | None:
        """Idempotently promote a user-selected HIGH event into the deep-analysis queue."""
        if event.severity != "HIGH":
            return None
        with self._lock:
            if not self._state.get("running"):
                return None
            existing = self._event_reports.get(event.event_id)
            if existing:
                # Clicking an automatically queued item is now an explicit
                # manual request, even if automatic analysis was paused.
                self._automatic_events.discard(event.event_id)
                return copy.deepcopy(existing)
            self._remember_event(event)
            self._enqueue(event, bypass_cooldown=True)
            self._persist_state()
            return copy.deepcopy(self._event_reports.get(event.event_id))

    def poll_once(self, *, automatic: bool = False) -> dict[str, int]:
        with self._lock:
            generation = self._auto_generation
            if automatic and not self._state["auto_update"]:
                return {"fetched": 0, "enqueued": 0, "skipped": 0}
        if not self._poll_lock.acquire(blocking=False):
            return {"fetched": 0, "enqueued": 0, "skipped": 0}
        try:
            all_events: list[MarketEvent] = []
            source_health: dict[str, Any] = {}
            for source in self.sources:
                with self._lock:
                    if automatic and (not self._state["auto_update"] or generation != self._auto_generation):
                        return {"fetched": 0, "enqueued": 0, "skipped": 0}
                try:
                    events = source.fetch()
                    all_events.extend(events)
                    source_health[source.name] = {"ok": True, "count": len(events), "error": None}
                except Exception as exc:
                    source_health[source.name] = {
                        "ok": False,
                        "count": 0,
                        "error": f"{type(exc).__name__}: {exc}",
                    }

            enqueued = 0
            skipped = 0
            with self._lock:
                # Ignore in-flight results if the user paused, even if resumed meanwhile.
                if automatic and (not self._state["auto_update"] or generation != self._auto_generation):
                    return {"fetched": len(all_events), "enqueued": 0, "skipped": len(all_events)}
                self._state["source_health"] = source_health
                self._state["last_poll_at"] = self.clock().isoformat(timespec="seconds")
                self._state["status"] = "listening"
                if not self._baseline_complete:
                    for event in all_events:
                        self._remember_event(event)
                        self._append_recent(event)
                    self._baseline_complete = True
                    self._state["phase"] = "监听中"
                    self._trace("建立基线", f"已记录 {len(all_events)} 条现有快讯，不触发旧闻。", "success")
                else:
                    all_events.sort(key=lambda item: news_sort_key(item.to_dict()))
                    for event in all_events:
                        self._append_recent(event)
                        if event.event_id in self._seen or any(
                            key in self._seen for key in news_keys(event.to_dict()) if key.startswith("content:")
                        ):
                            skipped += 1
                            continue
                        self._remember_event(event)
                        if event.severity != "HIGH" or not self._event_is_fresh(event):
                            skipped += 1
                            continue
                        if not self._state["auto_analyze"]:
                            continue
                        if self._enqueue(event):
                            self._automatic_events.add(event.event_id)
                            enqueued += 1
                        else:
                            skipped += 1
                self._state["last_error"] = None if any(v["ok"] for v in source_health.values()) else "全部新闻源不可用"
                try:
                    self.news_archive.record(all_events, now=self.clock())
                except (OSError, ValueError, TypeError):
                    # Storage failure must not stop homepage polling or lose a prior archive.
                    logging.getLogger(__name__).exception("Failed to archive fetched news")
                self._bump()
                self._persist_state()
            return {"fetched": len(all_events), "enqueued": enqueued, "skipped": skipped}
        finally:
            self._poll_lock.release()

    def inject_test_event(self, title: str = "突发：美联储宣布降息25个基点") -> MarketEvent:
        now = self.clock().astimezone(timezone.utc).isoformat(timespec="seconds")
        event = build_market_event(
            source="测试事件",
            source_id=f"debug-{now}",
            title=title,
            summary="用于验证 Event Trigger、混合 RAG、历史复盘和 Agent 自动唤醒闭环。",
            url="",
            published_at=now,
            fetched_at=now,
        )
        with self._lock:
            self._remember_event(event)
            self._enqueue(event, bypass_cooldown=True)
            self._persist_state()
        return event

    def _worker_loop(self) -> None:
        while not self._stop.is_set():
            try:
                event = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            with self._lock:
                automatic = event.event_id in self._automatic_events
                if automatic and not self._event_is_fresh(event):
                    self._automatic_events.discard(event.event_id)
                    self._event_reports.pop(event.event_id, None)
                    self._queue.task_done()
                    self._bump()
                    continue
                deferred = automatic and not self._state["auto_analyze"]
                if deferred:
                    self._queue.put(event)
                    self._queue.task_done()
                else:
                    self._automatic_events.discard(event.event_id)
                    # Claim work under the same lock used by pause.
                    self._state["analyzing"] = True
                    self._state["analyzing_event_id"] = event.event_id
            if deferred:
                self._stop.wait(0.2)
                continue
            initial_report = (
                "## 正在分析这条重要快讯\n\n"
                "正在补充新闻背景，并查找相关书籍与历史表现。"
            )
            with self._lock:
                self._state["latest_event"] = event.to_dict()
                self._state["latest_report"] = initial_report
                self._state["phase"] = "读取新闻"
                self._state["analyzing"] = True
                self._state["analyzing_event_id"] = event.event_id
                self._set_event_report(event.event_id, "analyzing", initial_report)
                self._trace("读取新闻", "正在核对事件信息与来源。", "thinking")
                self._bump()

            def event_progress(phase: str, partial_report: str | None = None) -> None:
                # Publish phase changes only; drafts must not become public reports.
                with self._lock:
                    cached = self._event_reports.get(event.event_id)
                    if cached is not None and phase not in cached["phases"]:
                        cached["phases"].append(phase)
                self._progress(phase)

            try:
                print(f"[新闻解读 {event.event_id[:12]}] 来源：{'自动解读' if automatic else '用户请求'} | 标的：{event.target} | 新闻：{event.title[:100]}")
                report = self.analyzer(event, event_progress)
                with self._lock:
                    self._state["latest_report"] = report
                    self._state["phase"] = "形成结论"
                    self._set_event_report(event.event_id, "complete", report)
                    self._trace("形成结论", "事件影响与应对参考已经整理完成。", "success")
                    self._state["last_error"] = None
            except Exception as exc:
                failure_report = (
                    "## 本次解读暂未完成\n\n"
                    "新闻已经保存，但补充资料或综合判断暂时未能完成。"
                    "你可以稍后再次检查新快讯；后台监控仍会继续运行。"
                )
                with self._lock:
                    self._state["phase"] = "暂未完成"
                    self._state["last_error"] = f"{type(exc).__name__}: {exc}"
                    self._state["latest_report"] = failure_report
                    self._set_event_report(event.event_id, "failed", failure_report)
                    self._trace("形成结论", "本次解读暂未完成，稍后可重试。", "failure")
            finally:
                self._queue.task_done()
                with self._lock:
                    self._state["analyzing"] = False
                    self._state["analyzing_event_id"] = None
                    self._bump()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            self._state["queue_size"] = self._queue.qsize()
            return copy.deepcopy(self._state)
