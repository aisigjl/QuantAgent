"""Structured research skills and a bounded, three-stage research workflow."""

import hashlib
import json, time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Literal
from fastapi import APIRouter
from pydantic import BaseModel, Field
from ..store import uid, now
from . import company_graph as graph, factor_lab as lab
from .execution import Options, freeze, target_weights, signal_history
from .confidence import confidence, retention, pit_signal
from .portfolio import (
    backtest,
    selection,
    StrategySpec,
    quote,
    portfolio_risk,
    PortfolioLimits,
)
from .research_accounts import describe
from .factors import evaluate_factor
from .workshop import Selection, bundle_for, resolve, scores


class Request(Options):
    strategy_id: str | None = None
    selection_mode: Literal["timing", "rank"] | None = None
    query: str = Field("研究因子表现与事件影响", min_length=1, max_length=2000)
    dsl_expression: str | None = None
    symbol: str | None = Field(None, pattern=r"^\d{6}$")
    pool_id: str
    account_id: str = "preset-balanced"
    factor_id: str = "mom_nd"
    params: dict[str, int] = Field(default_factory=dict)
    capital:float=Field(100000,gt=0,le=1e9)
    sessions:int|None=Field(None,ge=20,le=750)
    top_k: int = Field(10, ge=1, le=30)
    rebalance: int = Field(5, ge=1, le=60)
    winsorize_mad: bool = True
    neutralize_industry: bool = False
    neutralize_size: bool = False


class IntelligenceContract(BaseModel):
    news: list[dict]
    paths: list[dict]
    scores: dict[str, float]
    risks: list[str]


class TechnicalContract(BaseModel):
    formula: str
    params: dict
    metrics: dict
    backtest: dict
    candidates: dict[str, float]
    transparency: dict


class RiskVerdictContract(BaseModel):
    items: list[dict]
    account_id: str


def technical(store, body, data):
    if body.selection_mode == "timing":
        body = body.model_copy(update={"winsorize_mad": False})
    lab.prepare(store, data)
    parts = resolve(store, Selection(factor_id=body.factor_id, params=body.params,dsl_expression=body.dsl_expression))
    panel = lab.preprocess(
        scores(data, parts),
        data,
        body.winsorize_mad and body.selection_mode != "timing",
        body.neutralize_industry,
        body.neutralize_size,
    )
    days = data["calendar"]
    for s, m in data["markets"].items():
        m.setdefault("name", graph.NAMES.get(s, s))
        m.setdefault("source", m["bars"][-1].get("source", "冻结行情"))
    window = data.get("windows", {}).get("test") or [
        days[max(1, len(days) // 2)],
        days[-1],
    ]
    if body.sessions:window=[days[max(1,len(days)-body.sessions)],days[-1]]
    data.setdefault("windows", {})["test"] = window
    freeze(data, body.model_dump())
    spec = StrategySpec(mode=body.selection_mode or ("timing" if body.pool_id=="selected" and len(data["markets"])==1 and body.factor_id not in ("vol_nd", "downside_vol_nd", "tech.volatility_20d", "tech.atr_pct_14d") else "rank"), count=body.top_k, rebalance=body.rebalance)
    if not any(value is not None for day,row in panel.items() if window[0] <= day <= window[1] for value in row.values()):
        fields = sorted({name for part in parts for name in ("pe_ttm", "pb", "dividend_yield", "roe", "revenue_yoy", "profit_yoy") if name in (part["expression"] or "")})
        if fields:
            raise ValueError("所选区间无法计算该基本面策略（" + "、".join(fields) + "）。历史披露数据尚未覆盖，请改选动量/反转/均线策略，或同步该区间的PIT财务数据；系统不会用今天的数据补历史。")
        raise ValueError("所选区间没有有效因子值，请检查公式分母、预热周期和标的行情覆盖；未生成零成交的伪回测结果")
    bt = backtest(data, panel, {d: {"values": {}} for d in days}, spec, window,body.capital)
    ev = evaluate_factor(
        panel, data["markets"], days, window, 5, data["actions"]
    )
    picks = selection(spec, panel[days[-1]], {})
    opts = Options(**data.get("execution_options", {}))
    w = target_weights(
        picks,
        panel[days[-1]],
        signal_history(data, days[-1]),
        days[-1],
        bt["equity"][-1]["drawdown_pct"],
        opts,
    )
    frozen_contract = dict(
        data=data, panel=panel, graph={d: {"values": {}} for d in days},
        spec=spec.model_dump(), limits=PortfolioLimits().model_dump(),
        config=body.model_dump(), initial_cash=body.capital,
        contract_version=2, backtest=bt)
    digest = hashlib.sha256(json.dumps(frozen_contract, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    snapshot = store.save("strategy_experiments", {**frozen_contract, "content_hash": digest}, create_once=True)
    bt["experiment_id"] = snapshot["id"]
    bt["content_hash"] = digest
    formula = parts[0]["expression"] or parts[0]["id"]
    if parts[0]["weight"] < 0:
        formula = "-(" + formula + ")"
    trace = dict(
        formula=formula,
        parameters=body.model_dump(),
        process="已披露数据 → 每日截面预处理 → 排名与模板配权 → 次日开盘撮合 → 净值与成本归因",
        code="panel = preprocess(scores(data, parts), data, mad, industry, size)\nresult = backtest(data, panel, graph, strategy, window)",
    )
    return TechnicalContract(
        formula=formula,
        params=body.params,
        metrics={**ev,"latest_scores":panel[days[-1]]},
        backtest=bt,
        candidates=w,
        transparency=trace,
    ).model_dump()


def intelligence(store, body, day, sample):
    with store.db() as db:
        symbol = body.symbol or next(
            (s for s, n in graph.NAMES.items() if s in body.query or n in body.query),
            None,
        )
        events = db.execute(
            "SELECT contract,paths FROM graph_events WHERE publish_date<=? ORDER BY publish_date DESC",
            (day,),
        ).fetchall()
        hits = [(json.loads(c), json.loads(p)) for c, p in events]
        for r in db.execute(
            "SELECT * FROM event_ingests WHERE published_at_verified=1 AND substr(published_at,1,10)<=? ORDER BY published_at DESC LIMIT 50",
            (day,),
        ):
            if r["sentiment_score"] is None:
                continue
            entities = json.loads(r["related_symbols_json"])
            hits.append(
                (
                    dict(
                        event_id=r["id"],
                        text=r["title"],
                        publish_date=r["published_at"][:10],
                        primary_entities=entities,
                        event_polarity=r["sentiment_score"],
                        event_magnitude=1,
                        half_life_days=5,
                    ),
                    graph.paths(db, entities, 2),
                )
            )
        docs = []
        walks = []
        values = {}
        seen = set()
        for c, p in hits:
            if (
                c["event_id"] in seen
                or symbol
                and not any(symbol in x["nodes"] for x in p)
            ):
                continue
            seen.add(c["event_id"])
            out = graph.summarize(db, c, p, day)
            docs.append(c)
            walks += out["paths"]
            for s, v in out["scores"].items():
                values[s] = values.get(s, 0) + v
    return IntelligenceContract(
        news=docs,
        paths=walks,
        scores=values,
        risks=[] if docs else ["没有截止研究日可核验的相关事件"],
    ).model_dump()


SKILLS = {
    "builtin_multifactor_framework": ("多因子分析框架", technical, TechnicalContract),
    "builtin_event_graph_propagator": (
        "公司事件传导分析",
        intelligence,
        IntelligenceContract,
    ),
}


def skill_catalog():
    return [
        dict(
            id=k,
            name=n,
            version="1.0",
            input_schema=Request.model_json_schema(),
            output_schema=model.model_json_schema(),
            entrypoint=fn.__name__,
            readonly=True,
        )
        for k, (n, fn, model) in SKILLS.items()
    ]


def invoke(key, store, body, *args):
    start = time.perf_counter()
    name, fn, model = SKILLS[key]
    result = model.model_validate(fn(store, body, *args)).model_dump()
    return result, dict(
        skill=key,
        name=name,
        version="1.0",
        prompt=body.query,
        input_summary={
            "pool": body.pool_id,
            "factor": body.factor_id,
            "symbol": body.symbol,
        },
        duration_ms=round((time.perf_counter() - start) * 1000),
        output_summary={
            k: len(v) if isinstance(v, (dict, list)) else str(v)[:60]
            for k, v in result.items()
        },
    )


def analyze(store, body):
    data = bundle_for(store, body.pool_id)
    if len(data["calendar"]) < 2:
        raise ValueError("共同交易日不足")
    day = data["calendar"][-1]
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            invoke,
            "builtin_event_graph_propagator",
            store,
            body,
            day,
            data.get("event"),
        )
        second = pool.submit(invoke, "builtin_multifactor_framework", store, body, data)
        intel, it = first.result()
        tech, tt = second.result()
    combined = {
        s: 0.8 * w + 0.2 * intel["scores"].get(s, 0)
        for s, w in tech["candidates"].items()
    }
    sym = body.symbol or max(
        combined, key=combined.get, default=next(iter(data["markets"]))
    )
    bars = data["markets"].get(sym, {}).get("bars", [])
    trend = bars[-1]["close"] / bars[-21]["close"] - 1 if len(bars) >= 21 else None
    pit, stamp = pit_signal(store, sym, day)
    bt = tech["backtest"]
    conf = confidence(
        [r["rank_ic"] for r in tech["metrics"]["daily"]],
        retention([r["equity"] / bt["initial_cash"] for r in bt["equity"]]),
        [trend, pit, intel["scores"].get(sym)],
        [
            day if bars else None,
            stamp,
            max(
                (
                    n["publish_date"]
                    for n in intel["news"]
                    if sym in n["primary_entities"]
                ),
                default=None,
            ),
        ],
        day,
    )
    acct = describe(store, body.account_id)["account"]
    held = {p["ticker"]: dict(p) for p in acct["positions"]}
    markets = data["markets"]
    quotes = {}
    sectors = {}
    for s in set(combined) | set(held):
        if s not in markets:
            continue
        m = markets[s]
        last = m["bars"][-1]
        try:
            quotes[s] = quote(
                s, last, m["bars"][-2]["close"], last["close"], m["source"]
            )
        except ValueError:
            continue
        sectors[s] = m["sector"]
    equity = acct["cash"] + sum(
        q["quantity"] * quotes[s]["price"] for s, q in held.items() if s in quotes
    )
    proposals = []
    items = []
    for s in set(combined) | set(held):
        price = markets[s]["bars"][-1]["close"] if s in markets else 0
        weight = max(0, min(body.max_weight, combined.get(s, 0)))
        wanted = int(equity * weight / price / 100) * 100 if price else 0
        delta = wanted - held.get(s, {}).get("quantity", 0)
        if delta:
            proposals.append((delta, s, price))
    cash = acct["cash"]
    for delta, s, price in sorted(proposals):
        side = "buy" if delta > 0 else "sell"
        if s not in quotes or any(
            k not in quotes and v["quantity"] for k, v in held.items()
        ):
            qty = 0
            reasons = ["账户或候选标的缺少同日可核验报价"]
        else:
            risk = portfolio_risk(
                {
                    **acct,
                    "cash": cash,
                    "positions": [p for p in held.values() if p["quantity"]],
                },
                dict(
                    ticker=s, action=side, quantity=abs(delta), stop_price=price * 0.92
                ),
                quotes,
                day,
                PortfolioLimits(),
                sectors,
                markets[s]["bars"][-1]["volume"],
                bt["equity"][-1]["drawdown_pct"],
                {},
            )
            qty = risk["quantity"] // 100 * 100
            reasons = risk["reasons"]
            if qty:
                cash += risk["calculation"]["cash_change"]
                pos = held.setdefault(
                    s, dict(ticker=s, quantity=0, sellable=0, cost=price)
                )
                pos["quantity"] += qty if delta > 0 else -qty
                if delta < 0:
                    pos["sellable"] -= qty
        items.append(
            dict(
                symbol=s,
                name=markets.get(s, {}).get("name", s),
                action=side.upper(),
                reference_price=price,
                raw_shares=delta,
                approved_shares=qty,
                risk_status=(
                    "APPROVED"
                    if qty == abs(delta)
                    else "CLAMPED" if qty else "REJECTED"
                ),
                risk_reason="；".join(reasons),
            )
        )
    rid = uid()
    return dict(
        run_id=rid,
        as_of_date=day,
        stages=[
            {"role": role, "status": "succeeded"}
            for role in (
                "intelligence_analyst + technical_analyst",
                "deterministic_strategy",
                "risk_director",
            )
        ],
        intelligence_analyst=intel,
        technical_analyst=tech,
        strategy_engine=dict(
            weights={"technical": 0.8, "news": 0.2}, combined=combined, **conf
        ),
        risk_director=RiskVerdictContract(
            items=items, account_id=body.account_id
        ).model_dump(),
        tool_trace=[it, tt],
    )


def router(store):
    api = APIRouter()
    with store.db() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS contract_runs(id TEXT PRIMARY KEY,body TEXT,plan_id TEXT)"
        )

    @api.get("/multi-agent/skills")
    def catalog():
        return skill_catalog()

    @api.post("/multi-agent/analyze")
    def workflow(body: Request):
        result = analyze(store, body)
        with store.db() as db:
            db.execute(
                "INSERT INTO contract_runs VALUES(?,?,NULL)",
                (result["run_id"], json.dumps(result, ensure_ascii=False)),
            )
        return result

    @api.get("/multi-agent/runs/{ident}")
    def inspect(ident: str):
        with store.db() as db:
            row = db.execute(
                "SELECT body FROM contract_runs WHERE id=?", (ident,)
            ).fetchone()
            if not row:
                raise KeyError("任务不存在")
            return json.loads(row[0])

    @api.post("/multi-agent/runs/{ident}/plan")
    def plan(ident: str):
        from .rebalance import read

        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT body,plan_id FROM contract_runs WHERE id=?", (ident,)
            ).fetchone()
            if not row:
                raise KeyError("任务不存在")
            if row[1]:
                return read(db, row[1])
            r = json.loads(row[0])
            pid = uid()
            db.execute(
                "INSERT INTO rebalance_plans VALUES(?,?,?,?,?)",
                (pid, ident, None, r["as_of_date"], now()),
            )
            for item in r["risk_director"]["items"]:
                db.execute(
                    "INSERT INTO rebalance_items(id,plan_id,symbol,name,action,reference_price,raw_shares,approved_shares,risk_status,risk_reason,execution_status,note) VALUES(?,?,?,?,?,?,?,?,?,?,'pending','')",
                    (
                        uid(),
                        pid,
                        *(
                            item[k]
                            for k in (
                                "symbol",
                                "name",
                                "action",
                                "reference_price",
                                "raw_shares",
                                "approved_shares",
                                "risk_status",
                                "risk_reason",
                            )
                        ),
                    ),
                )
            db.execute("UPDATE contract_runs SET plan_id=? WHERE id=?", (pid, ident))
            return read(db, pid)

    @api.post("/strategies/evaluate")
    def evaluate(body: Request):
        data = bundle_for(store, body.pool_id)
        return technical(store, body, data)

    return api
