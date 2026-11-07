"""Normalized event model and deterministic high-impact classification rules."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
from event_trigger.news import normalized_publication, stable_locator


EVENT_CATEGORIES = {
    "fed_rate_hike",
    "fed_rate_cut",
    "corporate_restructuring",
    "regulatory",
    "earnings",
    "geopolitical",
    "other",
}

_A_SHARE_PATTERN = re.compile(
    r"(?<!\d)(?:60[0135]\d{3}|68[89]\d{3}|000\d{3}|001\d{3}|002\d{3}|003\d{3}|300\d{3}|301\d{3})(?!\d)"
)


@dataclass(slots=True)
class MarketEvent:
    event_id: str
    source: str
    title: str
    summary: str
    url: str
    published_at: str
    fetched_at: str
    category: str
    severity: str
    tickers: list[str] = field(default_factory=list)
    benchmark: str = "^SSEC"
    matched_terms: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "MarketEvent":
        allowed = {item.name for item in cls.__dataclass_fields__.values()}
        return cls(**{key: value for key, value in payload.items() if key in allowed})

    @property
    def target(self) -> str:
        return self.tickers[0] if self.tickers else self.benchmark


def _contains_any(text: str, terms: tuple[str, ...]) -> list[str]:
    lowered = text.lower()
    return [term for term in terms if term.lower() in lowered]


def classify_event(title: str, summary: str = "", source: str = "") -> dict[str, Any]:
    """Classify a headline without an LLM so polling remains fast and auditable."""
    text = f"{title} {summary}".strip()
    lowered = text.lower()
    fed_terms = _contains_any(lowered, ("美联储", "联储", "fed", "fomc", "鲍威尔"))
    hike_terms = _contains_any(lowered, ("加息", "上调利率", "提高利率", "raise rates", "rate hike"))
    cut_terms = _contains_any(lowered, ("降息", "下调利率", "降低利率", "rate cut", "lower rates"))

    category = "other"
    matched: list[str] = []
    if fed_terms and hike_terms:
        category, matched = "fed_rate_hike", fed_terms + hike_terms
    elif fed_terms and cut_terms:
        category, matched = "fed_rate_cut", fed_terms + cut_terms
    else:
        category_rules: list[tuple[str, tuple[str, ...]]] = [
            ("corporate_restructuring", ("重组", "并购", "借壳", "资产注入", "控制权变更", "破产重整")),
            ("regulatory", ("立案调查", "行政处罚", "监管", "停牌核查", "退市风险", "制裁")),
            ("earnings", ("业绩预告", "业绩快报", "净利润", "预亏", "暴增", "暴跌", "超预期")),
            (
                "geopolitical",
                (
                    "战争", "开战", "空袭", "冲突升级", "紧急状态", "全面制裁",
                    "霍尔木兹海峡", "海峡关闭", "封锁海峡", "航道关闭", "海上封锁",
                ),
            ),
        ]
        for candidate, terms in category_rules:
            hits = _contains_any(lowered, terms)
            if hits:
                category, matched = candidate, hits
                break

    high_signal_terms = _contains_any(
        lowered,
        (
            "突发", "紧急", "重组", "并购", "加息", "降息", "立案调查", "停牌",
            "退市", "全面制裁", "战争", "开战", "暴增", "暴跌", "预亏", "超预期",
        ),
    )
    medium_signal_terms = _contains_any(lowered, ("政策", "监管", "财报", "业绩", "汇率", "风险"))
    if category in {"fed_rate_hike", "fed_rate_cut", "corporate_restructuring", "geopolitical"}:
        severity = "HIGH"
    elif high_signal_terms:
        severity = "HIGH"
    elif category != "other" or medium_signal_terms:
        severity = "MED"
    else:
        severity = "LOW"

    tickers = list(dict.fromkeys(_A_SHARE_PATTERN.findall(text)))
    if category in {"fed_rate_hike", "fed_rate_cut"}:
        benchmark = "^GSPC"
    elif source in {"财联社", "新浪财经"} or re.search(r"[\u4e00-\u9fff]", text):
        benchmark = "^SSEC"
    else:
        benchmark = "^GSPC"

    return {
        "category": category,
        "severity": severity,
        "tickers": tickers,
        "benchmark": benchmark,
        "matched_terms": list(dict.fromkeys(matched + high_signal_terms + medium_signal_terms)),
    }


def build_market_event(
    *,
    source: str,
    title: str,
    summary: str = "",
    url: str = "",
    published_at: str = "",
    fetched_at: str = "",
    source_id: str = "",
) -> MarketEvent:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    published_at = normalized_publication(published_at)
    fetched_at = fetched_at or now
    title = re.sub(r"\s+", " ", title or "").strip()
    summary = re.sub(r"\s+", " ", summary or title).strip()
    # Article identifiers survive title edits; never use fetch time as identity.
    locator = stable_locator(source_id, url)
    identity_parts = (source, locator) if locator else (source, published_at[:10], title)
    identity = "|".join(identity_parts)
    event_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    classification = classify_event(title, summary, source)
    return MarketEvent(
        event_id=event_id,
        source=source,
        title=title,
        summary=summary,
        url=url,
        published_at=published_at,
        fetched_at=fetched_at,
        **classification,
    )
