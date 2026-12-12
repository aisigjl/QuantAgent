"""Deterministic evidence scores. Missing measurements receive zero credit."""

from datetime import date
from statistics import mean, pstdev


def confidence(ics, retention, signals, dates, as_of):
    ic = [x for x in ics[-60:] if x is not None]
    avg = mean(ic) if ic else 0
    sd = pstdev(ic) if len(ic) > 1 else 0
    ir = avg / sd if sd else 0
    stability = (
        100 * min(1, max(0, avg) / 0.1) * min(1, max(0, ir)) * min(1, len(ic) / 20)
    )
    directions = [1 if x > 0 else -1 if x < 0 else 0 for x in signals if x is not None]
    agreement = 100 * abs(sum(directions)) / 3
    missing = []
    for label, stamp, limit in zip(["行情", "PIT 财报", "事件"], dates, [5, 190, 30]):
        if not stamp:
            missing.append(label + "缺失")
        else:
            age = (date.fromisoformat(as_of[:10]) - date.fromisoformat(stamp[:10])).days
            if not 0 <= age <= limit:
                missing.append(label + "过期或尚未公开")
    complete = 100 * (3 - len(missing)) / 3
    values = [
        (
            "factor_ic_stability",
            "因子 IC 稳定性",
            30,
            stability,
            f"近窗有效 IC {len(ic)} 个，均值 {avg:.4f}，IC-IR {ir:.3f}",
        ),
        (
            "oos_robustness",
            "历史分段收益保持",
            25,
            100 * max(0, min(1, retention or 0)),
            (
                f"历史后段收益保持率 {retention:.2%}"
                if retention is not None
                else "缺少正收益参照区间"
            ),
        ),
        (
            "signal_alignment",
            "信号一致性",
            25,
            agreement,
            f"技术、PIT、事件方向 {signals}",
        ),
        (
            "data_completeness",
            "数据完整度",
            20,
            complete,
            "、".join(missing) or "三类数据在有效期内",
        ),
    ]
    breakdown = [
        dict(
            key=k,
            label=l,
            max=w,
            weight=w / 100,
            value=round(v, 2),
            score=round(round(v, 2) * w / 100, 3),
            reason=r,
        )
        for k, l, w, v, r in values
    ]
    return dict(
        score_kind="heuristic_evidence_not_probability",
        signal_direction="bullish" if sum(directions)>0 else "bearish" if sum(directions)<0 else "mixed",
        validation_basis="事后分段，未进行概率校准",
        confidence_score=sum(x["score"] for x in breakdown),
        confidence_breakdown=breakdown,
        uncertainty=(
            "当前信号分歧或数据不全，建议降低仓位或保持观望"
            if complete < 60 or agreement < 50
            else ""
        ),
        formula=" + ".join(f"{x['value']} × {x['max']}%" for x in breakdown),
    )


def retention(curve):
    if len(curve) < 4:
        return None
    n = int(len(curve) * 0.6)
    a = (curve[n - 1] - 1) / n
    return (curve[-1] / curve[n - 1] - 1) / (len(curve) - n) / a if a > 0 else None


def pit_signal(store, symbol, day):
    with store.db() as db:
        rows = db.execute(
            """WITH ranked AS (SELECT symbol,available_date,roe,row_number() OVER(PARTITION BY symbol ORDER BY available_date DESC,report_date DESC) n FROM security_fundamentals_pit WHERE available_date<=?) SELECT symbol,available_date,roe FROM ranked WHERE n=1 AND roe IS NOT NULL""",
            (day,),
        ).fetchall()
    target = next((r for r in rows if r[0] == symbol), None)
    if not target:
        return None, None
    rank = sum(r[2] < target[2] for r in rows) + 0.5 * sum(
        r[2] == target[2] for r in rows
    )
    return rank / len(rows) - 0.5, target[1]


def report_evidence(data, ics, kept, parts, settings):
    day = data["calendar"][-1]
    symbol = (data.get("event") or {}).get("origin") or next(iter(data["markets"]))
    bars = data["markets"][symbol]["bars"]
    last = bars[-1]
    trend = last["close"] / bars[-21]["close"] - 1 if len(bars) >= 21 else None
    event = data.get("event") or {}
    published = (event.get("available_at") or "")[:10] or None
    signal = last.get("news_driven_score")
    if (
        published
        and published <= day
        and signal is None
        and event.get("previous_revenue")
    ):
        signal = event["current_revenue"] / event["previous_revenue"] - 1
    roes = [m["bars"][-1].get("roe") for m in data["markets"].values()]
    valid = [v for v in roes if v is not None]
    roe = last.get("roe")
    fundamental = (
        (sum(v < roe for v in valid) + 0.5 * sum(v == roe for v in valid)) / len(valid)
        - 0.5
        if roe is not None and valid
        else None
    )
    result = confidence(
        ics,
        kept,
        [trend, fundamental, signal],
        [last["date"], last.get("fundamental_available_date"), published],
        day,
    )
    trace = dict(
        formula=" + ".join(str(p.get("expression") or p["id"]) for p in parts),
        parameters={
            k: settings[k]
            for k in (
                "factor_parameters",
                "rebalance",
                "top_n",
                "strategy_template",
                "execution_constraints",
            )
            if k in settings
        },
        process="冻结行情与已公开财报 → 信号日排名 → 下一交易日执行 → 样本外归因",
        code="scores = evaluate_factor(panel, markets, days, window, horizon, actions)",
    )
    return {**result, "transparency": trace}
