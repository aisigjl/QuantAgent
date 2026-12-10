from datetime import date, datetime, timedelta, timezone
from statistics import mean, stdev
import json
from fastapi import APIRouter
from pydantic import BaseModel
from .market import Symbol, sync_one
from .market_providers import LocalCacheFallbackProvider
from .research_accounts import describe, trial
from .live_events import model_text, NOTICE


class Request(BaseModel):
    symbol: Symbol
    account_id: str="real_synced"
    use_model: bool=True


def in_window(stamp, cutoff):
    try:
        moment = datetime.fromisoformat(stamp)
    except (ValueError, TypeError):
        return False
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone(timedelta(hours=8)))
    return cutoff <= moment <= datetime.now(timezone.utc)


def decision(store,body):
    symbol=body.symbol
    cache=LocalCacheFallbackProvider(store)
    bars=cache.bars(symbol)
    if len(bars)<21 or not cache.bars(symbol,"raw"):
        sync_one(store,symbol,120)
        bars=cache.bars(symbol)
    account=describe(store,body.account_id)
    position=next((p for p in account["holdings"] if p["ticker"]==symbol),{})
    bull,risk,sources=[],[],[]
    signals=[]
    factors={}
    raw=cache.bars(symbol,"raw")
    latest=raw[-1] if raw else None
    if len(bars)>=21:
        closes=[r["close"] for r in bars[-21:]]
        momentum=closes[-1]/closes[0]-1
        reversal=closes[-6]/closes[-1]-1
        vol=stdev(b/a-1 for a,b in zip(closes,closes[1:]))
        base=mean(r["volume"] for r in bars[-21:-1])
        ratio=bars[-1]["volume"]/base if base else None
        factors=dict(momentum_20d=momentum,reversal_5d=reversal,volatility_20d=vol,volume_ratio=ratio)
        signals.append(1 if momentum>.01 else -1 if momentum<-.01 else 0)
        (bull if momentum>0 else risk).append(f"20日动量 {momentum:+.2%}，5日反转 {reversal:+.2%}。")
        risk.append(f"日收益波动率 {vol:.2%}，请按波动留出风险预算。")
        sources.append(dict(title="后复权日线 · "+bars[-1]["source"],as_of_time=bars[-1]["date"]))
    cutoff=datetime.now(timezone.utc)-timedelta(days=30)
    with store.db() as db:
        records=db.execute("SELECT * FROM event_ingests ORDER BY created_at DESC LIMIT 500").fetchall()
        industry=db.execute("SELECT industry FROM security_master WHERE symbol=?",(symbol,)).fetchone()
        related={}
        for r in records:
            if symbol not in json.loads(r["related_symbols_json"]): continue
            for n in json.loads(r["evidence_items_json"]):
                stamp=n.get("published_at")
                if in_window(stamp, cutoff):
                    related.setdefault(n["url"],(n,r["sentiment_score"]))
        name=(db.execute("SELECT name FROM security_master WHERE symbol=?",(symbol,)).fetchone() or [symbol])[0]
        for n in db.execute("SELECT * FROM finance_news_cache WHERE published_at IS NOT NULL"):
            if (name in n["title"]+n["snippet"] or symbol in n["title"]+n["snippet"]) and in_window(n["published_at"], cutoff):
                related.setdefault(n["url"],(dict(n),0))
        peers=[r[0] for r in db.execute("SELECT change_pct FROM security_master WHERE industry=? AND change_pct IS NOT NULL AND price_updated_at>=?",(industry[0] if industry else "",(date.today()-timedelta(days=5)).isoformat()))]
    if related:
        sentiment=mean(v for _,v in related.values())
        signals.append(1 if sentiment>.15 else -1 if sentiment<-.15 else 0)
        sources.extend(dict(title=n["title"],url=n["url"],as_of_time=n["published_at"]) for n,_ in list(related.values())[:8])
    else:
        risk.append("近30日暂无已核验的关联新闻，事件判断覆盖不足。")
    metrics=[r for g in cache.overview().values() for r in g["items"] if r.get("change_pct") is not None and r["as_of_time"][:10]>=(date.today()-timedelta(days=5)).isoformat()]
    if metrics:
        macro=mean(r["change_pct"] for r in metrics)
        level=mean([macro,mean(peers)]) if peers else macro
        signals.append(1 if level>.2 else -1 if level<-.2 else 0)
        (bull if level>0 else risk).append(f"覆盖 {len(metrics)} 个指数，平均涨跌 {macro:+.2f}%。"+(f"同行业 {len(peers)} 只平均 {mean(peers):+.2f}%。" if peers else "行业同步报价不足。"))
        sources.extend(dict(title=r["name"],as_of_time=r["as_of_time"]) for r in metrics)
    fresh=bool(latest and latest["date"]>=(date.today()-timedelta(days=5)).isoformat())
    from .confidence import confidence as grade, pit_signal, retention
    today=date.today().isoformat()
    pit,stamp=pit_signal(store,symbol,today)
    # Use observed momentum ranks across recently cached peers for the IC series.
    with store.db() as db:
        rows=db.execute("SELECT symbol,trade_date,close FROM market_bars_daily WHERE adjust_type=? AND trade_date BETWEEN ? AND ? ORDER BY trade_date",("hfq",(date.today()-timedelta(days=160)).isoformat(),today)).fetchall()
    ic=[]; kept=None
    if rows:
        import pandas as pd
        frame=pd.DataFrame([tuple(r) for r in rows],columns=["symbol","date","close"]).pivot(index="date",columns="symbol",values="close")
        mom=frame.pct_change(20,fill_method=None)
        forward=frame.shift(-5)/frame-1
        for d in frame.index[:-5]:
            pair=pd.concat([mom.loc[d],forward.loc[d]],axis=1).dropna()
            if len(pair)>=3 and (pair.nunique()>1).all():ic.append(float(pair.rank().corr().iloc[0,1]))
        top=mom.rank(axis=1,pct=True).ge(.8).shift(1,fill_value=False)
        returns=frame.pct_change(fill_method=None).where(top).mean(axis=1).dropna()
        if len(returns):kept=retention((1+returns).cumprod().tolist())
    evidence=grade(ic,kept,[factors.get("momentum_20d"),pit,sentiment if related else None],[latest["date"] if latest else None,stamp,max((n["published_at"] for n,_ in related.values()),default=None)],today)
    transparency=dict(formula="ts_return(close,20)",parameters={"window":20,"neutralize_industry":False,"neutralize_size":False,"execution_constraints":None},code="momentum = close / close.shift(20) - 1",process="同日截面排名 → 已成熟 5 日收益 IC → 四维加权")
    stop=round(latest["close"]*(1-max(.03,min(.15,2*factors.get("volatility_20d",.025)))),2) if latest else None
    allowed=0
    if stop and fresh:
        try:
            result=trial(store,body.account_id,dict(ticker=symbol,action="buy",quantity=1000000,stop_price=stop))["decision"]
            allowed=result["quantity"]
            if not allowed:risk.extend(result["reasons"])
        except ValueError as exc:risk.append(str(exc))
    held=position.get("quantity",0)
    bias=sum(signals)
    action="hold" if held else "wait"
    if fresh and factors and bias>0 and allowed and (position.get("weight") or 0)<account["max_single_position_pct"]:
        action="buy"
    elif fresh and bias<0 and held and position.get("sellable",0)>0:
        action="sell"
    if (position.get("weight") or 0)>=account["max_single_position_pct"]:
        risk.append("已达到单票仓位上限，请控制仓位。")
    if not fresh:risk.append("近期报价不足，等待行情更新。")
    confidence=evidence["confidence_score"]
    label={"buy":"买入参考","hold":"持有观察","sell":"减仓警惕","wait":"暂观望"}[action]
    context=dict(price=latest["close"] if latest else None,market_date=latest["date"] if latest else None,held=held,sellable=position.get("sellable",0),weight=position.get("weight"),cash=account["account"]["cash"],
                 stop_price=stop,max_quantity=allowed,max_single_trade_risk=account["max_single_trade_risk"],account_id=body.account_id)
    narrative=f"{label}。"+(bull+risk or ["证据不足。"])[0]
    if body.use_model:
        model=model_text(store,"依据给定裁决与事实解释判断。返回 explanation、bull_points 和 risk_points，禁止改变风控数值或裁决。",
                         dict(action=label,factors=factors,account=context,confidence=evidence,bull_points=bull,risk_points=risk))
        if isinstance(model.get("explanation"),str): narrative=model["explanation"]
        for key,target in [("bull_points",bull),("risk_points",risk)]:
            target.extend(s[:240] for s in model.get(key,[])[:3] if isinstance(s,str)) if isinstance(model.get(key),list) else None
    return dict(symbol=symbol,action=action,action_label=label,confidence=confidence,**evidence,transparency=transparency,
                confidence_level="高" if confidence>=85 else "中高" if confidence>=65 else "中" if confidence>=40 else "低",
                factors=factors,account_context=context,sources=sources,bull_points=bull,risk_points=risk,explanation=narrative,disclaimer=NOTICE)


def router(store):
    api=APIRouter(prefix="/api/v1/finance")
    @api.post("/stocks/decision")
    def decide(body:Request):
        return decision(store,body)
    return api
