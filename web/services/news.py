import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from urllib.parse import urlsplit, urlunsplit
import time
from hashlib import sha256
from html import escape
from pathlib import Path
from typing import Any



from skills.book_knowledge import search_finance_books
from skills.web_sources import _search_public_source


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
from web.utils.persistence import get_data_dir
UPLOADED_SKILLS_DIR = get_data_dir() / "uploaded_skills"

HEADLINES_PER_SOURCE = 12
NEWS_PATHS = {
    "cls": re.compile(r"/detail/\d+/?"),
    "sina": re.compile(r"/(?:[^/]+/)*\d{4}-\d{2}-\d{2}/doc-[\w-]+\.shtml"),
    "quantpedia": re.compile(r"/(?:blog/)?[a-z0-9]+(?:-[a-z0-9]+)+/?"),
}

BASE_SKILLS = [
    {"name": "RAG 知识库", "tool": "search_finance_books", "desc": "本地金融书籍片段检索"},
    {"name": "财经网页检索", "tool": "search_financial_web", "desc": "白名单财经网站检索"},
    {"name": "技术指标工具", "tool": "calculate_technical_indicators", "desc": "MA/MACD/RSI/ATR/ADX"},
    {"name": "风险框架", "tool": "risk_controls", "desc": "情景、触发、失效条件"},
    {"name": "行情获取", "tool": "fetch_historical_data", "desc": "历史 K 线与元数据"},
    {"name": "价格行为", "tool": "analyze_price_action", "desc": "支撑阻力与趋势结构"},
]


IMPACT_LABELS = {"HIGH": "高关注", "MED": "中关注", "LOW": "低关注"}
THEMES = {
    "macro": ("宏观与利率", "对照利率、汇率和股指的变动幅度与时序。"),
    "industry": ("行业与公司", "对照行业指数、代表标的与相对成交量。"),
    "flow": ("市场与资金", "核对资金流、市场宽度与成交量变化。"),
    "strategy": ("量化策略", "按市场状态检验因子表现、回撤和交易成本。"),
}
THEME_TERMS = {
    "strategy": ("量化", "因子", "回测", "动量策略", "momentum", "trend-following", "backtest", "factor"),
    "macro": ("利率", "央行", "美联储", "汇率", "降息", "加息", "通胀", "cpi", "财政", "国债", "非农", "关税", "federal reserve"),
    "industry": ("板块", "行业", "个股", "半导体", "消费电子", "财报", "业绩", "营收", "芯片", "公司", "earnings", "semiconductor"),
}

def _source_headlines(source: str) -> list[dict[str, Any]]:
    """Keep article links and cap each publisher independently."""
    news = {}
    for item in _search_public_source(source, ""):
        title = str(item.get("title") or "").strip()
        link = urlsplit(item["url"])
        if not title or not NEWS_PATHS[source].fullmatch(link.path):
            continue
        url = urlunsplit(("https", link.netloc, link.path.rstrip("/"), "", ""))
        if url in news:
            continue
        source_date = re.search(r"/(\d{4}-\d{2}-\d{2})/", link.path)
        news[url] = {
            "time": item.get("published_at") or (source_date[1] if source_date else "时间未知"),
            "source": item["source"],
            "title": title,
            "summary": item.get("summary") or title,
            "url": url,
            "impact": _estimate_impact(title),
        }
    # 财联社文章编号按发布顺序递增，新浪用文章链接中的日期。
    if source == "cls":
        return sorted(news.values(), key=lambda item: int(item["url"].rsplit("/", 1)[1]), reverse=True)[:HEADLINES_PER_SOURCE]
    if source == "sina":
        return sorted(news.values(), key=lambda item: item["time"], reverse=True)[:HEADLINES_PER_SOURCE]
    return list(news.values())[:HEADLINES_PER_SOURCE]


def _load_live_news() -> list[dict[str, Any]]:
    with ThreadPoolExecutor(max_workers=len(NEWS_PATHS)) as pool:
        batches = list(pool.map(_source_headlines, ("cls","sina")))
    return [item for group in zip_longest(*batches) for item in group if item is not None]


def _estimate_impact(text: str) -> str:
    high_terms = ["突发", "大涨", "大跌", "监管", "降息", "加息", "制裁", "财报", "突破"]
    med_terms = ["走强", "回流", "震荡", "关注", "政策", "资金", "汇率"]
    if any(term in text for term in high_terms):
        return "HIGH"
    if any(term in text for term in med_terms):
        return "MED"
    return "LOW"


def _news_key(index: int, item: dict[str, Any]) -> str:
    identity = "\n".join(str(item.get(field, "")) for field in ("source", "title", "url"))
    return f"{index}-{sha256(identity.encode()).hexdigest()[:16]}"


def _event_theme(item: dict[str, Any]) -> str:
    text = f"{item.get('title', '')} {item.get('summary', '')}".lower()
    return next(
        (theme for theme, terms in THEME_TERMS.items() if any(term in text for term in terms)),
        "flow",
    )


def _extract_skill_md_name(content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            name = stripped[2:].strip()
            if name:
                return name[:40]
    for line in content.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped.lstrip("#").strip()[:40] or "Uploaded Skill"
    return "Uploaded Skill"


def _slugify(text: str) -> str:
    raw = text.lower()
    slug = "".join(ch if ch.isalnum() else "_" for ch in raw)
    slug = "_".join(part for part in slug.split("_") if part)
    return slug[:48] or "uploaded_skill"

def article_detail(item):
    """Resolve abbreviated wire headings from the publisher's article page."""
    from skills.web_sources import _fetch_text, _validate_allowed_url
    from bs4 import BeautifulSoup
    try:
        page=BeautifulSoup(_fetch_text(_validate_allowed_url(item["url"]),timeout=4),"html.parser")
        meta=page.select_one('meta[property="og:title"]')
        title=meta.get("content","") if meta else page.title.get_text(strip=True) if page.title else ""
        body=page.select_one("article, #artibody, .article-content")
        desc=page.select_one('meta[name="description"], meta[property="og:description"]')
        summary=body.get_text(" ",strip=True) if body else desc.get("content","") if desc else ""
        return dict(item,title=title.strip() if len(title.strip())>=8 else item["title"],
                    summary=summary.strip()[:4000] or item.get("summary") or item["title"])
    except (OSError, ValueError, TimeoutError):
        return item
