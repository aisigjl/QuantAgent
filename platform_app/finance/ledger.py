"""Manual fills and cash flows. Replay within the writer transaction before committing."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import Field

from ..store import uid, now
from .rules import StrictModel, D
from .market import Symbol


class Trade(StrictModel):
    symbol: Symbol
    side: Literal["BUY","SELL"]
    shares: int = Field(gt=0, strict=True)
    price: float = Field(gt=0, allow_inf_nan=False)
    fee: float = Field(default=0, ge=0, allow_inf_nan=False)
    trade_date: date
    reason_tag: str = Field(default="其他",max_length=100)
    note: str = Field(default="",max_length=1500)
    sync_to_journal: bool = False


class Transfer(StrictModel):
    amount: float = Field(allow_inf_nan=False)
    date: date


def init(store):
    with store.db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS manual_ledgers(id TEXT PRIMARY KEY,name TEXT,initial_cash REAL,start_date TEXT,benchmark_portfolio_id TEXT,created_at TEXT);
        CREATE TABLE IF NOT EXISTS ledger_events(id TEXT PRIMARY KEY,ledger_id TEXT,day TEXT,kind TEXT,symbol TEXT,shares INTEGER,price REAL,fee REAL,amount REAL,reason_tag TEXT,note TEXT,journal_id TEXT);
        CREATE INDEX IF NOT EXISTS ledger_chronology ON ledger_events(ledger_id,day);
        CREATE TABLE IF NOT EXISTS ledger_marks(ledger_id TEXT,day TEXT,PRIMARY KEY(ledger_id,day));
        """)


def details(db,ident,as_of=None):
    header=db.execute("SELECT * FROM manual_ledgers WHERE id=?",(ident,)).fetchone()
    if not header:raise ValueError("请选择实盘账本")
    cutoff=as_of or "9999-12-31"
    records=[dict(r) for r in db.execute("SELECT * FROM ledger_events WHERE ledger_id=? AND day<=? ORDER BY day,rowid",(ident,cutoff))]
    by_day=defaultdict(list)
    for event in records:by_day[event["day"]].append(event)
    marks={r[0] for r in db.execute("SELECT day FROM ledger_marks WHERE ledger_id=? AND day<=?",(ident,cutoff))}
    symbols={r["symbol"] for r in records if r["symbol"]}
    quotes=defaultdict(dict)
    names={}
    for s in symbols:
        names[s]=db.execute("SELECT name FROM security_master WHERE symbol=?",(s,)).fetchone()
        for day,price in db.execute("SELECT trade_date,close FROM market_bars_daily WHERE symbol=? AND adjust_type='raw' AND trade_date BETWEEN ? AND ? ORDER BY trade_date",(s,records[0]["day"],cutoff)):
            quotes[day][s]=D(price)
    cash=prior=D(header["initial_cash"])
    nav=Decimal(1)
    contributed=cash
    realized=Decimal(0)
    holdings=defaultdict(int)
    cost=defaultdict(Decimal)
    prices={}
    history=[]
    equity=cash
    day_pnl=Decimal(0)
    day_return=Decimal(0)
    for day in sorted(set(by_day)|marks|set(quotes)):
        flow=Decimal(0)
        for e in by_day[day]:
            if header["start_date"] and day<header["start_date"]:raise ValueError("记录早于账本建仓日期")
            s=e["symbol"]
            if e["kind"]=="TRANSFER":
                flow+=D(e["amount"])
                cash+=D(e["amount"])
            else:
                q=e["shares"]
                price=D(e["price"])
                fee=D(e["fee"])
                prices[s]=price
                if e["kind"]=="BUY":
                    cost[s]+=price*q+fee
                    holdings[s]+=q
                    cash-=price*q+fee
                else:
                    if q>holdings[s]:raise ValueError("可卖持仓不足")
                    basis=cost[s]*q/holdings[s]
                    cost[s]-=basis
                    holdings[s]-=q
                    cash+=price*q-fee
                    realized+=price*q-fee-basis
            if cash<0:raise ValueError("可用现金不足")
        prices.update(quotes[day])
        equity=cash+sum(q*prices[s] for s,q in holdings.items())
        day_pnl=equity-prior-flow
        day_return=day_pnl/(prior+flow) if prior+flow>0 else Decimal(0)
        nav*=1+day_return
        contributed+=flow
        history.append(dict(date=day,nav=float(nav),daily_return=float(day_return),total_equity=float(equity),cash=float(cash)))
        prior=equity
    positions=[dict(symbol=s,name=names[s][0] if names[s] else s,shares=q,avg_cost=float(cost[s]/q),latest_price=float(prices[s]),
                    available_to_sell_shares=q,unrealized_pnl=float(q*prices[s]-cost[s]),unrealized_pct=float(q*prices[s]/cost[s]-1))
               for s,q in holdings.items() if q]
    benchmark=None
    if header["benchmark_portfolio_id"]:
        b=db.execute("SELECT nav FROM paper_nav_history WHERE portfolio_id=? AND date<=? ORDER BY date DESC LIMIT 1",(header["benchmark_portfolio_id"],cutoff)).fetchone()
        benchmark=b[0]-1 if b else None
    return dict(**dict(header),portfolio_mode="manual_ledger",positions=positions,history=history,orders=[],trades=records,current_cash=float(cash),
                total_assets=float(equity),realized_pnl=float(realized),total_pnl=float(equity-contributed),total_return=float(nav-1),
                daily_pnl=float(day_pnl),daily_return=float(day_return),exposure=float((equity-cash)/equity) if equity else 0,
                benchmark_return=benchmark,last_run_date=history[-1]["date"] if history else None,next_date=None)


def record(db,ident,trade,journal_id=None):
    if trade.trade_date>date.today():raise ValueError("成交日期不可晚于今天")
    tid=uid()
    if trade.sync_to_journal and not journal_id:
        journal_id=journal(db,trade)
    db.execute("INSERT INTO ledger_events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (tid,ident,str(trade.trade_date),trade.side,trade.symbol,trade.shares,trade.price,trade.fee,0,trade.reason_tag,trade.note,journal_id))
    return tid,details(db,ident)


def journal(db,trade):
    ident=uid()
    name=db.execute("SELECT name FROM security_master WHERE symbol=?",(trade.symbol,)).fetchone()
    db.execute("INSERT INTO trade_journals VALUES(?,?,?,?,?,?,?,?,?)",(ident,trade.symbol,name[0] if name else trade.symbol,trade.side.lower(),str(trade.trade_date),trade.price,trade.reason_tag,trade.note,now()))
    return ident


def refresh(db,ident):
    view=details(db,ident)
    if view["last_run_date"]:
        db.execute("INSERT OR IGNORE INTO ledger_marks VALUES(?,?)",(ident,view["last_run_date"]))
    return view
