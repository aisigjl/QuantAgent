"""Dated cash distributions for the stock-pool backtest, frozen with the run."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import re

import requests

from .deep_market import snapshot
from .quality import Action


def source_url(symbol):
    code = ("SH" if symbol.startswith("6") else "SZ") + symbol
    return "https://emweb.securities.eastmoney.com/PC_HSF10/BonusFinancing/PageAjax?code=" + code


def load_plans(store, symbol):
    def fetch():
        response = requests.get(source_url(symbol), timeout=8)
        response.raise_for_status()
        rows = response.json()["fhyx"]
        if not isinstance(rows, list) or any(
            not isinstance(r, dict) or r.get("SECURITY_CODE") != symbol for r in rows
        ):
            raise ValueError("分红记录标的或格式不符")
        return rows

    try:
        plans, stale = snapshot(store, "distributions:" + symbol, 6 * 3600, fetch)
    except (requests.RequestException, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{symbol} 无法核验分红实施记录，请稍后重试") from exc
    if stale or not plans:
        raise ValueError(f"{symbol} 缺少可核对的公司行动记录")
    return plans


def cash_actions(symbol, plans, start, end, reviewed):
    result = {}
    for row in plans:
        if row.get("ASSIGN_PROGRESS") != "实施方案":
            continue
        day = (row.get("EX_DIVIDEND_DATE") or "")[:10]
        if not day:
            raise ValueError(f"{symbol} 实施方案缺少除权日")
        if not start <= day <= end or (symbol, day) in reviewed:
            continue
        # Do not infer cash or share changes from market prices or a proposed plan.
        match = re.fullmatch(r"10派(\d+(?:\.\d+)?)元", row.get("IMPL_PLAN_PROFILE") or "")
        if not match:
            raise ValueError(f"{symbol} {day} 需要手工核对送转或其他公司行动")
        try:
            action = Action(
                ticker=symbol, kind="distribution", effective_date=day,
                announced_at=row["NOTICE_DATE"][:10], pay_date=row["PAY_CASH_DATE"][:10],
                cash_per_share=Decimal(match[1]) / 10,
                source="东方财富分红融资 · 实施方案", source_url=source_url(symbol),
            ).model_dump(mode="json")
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"{symbol} {day} 请核对公告日、除权日和分红到账日") from exc
        if day in result and result[day] != action:
            raise ValueError(f"{symbol} {day} 存在冲突的分红记录")
        result[day] = action
    return list(result.values())


def add_distributions(store, data, sessions):
    start, end = data["calendar"][-sessions], data["calendar"][-1]
    reviewed = {(a["ticker"], a["effective_date"]) for a in data["actions"]
                if a["kind"] == "distribution"}

    def collect(symbol):
        return cash_actions(symbol, load_plans(store, symbol), start, end, reviewed)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for actions in pool.map(collect, data["markets"]):
            data["actions"].extend(actions)
