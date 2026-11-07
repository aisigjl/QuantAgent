"""Shared news identity, publication-time and feed eligibility rules."""
from datetime import datetime, timedelta, timezone
import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

CHINA_TZ = timezone(timedelta(hours=8))


def publication_time(value: str) -> datetime | None:
    """Chinese sources' timezone-less timestamps are Beijing time, never server time."""
    raw = str(value or "").strip()
    if not re.search(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", raw):
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=CHINA_TZ) if parsed.tzinfo is None else parsed
    except ValueError:
        return None


def normalized_publication(value: str) -> str:
    parsed = publication_time(value)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds") if parsed else ""


def display_publication(value: str, now: datetime | None = None) -> str:
    parsed = publication_time(value)
    if parsed is None:
        return "时间未知"
    local = parsed.astimezone(CHINA_TZ)
    current = (now or datetime.now(CHINA_TZ)).astimezone(CHINA_TZ)
    if local.date() == current.date():
        return local.strftime("%H:%M:%S")
    return local.strftime("%m-%d %H:%M" if local.year == current.year else "%Y-%m-%d %H:%M")


def article_url(value: str) -> str:
    """Drop tracking parameters, but retain query parameters identifying an article."""
    try:
        parts = urlsplit(str(value or ""))
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return ""
        path = parts.path.rstrip("/")
        if path.lower() in {"", "/roll", "/telegraph", "/index.html", "/index.shtml"}:
            return ""
        params = [(key, val) for key, val in parse_qsl(parts.query, keep_blank_values=True)
                  if not key.lower().startswith("utm_") and key.lower() not in
                  {"from", "spm", "source", "ref", "referrer"}]
        return urlunsplit(("https", parts.netloc.lower(), path, urlencode(sorted(params)), ""))
    except ValueError:
        return ""


def stable_locator(source_id: str = "", url: str = "") -> str:
    raw = str(source_id or "").strip()
    candidate = article_url(url)
    # The same CLS item arrives as a numeric source id or as a detail-page URL.
    for value in (raw, candidate):
        match = re.match(r"https?://(?:www\.|m\.)?cls\.cn/detail/(\d+)(?:[/?#]|$)", value)
        if match:
            return match.group(1)
    if raw and not raw.startswith(("http://", "https://")):
        return raw
    return article_url(raw) or candidate


def news_keys(item: dict) -> set[str]:
    """Match by any strong key, not just the first available one."""
    source = str(item.get("source") or "")
    keys = set()
    if item.get("event_id"):
        keys.add("id:" + str(item["event_id"]))
    locator = stable_locator(str(item.get("source_id") or ""), str(item.get("url") or ""))
    if locator:
        keys.add(f"locator:{source}:{locator}")
    else:
        title = re.sub(r"\s+", " ", str(item.get("title") or "")).strip()
        if title:
            parsed = publication_time(item.get("published_at"))
            day = parsed.astimezone(CHINA_TZ).date().isoformat() if parsed else ""
            keys.add(f"title:{source}:{day}:{title}")
    body = re.sub(r"\s+", " ", str(item.get("summary") or item.get("title") or "")).strip()
    published = normalized_publication(item.get("published_at"))
    if source and len(body) >= 20 and published:
        fingerprint = hashlib.sha256(f"{source}|{published}|{body}".encode("utf-8")).hexdigest()
        keys.add("content:" + fingerprint)
    return keys


def news_sort_key(item: dict) -> float:
    parsed = publication_time(item.get("published_at"))
    return parsed.timestamp() if parsed else float("-inf")


def is_feed_article(title: str, url: str) -> bool:
    """Exclude navigation and digest pages, not similar-but-distinct news stories."""
    text = re.sub(r"\s+", "", str(title or ""))
    if not text or "抓取失败" in text:
        return False
    if re.search(r"(?:快讯|新闻|要闻).{0,8}(?:汇总|一览|合集)|(?:早报|晚报|午报|盘前必读)", text):
        return False
    if text in {"半导体芯片", "财经", "股票", "滚动新闻", "财经新闻", "实时快讯"}:
        return False
    return bool(article_url(url))
