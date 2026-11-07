"""Historical event analog retrieval and deterministic market-window statistics."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from statistics import mean
from typing import Any

from skills.data_fetcher import fetch_historical_data


PROJECT_ROOT = Path(__file__).resolve().parent.parent
MACRO_EVENTS_FILE = PROJECT_ROOT / "data" / "knowledge" / "macro_events.json"
RATE_EVENT_TYPES = {"fed_rate_hike", "fed_rate_cut"}


def _parse_date(value: str | date | datetime) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value or "").strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(raw).date()
    except ValueError:
        return datetime.strptime(raw[:10], "%Y-%m-%d").date()


@lru_cache(maxsize=1)
def _load_macro_events() -> list[dict[str, Any]]:
    if not MACRO_EVENTS_FILE.exists():
        return []
    payload = json.loads(MACRO_EVENTS_FILE.read_text(encoding="utf-8"))
    return list(payload.get("events") or [])


def _round(value: float | None) -> float | None:
    return round(float(value), 4) if value is not None else None


def _return_pct(base: float, value: float) -> float:
    return (float(value) / float(base) - 1.0) * 100.0


def _select_rate_events(event_type: str, before: date, limit: int) -> list[dict[str, Any]]:
    matches = [
        event
        for event in _load_macro_events()
        if event.get("event_type") == event_type
        and _parse_date(event.get("decision_date", "1900-01-01")) < before
    ]
    matches.sort(key=lambda event: event.get("decision_date", ""), reverse=True)
    return matches[:limit]


def _calculate_event_window(
    event: dict[str, Any],
    rows: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    decision = _parse_date(event["decision_date"])
    normalized = []
    for row in rows:
        try:
            normalized.append((_parse_date(row["date"]), float(row["close"])))
        except (KeyError, TypeError, ValueError):
            continue
    normalized.sort(key=lambda item: item[0])

    prior = [item for item in normalized if item[0] < decision]
    after = [item for item in normalized if item[0] > decision]
    if not prior or not after:
        return None, f"{event['decision_date']} 缺少事件前后交易日数据"

    base_date, base_close = prior[-1]
    horizons = {1: 0, 3: 2, 5: 4}
    result: dict[str, Any] = {
        **event,
        "benchmark_base_date": base_date.isoformat(),
        "benchmark_base_close": _round(base_close),
    }
    for horizon, row_index in horizons.items():
        if len(after) > row_index:
            target_date, target_close = after[row_index]
            result[f"d{horizon}_date"] = target_date.isoformat()
            result[f"d{horizon}_return_pct"] = _round(_return_pct(base_close, target_close))
        else:
            result[f"d{horizon}_date"] = None
            result[f"d{horizon}_return_pct"] = None

    first_five = after[:5]
    window_returns = [_return_pct(base_close, close) for _day, close in first_five]
    result["max_rise_pct"] = _round(max(window_returns)) if window_returns else None
    result["max_drawdown_pct"] = _round(min(window_returns)) if window_returns else None
    return result, None


def _summarize(analogs: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {"sample_size": len(analogs)}
    for field in ("d1_return_pct", "d3_return_pct", "d5_return_pct", "max_rise_pct", "max_drawdown_pct"):
        values = [float(item[field]) for item in analogs if item.get(field) is not None]
        summary[f"average_{field}"] = _round(mean(values)) if values else None

    d5_values = [float(item["d5_return_pct"]) for item in analogs if item.get("d5_return_pct") is not None]
    if d5_values:
        positive_count = sum(value > 0 for value in d5_values)
        negative_count = sum(value < 0 for value in d5_values)
        summary["d5_positive_ratio"] = _round(positive_count / len(d5_values))
        summary["d5_direction_consistency"] = _round(max(positive_count, negative_count) / len(d5_values))
        summary["d5_dominant_direction"] = (
            "up" if positive_count > negative_count else "down" if negative_count > positive_count else "mixed"
        )
    else:
        summary.update({
            "d5_positive_ratio": None,
            "d5_direction_consistency": None,
            "d5_dominant_direction": "unavailable",
        })
    return summary


def _recent_context(event_day: date, ticker: str) -> dict[str, Any]:
    start = event_day - timedelta(days=35)
    payload = fetch_historical_data(ticker, start.isoformat(), event_day.isoformat(), "1d")
    metadata = payload.get("metadata") or {}
    if not payload.get("success") or payload.get("_demo") or metadata.get("is_demo"):
        return {
            "success": False,
            "ticker": ticker,
            "error": "真实近期行情不可用，未使用演示数据作为事件证据",
        }
    rows = list(payload.get("data") or [])
    if not rows:
        return {"success": False, "ticker": ticker, "error": "近期行情为空"}
    first_close = float(rows[0]["close"])
    last_close = float(rows[-1]["close"])
    return {
        "success": True,
        "ticker": ticker,
        "date_start": rows[0].get("date"),
        "date_end": rows[-1].get("date"),
        "row_count": len(rows),
        "change_pct": _round(_return_pct(first_close, last_close)),
        "source": metadata.get("source_name") or metadata.get("source"),
    }


def analyze_historical_analogs(
    event_type: str,
    event_time: str,
    benchmark: str = "^GSPC",
    limit: int = 3,
) -> dict:
    """Review the latest verified market windows for an event category.

    Rate decisions use the versioned FOMC calendar and one consolidated K-line
    request. Other event categories explicitly return the MVP limitation plus a
    recent-market context instead of inventing comparable events.
    """
    try:
        event_day = _parse_date(event_time)
    except (TypeError, ValueError) as exc:
        return {"success": False, "event_type": event_type, "error": f"event_time 无效: {exc}"}
    try:
        limit = max(1, min(int(limit), 5))
    except Exception:
        limit = 3

    event_type = str(event_type or "other").strip()
    benchmark = str(benchmark or "^GSPC").strip()
    if event_type not in RATE_EVENT_TYPES:
        return {
            "success": True,
            "event_type": event_type,
            "benchmark": benchmark,
            "analog_status": "unsupported_in_mvp",
            "analogs": [],
            "summary": {},
            "current_context": _recent_context(event_day, benchmark),
            "warnings": ["首版不伪造公司/监管事件的历史类比，仅展示近期真实行情上下文。"],
            "error": None,
        }

    selected = _select_rate_events(event_type, event_day, limit)
    if len(selected) < limit:
        return {
            "success": False,
            "event_type": event_type,
            "benchmark": benchmark,
            "analog_status": "insufficient_calendar_events",
            "analogs": [],
            "summary": {},
            "warnings": [f"事件日历仅找到 {len(selected)} 条早于当前事件的同方向记录。"],
            "error": "历史事件日历不足",
        }

    selected_dates = [_parse_date(item["decision_date"]) for item in selected]
    start = min(selected_dates) - timedelta(days=10)
    end = max(selected_dates) + timedelta(days=11)
    market_payload = fetch_historical_data(benchmark, start.isoformat(), end.isoformat(), "1d")
    metadata = market_payload.get("metadata") or {}
    if (
        not market_payload.get("success")
        or market_payload.get("_demo")
        or metadata.get("is_demo")
    ):
        return {
            "success": False,
            "event_type": event_type,
            "benchmark": benchmark,
            "analog_status": "real_market_data_unavailable",
            "analogs": [],
            "summary": {},
            "warnings": ["真实 K 线不可用；演示数据已被排除，未参与历史统计。"],
            "error": market_payload.get("error") or "真实 K 线不可用",
        }

    rows = list(market_payload.get("data") or [])
    analogs: list[dict[str, Any]] = []
    warnings: list[str] = []
    for event in selected:
        analog, warning = _calculate_event_window(event, rows)
        if analog:
            analogs.append(analog)
        if warning:
            warnings.append(warning)

    if not analogs:
        return {
            "success": False,
            "event_type": event_type,
            "benchmark": benchmark,
            "analog_status": "window_calculation_failed",
            "analogs": [],
            "summary": {},
            "warnings": warnings,
            "error": "没有可计算的历史事件窗口",
        }

    return {
        "success": len(analogs) == limit,
        "event_type": event_type,
        "benchmark": benchmark,
        "analog_status": "complete" if len(analogs) == limit else "partial",
        "analogs": analogs,
        "summary": _summarize(analogs),
        "data_source": metadata.get("source_name") or metadata.get("source"),
        "data_source_url": metadata.get("source_url"),
        "warnings": warnings,
        "error": None if len(analogs) == limit else "部分历史窗口不可用",
    }


def format_historical_analogs_markdown(payload: dict[str, Any]) -> str:
    """将历史样本整理成投资者可直接阅读的简明表格。"""
    if payload.get("analog_status") == "unsupported_in_mvp":
        context = payload.get("current_context") or {}
        if context.get("success"):
            return "暂未提供该类事件的历史对照；已获取标的近期行情，供后续走势研判。"
        return "暂未提供该类事件的历史对照，近期行情也暂时不可用。"
    analogs = payload.get("analogs") or []
    if not analogs:
        return "暂时无法取得可靠的历史行情，本次判断将更偏谨慎。"

    lines = [
        "| 决议日期 | 利率变动 | 次日 | 3个交易日后 | 5个交易日后 | 期间最好 | 期间最差 | 决议来源 |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for item in analogs:
        basis_points = float(item.get("basis_points") or 0)
        direction = "降息" if basis_points < 0 else "加息" if basis_points > 0 else "不变"
        change = f"{direction}{abs(basis_points) / 100:.2f}个百分点" if basis_points else direction
        lines.append(
            "| {date} | {change} | {d1:+.2f}% | {d3:+.2f}% | {d5:+.2f}% | {rise:+.2f}% | {drawdown:+.2f}% | [美联储公告]({url}) |".format(
                date=item.get("decision_date"),
                change=change,
                d1=float(item.get("d1_return_pct") or 0),
                d3=float(item.get("d3_return_pct") or 0),
                d5=float(item.get("d5_return_pct") or 0),
                rise=float(item.get("max_rise_pct") or 0),
                drawdown=float(item.get("max_drawdown_pct") or 0),
                url=item.get("source_url"),
            )
        )
    summary = payload.get("summary") or {}
    sample_size = int(summary.get("sample_size") or len(analogs))
    positive_count = round(float(summary.get("d5_positive_ratio") or 0) * sample_size)
    dominant = "整体偏强" if summary.get("d5_dominant_direction") == "up" else "整体偏弱"
    lines.append("")
    lines.append(
        f"**历史表现概览**：过去 {sample_size} 次同类事件后，市场次日平均"
        f" {float(summary.get('average_d1_return_pct') or 0):+.2f}%，5个交易日平均"
        f" {float(summary.get('average_d5_return_pct') or 0):+.2f}%；"
        f"其中 {positive_count} 次上涨，{dominant}。"
    )
    lines.append(
        f"观察期内平均最好表现为 {float(summary.get('average_max_rise_pct') or 0):+.2f}%，"
        f"平均最差表现为 {float(summary.get('average_max_drawdown_pct') or 0):+.2f}%。"
    )
    lines.append(f"*行情来源：{payload.get('data_source') or '公开市场行情'}；历史样本不代表未来表现。*")
    return "\n".join(lines)
