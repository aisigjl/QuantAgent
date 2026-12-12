"""
Whitelisted public financial web sources.

Phase 1 implementation:
- CLS, Sina Finance, and Quantpedia public pages are fetched directly.
- Wind and Wanfang are represented as gated sources that require credentials/API.
- All outbound URLs are validated against a hardcoded allowlist.
"""

import html
import json
import re
import time
from datetime import datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse
from urllib.request import Request, urlopen


ALLOWED_DOMAINS = {
    "finance.eastmoney.com": "东方财富",
    "stock.10jqka.com.cn": "同花顺",
    "www.cls.cn": "财联社",
    "cls.cn": "财联社",
    "finance.sina.com.cn": "新浪财经",
    "www.wind.com.cn": "Wind",
    "wind.com.cn": "Wind",
    "www.wanfangdata.com.cn": "万方数据",
    "wanfangdata.com.cn": "万方数据",
    "quantpedia.com": "Quantpedia",
    "www.quantpedia.com": "Quantpedia",
}

SOURCE_ALIASES = {
    "all": "all",
    "cls": "cls",
    "财联社": "cls",
    "sina": "sina",
    "新浪": "sina",
    "新浪财经": "sina",
    "quantpedia": "quantpedia",
    "wind": "wind",
    "万得": "wind",
    "wanfang": "wanfang",
    "万方": "wanfang",
    "万方数据": "wanfang",
}

SOURCE_START_URLS = {
    "cls": [
        "https://www.cls.cn/",
        "https://www.cls.cn/telegraph",
    ],
    "sina": [
        "https://finance.sina.com.cn/",
        "https://finance.sina.com.cn/roll/",
    ],
    "quantpedia": [
        "https://quantpedia.com/QuantPedia",
    ],
}

GATED_SOURCES = {
    "wind": {
        "source": "Wind",
        "url": "https://www.wind.com.cn/",
        "status": "requires_account_or_api",
        "message": "Wind 数据通常需要终端、账号或授权 API；第一阶段未直接抓取网页内容。",
    },
    "wanfang": {
        "source": "万方数据",
        "url": "https://www.wanfangdata.com.cn/index.html",
        "status": "requires_account_or_api",
        "message": "万方论文/数据通常需要登录或机构权限；第一阶段未直接抓取受限内容。",
    },
}


class LinkExtractor(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__()
        self.base_url = base_url
        self.links: list[dict[str, str]] = []
        self._href: str | None = None
        self._text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        attrs_dict = dict(attrs)
        href = attrs_dict.get("href")
        if href:
            self._href = href
            self._text_parts = []

    def handle_data(self, data: str) -> None:
        if self._href:
            self._text_parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or not self._href:
            return
        title = _clean_text("".join(self._text_parts))
        if title and len(title) >= 4:
            self.links.append({
                "title": title,
                "url": urljoin(self.base_url, self._href),
            })
        self._href = None
        self._text_parts = []


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _clean_text(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _tokenize(text: str) -> list[str]:
    text = (text or "").lower()
    ascii_terms = re.findall(r"[a-z0-9_]{2,}", text)
    chinese = re.findall(r"[\u4e00-\u9fff]", text)
    terms = ascii_terms[:]
    terms.extend(chinese)
    terms.extend("".join(pair) for pair in zip(chinese, chinese[1:]))
    return terms


def _normalize_sources(sources: list[str] | str | None) -> list[str]:
    if not sources:
        return ["cls", "sina", "quantpedia", "wind", "wanfang"]
    if isinstance(sources, str):
        raw = [item.strip() for item in re.split(r"[,，\s]+", sources) if item.strip()]
    else:
        raw = [str(item).strip() for item in sources if str(item).strip()]

    normalized = []
    for item in raw:
        key = SOURCE_ALIASES.get(item.lower()) or SOURCE_ALIASES.get(item)
        if key == "all":
            return ["cls", "sina", "quantpedia", "wind", "wanfang"]
        if key and key not in normalized:
            normalized.append(key)
    return normalized or ["cls", "sina", "quantpedia"]


def _validate_allowed_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"不允许的 URL scheme: {parsed.scheme}")
    host = parsed.netloc.lower()
    if host not in ALLOWED_DOMAINS:
        raise ValueError(f"不在白名单内的域名: {host}")
    return url


def _fetch_text(url: str, timeout: float = 8.0) -> str:
    url = _validate_allowed_url(url)
    req = Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read(2_000_000)
        content_type = resp.headers.get("content-type", "")
    declared = re.search(r"charset\s*=\s*[\"']?([\w-]+)", content_type, flags=re.I)
    meta = re.search(rb"charset\s*=\s*[\"']?([\w-]+)", raw[:4096], flags=re.I)
    encodings = [declared.group(1) if declared else None, meta.group(1).decode('ascii') if meta else None,
                 'utf-8-sig', 'gb18030']
    for charset in filter(None, encodings):
        try:
            return raw.decode(charset)
        except (LookupError, UnicodeError):
            continue
    return raw.decode('utf-8', errors='replace')


def _extract_links(url: str, source_name: str) -> list[dict[str, Any]]:
    text = _fetch_text(url)
    parser = LinkExtractor(url)
    parser.feed(text)
    seen = set()
    results = []
    for link in parser.links:
        try:
            link_url = _validate_allowed_url(link["url"])
        except ValueError:
            continue
        key = (link["title"], link_url)
        if key in seen:
            continue
        seen.add(key)
        results.append({
            "source": source_name,
            "title": link["title"],
            "url": link_url,
            "summary": link["title"],
            "published_at": "",
            "fetched_at": _now_iso(),
        })
    return results


def _score_result(result: dict[str, Any], query_terms: list[str]) -> float:
    haystack = f"{result.get('title', '')} {result.get('summary', '')}".lower()
    score = 0.0
    for term in query_terms:
        if term and term.lower() in haystack:
            score += 1.0 if len(term) == 1 else 2.5
    return score


def _search_public_source(source_key: str, query: str) -> list[dict[str, Any]]:
    source_name = {
        "cls": "财联社",
        "sina": "新浪财经",
        "quantpedia": "Quantpedia",
    }[source_key]

    urls = list(SOURCE_START_URLS.get(source_key, []))
    if source_key == "quantpedia" and query:
        urls.insert(0, f"https://quantpedia.com/?s={quote_plus(query)}")

    all_results = []
    for url in urls:
        try:
            all_results.extend(_extract_links(url, source_name))
            time.sleep(0.2)
        except Exception as exc:
            all_results.append({
                "source": source_name,
                "title": f"{source_name} 抓取失败",
                "url": url,
                "summary": f"{type(exc).__name__}: {exc}",
                "published_at": "",
                "fetched_at": _now_iso(),
                "error": True,
            })

    query_terms = _tokenize(query)
    if not query_terms:
        return [item for item in all_results if not item.get("error")]

    scored = []
    for item in all_results:
        if item.get("error"):
            continue
        score = _score_result(item, query_terms)
        if score > 0:
            item = dict(item)
            item["score"] = round(score, 4)
            scored.append(item)
    scored.sort(key=lambda item: item.get("score", 0), reverse=True)
    return scored


def search_financial_web(
    query: str,
    sources: list[str] | str | None = None,
    top_k: int = 8,
) -> dict:
    """
    Search whitelisted financial websites for public information.

    Args:
        query: Keyword or question to search.
        sources: Optional source list: cls, sina, quantpedia, wind, wanfang, all.
        top_k: Maximum number of public results to return, 1-12.
    """
    query = (query or "").strip()
    if not query:
        return {"success": False, "query": query, "results": [], "errors": ["query 不能为空"]}

    try:
        top_k = max(1, min(int(top_k), 12))
    except Exception:
        top_k = 8

    selected = _normalize_sources(sources)
    results: list[dict[str, Any]] = []
    notices: list[dict[str, Any]] = []
    errors: list[str] = []

    for source in selected:
        if source in GATED_SOURCES:
            notices.append({**GATED_SOURCES[source], "fetched_at": _now_iso()})
            continue
        try:
            results.extend(_search_public_source(source, query))
        except Exception as exc:
            errors.append(f"{source}: {type(exc).__name__}: {exc}")

    results.sort(key=lambda item: item.get("score", 0), reverse=True)
    trimmed = results[:top_k]

    return {
        "success": bool(trimmed) or bool(notices),
        "query": query,
        "sources_requested": selected,
        "results": trimmed,
        "notices": notices,
        "count": len(trimmed),
        "fetched_at": _now_iso(),
        "allowlist": sorted(ALLOWED_DOMAINS),
        "errors": errors,
    }


def fetch_financial_source_url(url: str, max_chars: int = 1800) -> dict:
    """Fetch and summarize text from a single whitelisted URL."""
    try:
        max_chars = max(200, min(int(max_chars), 4000))
    except Exception:
        max_chars = 1800

    try:
        url = _validate_allowed_url((url or "").strip())
        raw = _fetch_text(url, timeout=10.0)
        title_match = re.search(r"<title[^>]*>(.*?)</title>", raw, flags=re.I | re.S)
        title = _clean_text(title_match.group(1)) if title_match else ""
        body_text = _clean_text(raw)
        return {
            "success": True,
            "source": ALLOWED_DOMAINS[urlparse(url).netloc.lower()],
            "title": title,
            "url": url,
            "excerpt": body_text[:max_chars],
            "fetched_at": _now_iso(),
            "error": None,
        }
    except Exception as exc:
        return {
            "success": False,
            "url": url,
            "excerpt": "",
            "fetched_at": _now_iso(),
            "error": f"{type(exc).__name__}: {exc}",
        }
