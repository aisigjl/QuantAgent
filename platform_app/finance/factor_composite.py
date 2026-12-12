"""Daily cross-sectional research portfolios. Signals at close, entries at next open."""
import numpy as np
import pandas as pd
from pydantic import BaseModel, Field
from . import workshop, fundamentals


class Composite(BaseModel):
    factors:list[str]=Field(min_length=2,max_length=5)
    symbols:list[str]=Field(min_length=5,max_length=200)
    rolling:bool=False


def evaluate(store,body):
    ids=list(dict.fromkeys(body.factors))
    if len(ids)!=len(body.factors):raise ValueError("请选择不同因子")
    data=workshop.bundle_for(store,"selected",symbols=list(dict.fromkeys(body.symbols)))
    fundamentals.align(store,data)
    prices=pd.DataFrame({s:{b["date"]:b["open"] for b in m["bars"]} for s,m in data["markets"].items()}).sort_index()
    future=prices.shift(-2)/prices.shift(-1)-1
    panels={}
    for ident in ids:
        parts=workshop.resolve(store,workshop.Selection(factor_id=ident))
        raw=pd.DataFrame.from_dict(workshop.scores(data,parts),orient="index",dtype=float).reindex_like(prices)
        med=raw.median(axis=1)
        mad=raw.sub(med,axis=0).abs().median(axis=1)*1.4826
        clipped=raw.clip(med-3*mad,med+3*mad,axis=0)
        z=clipped.sub(clipped.mean(axis=1),axis=0).div(clipped.std(axis=1).replace(0,np.nan),axis=0)
        panels[ident]=z.T.fillna(z.median(axis=1)).T
    def ic(panel):
        return panel.rank(axis=1).corrwith(future.rank(axis=1),axis=1)
    def ratio(series):
        sd=series.std()
        return series.mean()/sd if sd>0 else None
    series=pd.DataFrame({k:ic(p) for k,p in panels.items()})
    if body.rolling:
        # Day t signal's label matures at t+2 open. Exclude current day's observations.
        past=series.shift(3).rolling(60,min_periods=10)
        weights=(past.mean()/past.std().replace(0,np.nan)).replace([np.inf,-np.inf],np.nan)
        weights=weights.div(weights.abs().sum(axis=1),axis=0)
    else:weights=pd.DataFrame(1/len(ids),columns=ids,index=prices.index)
    combined=sum(p.mul(weights[k],axis=0) for k,p in panels.items())
    def performance(panel):
        labs=np.ceil(panel.rank(axis=1,method="first",pct=True)*5)
        labs=labs.where(panel.count(axis=1)>=5)
        top=labs.eq(5)
        allocations=top.div(top.sum(axis=1).replace(0,np.nan),axis=0)
        groups=[future.where(labs==i).mean(axis=1).dropna() for i in range(1,6)]
        topnet=(1+groups[-1]).cumprod()
        ret=groups[-1]-groups[0]
        return dict(icir=ratio(ic(panel)),annual=[(1+g).prod()**(252/len(g))-1 if len(g) else None for g in groups],
                    long_short=ret.mean()*252,win_rate=(ret.dropna()>0).mean() if ret.notna().any() else None,
                    drawdown=(1-topnet/topnet.cummax().clip(lower=1)).max(),turnover=allocations.diff().abs().sum(axis=1,min_count=1).mean()/2)
    metrics={k:performance(p) for k,p in panels.items()}
    comp=performance(combined)
    if all(v is None for v in comp["annual"]):raise ValueError("没有同时覆盖五档和次日行情的有效样本，或滚动权重尚未完成预热")
    corr=[[panels[a].corrwith(panels[b],axis=1).mean() for b in ids] for a in ids]
    def clean(v):
        if isinstance(v,dict):return {k:clean(x) for k,x in v.items()}
        if isinstance(v,list):return [clean(x) for x in v]
        return round(float(v),6) if v is not None and np.isfinite(v) else None
    import json
    for key in ids:metrics[key]["rank_ic"]=series[key].mean()
    result=clean(dict(matrix=corr,single=metrics,combined=comp))
    with store.db() as db:
        db.executemany("INSERT OR REPLACE INTO factor_measurements VALUES(?,?)",[(key,json.dumps(v)) for key,v in result["single"].items()])
    return result
