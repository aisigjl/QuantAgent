from datetime import date
from typing import Literal
from statistics import mean
from fastapi import APIRouter
from pydantic import BaseModel,Field
from ..store import now,uid
from .market import Symbol


class Journal(BaseModel):
    symbol:Symbol
    name:str=Field(min_length=1,max_length=100)
    action:Literal["buy","sell","hold_decision"]
    decision_date:date
    entry_price:float=Field(gt=0,le=1e8,allow_inf_nan=False)
    reason_tag:Literal["因子信号","公告或政策催化","止损纪律","基本面估值","情绪追高","其他"]
    note:str=Field(default="",max_length=1500)


def entries(store):
    with store.db() as db:
        rows=db.execute("""SELECT j.*,b.close latest_price,b.trade_date latest_date FROM trade_journals j LEFT JOIN market_bars_daily b
        ON b.symbol=j.symbol AND b.adjust_type='raw' AND b.trade_date=(SELECT max(trade_date) FROM market_bars_daily WHERE symbol=j.symbol AND adjust_type='raw' AND trade_date>j.decision_date)
        ORDER BY decision_date DESC, created_at DESC""")
        result=[]
        for row in rows:
            change=(row["latest_price"]/row["entry_price"]-1)*100 if row["latest_price"] else None
            result.append({**dict(row),"post_return_pct":change,"met_expectation":None if change is None else (change<0 if row["action"]=="sell" else change>0)})
        return result


def router(store):
    with store.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS trade_journals(id TEXT PRIMARY KEY,symbol TEXT,name TEXT,action TEXT,decision_date TEXT,entry_price REAL,reason_tag TEXT,note TEXT,created_at TEXT)""")
    api=APIRouter(prefix="/api/v1/finance/journals")
    @api.get("")
    def listing():return entries(store)
    @api.post("")
    def save(body:Journal):
        if body.decision_date>date.today():raise ValueError("决策日期不可晚于今天")
        ident=uid()
        with store.db() as db:db.execute("INSERT INTO trade_journals VALUES(?,?,?,?,?,?,?,?,?)",(ident,*body.model_dump(mode="json").values(),now()))
        return {"id":ident}
    @api.delete("/{ident}")
    @api.delete("")
    def remove(ident:str):
        with store.db() as db:
            if not db.execute("DELETE FROM trade_journals WHERE id=?",(ident,)).rowcount:raise KeyError("日记不存在")
        return {"deleted":ident}
    @api.get("/stats")
    def stats():
        groups={}
        for r in entries(store):groups.setdefault(r["reason_tag"],[]).append(r)
        result=[]
        for tag,rows in groups.items():
            observed=[r["post_return_pct"] for r in rows if r["post_return_pct"] is not None]
            result.append(dict(reason_tag=tag,count=len(rows),verified_count=len(observed),
                               win_rate=mean(v>0 for v in observed) if observed else None,avg_post_return_pct=mean(observed) if observed else None))
        return result
    return api
