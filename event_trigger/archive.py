"""Date-partitioned HIGH news from the homepage's existing ingestion pipeline."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import tempfile
import threading
from datetime import datetime, timedelta

from event_trigger.news import CHINA_TZ, is_feed_article, news_keys, news_sort_key, publication_time

DEFAULT_ARCHIVE_DIR = Path(__file__).resolve().parent.parent / "data" / "news"
_LOCK = threading.RLock()
log = logging.getLogger(__name__)


class NewsArchive:
    def __init__(self, root=DEFAULT_ARCHIVE_DIR):
        self.root = Path(root)

    def _read(self, path):
        if not path.exists():
            return []
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
            raise ValueError("Invalid news archive")
        return payload["events"]

    def record(self, events, *, now=None):
        """Record accepted fetch results, including baseline; never trigger analysis."""
        current = (now or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
        grouped = {}
        for event in events:
            item = event.to_dict()
            published = publication_time(item.get("published_at"))
            if not published or published > current or not is_feed_article(item["title"], item["url"]):
                continue
            day = published.astimezone(CHINA_TZ).date().isoformat()
            grouped.setdefault(day, []).append(item)
        with _LOCK:
            for day, incoming in grouped.items():
                path = self.root / day / "high_events.json"
                rows = self._read(path)
                before = list(rows)
                for item in incoming:
                    keys = news_keys(item)
                    rows = [row for row in rows if not keys.intersection(news_keys(row))]
                    if item["severity"] == "HIGH":
                        rows.append(item)
                rows.sort(key=news_sort_key, reverse=True)
                if rows == before:
                    continue
                path.parent.mkdir(parents=True, exist_ok=True)
                # Replace atomically so concurrent readers never see half a JSON file.
                temp_path = None
                try:
                    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                                     suffix=".tmp", delete=False) as handle:
                        temp_path = Path(handle.name)
                        json.dump({"schema_version": 1, "events": rows}, handle, ensure_ascii=False, indent=2)
                    os.replace(temp_path, path)
                finally:
                    if temp_path and temp_path.exists():
                        temp_path.unlink()

    def recent(self, *, now=None):
        """Today and the preceding four Beijing calendar days; no fabricated times."""
        current = (now or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
        first_day = current.date() - timedelta(days=4)
        rows, errors = [], False
        with _LOCK:
            for offset in range(5):
                day = current.date() - timedelta(days=offset)
                try:
                    rows.extend(self._read(self.root / day.isoformat() / "high_events.json"))
                except (OSError, ValueError, TypeError):
                    log.warning("Cannot read news archive for %s", day)
                    errors = True
        result, seen = [], set()
        for item in sorted((row for row in rows if isinstance(row, dict)), key=news_sort_key, reverse=True):
            published = publication_time(item.get("published_at"))
            if (item.get("severity") != "HIGH" or not published or published > current
                    or not first_day <= published.astimezone(CHINA_TZ).date() <= current.date()
                    or not is_feed_article(item.get("title", ""), item.get("url", ""))):
                continue
            keys = news_keys(item)
            if not seen.intersection(keys):
                result.append(item)
                seen.update(keys)
        return result, errors
