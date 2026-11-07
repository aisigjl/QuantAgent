"""Process-wide EventMonitor singleton used by the Gradio application."""

from __future__ import annotations

import threading

from config.settings import settings
from event_trigger.monitor import EventMonitor
from event_trigger.archive import NewsArchive
from event_trigger.service import TriggeredEventAnalyzer
from event_trigger.sources import ClsTelegraphSource, SinaRollSource


_LOCK = threading.Lock()
_MONITOR: EventMonitor | None = None


def get_event_monitor() -> EventMonitor:
    global _MONITOR
    if _MONITOR is None:
        with _LOCK:
            if _MONITOR is None:
                _MONITOR = EventMonitor(
                    sources=[ClsTelegraphSource(), SinaRollSource()],
                    analyzer=TriggeredEventAnalyzer(),
                    poll_interval=settings.EVENT_POLL_INTERVAL_SECONDS,
                    max_age_seconds=settings.EVENT_MAX_AGE_SECONDS,
                    cooldown_seconds=settings.EVENT_COOLDOWN_SECONDS,
                    news_archive=NewsArchive(),
                    auto_analyze=settings.EVENT_AUTO_ANALYZE_ENABLED,
                )
    return _MONITOR
