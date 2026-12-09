"""Live portfolio projections and versioned custom study accounts."""
from pydantic import Field
from .rules import Account, RiskPolicy, StrictModel
from .market_providers import LocalCacheFallbackProvider
from .market import sync_one
from .portfolio import quote, risk_decision
from ..store import now, uid


class Settings(StrictModel):
    name: str = Field(min_length=1,max_length=100)
    cash: float = Field(ge=0,le=1e12)
    max_single_trade_risk: float = Field(default=1000,gt=0,le=1e10)
    max_single_position_pct: float = Field(default=.25,gt=0,le=1)
    max_total_position_pct: float = Field(default=.8,gt=0,le=1)


def init(store):
    with store.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS research_accounts(id TEXT PRIMARY KEY,name TEXT,account_type TEXT,cash REAL,
        max_single_trade_risk REAL,max_single_position_pct REAL,max_total_position_pct REAL,created_at TEXT,deleted INTEGER DEFAULT 0)""")
        db.execute("INSERT OR IGNORE INTO research_accounts VALUES('real_synced','我的真实账户（同步资产与自选）','real_synced',0,1000,.25,.8,?,0)",(now(),))


def describe(store, ident, version=None):
    with store.db() as db:
        meta=db.execute("SELECT * FROM research_accounts WHERE id=?",(ident,)).fetchone()
        if meta and meta["deleted"]:
            raise KeyError("账户已删除")
        if ident=="real_synced":
            profile=db.execute("SELECT * FROM user_risk_profile").fetchone()
            positions=[dict(ticker=r["symbol"],name=r["name"],quantity=r["qty"],cost=r["cost"],sellable=r["sellable"])
                       for r in db.execute("SELECT symbol,name,sum(shares) qty,sum(shares*avg_cost)/sum(shares) cost, sum(CASE WHEN substr(updated_at,1,10)<(SELECT max(trade_date) FROM market_bars_daily WHERE symbol=user_positions.symbol AND adjust_type='raw') THEN shares ELSE 0 END) sellable FROM user_positions GROUP BY symbol")]
            account=Account(name=meta["name"],cash=profile["total_cash"],positions=positions).model_dump()
            item=dict(id=ident,version=1,account=account)
        else:
            item=store.get("accounts",ident,version)
            account=item["account"]
        kind="builtin_demo" if ident.startswith("preset-") else "real_synced" if ident=="real_synced" else "custom"
        cache=LocalCacheFallbackProvider(store)
        from .quant import load_sample
        sample=load_sample()["markets"] if kind=="builtin_demo" else {}
        values=[]
        for p in account["positions"]:
            bars=sample.get(p["ticker"],{}).get("bars",[]) if kind=="builtin_demo" else cache.bars(p["ticker"],"raw")
            value=bars[-1]["close"]*p["quantity"] if bars else None
            name=db.execute("SELECT name FROM security_master WHERE symbol=?",(p["ticker"],)).fetchone()
            values.append({**p,"name":p.get("name") or (name[0] if name else p["ticker"]),"market_value":value})
        equity=account["cash"]+sum(v["market_value"] for v in values) if all(v["market_value"] is not None for v in values) else None
        for v in values:
            v["weight"]=v["market_value"]/equity if equity else None
        policy=account["policy"]
        budget=(profile["max_single_trade_risk"] if ident=="real_synced" else meta["max_single_trade_risk"] if meta else
                (equity or account["cash"])*policy["risk_per_trade_pct"]/100)
        single=profile["max_single_position_pct"] if ident=="real_synced" else policy["max_position_pct"]/100
        if kind!="builtin_demo":
            policy.update(max_position_pct=single*100,risk_per_trade_pct=min(10,100*budget/equity) if equity else 1)
        return {**item,"account_type":kind,"equity":equity,"holdings":values,"max_single_trade_risk":budget,
                "max_single_position_pct":single,"max_total_position_pct":policy["max_exposure_pct"]/100}


def accounts(store):
    with store.db() as db:
        hidden={r[0] for r in db.execute("SELECT id FROM research_accounts WHERE deleted=1")}
    return [describe(store,"real_synced"),*(describe(store,r["id"]) for r in store.list("accounts") if r["id"] not in hidden and r["id"]!="real_synced")]


def save(store,body,ident=None):
    settings=Settings.model_validate(body)
    with store.db() as db:
        if ident:
            current=describe(store,ident)
            if current["account_type"]!="custom":
                raise ValueError("仅自定义账户可在此编辑")
        else:
            current={"account":{"positions":[]}}
        ident=ident or uid()
        rule=RiskPolicy(max_position_pct=settings.max_single_position_pct*100,max_exposure_pct=settings.max_total_position_pct*100)
        account=Account(name=settings.name,cash=settings.cash,policy=rule,positions=current["account"]["positions"])
        store.save("accounts",{"account":account.model_dump()},ident)
        db.execute("""INSERT INTO research_accounts VALUES(?,?,'custom',?,?,?,?,?,0)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name,cash=excluded.cash,max_single_trade_risk=excluded.max_single_trade_risk,
        max_single_position_pct=excluded.max_single_position_pct,max_total_position_pct=excluded.max_total_position_pct""",
                   (ident,settings.name,settings.cash,settings.max_single_trade_risk,settings.max_single_position_pct,settings.max_total_position_pct,now()))
    return describe(store,ident)


def trial(store,ident,proposal):
    account=describe(store,ident)
    quotes={}
    cache=LocalCacheFallbackProvider(store)
    for symbol in dict.fromkeys([proposal["ticker"],*(p["ticker"] for p in account["holdings"])]):
        bars=cache.bars(symbol,"raw")
        if len(bars)<2:
            sync_one(store,symbol,120)
            bars=cache.bars(symbol,"raw")
        if len(bars)<2:
            raise ValueError(f"{symbol} 缺少可核验的实际报价，请同步行情后再试")
        last=bars[-1]
        quotes[symbol]=quote(symbol,last,bars[-2]["close"],last["close"],last["source"])
    account=describe(store,ident)
    day=quotes[proposal["ticker"]]["market_date"]
    return dict(date=day,account_version=account["version"],price=quotes[proposal["ticker"]]["price"],
                source=quotes[proposal["ticker"]]["evidence_id"],decision=risk_decision(account["account"],proposal,quotes,day))
