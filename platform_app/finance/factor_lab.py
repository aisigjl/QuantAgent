"""Daily cross-sectional preprocessing and strictly matured IC weights."""

import numpy as np
import pandas as pd
from fastapi import APIRouter
from typing import Literal
from pydantic import Field
from .rules import StrictModel
from .execution import TEMPLATES
from . import fundamentals, company_graph

LIBRARY = {
    "event_sentiment_decay": ("事件情感衰减","情感与事件","event_sentiment_decay",None,"交易日半衰期 5 天"),
    "event_intensity_5d": ("事件强度","情感与事件","event_intensity_5d",None,"近 5 日事件强度"),
    "mom_nd": ("N 日动量", "动量", "ts_return(close,{n})", 20, "趋势延续"),
    "mom_long_nd": ("中长期动量", "动量", "ts_return(close,{n})", 60, "中长期趋势"),
    "rev_short_nd": ("短期反转", "反转", "-ts_return(close,{n})", 5, "均值回归"),
    "vol_nd": ("收益波动率", "波动", "ts_std(ts_return(close,1),{n})", 20, "风险监测"),
    "downside_vol_nd": (
        "下行波动率",
        "波动",
        "ts_std(clip(ts_return(close,1),-1,0),{n})",
        20,
        "下行风险",
    ),
    "turnover_nd": (
        "成交额相对均值",
        "流动性",
        "ts_ratio(amount,ts_mean(amount,{n}))",
        20,
        "量能变化",
    ),
    "ep_ttm_pit": ("盈利收益率", "价值", "1 / pe_ttm", None, "价值轮动"),
    "bp_mrq_pit": ("账面市值比", "价值", "1 / pb", None, "估值修复"),
    "dividend_yield_pit": ("股息率", "红利", "dividend_yield", None, "红利防御"),
    "roe_pit": ("净资产收益率", "质量", "roe", None, "盈利质量"),
    "revenue_yoy_pit": ("营收同比", "成长", "revenue_yoy", None, "业绩扩张"),
    "profit_yoy_pit": ("净利润同比", "成长", "profit_yoy", None, "盈利增长"),
    "news_driven_score": (
        "NewsDrivenFactor",
        "事件",
        "news_driven_score",
        None,
        "事件驱动",
    ),
}


def expression(key, params):
    n = LIBRARY[key][3]
    if set(params) - ({"window"} if n else set()):
        raise ValueError("因子参数不受支持")
    n = params.get("window", n)
    if n is not None and (type(n) != int or not 1 <= n <= 252):
        raise ValueError("窗口须为 1 到 252 的整数")
    return LIBRARY[key][2].format(n=n)


def catalog():
    return [
        dict(
            factor_id=k,
            name=name,
            category=category,
            category_label=category,
            source="builtin",
            formula_dsl=expression(k, {}),
            params_schema=(
                {"window": dict(type="integer", default=n, min=1, max=252)} if n else {}
            ),
            description=name + " · " + regime,
            plain_description=name + " · " + regime,
            applicable_regime=regime,
            requires_pit=k.endswith("_pit"),
            direction_hint="原始值越高波动越大；负权重偏好低波动" if category == "波动" else "高值优先",
            default_weight=-1 if category == "波动" else 1,
            tags=[category],
        )
        for k, (name, category, _, n, regime) in LIBRARY.items()
    ]


def prepare(store, data):
    fundamentals.align(store, data)
    with store.db() as db:
        groups = dict(db.execute("SELECT symbol,industry FROM security_master"))
    for s, m in data["markets"].items():
        m.setdefault("sector", groups.get(s) or "未分类")
    company_graph.align(store, data)


def preprocess(panel, data, mad=True, industry=False, size=False):
    result = {}
    bars = {s: {b["date"]: b for b in m["bars"]} for s, m in data["markets"].items()}
    for day, row in panel.items():
        v = pd.Series(row, dtype=float).dropna()
        if mad and len(v):
            med = v.median()
            spread = (v - med).abs().median()
            if spread:
                v = v.clip(med - 3 * 1.4826 * spread, med + 3 * 1.4826 * spread)
            v = (v - v.mean()) / (v.std(ddof=0) or 1)
        if (industry or size) and len(v):
            x = pd.DataFrame({"intercept": 1.0}, index=v.index)
            if industry:
                groups = pd.Series(
                    {s: data["markets"][s].get("sector", "未分类") for s in v.index}
                )
                x = x.join(pd.get_dummies(groups, drop_first=True, dtype=float))
            if size:

                def proxy(s):
                    b = bars[s].get(day, {})
                    a = b.get("amount") or b.get("close", 0) * b.get("volume", 0)
                    return np.log(a) if a > 0 else np.nan

                x["size"] = [proxy(s) for s in v.index]
            x = x.dropna()
            v = v.loc[x.index]
            if len(v):
                v = v - x @ np.linalg.lstsq(x.to_numpy(), v.to_numpy(), rcond=None)[0]
        result[day] = {s: float(v[s]) if s in v else None for s in row}
    return result


class Factor(StrictModel):
    factor_id: str
    params: dict[str, int] = Field(default_factory=dict)


class Multi(StrictModel):
    factors: list[Factor | str] = Field(min_length=2, max_length=8)
    dataset_id: str = "builtin_pingan_frozen"
    winsorize_mad: bool = True
    neutralize_industry: bool = False
    neutralize_size: bool = False
    method: Literal["equal_weight", "ic_ir_weight"] = "equal_weight"
    horizon: int = Field(5, ge=1, le=60)


def evaluate(store, body, composite):
    from .workshop import Selection, bundle_for, resolve, scores
    from .factors import evaluate_factor

    data = bundle_for(store, body.dataset_id)
    prepare(store, data)
    frames = {}
    history = {}
    days = data["calendar"]
    for f in body.factors:
        f = Factor(factor_id=f) if isinstance(f, str) else f
        key = f.factor_id + (str(f.params) if f.params else "")
        if key in frames:
            raise ValueError("请选择不同的因子或参数组合")
        parts = resolve(store, Selection(**f.model_dump()))
        panel = preprocess(
            scores(data, parts),
            data,
            body.winsorize_mad,
            body.neutralize_industry,
            body.neutralize_size,
        )
        frames[key] = pd.DataFrame.from_dict(panel, orient="index").astype(float)
        if composite:
            ev = evaluate_factor(
                panel,
                data["markets"],
                days,
                [days[0], days[-1]],
                body.horizon,
                data["actions"],
            )
            history[key] = (
                pd.Series({r["date"]: r["rank_ic"] for r in ev["daily"]}, dtype=float)
                .reindex(days)
                .shift(body.horizon + 1)
            )
    if not composite:
        keys = list(frames)
        matrix = []
        for a in keys:
            line = []
            for b in keys:
                if a == b:
                    line.append(1.0)
                    continue
                corrs = []
                for d in days:
                    pair = pd.concat(
                        [frames[a].loc[d], frames[b].loc[d]], axis=1
                    ).dropna()
                    if len(pair) >= 3 and (pair.nunique() > 1).all():
                        corrs.append(pair.rank().corr().iloc[0, 1])
                line.append(float(np.mean(corrs)) if corrs else None)
            matrix.append(line)
        return dict(
            factors=keys,
            matrix=matrix,
            redundant_pairs=[
                [a, keys[j]]
                for i, a in enumerate(keys)
                for j in range(i + 1, len(keys))
                if matrix[i][j] is not None and abs(matrix[i][j]) >= 0.7
            ],
        )
    weights = pd.DataFrame(1.0, index=days, columns=list(frames))
    if body.method == "ic_ir_weight":
        past = pd.DataFrame(history)
        weights = past.rolling(60, min_periods=5).mean() / past.rolling(
            60, min_periods=5
        ).std().replace(0, np.nan)
        weights = weights.fillna(0)
        weights.loc[weights.abs().sum(axis=1) == 0] = 1.0
    weights = weights.div(weights.abs().sum(axis=1), axis=0)
    combined = sum(frame.mul(weights[key], axis=0) for key, frame in frames.items())
    panel = combined.astype(object).where(combined.notna(), None).to_dict("index")
    stats = evaluate_factor(
        panel, data["markets"], days, [days[0], days[-1]], body.horizon, data["actions"]
    )
    return dict(
        method=body.method,
        factors=list(frames),
        weights=weights.iloc[-1].to_dict(),
        metrics=stats,
        lag_sessions=body.horizon + 1,
    )


def router(store):
    api = APIRouter()

    @api.get("/strategies/templates")
    def templates():
        return [
            dict(
                id=k,
                name=v,
                params_schema=dict(
                    top_n=dict(default=10, min=1, max=30),
                    rebalance=dict(default=5, min=1, max=60),
                    max_weight=dict(default=0.25, min=0.01, max=1),
                    drawdown_threshold=dict(default=0.08),
                    defensive_exposure=dict(default=0.5),
                ),
            )
            for k, v in TEMPLATES.items()
        ]

    @api.post("/factors/correlation-matrix")
    def matrix(body: Multi):
        return evaluate(store, body, False)

    @api.post("/factors/composite-evaluate")
    def composite(body: Multi):
        return evaluate(store, body, True)

    return api
