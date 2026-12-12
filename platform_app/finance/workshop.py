from . import fundamentals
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


def bundle_for(store, dataset_id, industry=None, *, adjust="raw", union_calendar=True, symbols=None):
    from .market import POOLS, pool_symbols
    from .market_providers import LocalCacheFallbackProvider
    if dataset_id == "builtin_pingan_frozen":
        return load_sample()
    if symbols is not None or dataset_id in POOLS:
        markets = {}
        cache = LocalCacheFallbackProvider(store)
        symbols=symbols if symbols is not None else selected_symbols(store,dataset_id,industry)
        for symbol in symbols:
            bars = cache.bars(symbol, adjust)
            if bars:
                markets[symbol] = {"bars": bars, "price_basis": adjust}
                if adjust == "raw":
                    adjusted = {b["date"]: b for b in cache.bars(symbol, "hfq")}
                    from .corporate_actions import adjustment_breaks
                    markets[symbol]["adjustment_breaks"] = adjustment_breaks(bars, adjusted)

        missing=set(symbols)-set(markets)
        if dataset_id == "selected" and missing:
            raise ValueError("标的缺少可用日线："+"、".join(sorted(missing)))
        if not markets:
            raise ValueError("此证券池暂无日线，请先同步行情")
        days = sorted((set.union if union_calendar else set.intersection)(*({b["date"] for b in m["bars"]} for m in markets.values())))
        if not days:
            raise ValueError("证券间缺少共同交易日期")
        from .quality import latest_calendar
        calendar = latest_calendar(store)
        calendar_basis = "observed_union" if union_calendar else "intersection"
        if calendar and calendar["start"] <= days[0] and calendar["end"] >= days[-1]:
            sessions = [d for d in calendar["sessions"] if days[0] <= d <= days[-1]]
            if not sessions:
                raise ValueError("已核验交易日历在行情范围内没有交易日")
            days = sessions
            calendar_basis = "verified_exchange_calendar"
        common = set(days)
        for m in markets.values():
            m["bars"] = [b for b in m["bars"] if b["date"] in common]
        from .event_article import align_observations
        align_observations(store,markets,days)
        from .corporate_actions import records
        actions = records(store, markets)
        return dict(markets=markets,calendar=days,actions=actions,edges=[],event=None,
                    data_contract={"price_basis": adjust, "calendar": calendar_basis,
                                   "universe_basis": "当前所选代表样本，非历史指数成分",
                                   "corporate_actions": "原始价格；复权变化缺少公司行动时阻止回测",
                                   "excluded_symbols": sorted(missing),
                                   "requested_symbols": list(symbols),
                                   "metadata_basis": "当前证券元数据，非历史逐日快照"})
    return (
        store.get("quant_datasets", dataset_id)["bundle"]
        if dataset_id
        else load_sample()
    )


from . import factor_lab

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
    for key,(name,expr,desc) in fundamentals.PRESETS.items():
        result.append(dict(factor_id=key,name=name,source="builtin",category="fundamental",category_label="基本面",params_schema={},default_weight=1,
                           direction_hint="高分优先",tags=["基本面","披露日对齐"],plain_description=desc,dsl_expression=expr))
    return result+factor_lab.catalog()


def selected_symbols(store,pool,industry):
    from .market import pool_symbols
    symbols=pool_symbols(store,pool)
    if not industry:return symbols[:30]
    with store.db() as db:
        return [s for s in symbols if db.execute("SELECT 1 FROM security_master WHERE symbol=? AND industry=?",(s,industry)).fetchone()][:30]


class Selection(StrictModel):
    params:dict[str,int]=Field(default_factory=dict)
    winsorize_mad:bool=True
    neutralize_industry:bool=False
    neutralize_size:bool=False
    industry: str | None=None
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
    catalog = {f["factor_id"]: f for f in builtin()}
    key = sel.factor_id or "draft"
    weights = sel.composite_factors or {key: catalog.get(key, {}).get("default_weight", 1)}
    registry = set(catalog)
    parts = []
    for key, w in weights.items():
        if not isfinite(w) or not 0 < abs(w) <= 2:
            raise ValueError("请选择非零权重（−2 至 2）")
        expr = None
        if key.startswith("favorite."):
            key=key.removeprefix("favorite.")
        if key == "draft":
            expr = sel.dsl_expression
        elif key in factor_lab.LIBRARY:
            expr=factor_lab.expression(key,sel.params)
        elif key in fundamentals.PRESETS:
            expr=fundamentals.PRESETS[key][1]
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


def expression_panel(expression, fields, actions):
    """Evaluate each segment using only corporate actions effective by that segment.

    Past signals are retained, never recomputed using a later ex-date adjustment.
    """
    days = fields["close"].index
    changes = {}
    for action in actions:
        if action["kind"] == "distribution" and action["effective_date"] <= days[-1]:
            changes.setdefault(action["effective_date"], []).append(action)
    if not changes:
        return dsl.calculate(expression, fields)
    adjusted = {k: v.copy() for k,v in fields.items()}
    pieces = []
    start = days[0]
    for day in sorted(changes):
        if day > start:
            panel = dsl.calculate(expression, adjusted)
            pieces.append(panel.loc[(panel.index >= start) & (panel.index < day)])
        for action in changes[day]:
            ticker = action["ticker"]
            if ticker not in adjusted["close"]:
                continue
            for field in ("open", "high", "low", "close"):
                frame = adjusted[field]
                mask = frame.index < day
                frame.loc[mask, ticker] = (frame.loc[mask, ticker] - action["cash_per_share"]) / action["share_multiplier"]
            frame = adjusted["volume"]
            frame.loc[frame.index < day, ticker] *= action["share_multiplier"]
        start = max(start, day)
    panel = dsl.calculate(expression, adjusted)
    pieces.append(panel.loc[panel.index >= start])
    return pd.concat(pieces).reindex(days)


def scores(data, parts, half_life=5):
    days = data["calendar"]
    markets = data["markets"]
    graph = {
        d: trace_event(data["event"], data["edges"], d + "T15:00:00+08:00", half_life)[
            "values"
        ]
        for d in days
    } if data["event"] else {d: {} for d in days}
    panels = {}
    fields = {}
    for col in dsl.FIELDS:
        fields[col] = pd.DataFrame(
            {
                t: (
                    [graph[d].get(t, {}).get("news.event_impact", 0.0 if not data.get("event") else None) for d in days]
                    if col == "news_impact"
                    else pd.Series({b["date"]:b.get(
                            col, b["close"] * b["volume"] if col == "amount" else b.get("turnover_rate") if col=="turnover" else None
                        )
                        for b in m["bars"]}).reindex(days)
                )
                for t, m in markets.items()
            },
            index=days,
        )
    fields["roe_pit"]=fields["roe"]
    fields["dividend_yield_pit"]=fields["dividend_yield"]
    technical = {}
    for part in parts:
        key = part["id"]
        if part["expression"]:
            panel = expression_panel(part["expression"], fields, data["actions"])
        elif key.startswith("news."):
            panel = pd.DataFrame(
                {t: [graph[d].get(t, {}).get(key, 0.0 if not data.get("event") and key == "news.event_impact" else None) for d in days] for t in markets},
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
                {t: [technical[t].get(d,{}).get(key) for d in days] for t in markets},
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

    for pattern,term,label in [("股息|红利","cs_rank(dividend_yield)","股息率排名"),("低估值|低市盈率","-cs_rank(pe_ttm)","低市盈率优先"),("低市净率","-cs_rank(pb)","低市净率优先"),("ROE|净资产收益","cs_rank(roe)","净资产收益率排名"),("营收增长|营收同比","cs_rank(revenue_yoy)","营收增长排名")]:
        if re.search(pattern,prompt,re.I):terms.append(term);steps.append(label)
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

        db.execute("CREATE TABLE IF NOT EXISTS factor_measurements(id TEXT PRIMARY KEY,metrics TEXT)")
    @api.post("/favorite")
    def favorite(body:dict):
        spec=next((r for r in builtin() if r["factor_id"]==body.get("id")),None)
        if not spec:raise ValueError("未知内置因子")
        ident="favorite."+spec["factor_id"]
        with store.db() as db:
            db.execute("INSERT OR IGNORE INTO custom_factors VALUES(?,?,?,?,?,?,?,?,?)",(ident,spec["name"],"",spec.get("formula_dsl") or spec.get("dsl_expression") or "",spec["plain_description"],"{}","passed",now(),now()))
        return {"factor_id":ident}

    @api.get("/catalog")
    def catalog():
        with store.db() as db:
            measurements=dict(db.execute("SELECT id,metrics FROM factor_measurements"))
            rows = db.execute(
                "SELECT * FROM custom_factors ORDER BY updated_at DESC"
            ).fetchall()
        return builtin() + [
            dict(
                **dict(r),
                factor_id=r["id"],last_metrics=json.loads(measurements.get(r["id"],"null")),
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

    from .factor_composite import Composite, evaluate
    @api.post("/composite")
    def composite(body:Composite):
        return evaluate(store,body)

    @api.post("/generate")
    def generate(body:dict):
        from .ai_factor_gen import generate
        return generate(body)

    @api.post("/draft")
    def draft(body: dict):
        prompt = str(body.get("prompt", "")).strip()[:1000]
        from ..model import default_model
        model=default_model(store)
        if body.get("use_model") and model:
            msg, _ = complete(
                model,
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
        from .market import POOLS
        dynamic=sel.dataset_id in POOLS and sel.dataset_id!="builtin_pingan_frozen"
        try:
            data = bundle_for(store, sel.dataset_id,sel.industry)
        except ValueError:
            if dynamic:return dict(needs_sync=True,periods=[],symbols=selected_symbols(store,sel.dataset_id,sel.industry))
            raise
        days = data["calendar"]
        factor_lab.prepare(store,data)
        parts=resolve(store,sel)
        panel=factor_lab.preprocess(scores(data,parts),data,sel.winsorize_mad,sel.neutralize_industry,sel.neutralize_size)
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
                    horizon=h,security_count=len(data["markets"]),pit_rule="available_date <= t",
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
        for report in reports:
            top,bottom=report["quantile_returns"]
            spread=top["avg_return"]-bottom["avg_return"] if top["avg_return"] is not None and bottom["avg_return"] is not None else None
            report["plain_language"]=(f"过去 {report['metrics']['valid_dates']} 个有效截面日，每 {report['horizon']} 日高分组平均比低分组{'多赚' if spread>=0 else '少赚'} {abs(spread):.2%}。" if spread is not None else "暂无有效分组收益。")+f"本次覆盖 {len(data['markets'])} 只证券。"+("样本较少，建议扩充到15只以上再验证。" if len(data["markets"])<15 else "")
        return {**reports[0],"transparency":{"code":"panel = preprocess(scores(data, parts), data, mad, industry, size)","formula":" + ".join(p["expression"] or p["id"] for p in parts),"factors":parts,"parameters":sel.model_dump(),"process":"按可用日对齐 → 每日截面预处理 → 排名 → 分层收益与 Rank IC"},"periods":reports,"needs_sync":dynamic and not any(r["metrics"]["valid_dates"] for r in reports),"symbols":selected_symbols(store,sel.dataset_id,sel.industry) if dynamic else []}

    return api
