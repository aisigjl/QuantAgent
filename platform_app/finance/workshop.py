import json
import re
from math import prod, isfinite
from statistics import mean
import pandas as pd
from fastapi import APIRouter
from pydantic import Field
from ..store import now, uid
from ..model import complete
from . import factor_dsl as dsl
from .quant import load_sample
from .news_factors import NEWS, trace_event
from .factors import FACTORS, point_in_time_technicals, combine_factors, evaluate_factor
from .rules import StrictModel

EXAMPLES = ["10日涨幅靠前且20日波动率较低", "5日缩量回调反转", "20日动量叠加正面公告"]
REV = "tech.reversal_5d"
DESCRIPTIONS = {
    "return_20d": "比较过去一个月的累计涨跌幅。",
    "return_5d": "比较最近五个交易日的累计涨跌幅。",
    "volatility_20d": "衡量近期每日收益的波动，负权重偏好走势平稳的股票。",
    "volume_ratio_5_20": "比较近期与过去一个月的平均成交量。",
    "reversal_5d": "观察近期跌幅较大的股票是否反弹。",
    "event_impact": "按公告收入变化、关联路径和时间衰减估计事件影响。",
    "ma_gap_5_20": "比较短期与长期平均价格。",
    "atr_pct_14d": "比较每日真实价格波幅与股价。",
    "rsi_14d": "衡量近期上涨幅度占全部波动的比例。",
    "macd_hist": "观察短期趋势相对长期趋势的变化。",
    "bollinger_position": "观察价格位于近期波动区间的位置。",
    "entity_exposure": "根据公告关联路径估计事件暴露。",
    "time_decay": "衡量公告随时间衰减后的剩余影响。",
}


def bundle_for(store, dataset_id):
    return (
        store.get("quant_datasets", dataset_id)["bundle"]
        if dataset_id
        else load_sample()
    )


def builtin():
    result = []
    for spec in [*FACTORS, *NEWS, None]:
        fid = spec.id if spec else REV
        key = fid.split(".")[-1]
        category = (
            ("event", "公告事件")
            if fid.startswith("news.")
            else (
                ("volume", "量价异动")
                if "volume" in key
                else (
                    ("risk", "波动风险")
                    if key.startswith(("volatility", "atr"))
                    else ("momentum", "趋势动量")
                )
            )
        )
        result.append(
            dict(
                factor_id=fid,
                name=spec.name if spec else "5日短期反转",
                source="builtin",
                category=category[0],
                category_label=category[1],
                plain_description=DESCRIPTIONS.get(key, "衡量近期行情中的相对强弱。"),
                direction_hint=(
                    "负权重偏好较低值" if category[0] == "risk" else "正权重优先较高值"
                ),
                default_weight=-1 if category[0] == "risk" else 1,
                params_schema={
                    k: dict(default=v, min=1, max=252)
                    for k, v in (spec.parameters if spec else {"window": 5}).items()
                },
                tags=[category[1], "日频"],
            )
        )
    return result


class Selection(StrictModel):
    factor_id: str | None = None
    dsl_expression: str | None = None
    composite_factors: dict[str, float] = Field(default_factory=dict, max_length=8)
    dataset_id: str | None = None
    horizons: list[int] = Field(
        default_factory=lambda: [5, 20], min_length=1, max_length=4
    )


class Saved(StrictModel):
    id: str | None = None
    name: str = Field(min_length=1, max_length=80)
    raw_prompt: str = ""
    dsl_expression: str = ""
    plain_explanation: str = ""
    composite_factors: dict[str, float] = Field(default_factory=dict, max_length=8)


def resolve(store, sel):
    weights = sel.composite_factors or {sel.factor_id or "draft": 1}
    registry = {f["factor_id"] for f in builtin()}
    parts = []
    for key, w in weights.items():
        if not isfinite(w) or not 0 < abs(w) <= 2:
            raise ValueError("请选择非零权重（−2 至 2）")
        expr = None
        if key == "draft":
            expr = sel.dsl_expression
        elif key == REV:
            expr = "-ts_return(close,5)"
        elif key not in registry:
            with store.db() as db:
                row = db.execute(
                    "SELECT * FROM custom_factors WHERE id=?", (key,)
                ).fetchone()
            if not row:
                raise ValueError("找不到所选因子")
            if json.loads(row["params_json"]):
                raise ValueError("请先展开已保存的组合")
            expr = row["dsl_expression"]
        if expr is not None or key == "draft":
            dsl.validate(expr)
        parts.append(dict(id=key, weight=w, expression=expr))
    return parts


def scores(data, parts, half_life=5):
    days = data["calendar"]
    markets = data["markets"]
    graph = {
        d: trace_event(data["event"], data["edges"], d + "T15:00:00+08:00", half_life)[
            "values"
        ]
        for d in days
    }
    panels = {}
    fields = {}
    for col in dsl.FIELDS:
        fields[col] = pd.DataFrame(
            {
                t: (
                    [graph[d].get(t, {}).get("news.event_impact") for d in days]
                    if col == "news_impact"
                    else [
                        b.get(
                            col, b["close"] * b["volume"] if col == "amount" else None
                        )
                        for b in m["bars"]
                    ]
                )
                for t, m in markets.items()
            },
            index=days,
        )
    technical = {}
    for part in parts:
        key = part["id"]
        if part["expression"]:
            panel = dsl.calculate(part["expression"], fields)
        elif key.startswith("news."):
            panel = pd.DataFrame(
                {t: [graph[d].get(t, {}).get(key) for d in days] for t in markets},
                index=days,
            )
        else:
            if not technical:
                technical = {
                    t: point_in_time_technicals(
                        m["bars"], [a for a in data["actions"] if a["ticker"] == t]
                    )
                    for t, m in markets.items()
                }
            panel = pd.DataFrame(
                {t: [technical[t][d].get(key) for d in days] for t in markets},
                index=days,
            )
        panels[key] = panel.astype(object).where(panel.notna(), None).to_dict("index")
    if len(parts) == 1:
        p = parts[0]
        return {
            d: {
                t: None if v is None else v * (1 if p["weight"] > 0 else -1)
                for t, v in row.items()
            }
            for d, row in panels[p["id"]].items()
        }
    weights = {p["id"]: p["weight"] for p in parts}
    return {
        d: combine_factors(
            {t: {k: v[d][t] for k, v in panels.items()} for t in markets}, weights
        )
        for d in days
    }


def draft_rules(prompt):
    terms = []
    steps = []

    def window(pattern, default):
        m = re.search(r"(\d+)\s*(?:个交易|交易|天|日)*(?:的)?" + pattern, prompt)
        return int(m[1]) if m else default

    if re.search("动量|涨幅|反转|回调", prompt):
        n = window("(?:动量|涨幅|缩量|反转)", 5 if "反转" in prompt else 20)
        terms.append(
            ("-" if "反转" in prompt else "") + f"cs_rank(ts_return(close,{n}))"
        )
        steps.append(
            f"按过去 {n} 日收益" + ("反向排名" if "反转" in prompt else "排名")
        )
    if re.search("波动|低波|稳健", prompt):
        n = window("(?:低波|波动)", 20)
        terms.append(f"-cs_rank(ts_std(ts_return(close,1),{n}))")
        steps.append(f"降低 {n} 日高波动标的得分")
    if re.search("放量|缩量|量比", prompt):
        terms.append(
            ("-" if "缩量" in prompt else "")
            + "cs_rank(ts_ratio(ts_mean(volume,5),ts_mean(volume,20)))"
        )
        steps.append("比较 5 日与 20 日平均成交量")
    if re.search("新闻|公告", prompt):
        terms.append("cs_rank(news_impact)")
        steps.append("叠加已公开公告的传导影响")
    if not terms:
        return {"status": "unrecognized", "examples": EXAMPLES}
    return dict(
        name=prompt[:60],
        dsl_expression=" + ".join(terms),
        plain_explanation="，".join(steps),
        logic_steps=steps,
    )


def router(store):
    api = APIRouter(prefix="/api/v1/finance/factors")
    with store.db() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS custom_factors(id TEXT PRIMARY KEY,name TEXT,raw_prompt TEXT,dsl_expression TEXT,plain_explanation TEXT,params_json TEXT,validation_status TEXT,created_at TEXT,updated_at TEXT)"
        )

    @api.get("/catalog")
    def catalog():
        with store.db() as db:
            rows = db.execute(
                "SELECT * FROM custom_factors ORDER BY updated_at DESC"
            ).fetchall()
        return builtin() + [
            dict(
                **dict(r),
                factor_id=r["id"],
                source="custom",
                category="custom",
                category_label="自定义",
                direction_hint="依照保存的公式",
                default_weight=1,
                params_schema={},
                tags=["本机保存"],
                plain_description=r["plain_explanation"],
                composite_factors=json.loads(r["params_json"]),
            )
            for r in rows
        ]

    @api.post("/draft")
    def draft(body: dict):
        prompt = str(body.get("prompt", "")).strip()[:1000]
        models = [
            c
            for c in store.list("connections")
            if c.get("kind") == "model" and c.get("model")
        ]
        if body.get("use_model") and models:
            msg, _ = complete(
                models[0],
                [
                    {
                        "role": "system",
                        "content": "仅返回 JSON，含 name,dsl_expression,plain_explanation,logic_steps。使用这些算子 "
                        + ", ".join(dsl.ARITY)
                        + " 和字段 "
                        + ", ".join(dsl.FIELDS),
                    },
                    {"role": "user", "content": prompt},
                ],
            )
            try:
                r = json.loads(msg["content"])
            except (KeyError, TypeError, ValueError):
                raise ValueError("模型未返回可核对的因子方案") from None
            if (
                not isinstance(r, dict)
                or not isinstance(r.get("logic_steps"), list)
                or not all(isinstance(s, str) for s in r["logic_steps"])
            ):
                raise ValueError("因子草稿格式无效")
        else:
            r = draft_rules(prompt)
        if r.get("status") == "unrecognized":
            return r
        dsl.validate(r.get("dsl_expression"))
        return {**r, "raw_prompt": prompt, "validation_status": "passed"}

    @api.post("/validate")
    def validate(body: dict):
        dsl.validate(body.get("dsl_expression"))
        return {"validation_status": "passed"}

    @api.post("")
    def save(body: Saved):
        if body.composite_factors:
            resolve(store, Selection(composite_factors=body.composite_factors))
        else:
            dsl.validate(body.dsl_expression)
        ident = body.id or "user." + uid()
        with store.db() as db:
            if (
                body.id
                and not db.execute(
                    "SELECT 1 FROM custom_factors WHERE id=?", (ident,)
                ).fetchone()
            ):
                raise ValueError("因子已删除")
            db.execute(
                "INSERT INTO custom_factors VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,raw_prompt=excluded.raw_prompt,dsl_expression=excluded.dsl_expression,plain_explanation=excluded.plain_explanation,params_json=excluded.params_json,updated_at=excluded.updated_at",
                (
                    ident,
                    body.name,
                    body.raw_prompt,
                    body.dsl_expression,
                    body.plain_explanation,
                    json.dumps(body.composite_factors),
                    "passed",
                    now(),
                    now(),
                ),
            )
        return {"factor_id": ident}

    @api.delete("/{ident}")
    def delete(ident: str):
        with store.db() as db:
            if any(
                ident in json.loads(r[0])
                for r in db.execute("SELECT params_json FROM custom_factors")
            ):
                raise ValueError("请先移除组合中的该因子")
            db.execute("DELETE FROM custom_factors WHERE id=?", (ident,))
        return {"deleted": ident}

    @api.post("/checkup")
    def checkup(sel: Selection):
        data = bundle_for(store, sel.dataset_id)
        days = data["calendar"]
        panel = scores(data, resolve(store, sel))
        reports = []
        for h in sel.horizons:
            if not 1 <= h <= 120:
                raise ValueError("周期应为 1 至 120 日")
            r = evaluate_factor(
                panel, data["markets"], days, [days[0], days[-1]], h, data["actions"]
            )
            daily = r["daily"]
            groups = []
            for key, label in [("top_return", "高分组"), ("bottom_return", "低分组")]:
                vals = [x[key] for x in daily if key in x]
                # Non-overlapping holding windows for compounded group performance.
                sampled = [x[key] for x in daily[::h] if key in x]
                groups.append(
                    dict(
                        group_label=label,
                        avg_return=mean(vals) if vals else None,
                        cumulative_return=(
                            prod(1 + v for v in sampled) - 1 if sampled else None
                        ),
                    )
                )
            small = r["valid_dates"] < 30 or len(data["markets"]) < 10
            ic = r["rank_ic_mean"] or 0
            turnover = [
                x["top_turnover"] for x in daily if x.get("top_turnover") is not None
            ]
            reports.append(
                dict(
                    horizon=h,
                    rating=(
                        "weak_or_insufficient"
                        if small or ic <= 0
                        else "effective" if ic > 0.05 else "watch"
                    ),
                    plain_summary=f'{len(data["markets"])} 只证券，{r["valid_dates"]} 个有效截面日。'
                    + (
                        "样本有限，请谨慎解释。"
                        if small
                        else "结合样本外结果判断稳定性。"
                    ),
                    metrics=dict(
                        rank_ic=r["rank_ic_mean"],
                        ic=r["ic_mean"],
                        icir=r["icir"],
                        rank_icir=r["rank_icir"],
                        coverage_ratio=mean(x["coverage"] for x in daily),
                        valid_dates=r["valid_dates"],
                        turnover_proxy=mean(turnover) if turnover else None,
                    ),
                    daily_ic_series=daily,
                    quantile_returns=groups,
                )
            )
        return {**reports[0], "periods": reports}

    return api
