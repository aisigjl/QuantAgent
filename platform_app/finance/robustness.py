"""Retrospective segment diagnostics on the run's captured panel, using the portfolio simulator."""
import ast,json
from math import sqrt
from statistics import mean,stdev
from pydantic import BaseModel,Field
from fastapi import APIRouter
from .portfolio import backtest,StrategySpec,PortfolioLimits
from .quant import stage_result
from .workshop import scores
from .factors import point_in_time_technicals,factor_spec


def experiment(store,ident):
    run=store.run(ident)
    if run["status"]!="succeeded":raise ValueError("请选择已完成的研究")
    if run["tool_id"]=="research.live":
        try: return store.get("live_experiments",ident)
        except KeyError:raise ValueError("此旧任务未保存实验面板，请重新提交研究") from None
    if run["tool_id"]!="research.announcement":raise ValueError("任务没有策略净值")
    study=store.get("quant_studies",run["input"]["study_id"],run["input"]["version"])
    study["execution_id"]=ident
    get=lambda name:stage_result(store,study,name)["value"]
    cfg=study["settings"]
    factor=study["active_factor"]
    panel={d:{s:v.get(factor) for s,v in row.items()} for d,row in get("factor.compute").items()}
    return dict(data=study["bundle"],settings=cfg,panel=panel,graph=get("graph.trace_event"),
                parts=study.get("workshop_parts"),title=run["title"],mode="overlay",id=ident)


def settings(e):
    cfg=e["settings"]
    return dict(window=cfg.get("factor_parameters",{}).get("window",factor_spec(cfg["factor"].removeprefix("tech.")).parameters.get("window",20)),
                rebalance=cfg["rebalance"],factor=cfg["factor"],count=cfg["top_n"],mode=e["mode"],
                news_filter=e["mode"]=="overlay",**e["data"].get("execution_options",{}))


def vary(e,n):
    import re
    cfg=e["settings"]
    if n==settings(e)["window"]:return e["panel"]
    data=e["data"]
    if e.get("parts") or cfg.get("weights"):
        parts=e.get("parts") or [dict(id=k,weight=v,expression=None) for k,v in cfg["weights"].items()]
        changed=[]
        for part in parts:
            expr=part["expression"]
            if expr:
                tree=ast.parse(expr,mode="eval")
                for node in ast.walk(tree):
                    if isinstance(node,ast.Call) and node.func.id.startswith("ts_") and len(node.args)==2 and isinstance(node.args[1],ast.Constant):node.args[1].value=n
                expr=ast.unparse(tree)
            elif re.fullmatch(r"tech.return_\d+d",part["id"]):expr=f"ts_return(close,{n})"
            changed.append({**part,"expression":expr})
        return scores(data,changed)
    key=cfg["factor"].removeprefix("tech.")
    params=dict(cfg.get("factor_parameters") or factor_spec(key).parameters)
    if "window" in params:params["window"]=n
    elif "slow" in params:params.update(slow=n,fast=min(params["fast"],max(1,n//2)))
    spec=factor_spec(key,params)
    series={s:point_in_time_technicals(m["bars"],[a for a in data["actions"] if a["ticker"]==s],(key,params)) for s,m in data["markets"].items()}
    return {d:{s:v[d][spec.id] for s,v in series.items()} for d in data["calendar"]}


def simulate(e,panel,rebalance,window,full=False):
    cfg=e["settings"]
    spec=StrategySpec(mode=e["mode"],count=cfg["top_n"],rebalance=rebalance,factor=cfg["factor"])
    bt=backtest(e["data"],panel,e["graph"],spec,window,limits=PortfolioLimits.model_validate(cfg.get("limits") or {}))
    if full:return bt
    return [dict(date=r["date"],nav=r["equity"]/bt["initial_cash"]) for r in bt["equity"]]


def metrics(series):
    values=[1,*[r["nav"] for r in series]]
    daily=[b/a-1 for a,b in zip(values,values[1:])]
    vol=stdev(daily) if len(daily)>1 else 0
    peak=1
    dd=0
    for v in values:
        peak=max(peak,v)
        dd=max(dd,1-v/peak)
    annual=values[-1]**(252/len(daily))-1
    return dict(days=len(daily),net_return=values[-1]-1,max_drawdown=dd,sharpe_ratio=mean(daily)*sqrt(252)/vol if vol else None,
                annual_return=annual,win_rate=sum(v>0 for v in daily)/len(daily),calmar_ratio=annual/dd if dd else None)


def performance(store,e):
    cfg=settings(e)
    data=e["data"]
    period=data["windows"]["test"]
    bt=simulate(e,e["panel"],cfg["rebalance"],period,True)
    series=[dict(date=r["date"],nav=r["equity"]/bt["initial_cash"]) for r in bt["equity"]]
    days=[r["date"] for r in series]
    before=data["calendar"][data["calendar"].index(days[0])-1]
    with store.db() as db:
        index=dict(db.execute("SELECT trade_date,close FROM market_bars_daily WHERE symbol='sh000300' AND adjust_type='raw' AND trade_date BETWEEN ? AND ?",(before,days[-1])).fetchall())
    if all(d in index for d in [before,*days]):
        benchmark=[index[d]/index[before] for d in days]
        basis="沪深300价格指数"
    else:
        # Corporate actions must be reflected in the fallback benchmark too.
        from .factors import holding_return
        nav=[0.0]*len(days)
        for s,m in data["markets"].items():
            bars={b["date"]:b for b in m["bars"]}
            entry={**bars[before],"open":bars[before]["close"]}
            actions=[a for a in data["actions"] if a["ticker"]==s]
            for i,d in enumerate(days):nav[i]+=(1+holding_return(entry,bars[d],actions))/len(data["markets"])
        benchmark=nav
        basis="等权股票池（期初等权持有）"
    for r,b in zip(series,benchmark):r["benchmark"]=b
    stats=metrics(series)
    stats.update({k:bt[k] for k in ("gross_annual_return","net_annual_return","total_transaction_cost","cost_ratio","blocked_orders_summary") if k in bt})
    stats["alpha"]=series[-1]["nav"]-benchmark[-1]
    return dict(id=e["id"],title=e["title"],parameters=cfg,series=series,metrics=stats,benchmark_basis=basis)


def robustness(store,ident):
    e=experiment(store,ident)
    current=performance(store,e)
    days=[r["date"] for r in current["series"]]
    if len(days)<2:raise ValueError("检验期至少需要两个交易日")
    cut=max(1,min(len(days)-1,int(len(days)*.6)))
    cfg=current["parameters"]
    results=[]
    for n in [5,10,15,20,30]:
        panel=vary(e,n)
        for r in [3,5,10,15]:
            stats=metrics(simulate(e,panel,r,[days[0],days[-1]]))
            results.append(dict(window=n,rebalance=r,is_current=n==cfg["window"] and r==cfg["rebalance"],**stats))
    folds=[]
    for window in [[days[0],days[cut-1]],[days[cut],days[-1]]]:
        folds.append(dict(period=window,**metrics(simulate(e,e["panel"],cfg["rebalance"],window))))
    count=sum(v["net_return"]>0 for v in results)
    level="分段与邻域表现较稳定" if count>=15 and folds[1]["net_return"]>0 else "过拟合风险偏高" if count<=5 or folds[0]["net_return"]>0>=folds[1]["net_return"] else "中等"
    return dict(validation_kind="retrospective_segments", is_out_of_sample=False, grid=results,positive_count=count,robustness_level=level,performance=current,in_sample=folds[0],out_sample=folds[1],
                win_rate_decay=folds[0]["win_rate"]-folds[1]["win_rate"],
                explanation=f"周边 20 组参数中有 {count} 组盈利。后段 {folds[1]['days']} 天收益 {folds[1]['net_return']:+.2%}。"+
                            ("后段区间较短，评级仅作初筛。" if folds[1]["days"]<30 else "这是事后分段诊断，不是未见数据上的样本外验证。"))


class Compare(BaseModel):
    run_ids:list[str]=Field(min_length=2,max_length=3)


def router(store):
    api=APIRouter(prefix="/api/v1/finance/runs")
    @api.post("/compare")
    def compare(body:Compare):
        if len(set(body.run_ids))!=len(body.run_ids):raise ValueError("请选择不同任务")
        items=[performance(store,experiment(store,i)) for i in body.run_ids]
        return dict(items=items,differences=[k for k in sorted(set().union(*(r["parameters"] for r in items))) if len({json.dumps(r["parameters"].get(k),sort_keys=True) for r in items})>1])
    @api.post("/{ident}/robustness")
    def evaluate(ident:str):return robustness(store,ident)
    @api.get("/{ident}/performance")
    def perf(ident:str):return performance(store,experiment(store,ident))
    return api
