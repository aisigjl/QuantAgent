"""Session-specific decision briefs built from dated observations and manual ledgers."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json
from threading import Lock
from time import time
from typing import Literal
from fastapi import APIRouter
from pydantic import BaseModel, Field
from ..store import now
from . import market, ledger, fact_pack as fp
from . import deep_market
from .stock_room import generate, TIP
from .live_events import news


def exposure(store):
    with store.db() as db:
        rows = [
            dict(
                ledger_id="real_synced",
                symbol=r[0],
                name=r[1],
                shares=r[2],
                avg_cost=r[3],
            )
            for r in db.execute(
                "SELECT symbol,name,sum(shares),sum(shares*avg_cost)/sum(shares) FROM user_positions GROUP BY symbol"
            )
        ]

        watch = [
            dict(r)
            for r in db.execute("SELECT DISTINCT symbol,name FROM watchlist_items")
        ]
    return rows, watch


def inspect_positions(store, rows, quotes):
    alerts = []
    contributions = []
    with store.db() as db:
        for r in rows:
            symbol = r["symbol"]
            q = quotes.get(symbol) or {}
            price = q.get("price")
            change = q.get("change_pct")
            cost = r["avg_cost"]
            if not price or not cost:
                continue
            gain = price / cost - 1
            if change is not None and change > -100:
                contributions.append(
                    dict(
                        symbol=symbol,
                        name=r["name"],
                        amount=round(r["shares"] * price * change / (100 + change), 2),
                        as_of=q["as_of"],
                    )
                )
            key = (r["ledger_id"], symbol)
            saved = db.execute(
                "SELECT stop,peak FROM position_protection WHERE ledger_id=? AND symbol=?",
                key,
            ).fetchone()
            peak = max(price, saved[1] if saved else price)
            db.execute(
                "INSERT INTO position_protection VALUES(?,?,?,?) ON CONFLICT(ledger_id,symbol) DO UPDATE SET peak=max(peak,excluded.peak)",
                (*key, saved[0] if saved else 0, peak),
            )
            base = dict(
                symbol=symbol,
                name=r["name"],
                ledger_id=key[0],
                price=price,
                as_of=q["as_of"],
            )
            if key[0] != "real_synced":
                last = db.execute(
                    "SELECT note FROM ledger_events WHERE ledger_id=? AND symbol=? AND kind='BUY' AND note LIKE '[%' ORDER BY day DESC,rowid DESC LIMIT 1",
                    key,
                ).fetchone()
                if last:
                    try:
                        rules = json.loads(last[0])
                    except ValueError:
                        rules = []
                    for rule in rules if isinstance(rules, list) else []:
                        if (
                            isinstance(rule, dict)
                            and rule.get("field") in ("low_20d", "ma60")
                            and isinstance(rule.get("value"), (float, int))
                            and price < rule["value"]
                        ):
                            alerts.append(
                                dict(
                                    **base,
                                    level="danger",
                                    text=f"{rule['label']}，触发建仓时记录的证伪位 {rule['value']:.2f} 元",
                                )
                            )
            if saved and price < saved[0]:
                alerts.append(
                    dict(
                        **base,
                        level="danger",
                        text=f"现价已跌破保护位 {saved[0]:.2f} 元",
                    )
                )
            elif gain >= 0.08:
                proposed = round(max(cost, peak * 0.95), 2)
                if proposed < price and (not saved or proposed > saved[0]):
                    alerts.append(
                        dict(
                            **base,
                            level="protect",
                            suggested=proposed,
                            text=f"浮盈 {gain:.1%}，可将保护位上移至 {proposed:.2f} 元",
                        )
                    )
    return alerts, sorted(contributions, key=lambda r: -r["amount"])


def build(store, session, analyze=True):
    rows, watch = exposure(store)
    with store.db() as db:
        universe = [
            dict(r)
            for r in db.execute(
                "SELECT symbol,name,industry FROM security_master WHERE industry IS NOT NULL ORDER BY symbol LIMIT 180"
            )
        ]
    syms = list(dict.fromkeys([r["symbol"] for r in rows + watch + universe]))
    with ThreadPoolExecutor(max_workers=5) as pool:
        indices = pool.submit(market.refresh_overview, store)
        feed = pool.submit(news, store, "", 12, True)
        batches = list(
            pool.map(
                lambda i: fp.safe(fp.quotes, syms[i : i + 60], default={}),
                range(0, len(syms), 60),
            )
        )
        overview = indices.result()
        items = feed.result()["items"]
    quotes = {s: q for batch in batches for s, q in batch.items()}
    alerts, pnl = inspect_positions(store, rows, quotes)
    moves = [
        (r["industry"], quotes[r["symbol"]]["change_pct"])
        for r in universe
        if quotes.get(r["symbol"], {}).get("change_pct") is not None
    ]
    by = {}
    for group, move in moves:
        by.setdefault(group, []).append(move)
    ranks = sorted(
        [(k, round(sum(v) / len(v), 2)) for k, v in by.items()], key=lambda r: -r[1]
    )
    with store.db() as db:
        pending = db.execute(
            "SELECT count(*) FROM rebalance_items WHERE execution_status='pending'"
        ).fetchone()[0]
    if session == "pre_market":
        sections = [
            (
                "隔夜美股与中概",
                [
                    f"{r['name']} {r['change_pct']:+.2f}%"
                    for k in ("US_INDEX", "HK_CN_ADR")
                    for r in overview[k]["items"]
                    if r["change_pct"] is not None
                ],
            ),
            ("盘前政策与公告", [n["title"] for n in items if n.get("policy")][:5]),
            ("开盘关注", [r["name"] + " " + r["symbol"] for r in (rows + watch)[:8]]),
        ]
    elif session == "intraday":
        sections = [
            (
                "板块领涨与领跌",
                [
                    f"{k} {v:+.2f}%"
                    for k, v in (ranks[:3] + ranks[-3:] if len(ranks) > 6 else ranks)
                ],
            ),
            (
                "已覆盖标的市场宽度",
                [
                    f"上涨 {sum(v>0 for _,v in moves)} 只，下跌 {sum(v<0 for _,v in moves)} 只，覆盖 {len(moves)} 只"
                ],
            ),
            ("持仓价格变动贡献", [f"{r['name']} {r['amount']:+,.2f} 元" for r in pnl]),
        ]
    else:
        sections = [
            ("收盘主线", [f"{k} {v:+.2f}%" for k, v in ranks[:3]]),
            ("持仓收盘归因", [f"{r['name']} {r['amount']:+,.2f} 元" for r in pnl]),
            (
                "明日观察与执行",
                [
                    f"待人工确认的调仓记录共 {pending} 笔",
                    *[n["title"] for n in items[:2]],
                ],
            ),
        ]
    width = None
    if session in ("intraday", "post_market"):
        width = deep_market.breadth(store, [v for _, v in moves])
        summary = f"{width['scope']} · 上涨 {width['up']:,} 只 / 下跌 {width['down']:,} 只 / 平盘 {width['flat']:,} 只"
        if session == "intraday":
            sections[1] = ("盘中市场宽度", [summary])
        else:
            sections[0][1].append(summary)
    evidence = {f"F{i}": dict(title=t, items=v) for i, (t, v) in enumerate(sections, 1)}
    synthesis = generate(
        store,
        "市场研究员",
        evidence,
        session + "：结合实际观测解释今天最值得跟踪的矛盾",
    ) if analyze else None
    return dict(
        session=session,
        has_positions=bool(rows),
        breadth=width,
        as_of=now(),
        quote_date=max((q["as_of"] for q in quotes.values()), default=None),
        sections=evidence,
        alerts=alerts,
        mode="model" if synthesis else "facts",
        analysis=synthesis or dict(text=TIP, refs=[]),
    )


class Beginner(BaseModel):
    rebalance: int = Field(5,ge=1,le=60)
    max_weight: float = Field(.25,gt=0,le=1)
    stop_pct: float = Field(.08,gt=0,lt=1)
    commission: float = Field(.00025,ge=0,le=.05)
    slippage_bps: float = Field(10,ge=0,le=50)
    symbols: list[market.Symbol] = Field(min_length=1,max_length=10000)
    strategy_template: Literal["top_k_equal_weight","score_weighted_long_only","inv_vol_weighting","drawdown_guard_defensive"] | None = None
    idea: str = "mom_nd"
    strategy_id: str | None = None
    selection_mode: Literal["timing", "rank"] | None = None
    dsl_expression: str | None = None
    capital: float = Field(100000, gt=0, le=1e9)
    sessions: int = Field(250, ge=20, le=750)
    real: bool = True
    start_date: date | None = None
    end_date: date | None = None


class Protect(BaseModel):
    ledger_id: str
    symbol: market.Symbol
    price: float = Field(gt=0, allow_inf_nan=False)


def router(store):
    api = APIRouter()
    cache = {}
    locks = {s: Lock() for s in ("pre_market", "intraday", "post_market")}

    @api.get("/briefings/daily")
    def daily(
        session: Literal["pre_market", "intraday", "post_market"] = "pre_market",
        auto_refresh: bool = True,
    ):
        with locks[session]:
            old = cache.get(session)
            if old and (not auto_refresh or time() - old[0] < 300):
                return old[1]
            value = build(store, session)
            if value["quote_date"]:
                cache[session] = (time(), value)
            return value

    @api.post("/briefings/protect")
    def protect(body: Protect):
        rows, _ = exposure(store)
        if not any(
            r["ledger_id"] == body.ledger_id and r["symbol"] == body.symbol
            for r in rows
        ):
            raise ValueError("该账户当前未持有此标的")
        pack = fp.get_pack(store, body.symbol)
        if body.price >= pack["quote"].get("price", 0):
            raise ValueError("保护位必须低于当前报价")
        with store.db() as db:
            db.execute(
                "UPDATE position_protection SET stop=max(stop,?) WHERE ledger_id=? AND symbol=?",
                (body.price, body.ledger_id, body.symbol),
            )
        cache.clear()
        return {"updated": True}

    @api.get("/strategies/experiments/{experiment_id}")
    def frozen_experiment(experiment_id: str):
        return store.get("strategy_experiments", experiment_id, 1)

    @api.get("/strategies/catalog")
    def strategy_catalog():
        from .backtest_pipeline import STRATEGIES
        return STRATEGIES

    @api.post("/strategies/beginner")
    def beginner(body: Beginner):
        from .contracts import technical, Request
        from .workshop import bundle_for

        from . import backtest_pipeline as pipeline
        from fastapi.responses import JSONResponse
        from .factor_dsl import FormulaError
        try:
            body = pipeline.normalize(body)
            if body.dsl_expression:
                from .factor_dsl import validate
                validate(body.dsl_expression)
            from .multi_asset import metadata
            if any(not metadata(s)["execution_supported"] for s in body.symbols):
                raise ValueError("所选品种的交易撮合尚未接入，仅支持个股分析与手工记录")
        except FormulaError as exc:
            return JSONResponse(status_code=422, content=dict(code='LOOKAHEAD_BIAS_BLOCKED', message=str(exc), offending_token=exc.token, pipeline=pipeline.failed('configuration',str(exc))))
        except ValueError as exc:
            return JSONResponse(status_code=422, content=dict(message=str(exc), detail=str(exc), pipeline=pipeline.failed('configuration',str(exc))))
        from .backtest_data import prepare
        ident = "selected"
        symbols = list(dict.fromkeys(body.symbols))
        try:
            data, sessions = prepare(store, body)
        except ValueError as exc:
            return JSONResponse(status_code=422, content=dict(message=str(exc), detail=str(exc), pipeline=pipeline.failed('data',str(exc))))
        templates = {
            "mom_nd": "top_k_equal_weight",
            "dividend_yield_pit": "score_weighted_long_only",
            "rev_short_nd": "top_k_equal_weight",
            "vol_nd": "drawdown_guard_defensive",
        }
        try:
            study = technical(
                store,
                Request(
                    strategy_id=body.strategy_id,
                    selection_mode=body.selection_mode,
                    pool_id=ident,winsorize_mad=len(symbols)>1,
                    factor_id=body.idea,dsl_expression=body.dsl_expression,
                    capital=body.capital,
                    sessions=sessions,
                    strategy_template=body.strategy_template or templates.get(body.idea,"top_k_equal_weight"),
                    rebalance=body.rebalance, max_weight=body.max_weight, stop_pct=body.stop_pct,
                    execution_constraints=dict(buy_commission_rate=body.commission,sell_commission_rate=body.commission,slippage_bps=body.slippage_bps) if body.real else None,
                ),
                data,
            )
        except ValueError as exc:
            return JSONResponse(status_code=422, content=dict(message=str(exc), detail=str(exc), pipeline=pipeline.failed('simulation',str(exc))))
        bt=study["backtest"]
        import requests

        lo, hi = bt["window"]
        prev = data["calendar"][data["calendar"].index(lo) - 1]

        def index():
            from datetime import date, timedelta

            start = date.fromisoformat(prev)
            end = date.fromisoformat(hi)
            result = {}
            while start <= end:
                until = min(start + timedelta(days=650), end)
                resp = requests.get(
                    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                    params={"param": f"sh000300,day,{start},{until},640,"},
                    timeout=5,
                )
                result.update(
                    {r[0]: float(r[2]) for r in resp.json()["data"]["sh000300"]["day"]}
                )
                start = until + timedelta(days=1)
            return result

        bench, _ = deep_market.snapshot(
            store,
            "benchmark:" + prev + ":" + hi,
            86400,
            lambda: deep_market.ak_rows("benchmark", prev, hi)
            or fp.safe(index, default={}),
        )
        bench = bench or {}
        adv = []
        last = body.capital
        prior = prev
        for r in bt["equity"]:
            d = r["date"]
            if prior in bench and d in bench and bench[d] / bench[prior] < 0.98:
                adv.append(100 * (r["equity"] / last - bench[d] / bench[prior]))
            prior = d
            last = r["equity"]
        paired = []
        prior_day, prior_value = prev, body.capital
        for row in bt["equity"]:
            day = row["date"]
            if bench.get(day) and bench.get(prior_day) and prior_value:
                paired.append((bench[day]/bench[prior_day]-1, row["equity"]/prior_value-1))
            prior_day, prior_value = day, row["equity"]
        alpha = None
        if len(paired)>1:
            xbar, ybar = (sum(v)/len(v) for v in zip(*paired))
            variance = sum((x-xbar)**2 for x,y in paired)
            if variance:
                beta = sum((x-xbar)*(y-ybar) for x,y in paired)/variance
                alpha = 252*(ybar-beta*xbar)
        contribution={s:0.0 for s in symbols}
        for order in bt["ledger"]:
            side=1 if order["side"].lower()=="sell" else -1
            contribution[order["ticker"]]+=side*order["quantity"]*order["price"]-order["fee"]
        for action in bt.get("corporate_actions",[]):
            contribution[action["ticker"]]+=action["dividend_receivable"]
        for symbol,quantity in bt["equity"][-1]["positions"].items():
            if quantity:
                close=next(b["close"] for b in reversed(data["markets"][symbol]["bars"]) if b["date"]==hi)
                contribution[symbol]+=close*quantity
        return dict(
            pipeline=pipeline.completed(body,data,study),contributions=contribution,alpha=alpha,
            strategy_id=body.strategy_id,
            symbols=symbols, scores=study["metrics"]["latest_scores"],rank_ic=study["metrics"]["rank_ic_mean"],
            icir=study["metrics"]["icir"], rank_icir=study["metrics"]["rank_icir"],
            factor_groups={
                "top20": (sum(r["top20_return"] for r in study["metrics"]["daily"] if "top20_return" in r)/sum("top20_return" in r for r in study["metrics"]["daily"])) if any("top20_return" in r for r in study["metrics"]["daily"]) else None,
                "bottom20": (sum(r["bottom20_return"] for r in study["metrics"]["daily"] if "bottom20_return" in r)/sum("bottom20_return" in r for r in study["metrics"]["daily"])) if any("bottom20_return" in r for r in study["metrics"]["daily"]) else None,
                "basis": "每日截面前/后20%组的未来5日平均收益（次日开盘起算、未扣费；非可交易多空净值）",
                "valid_dates": sum("top20_return" in r for r in study["metrics"]["daily"]),
            },
            excess_return=((last/body.capital-1)-(bench[hi]/bench[prev]-1)) if hi in bench and prev in bench else None,
            strategy_template=body.strategy_template or templates.get(body.idea,"top_k_equal_weight"),
            curve=[
                dict(
                    date=r["date"],
                    strategy=r["equity"] / body.capital - 1,
                    benchmark=(
                        bench[r["date"]] / bench[prev] - 1
                        if prev in bench and r["date"] in bench
                        else None
                    ),
                )
                for r in bt["equity"]
            ],
            trades=[r for r in bt["ledger"] if r["quantity"] > 0],
            orders=bt["ledger"],
            experiment_id=bt["experiment_id"],
            price_basis=bt["price_basis"],
            data_quality=data["data_contract"],
            warnings=data["data_contract"].get("warnings", []) + ([bt["no_trade_reason"]] if bt.get("no_trade_reason") else []),
            performance=deep_market.performance(bt["equity"], body.capital),
            capital=body.capital,
            profit=round(last - body.capital, 2),
            benchmark_profit=(
                round(body.capital * (bench[hi] / bench[prev] - 1), 2)
                if hi in bench and prev in bench
                else None
            ),
            downside=sum(adv) / len(adv) if adv else None,
            drawdown=bt["max_drawdown_pct"],
            window=bt["window"],
            sessions=len(bt["equity"]),
        )

    return api
