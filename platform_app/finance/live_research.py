"""Research current events and market pools without assigning historical announcement signals."""
from concurrent.futures import ThreadPoolExecutor
from fastapi import HTTPException
from .market import POOLS, pool_symbols, sync_one
from .market_providers import LocalCacheFallbackProvider
from .workshop import Selection, resolve, scores
from .factors import evaluate_factor
from .research_accounts import describe
from .quant import catalog, fingerprint


def pool_sample(store, pool):
    symbols=pool_symbols(store,pool)
    with store.db() as db:
        names={s:(db.execute("SELECT name FROM security_master WHERE symbol=?",(s,)).fetchone() or [s])[0] for s in symbols}
    return dict(event=dict(title=POOLS[pool][0],origin=next(iter(symbols),""),available_at=None),
                calendar=[],windows={},limitations=[],universe=symbols,names=names,catalog=catalog(),closing_prices={})


def launch(store, body, key):
    import json
    source=body.source_type or "pool"
    pool=body.pool_id or body.dataset_id
    evidence=[]
    interpretation=""
    if body.event_ingest_id:
        with store.db() as db:
            event=db.execute("SELECT * FROM event_ingests WHERE id=?",(body.event_ingest_id,)).fetchone()
        if not event:
            raise KeyError("事件不存在")
        source=event["source_type"]
        title=event["title"]
        interpretation=event["summary"]
        evidence=json.loads(event["evidence_items_json"])
        from .live_events import selected_companies
        reasons=selected_companies(store,evidence)
        candidates=list(reasons)
        if set(body.tickers or [])-set(candidates):raise ValueError("所选标的与本次勾选证据无关联")
        symbols=sorted(set(body.tickers or candidates))
    else:
        if pool not in POOLS or pool=="builtin_pingan_frozen":
            raise ValueError("请选择有效的动态股票池")
        candidates=pool_symbols(store,pool)
        symbols=sorted(set(body.tickers or candidates))
        if not set(symbols)<=set(candidates):
            raise ValueError("标的超出所选股票池")
        title=POOLS[pool][0]
    if not symbols:
        raise ValueError("研究对象尚无关联标的，请先添加自选股或选择股票池")
    cache=LocalCacheFallbackProvider(store)
    def read(s):
        bars=cache.bars(s)
        if len(bars)<21:
            sync_one(store,s,150)
            bars=cache.bars(s)
        return s,bars
    with ThreadPoolExecutor(max_workers=3) as workers:
        series=dict(workers.map(read,symbols))
    missing=[s for s,b in series.items() if len(b)<21]
    if missing:
        raise HTTPException(422,detail="MARKET_BARS_MISSING · 历史日线不足，请稍后同步："+"、".join(missing))
    days=sorted(set.intersection(*({v["date"] for v in b} for b in series.values())))
    if len(days)<21:
        raise ValueError("共同交易日不足 21 天，请补充行情")
    dates=set(days)
    markets={s:{"bars":[v for v in b if v["date"] in dates]} for s,b in series.items()}
    data=dict(markets=markets,calendar=days,actions=[],edges=[],event=None)
    sel=Selection.model_validate(body.workshop_selection or ({"composite_factors":body.weights} if body.weights else {"factor_id":body.factor}))
    from .fundamentals import align
    align(store,data)
    from .company_graph import align as align_events
    align_events(store,data)
    panel=scores(data,resolve(store,sel))
    if body.factor_parameters and not body.workshop_selection and not body.weights:
        from .factors import point_in_time_technicals, factor_spec
        factor=body.factor.removeprefix("tech.")
        spec=factor_spec(factor,body.factor_parameters)
        technical={s:point_in_time_technicals(m["bars"],[],(factor,body.factor_parameters)) for s,m in markets.items()}
        panel={day:{s:v[day][spec.id] for s,v in technical.items()} for day in days}
    last=days[-1]
    stats=evaluate_factor(panel,markets,days,[days[0],last],5,[])
    account=describe(store,body.account_id)
    with store.db() as db:
        rows=[dict(symbol=s,name=(db.execute("SELECT name FROM security_master WHERE symbol=?",(s,)).fetchone() or [s])[0],
                   factor_value=panel[last].get(s),as_of_time=last) for s in symbols]
    selection=dict(type=source,ingest_id=body.event_ingest_id,pool_id=pool,title=title,symbols=symbols)
    result=dict(active_research_source=selection,event_summary=interpretation,evidence_items=evidence,rows=rows,trade_days=len(days),as_of_time=last,
                valid_dates=stats["valid_dates"],rank_ic=stats["rank_ic_mean"],account_name=account["account"]["name"],factor=sel.model_dump())
    from .confidence import report_evidence,retention
    curve=[1.]
    for r in stats["daily"]:
        if r.get("top_return") is not None and (days.index(r["date"])%5==0):curve.append(curve[-1]*(1+r["top_return"]))
    result.update(report_evidence(data,[r["rank_ic"] for r in stats["daily"]],retention(curve),resolve(store,sel),body.model_dump()))
    if body.event_ingest_id:
        topics=" ".join(n["title"] for n in evidence)
        label=next((k for k,words in [("风险澄清",("澄清","风险","传闻")),("业绩变动",("业绩","财报","利润","年报")),("实质利好",("回购","中标","增持"))] if any(w in topics for w in words)),"行业催化")
        result["event_label"]=label
        result["focus"]=[dict(symbol=s,name=next(r["name"] for r in rows if r["symbol"]==s),reason=reasons[s]) for s in candidates if s in symbols][:3]
        with store.db() as db:
            for item in result["focus"]:
                cached=db.execute("SELECT body FROM stock_fact_cache WHERE symbol=?",(item["symbol"],)).fetchone()
                if cached:item["dimensions"]=json.loads(cached[0])["dimensions"]
    sig=fingerprint([selection,result,body.account_id,body.factor_parameters])
    run=store.new_run(dict(title=title,tool_id="research.live",input={"report":result,"request_input_hash":sig}),
                         (key or sig)[:100]+":"+sig,status="succeeded",reuse_hash=sig,force_new=body.force_new)
    for s,m in markets.items():
        m.update(source=m["bars"][-1]["source"],sector="未分类",name=s)
    data["windows"]={"test":[days[min(30,len(days)//2)],last]}
    from .execution import freeze
    freeze(data,body.model_dump())
    store.save("live_experiments",dict(data=data,settings=body.model_dump(),panel=panel,graph={d:{"values":{}} for d in days},
                                      parts=resolve(store,sel) if body.workshop_selection or body.weights else None,title=title,mode="rank"),run["id"],create_once=True)
    return run
