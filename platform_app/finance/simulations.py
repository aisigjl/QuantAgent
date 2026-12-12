"""Historical scenarios and transactionally settled daily paper portfolios."""

import json
from fastapi import APIRouter
from pydantic import Field
from datetime import date
from typing import Literal
from .market import Symbol
from . import ledger
from ..store import now, uid
from .workshop import Selection, resolve, scores, bundle_for
from .personal import snapshot, protection, DISCLAIMER
from .portfolio import (
    backtest,
    StrategySpec,
    PortfolioLimits,
    quote,
    ex_reference,
    risk_decision,
)
from .rules import StrictModel, RiskPolicy
from .fundamentals import align
from .news_factors import trace_event
from .quant import load_sample, stage_result


from .execution import Constraints

class Advance(StrictModel):
    execution_constraints: Constraints | None = None
    steps: int = Field(default=1,ge=1,le=20,strict=True)
    as_of_date: date | None = None
    trade_date: date | None = None
    advance_to_latest: bool = False


from .execution import Options, freeze

class PaperConfig(Options):
    portfolio_mode: Literal["strategy_paper","manual_ledger"] = "strategy_paper"
    symbols: list[Symbol] | None = Field(None,min_length=1,max_length=20)
    initial_date: date | None = None
    benchmark_portfolio_id: str | None = None
    name: str = Field(default="动量模拟组合", min_length=1, max_length=100)
    initial_cash: float = Field(default=100000, gt=0, le=1e10)
    source_run_id: str | None = None
    experiment_id: str | None = None
    dataset_id: str | None = None
    selection: Selection | None = None
    mode: str = Field(default="rank", pattern="^(rank|overlay|timing|reversal|equal)$")
    count: int = Field(default=2, ge=1, le=20)
    rebalance: int = Field(default=5, ge=1, le=60)


class Scenario(StrictModel):
    source: str = Field(default="example", pattern="^(example|personal)$")
    start: str | None = None
    end: str | None = None
    apply_stop_loss: bool = True
    apply_news_filter: bool = True
    apply_rebalance: bool = False


def graphs(data):
    if not data.get("event"):
        return {day: {"values": {}} for day in data["calendar"]}
    return {
        d: trace_event(data["event"], data["edges"], d + "T15:00:00+08:00")
        for d in data["calendar"]
    }


class PaperService:
    def __init__(self, store):
        self.store = store
        with store.db() as db:
            db.executescript("""
        CREATE TABLE IF NOT EXISTS paper_portfolios(id TEXT PRIMARY KEY,name TEXT,initial_cash REAL,current_cash REAL,strategy_config_json TEXT,status TEXT,last_run_date TEXT,created_at TEXT);
        CREATE TABLE IF NOT EXISTS paper_positions(portfolio_id TEXT,symbol TEXT,shares INTEGER,avg_cost REAL,available_to_sell_shares INTEGER,PRIMARY KEY(portfolio_id,symbol));
        CREATE TABLE IF NOT EXISTS paper_orders(id TEXT PRIMARY KEY,portfolio_id TEXT,signal_date TEXT,trade_date TEXT,symbol TEXT,side TEXT,shares INTEGER,price REAL,fee REAL,status TEXT,reason TEXT);
        CREATE TABLE IF NOT EXISTS paper_nav_history(portfolio_id TEXT,date TEXT,nav REAL,total_equity REAL,cash REAL,daily_return REAL,PRIMARY KEY(portfolio_id,date));
        """)

    def create(self, body):
        cfg = body.model_dump(mode="json")
        if body.portfolio_mode == "manual_ledger":
            with self.store.db() as db:
                db.execute("BEGIN IMMEDIATE")
                if body.benchmark_portfolio_id and not db.execute("SELECT 1 FROM paper_portfolios WHERE id=?", (body.benchmark_portfolio_id,)).fetchone():
                    raise ValueError("对标策略不存在")
                ident=ledger.REAL
                if not db.execute("SELECT 1 FROM ledger_events WHERE ledger_id=?",(ident,)).fetchone() and "initial_cash" in body.model_fields_set:
                    db.execute("UPDATE manual_ledgers SET initial_cash=? WHERE id=?",(body.initial_cash,ident))
                    db.execute("UPDATE user_risk_profile SET total_cash=? WHERE id=1",(body.initial_cash,))
                return ledger.details(db,ident)
        limits = PortfolioLimits()
        if body.experiment_id:
            frozen = self.store.get("strategy_experiments", body.experiment_id, 1)
            if body.model_fields_set - {"name", "experiment_id", "portfolio_mode"}:
                raise ValueError("引用冻结实验时不能同时覆盖股票池或因子")
            data, panel, graph = frozen["data"], frozen["panel"], frozen["graph"]
            spec = StrategySpec.model_validate(frozen["spec"])
            limits = PortfolioLimits.model_validate(frozen["limits"])
            body.initial_cash = frozen["initial_cash"]
            cfg = {**frozen["config"], "experiment_id": body.experiment_id}
        elif body.source_run_id:
            r = self.store.run(body.source_run_id)
            if (
                r.get("tool_id") != "research.announcement"
                or r["status"] != "succeeded"
            ):
                raise ValueError("请选择已完成的公告研究")
            study = self.store.get(
                "quant_studies", r["input"]["study_id"], r["input"]["version"]
            )
            study["execution_id"] = r["id"]
            data = study["bundle"]
            graph = stage_result(self.store, study, "graph.trace_event")["value"]
            spec = StrategySpec.model_validate(
                stage_result(self.store, study, "strategy.build")["value"][body.mode]
            )
            raw = stage_result(self.store, study, "factor.compute")["value"]
            panel = {
                d: {t: row.get(spec.factor) for t, row in rows.items()}
                for d, rows in raw.items()
            }
            limits = PortfolioLimits.model_validate(study["settings"]["limits"])
        else:
            if not (body.symbols or body.dataset_id or (body.selection and body.selection.dataset_id)):
                raise ValueError("请先选择目标股票池")
            selection = body.selection or Selection(factor_id="tech.return_20d")
            if body.symbols:
                from .fact_pack import history
                from .market_providers import LocalCacheFallbackProvider
                for symbol in body.symbols:
                    if not LocalCacheFallbackProvider(self.store).bars(symbol,"raw"):
                        history(self.store,symbol)
            data = bundle_for(self.store, "selected" if body.symbols else body.dataset_id or selection.dataset_id, selection.industry, adjust="raw",union_calendar=True,symbols=body.symbols)
            align(self.store, data)
            from .company_graph import align as align_events
            align_events(self.store,data)
            graph = graphs(data)
            parts = resolve(self.store, selection)
            panel = scores(data, parts)
            if "windows" not in data:
                days = data["calendar"]
                start = next((day for prior, day in zip(days, days[1:])
                              if body.mode == "equal" or any(value is not None for value in panel[prior].values())), None)
                if start is None:
                    raise ValueError("股票池缺少可用于下一交易日结算的因子信号，请补充历史数据")
                data["windows"] = {"test": [start, days[-1]]}
                with self.store.db() as db:
                    metadata = {r["symbol"]: r for r in db.execute("SELECT symbol,name,industry FROM security_master")}
                for symbol, market in data["markets"].items():
                    security = metadata.get(symbol)
                    market.update(name=security["name"] if security else symbol,
                                  sector=(security["industry"] if security else None) or "未分类",
                                  source=market["bars"][-1]["source"])
            spec = StrategySpec(
                mode=body.mode,
                count=body.count,
                rebalance=body.rebalance,
                factor="paper.selection",
            )
        freeze(data,cfg)
        ident = uid()
        frozen = dict(
            data=data,
            graph=graph,
            panel=panel,
            spec=spec.model_dump(),
            limits=limits.model_dump(),
            config=cfg,
        )
        with self.store.db() as db:
            db.execute(
                "INSERT INTO paper_portfolios VALUES(?,?,?,?,?,?,?,?)",
                (
                    ident,
                    body.name,
                    body.initial_cash,
                    body.initial_cash,
                    json.dumps(frozen),
                    "active",
                    None,
                    now(),
                ),
            )
        return self.detail(ident)

    def detail(self, ident):
        with self.store.db() as db:
            db.execute("BEGIN")
            p = db.execute(
                "SELECT * FROM paper_portfolios WHERE id=?", (ident,)
            ).fetchone()
            if not p:
                if db.execute("SELECT 1 FROM manual_ledgers WHERE id=?",(ident,)).fetchone():return ledger.details(db,ident)
                raise KeyError("模拟组合不存在")
            row = dict(p)
            cfg = json.loads(row.pop("strategy_config_json"))
            data = cfg["data"]
            row["execution_diagnostics"]=cfg.get("execution_diagnostics")
            row["experiment_id"] = cfg.get("config", {}).get("experiment_id")
            row["data_contract"] = data.get("data_contract")
            row["strategy_spec"] = cfg["spec"]
            row["execution_options"] = data.get("execution_options", {})
            row["universe"]=[dict(symbol=s,name=m.get("name",s)) for s,m in data["markets"].items()]
            dates = [
                d
                for d in data["calendar"]
                if data["windows"]["test"][0] <= d <= data["windows"]["test"][1]
            ]
            row["next_date"] = next(
                (d for d in dates if d > (row["last_run_date"] or "")), None
            )
            for label, table, order in [
                ("positions", "paper_positions", "symbol"),
                ("orders", "paper_orders", "trade_date DESC,rowid DESC"),
                ("history", "paper_nav_history", "date"),
            ]:
                row[label] = [
                    dict(r)
                    for r in db.execute(
                        f"SELECT * FROM {table} WHERE portfolio_id=? ORDER BY {order}",
                        (ident,),
                    )
                ]
            for position in row["positions"]:
                position["name"]=data["markets"][position["symbol"]]["name"]
                market=data["markets"][position["symbol"]]
                price=next(b["close"] for b in reversed(market["bars"]) if b["date"]<=row["last_run_date"])
                cost=position["avg_cost"]
                position.update(latest_price=price,unrealized_pnl=(price-cost)*position["shares"],unrealized_pct=price/cost-1 if cost else 0)
            h=row["history"]
            assets=h[-1]["total_equity"] if h else row["initial_cash"]
            previous=h[-2]["total_equity"] if len(h)>1 else row["initial_cash"]
            row.update(portfolio_mode="strategy_paper",total_assets=assets,total_pnl=assets-row["initial_cash"],total_return=assets/row["initial_cash"]-1,
                       daily_pnl=assets-previous,daily_return=assets/previous-1,exposure=sum(p["latest_price"]*p["shares"] for p in row["positions"])/assets if assets else 0)
            return row

    def run_paper_portfolio_step(self, portfolio_id, as_of_date, constraints=None):
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            p = db.execute(
                "SELECT * FROM paper_portfolios WHERE id=?", (portfolio_id,)
            ).fetchone()
            if not p:
                raise KeyError("模拟组合不存在")
            if db.execute(
                "SELECT 1 FROM paper_nav_history WHERE portfolio_id=? AND date=?",
                (portfolio_id, as_of_date),
            ).fetchone():
                return self.detail(portfolio_id)
            cfg = json.loads(p["strategy_config_json"])
            data = cfg["data"]
            if constraints is not None:
                if (p["last_run_date"] or cfg.get("config", {}).get("experiment_id")) and data.get("execution_options",{}).get("execution_constraints")!=constraints.model_dump():
                    raise ValueError("已有结算记录，撮合参数已冻结")
                freeze(data,{**cfg["config"],"execution_constraints":constraints.model_dump()})
            start, end = data["windows"]["test"]
            day = next(
                (
                    d
                    for d in data["calendar"]
                    if start <= d <= end and d > (p["last_run_date"] or "")
                ),
                None,
            )
            if not day or day != as_of_date:
                raise ValueError("请选择下一个可用交易日")
            result = backtest(
                data,
                cfg["panel"],
                cfg.get("graph") or graphs(data),
                StrategySpec.model_validate(cfg["spec"]),
                [start, day],
                p["initial_cash"],
                PortfolioLimits.model_validate(cfg["limits"]),
            )
            if "total_transaction_cost" in result:
                cfg["execution_diagnostics"]={k:result[k] for k in ("gross_annual_return","net_annual_return","cost_ratio","total_transaction_cost","cost_breakdown","blocked_orders_summary")}
                db.execute("UPDATE paper_portfolios SET strategy_config_json=? WHERE id=?",(json.dumps(cfg),portfolio_id))
            last = result["equity"][-1]
            costs = {
                r["symbol"]: (r["shares"], r["avg_cost"])
                for r in db.execute(
                    "SELECT * FROM paper_positions WHERE portfolio_id=?",
                    (portfolio_id,),
                )
            }
            for a in data["actions"]:
                if (
                    a["effective_date"] == day
                    and a["kind"] == "distribution"
                    and a["ticker"] in costs
                ):
                    q, c = costs[a["ticker"]]
                    costs[a["ticker"]] = (
                        int(q * a["share_multiplier"]),
                        (c - a["cash_per_share"]) / a["share_multiplier"],
                    )
            bought = {}
            for order in result["ledger"]:
                if order["date"] != day:
                    continue
                t = order["ticker"]
                q = order["quantity"]
                size, cost = costs.get(t, (0, 0.0))
                if q and order["side"] == "buy":
                    bought[t] = q
                    costs[t] = (
                        size + q,
                        (size * cost + q * order["price"] + order["fee"]) / (size + q),
                    )
                db.execute(
                    "INSERT INTO paper_orders VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        uid(),
                        portfolio_id,
                        order["signal_date"],
                        day,
                        t,
                        order["side"],
                        q,
                        order["price"],
                        order["fee"],
                        order["risk"]["status"],
                        "；".join(order["constraints"]),
                    ),
                )
            db.execute(
                "DELETE FROM paper_positions WHERE portfolio_id=?", (portfolio_id,)
            )
            for t, q in last["positions"].items():
                if q:
                    db.execute(
                        "INSERT INTO paper_positions VALUES(?,?,?,?,?)",
                        (portfolio_id, t, q, costs[t][1], q - bought.get(t, 0)),
                    )
            prev = (
                result["equity"][-2]["equity"]
                if len(result["equity"]) > 1
                else p["initial_cash"]
            )
            db.execute(
                "INSERT INTO paper_nav_history VALUES(?,?,?,?,?,?)",
                (
                    portfolio_id,
                    day,
                    last["equity"] / p["initial_cash"],
                    last["equity"],
                    last["cash"],
                    last["equity"] / prev - 1,
                ),
            )
            db.execute(
                "UPDATE paper_portfolios SET last_run_date=?,current_cash=?,status=? WHERE id=?",
                (
                    day,
                    last["cash"],
                    "completed" if day == end else "active",
                    portfolio_id,
                ),
            )
        return self.detail(portfolio_id)


def what_if(store, body):
    data = load_sample()
    days = data["calendar"]
    state = snapshot(store)
    profile = state["profile"]
    start = body.start or data["windows"]["test"][0]
    end = body.end or data["windows"]["test"][1]
    if start not in days[1:] or end not in days or start > end:
        raise ValueError("请选择冻结交易日内的有效区间")
    holdings = (
        state["positions"]
        if body.source == "personal"
        else [
            {"symbol": "000001", "shares": 5000},
            {"symbol": "600036", "shares": 1000},
        ]
    )
    if not holdings:
        raise ValueError("请先录入持仓或选择示例组合")
    initial = {}
    for h in holdings:
        t = h["symbol"]
        if t not in data["markets"]:
            raise ValueError(t + " 缺少完整历史行情")
        initial[t] = initial.get(t, 0) + h["shares"]
    graph = graphs(data)
    cash0 = profile["total_cash"] if body.source == "personal" else 20000
    markets = data["markets"]
    first = days.index(start)
    prior_value = cash0 + sum(
        q * markets[t]["bars"][first - 1]["close"] for t, q in initial.items()
    )

    def simulate(active):
        cash = cash0
        q = initial.copy()
        peak = prior_value
        drawdown = fees_paid = 0.0
        curve = []
        events = []
        due = []
        entry = {t: markets[t]["bars"][first - 1]["close"] for t in q}
        for i in range(first, days.index(end) + 1):
            day = days[i]
            prior = days[i - 1]
            quotes = {}
            targets = q.copy()
            reasons = {}
            for t in q:
                m = markets[t]
                bar = m["bars"][i]
                prev = m["bars"][i - 1]["close"]
                if active and q[t]:
                    if body.apply_stop_loss:
                        stop, _ = protection(
                            entry[t], q[t], profile["max_single_trade_risk"], t
                        )
                        if stop is None or prev <= stop:
                            targets[t] = 0
                            reasons[t] = "触及单笔止损预算"
                    if (
                        body.apply_news_filter
                        and graph[prior]["values"]
                        .get(t, {})
                        .get("news.event_impact", 0)
                        < -0.01
                    ):
                        targets[t] = 0
                        reasons[t] = "负面公告因子低于 −0.01"
                a = next(
                    (
                        a
                        for a in data["actions"]
                        if a["kind"] == "distribution"
                        and a["ticker"] == t
                        and a["effective_date"] == day
                    ),
                    None,
                )
                if a:
                    due.append((a["pay_date"], q[t] * a["cash_per_share"]))
                    q[t] = int(q[t] * a["share_multiplier"])
                    targets[t] = int(targets[t] * a["share_multiplier"])
                    entry[t] = ex_reference(entry[t], a)
                quotes[t] = quote(
                    t, bar, ex_reference(prev, a), bar["open"], m["source"]
                )
            cash += sum(v for d, v in due if d <= day)
            due = [x for x in due if x[0] > day]
            equity = cash + sum(q[t] * quotes[t]["price"] for t in q)
            if active and body.apply_rebalance and (i - first) % 5 == 0:
                for t in q:
                    if t not in reasons:
                        targets[t] = (
                            int(equity / len(q) / quotes[t]["price"] / 100) * 100
                        )
                        reasons[t] = "每五日等权再平衡"
            for t in sorted(q, key=lambda t: targets[t] > q[t]):
                delta = targets[t] - q[t]
                if not delta:
                    continue
                policy = RiskPolicy(
                    max_position_pct=profile["max_single_position_pct"] * 100,
                    risk_per_trade_pct=min(
                        10, 100 * profile["max_single_trade_risk"] / max(equity, 1)
                    ),
                ).model_dump()
                acct = {
                    "cash": cash,
                    "positions": [
                        dict(ticker=k, quantity=v, sellable=v, cost=entry[k])
                        for k, v in q.items()
                        if v
                    ],
                    "policy": policy,
                }
                px = quotes[t]["price"]
                side = "buy" if delta > 0 else "sell"
                decision = risk_decision(
                    acct,
                    dict(
                        ticker=t,
                        action=side,
                        quantity=abs(delta),
                        stop_price=px * 0.92 if delta > 0 else None,
                    ),
                    quotes,
                    day,
                )
                size = decision["quantity"]
                fee = decision["calculation"].get("estimated_fees", 0)
                if size and delta > 0:
                    entry[t] = (entry[t] * q[t] + px * size + fee) / (q[t] + size)
                q[t] += size if delta > 0 else -size
                cash += (size * px if delta < 0 else -size * px) - fee
                cash = round(cash, 2)
                fees_paid += fee
                events.append(
                    dict(
                        signal_date=prior,
                        date=day,
                        symbol=t,
                        reason=reasons[t],
                        side=side,
                        shares=size,
                        fee=fee,
                        status=decision["status"],
                    )
                )
            value = (
                cash
                + sum(v for _, v in due)
                + sum(q[t] * markets[t]["bars"][i]["close"] for t in q)
            )
            peak = max(peak, value)
            drawdown = max(drawdown, 1 - value / peak)
            curve.append({"date": day, "nav": value / prior_value})
        return (
            curve,
            dict(
                return_pct=(curve[-1]["nav"] - 1) * 100,
                max_drawdown_pct=drawdown * 100,
                fees=round(fees_paid, 2),
            ),
            events,
        )

    base, bm, _ = simulate(False)
    disc, dm, events = simulate(True)
    return dict(
        baseline=base,
        disciplined=disc,
        metrics=dict(
            baseline=bm,
            disciplined=dm,
            drawdown_improvement_pp=bm["max_drawdown_pct"] - dm["max_drawdown_pct"],
        ),
        key_interventions=events,
        disclaimer=DISCLAIMER,
    )


def router(store):
    api = APIRouter(prefix="/api/v1/finance")
    ledger.init(store)
    ledger.initialize_real(store)
    paper = PaperService(store)

    @api.post("/portfolio/what-if")
    def scenario(body: Scenario):
        return what_if(store, body)

    @api.post("/paper/portfolios")
    def create(body: PaperConfig):
        return paper.create(body)

    @api.get("/paper/portfolios")
    def portfolios():
        with store.db() as db:
            return [
                dict(r)
                for r in db.execute(
                    """SELECT id,name,status,last_run_date,current_cash,'strategy_paper' portfolio_mode,created_at FROM paper_portfolios UNION ALL SELECT id,name,'active',NULL,NULL,'manual_ledger',created_at FROM manual_ledgers WHERE id='real_synced' ORDER BY created_at DESC"""
                )
            ]

    @api.get("/paper/portfolios/{ident}")
    def detail(ident: str):
        return paper.detail(ident)

    @api.post("/paper/portfolios/{ident}/step")
    def step(ident: str, body: Advance):
        detail=paper.detail(ident)
        if detail["portfolio_mode"]!="strategy_paper":raise ValueError("实盘账本不能推进策略")
        anchor=body.as_of_date or body.trade_date
        start=str(anchor) if anchor else detail["next_date"]
        with store.db() as db:
            cfg=json.loads(db.execute("SELECT strategy_config_json FROM paper_portfolios WHERE id=?",(ident,)).fetchone()[0])
        lo,hi=cfg["data"]["windows"]["test"]
        days=[d for d in cfg["data"]["calendar"] if lo<=d<=hi]
        if start and start not in days:raise ValueError("请选择有效交易日")
        target=days[days.index(start):] if start else []
        if not body.advance_to_latest:target=target[:body.steps]
        before={r["date"] for r in detail["history"]}
        for day in target:
            if day not in before:detail=paper.run_paper_portfolio_step(ident,day,body.execution_constraints)
        if "steps" in body.model_fields_set or "advance_to_latest" in body.model_fields_set:
            changes=[r for r in detail["history"] if r["date"] in target and r["date"] not in before]
            detail.update(advanced_days=len(changes),settlements=changes,at_latest=detail["next_date"] is None)
        return detail

    @api.post("/paper/portfolios/{ident}/trades")
    def trade(ident:str,body:ledger.Trade):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            return ledger.record(db,ident,body)[1]

    @api.post("/paper/portfolios/{ident}/transfers")
    def transfer(ident:str,body:ledger.Transfer):
        if body.amount==0 or body.date>date.today():raise ValueError("请检查划转日期与金额")
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO ledger_events(id,ledger_id,day,kind,amount) VALUES(?,?,?,'TRANSFER',?)",(uid(),ident,str(body.date),body.amount))
            return ledger.project(db,ident)

    @api.delete("/paper/portfolios/{ident}/trades/{tid}")
    def reverse(ident:str,tid:str):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            event=db.execute("SELECT journal_id FROM ledger_events WHERE ledger_id=? AND id=?",(ident,tid)).fetchone()
            if not event:raise KeyError("成交不存在")
            review=db.execute("SELECT id FROM trade_journal WHERE event_id=?",(tid,)).fetchone()
            if review:
                from .review_rag import unindex
                unindex(db,"T",review[0])
                db.execute("DELETE FROM trade_journal WHERE id=?",(review[0],))
            db.execute("DELETE FROM ledger_event_clock WHERE event_id=?",(tid,))
            db.execute("DELETE FROM ledger_events WHERE id=?",(tid,))
            db.execute("DELETE FROM trade_journals WHERE id=?",tuple(event))
            db.execute("UPDATE rebalance_items SET execution_status='pending',trade_id=NULL,journal_id=NULL WHERE trade_id=?",(tid,))
            return ledger.project(db,ident)

    @api.post("/paper/portfolios/{ident}/refresh-valuation")
    def refresh(ident:str):
        from .market import sync_one
        with store.db() as db: positions=ledger.details(db,ident)["positions"]
        for pos in positions:sync_one(store,pos["symbol"],120)
        with store.db() as db:return ledger.refresh(db,ident)

    @api.delete("/paper/portfolios/{ident}")
    def remove(ident:str):
        if ident==ledger.REAL:raise ValueError("真实账本不可删除")
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM manual_ledgers WHERE benchmark_portfolio_id=?",(ident,)).fetchone():raise ValueError("请先解除对标关联")
            if db.execute("SELECT 1 FROM rebalance_plans WHERE portfolio_id=? OR ledger_id=?",(ident,ident)).fetchone():raise ValueError("已有调仓清单关联此组合")
            for table in ("paper_nav_history","paper_orders","paper_positions"):
                db.execute(f"DELETE FROM {table} WHERE portfolio_id=?",(ident,))
            for table in ("ledger_events","ledger_marks"):
                db.execute(f"DELETE FROM {table} WHERE ledger_id=?",(ident,))
            db.execute("DELETE FROM paper_portfolios WHERE id=?",(ident,))
            db.execute("DELETE FROM manual_ledgers WHERE id=?",(ident,))
        return {"deleted":ident}
    return api
