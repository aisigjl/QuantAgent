"""Frozen strategy targets, portfolio risk checks and atomic manual acknowledgements."""
import csv,io,json
from datetime import date
from typing import Literal
from fastapi import APIRouter,Query
from fastapi.responses import PlainTextResponse
from pydantic import Field
from . import ledger
from .execution import Options, target_weights, signal_history, fee_policy
from .portfolio import portfolio_risk,selection,StrategySpec,PortfolioLimits,quote
from .rules import StrictModel,RiskPolicy
from .research_accounts import describe
from ..store import now,uid


class Generate(StrictModel):
    portfolio_id:str
    as_of_date:date|None=None
    target_ledger_id:str|None=None
    account_id:str|None=None


class Update(StrictModel):
    execution_status:Literal["pending","executed","skipped"]
    actual_price:float|None=Field(default=None,gt=0,allow_inf_nan=False)
    actual_shares:int|None=Field(default=None,gt=0,strict=True)
    fee:float=Field(default=0,ge=0,allow_inf_nan=False)
    note:str=""
    sync_to_ledger_id:str|None=None
    sync_to_journal:bool=False


def read(db,pid):
    h=db.execute("SELECT * FROM rebalance_plans WHERE id=?",(pid,)).fetchone()
    if not h:raise KeyError("清单不存在")
    items=[dict(r) for r in db.execute("SELECT * FROM rebalance_items WHERE plan_id=? ORDER BY rowid",(pid,))]
    audit = db.execute("SELECT body FROM rebalance_plan_audits WHERE plan_id=?", (pid,)).fetchone()
    return dict(**dict(h),audit=json.loads(audit[0]) if audit else None,plan_id=pid,items=items,summary={s:sum(r["risk_status"]==s for r in items) for s in ("APPROVED","CLAMPED","REJECTED")},total=len(items))


def generate(store,db,body):
    p=db.execute("SELECT * FROM paper_portfolios WHERE id=?",(body.portfolio_id,)).fetchone()
    if not p:raise ValueError("请选择策略组合")
    cfg=json.loads(p["strategy_config_json"])
    data=cfg["data"]
    day=str(body.as_of_date or data["calendar"][-1])
    if day not in cfg["panel"]:raise ValueError("策略没有该交易日的信号")
    spec=StrategySpec.model_validate(cfg["spec"])
    news=cfg["graph"][day]["values"]
    picks=selection(spec,cfg["panel"][day],news)
    policy=RiskPolicy().model_dump()
    if body.account_id:policy=describe(store,body.account_id)["account"]["policy"]
    options = Options(**data.get("execution_options", {}))
    if options.execution_constraints:
        shared_fees = fee_policy(options.execution_constraints)
        policy.update({k: shared_fees[k] for k in ("commission_rate", "sell_commission_rate", "minimum_commission", "stamp_duty_rate", "transfer_fee_rate")})
    locked={}
    if body.target_ledger_id=="real_synced":
        cash=db.execute("SELECT total_cash FROM user_risk_profile WHERE id=1").fetchone()[0]
        positions=dict(db.execute("SELECT symbol,sum(shares) FROM user_positions GROUP BY symbol"))
        locked=dict(db.execute("SELECT symbol,sum(shares) FROM ledger_events WHERE ledger_id='real_synced' AND kind='BUY' AND day=? GROUP BY symbol",(day,)))
    elif body.target_ledger_id:
        view=ledger.details(db,body.target_ledger_id,day)
        for event in view["trades"]:
            if event["day"]==day and event["kind"]=="BUY":locked[event["symbol"]]=locked.get(event["symbol"],0)+event["shares"]
        cash=view["current_cash"]
        positions={r["symbol"]:r["shares"] for r in view["positions"]}
    else:
        last=db.execute("SELECT cash FROM paper_nav_history WHERE portfolio_id=? AND date<=? ORDER BY date DESC LIMIT 1",(p["id"],day)).fetchone()
        cash=last[0] if last else p["initial_cash"]
        locked=dict(db.execute("SELECT symbol,sum(shares) FROM paper_orders WHERE portfolio_id=? AND trade_date=? AND side='buy' GROUP BY symbol",(p["id"],day)))
        positions={}
        for t,q in db.execute("SELECT symbol,sum(CASE side WHEN 'buy' THEN shares ELSE -shares END) FROM paper_orders WHERE portfolio_id=? AND trade_date<=? GROUP BY symbol",(p["id"],day)):
            if q:positions[t]=q
    sectors,quotes,volumes,names={},{},{},{}
    for t in sorted(set(picks)|set(positions)):
        market=data["markets"].get(t)
        if market:
            bars=[b for b in market["bars"] if b["date"]<=day]
        else:
            bars=[dict(r) for r in db.execute("SELECT *,trade_date date FROM market_bars_daily WHERE symbol=? AND adjust_type='raw' AND trade_date<=? ORDER BY trade_date DESC LIMIT 2",(t,day))][::-1]
        if not bars or bars[-1]["date"]!=day:raise ValueError(t+" 缺少清单日收盘价")
        bar=bars[-1]
        quotes[t]=quote(t,bar,bars[-2]["close"] if len(bars)>1 else bar["close"],bar["close"],(market or {}).get("source") or bar["source"])
        sectors[t]=(market or {}).get("sector","未分类")
        volumes[t]=bar["volume"]
        names[t]=(market or {}).get("name",t)
    equity=cash+sum(q*quotes[t]["price"] for t,q in positions.items())
    h=[r[0] for r in db.execute("SELECT nav FROM paper_nav_history WHERE portfolio_id=? AND date<=? ORDER BY date",(p["id"],day))]
    drawdown=100*(1-h[-1]/max(1,*h)) if h else 0
    if not h and cfg.get("config", {}).get("experiment_id"):
        experiment = store.get("strategy_experiments", cfg["config"]["experiment_id"], 1)
        prior_curve = [r for r in experiment["backtest"]["equity"] if r["date"] <= day]
        drawdown = prior_curve[-1]["drawdown_pct"] if prior_curve else 0
    weights = target_weights(picks, cfg["panel"][day],
        signal_history(data, day),
        day, drawdown, Options(**data.get("execution_options", {})))
    deltas={}
    for t in quotes:
        target = int(equity * weights.get(t, 0) / quotes[t]["price"] / 100) * 100
        delta = target - positions.get(t,0)
        if delta:deltas[t]=delta
    pid=uid()
    db.execute("INSERT INTO rebalance_plans VALUES(?,?,?,?,?)",(pid,p["id"],body.target_ledger_id,day,now()))
    db.execute("INSERT INTO rebalance_plan_audits VALUES(?,?)", (pid, json.dumps(dict(
        contract_version=2, experiment_id=cfg.get("config", {}).get("experiment_id"),
        signal_date=day, execution_basis="收盘后形成的下一交易时段草案；非当日成交",
        target_weights=weights, residual_cash_weight=max(0, 1-sum(weights.values())),
        drawdown_pct=drawdown, strategy=spec.model_dump(),
        execution_options=data.get("execution_options", {}),
        account_basis="当前账户持仓及现金；不是历史账户快照", status="draft",
        funding_basis="买入额度以草案中卖出先成交为条件，实际执行前需重新校验"
    ), ensure_ascii=False)))
    for t,delta in sorted(deltas.items(),key=lambda pair:(pair[1]>0,pair[0])):
        price=quotes[t]["price"]
        side="buy" if delta>0 else "sell"
        account=dict(cash=cash,positions=[dict(ticker=k,quantity=q,sellable=max(0,q-locked.get(k,0)),cost=quotes[k]["price"]) for k,q in positions.items() if q],policy=policy)
        result=portfolio_risk(account,dict(ticker=t,action=side,quantity=abs(delta),stop_price=price*.92),quotes,day,PortfolioLimits(**cfg["limits"]),sectors,volumes[t],drawdown,news)
        qty=result["quantity"]//100*100
        status="APPROVED" if qty==abs(delta) else "CLAMPED" if qty else "REJECTED"
        db.execute("""INSERT INTO rebalance_items(id,plan_id,symbol,name,action,reference_price,raw_shares,approved_shares,risk_status,risk_reason,execution_status,note)
            VALUES(?,?,?,?,?,?,?,?,?,?,'pending','')""",(uid(),pid,t,names[t],side.upper(),price,delta,qty,status,"；".join(result["reasons"])))
        if qty:
            positions[t]=positions.get(t,0)+(qty if delta>0 else -qty)
            cash+=float(result["calculation"]["cash_change"])
    return read(db,pid)


def router(store):
    with store.db() as db:db.executescript("""
    CREATE TABLE IF NOT EXISTS rebalance_plan_audits(plan_id TEXT PRIMARY KEY,body TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS rebalance_plans(id TEXT PRIMARY KEY,portfolio_id TEXT,ledger_id TEXT,as_of_date TEXT,created_at TEXT);
    CREATE TABLE IF NOT EXISTS rebalance_items(id TEXT PRIMARY KEY,plan_id TEXT,symbol TEXT,name TEXT,action TEXT,reference_price REAL,raw_shares INTEGER,approved_shares INTEGER,risk_status TEXT,risk_reason TEXT,execution_status TEXT,note TEXT,actual_price REAL,actual_shares INTEGER,fee REAL,trade_id TEXT,journal_id TEXT);
    """)
    api=APIRouter(prefix="/rebalance-plans")
    @api.post("/generate")
    def new(body:Generate):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            return generate(store,db,body)
    @api.get("")
    def listing(portfolio_id:str|None=None,limit:int=Query(30,ge=1,le=200)):
        with store.db() as db:return [dict(r) for r in db.execute("SELECT * FROM rebalance_plans WHERE (? IS NULL OR portfolio_id=?) ORDER BY created_at DESC LIMIT ?",(portfolio_id,portfolio_id,limit))]
    @api.get("/{pid}")
    def detail(pid:str):
        with store.db() as db:return read(db,pid)
    @api.patch("/{pid}/items/{iid}")
    def update(pid:str,iid:str,body:Update):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            plan=read(db,pid)
            row=next((r for r in plan["items"] if r["id"]==iid),None)
            if not row:raise KeyError("清单项不存在")
            if row["execution_status"]=="executed":
                if body.execution_status=="executed":return plan
                raise ValueError("请先撤销关联成交")
            tid=jid=None
            price=body.actual_price or row["reference_price"]
            qty=body.actual_shares or row["approved_shares"]
            if body.execution_status=="executed":
                if not 0<qty<=row["approved_shares"]:raise ValueError("成交数量超出风控核准范围")
                trade=ledger.Trade(symbol=row["symbol"],side=row["action"],shares=qty,price=price,fee=body.fee,trade_date=date.today(),reason_tag="因子信号",note=body.note)
                if body.sync_to_journal:jid=ledger.journal(db,trade)
                if body.sync_to_ledger_id:tid=ledger.record(db,body.sync_to_ledger_id,trade,jid)[0]
            db.execute("UPDATE rebalance_items SET execution_status=?,actual_price=?,actual_shares=?,fee=?,note=?,trade_id=?,journal_id=? WHERE id=?",(body.execution_status,price,qty,body.fee,body.note,tid,jid,iid))
            return read(db,pid)
    @api.get("/{pid}/export")
    def export(pid:str,format:Literal["csv","markdown"]="markdown"):
        with store.db() as db:plan=read(db,pid)
        rows=[["代码","名称","方向","参考价","原始股数","核准股数","裁决","原因","执行状态"]]
        rows.extend([[str(r[k]) for k in ("symbol","name","action","reference_price","raw_shares","approved_shares","risk_status","risk_reason","execution_status")] for r in plan["items"]])
        if format=="csv":
            buf=io.StringIO();csv.writer(buf).writerows(rows)
            return PlainTextResponse("\ufeff"+buf.getvalue(),media_type="text/csv",headers={"Content-Disposition":'attachment; filename="rebalance.csv"'})
        rows.insert(1,["---"]*len(rows[0]))
        return PlainTextResponse("# "+plan["as_of_date"]+" 调仓清单\n\n"+"\n".join("| "+" | ".join(r)+" |" for r in rows))
    return api
