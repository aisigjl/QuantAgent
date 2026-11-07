"""Public breaking-news source adapters for CLS and Sina Finance."""

from __future__ import annotations

import hashlib
import html
import json
import re
import time
from datetime import datetime, timezone
from typing import Any, Callable, Protocol
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from event_trigger.models import MarketEvent, build_market_event
from event_trigger.news import is_feed_article
from skills.web_sources import search_financial_web


class EventSource(Protocol):
    name: str

    def fetch(self) -> list[MarketEvent]: ...


def cls_signature(params: dict[str, Any]) -> str:
    """Compute CLS' zero-key signature: md5(sha1(query sorted by key))."""
    query = urlencode(sorted((key, str(value)) for key, value in params.items()))
    sha1_hex = hashlib.sha1(query.encode("utf-8")).hexdigest()
    return hashlib.md5(sha1_hex.encode("utf-8")).hexdigest()


def _clean_text(value: str) -> str:
    value = html.unescape(str(value or ""))
    value = re.sub(r"<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


class ClsTelegraphSource:
    name = "财联社"
    endpoint = "https://www.cls.cn/v1/roll/get_roll_list"

    def __init__(self, timeout: float = 5.0, rows: int = 30):
        self.timeout = timeout
        self.rows = rows

    def _request_payload(self) -> dict[str, Any]:
        params: dict[str, Any] = {
            "app": "CailianpressWeb",
            "category": "",
            "last_time": int(time.time()),
            "os": "web",
            "refresh_type": 1,
            "rn": self.rows,
            "sv": "8.4.6",
        }
        params["sign"] = cls_signature(params)
        request = Request(
            f"{self.endpoint}?{urlencode(params)}",
            headers={
                "Accept": "application/json,text/plain,*/*",
                "Referer": "https://www.cls.cn/telegraph",
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
                ),
            },
        )
        with urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read(2_000_000).decode("utf-8", errors="ignore"))

    def fetch(self) -> list[MarketEvent]:
        payload = self._request_payload()
        data = payload.get("data") or {}
        rows = data.get("roll_data") or data.get("data") or []
        if not isinstance(rows, list):
            return []
        fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        events: list[MarketEvent] = []
        for item in rows:
            if not isinstance(item, dict):
                continue
            content = _clean_text(item.get("content") or item.get("title") or item.get("brief"))
            if not content:
                continue
            source_id = str(item.get("id") or item.get("roll_id") or item.get("article_id") or "")
            try:
                timestamp = int(item.get("ctime") or item.get("publish_time") or 0)
            except (TypeError, ValueError):
                timestamp = 0
            try:
                if timestamp > 100_000_000_000:
                    timestamp /= 1000  # Some upstream responses use milliseconds.
                published_at = (datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")
                                if timestamp > 0 else str(item.get("publish_time") or ""))
            except (ValueError, OverflowError, OSError):
                published_at = ""
            url = f"https://www.cls.cn/detail/{source_id}" if source_id else "https://www.cls.cn/telegraph"
            if not is_feed_article(content, url):
                continue
            events.append(build_market_event(
                source=self.name,
                source_id=source_id,
                title=content[:180],
                summary=content,
                url=url,
                published_at=published_at,
                fetched_at=fetched_at,
            ))
        return events


class SinaRollSource:
    name = "新浪财经"

    def __init__(
        self,
        searcher: Callable[..., dict[str, Any]] = search_financial_web,
    ):
        self.searcher = searcher

    def fetch(self) -> list[MarketEvent]:
        payload = self.searcher(
            "突发 加息 降息 重组 并购 监管 立案 业绩 制裁 冲突 市场",
            sources=["sina"],
            top_k=12,
        )
        if not payload.get("success"):
            raise RuntimeError("新浪财经新闻获取失败")
        rows = payload.get("results") or []
        fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        events: list[MarketEvent] = []
        for item in rows:
            title = _clean_text(item.get("title"))
            if not is_feed_article(title, str(item.get("url") or "")):
                continue
            events.append(build_market_event(
                source=self.name,
                source_id=str(item.get("url") or ""),
                title=title,
                summary=_clean_text(item.get("summary") or title),
                url=str(item.get("url") or "https://finance.sina.com.cn/roll/"),
                published_at=str(item.get("published_at") or ""),
                fetched_at=fetched_at,
            ))
        return events


class StaticEventSource:
    """Deterministic source used by unit tests and local demonstrations."""

    def __init__(self, name: str, batches: list[list[MarketEvent]]):
        self.name = name
        self.batches = list(batches)

    def fetch(self) -> list[MarketEvent]:
        if not self.batches:
            return []
        return self.batches.pop(0)
