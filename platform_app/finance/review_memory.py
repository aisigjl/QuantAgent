"""Account review snapshots and explicitly confirmed, scoped research memories."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from ..store import uid, now
from . import personal, frameworks


def recall(store,symbol="",query=""):
    with store.db() as db:
        industry=db.execute("SELECT industry FROM security_master WHERE symbol=?",(symbol,)).fetchone()
        rows=db.execute("""SELECT * FROM review_memories WHERE
          (symbol!='' AND (symbol=? OR instr(?,symbol)>0)) OR
          (industry!='' AND (industry=? OR instr(?,industry)>0)) OR
          (tag!='' AND instr(?,tag)>0)
          ORDER BY (symbol=?) DESC,created_at DESC LIMIT 5""",
          (symbol,query,industry[0] if industry else "",query,query,symbol))
        return [dict(dict(r),ref=f"M{i}") for i,r in enumerate(rows,1)]


class Memory(BaseModel):
    text:str=Field(min_length=1,max_length=2000)
    symbol:str=""
    industry:str=""
    tag:str=""


def router(store):
    api=APIRouter(prefix="/review")
    with store.db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS daily_reviews(day TEXT PRIMARY KEY,body TEXT);
        CREATE TABLE IF NOT EXISTS review_memories(id TEXT PRIMARY KEY,text TEXT,symbol TEXT,industry TEXT,tag TEXT,created_at TEXT);
        """)
    @api.get("/memories")
    def memories(symbol:str="",q:str=""):
        if symbol or q:return recall(store,symbol,q)
        with store.db() as db:return [dict(r) for r in db.execute("SELECT * FROM review_memories ORDER BY created_at DESC")]
    @api.post("/memories")
    def save(body:Memory):
        ident=uid()
        with store.db() as db:db.execute("INSERT INTO review_memories VALUES(?,?,?,?,?,?)",(ident,body.text,body.symbol,body.industry,body.tag,now()))
        return {"id":ident}
    @api.put("/memories/{ident}")
    def edit(ident:str,body:Memory):
        with store.db() as db:
            if not db.execute("UPDATE review_memories SET text=?,symbol=?,industry=?,tag=? WHERE id=?",
                         (body.text,body.symbol,body.industry,body.tag,ident)).rowcount:raise HTTPException(404,"记忆不存在")
        return {"ok":True}
    @api.delete("/memories/{ident}")
    def forget(ident:str):
        with store.db() as db:db.execute("DELETE FROM review_memories WHERE id=?",(ident,))
        return {"ok":True}
    @api.get("/notes")
    def notes():
        with store.db() as db:return [dict(r) for r in db.execute("SELECT * FROM review_notes ORDER BY created_at DESC LIMIT 120")]
    @api.get("/daily")
    def history():
        with store.db() as db:return [json.loads(r[0]) for r in db.execute("SELECT body FROM daily_reviews ORDER BY day DESC")]
    @api.patch("/daily/{day}")
    def edit_summary(day:str,body:Memory):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT body FROM daily_reviews WHERE day=?",(day,)).fetchone()
            if not row:raise HTTPException(404,"复盘不存在")
            report=json.loads(row[0])
            report["summary"]=body.text
            db.execute("UPDATE daily_reviews SET body=? WHERE day=?",(json.dumps(report,ensure_ascii=False),day))
        return {"ok":True}
    @api.delete("/daily/{day}")
    def delete(day:str):
        with store.db() as db:db.execute("DELETE FROM daily_reviews WHERE day=?",(day,))
        return {"ok":True}
    @api.post("/daily")
    def generate():
        day=datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        health=personal.health(store)
        holdings=[]
        with store.db() as db:
            for c in health["cards"]:
                if not c["shares"]:continue
                code=c["symbol"]
                quote=db.execute("SELECT latest_price,change_pct,price_updated_at,industry FROM security_master WHERE symbol=?",(code,)).fetchone()
                last,pct,asof,industry=tuple(quote) if quote else (None,None,None,"")
                changed=db.execute("SELECT 1 FROM user_positions WHERE symbol=? AND substr(updated_at,1,10)=?",(code,day)).fetchone()
                daily=round(c["shares"]*last*pct/(100+pct),2) if not changed and last and pct is not None and pct>-100 and (asof or "")[:10]==day else None
                holdings.append(dict(symbol=code,name=c["name"],industry=industry or "",daily=daily,as_of=asof,
                    pnl=c["pnl"],stop=c["stop_price"],distance=round(last-c["stop_price"],3) if last and c["stop_price"] else None))
            actions=[dict(r) for r in db.execute("""SELECT symbol,action,risk_status,execution_status FROM rebalance_items
            JOIN rebalance_plans ON plan_id=rebalance_plans.id WHERE as_of_date=? AND ledger_id='real_synced'""",(day,))]
            trades=[dict(r) for r in db.execute("SELECT symbol,kind,shares,price,fee FROM ledger_events WHERE ledger_id='real_synced' AND day=?",(day,))]
            notes=[dict(r) for r in db.execute("SELECT symbol,text FROM review_notes WHERE day=? ORDER BY created_at",(day,))]
            indices=[dict(r) for r in db.execute("SELECT name,change_pct,as_of_time FROM macro_market_snapshots WHERE substr(as_of_time,1,10)=?",(day,))]
        body=dict(day=day,holdings=holdings,actions=actions,trades=trades,notes=notes,market=indices,notices=health["notices"],discipline=health["budget_summary"])
        sector_changes={}
        with store.db() as db:
            for h in holdings:
                sector=h["industry"]
                if sector and sector not in sector_changes:
                    sector_changes[sector]=db.execute("SELECT AVG(change_pct) FROM security_master WHERE industry=? AND substr(price_updated_at,1,10)=?",(sector,day)).fetchone()[0]
        body["sector_changes"]=sector_changes
        answer=frameworks.structured("基于真实复盘快照写中文归因与明日观察。daily=null 表示当日盈亏无法确认。禁止虚构成交与因果。仅返回 JSON：summary、watch（文本）、lessons（最多三条含 text,symbol,industry,tag 的对象）。",body)
        body.update(summary=answer.get("summary") or "按下列可核验估值复盘。缺少同日行情或仓位有变动的股票暂不计算日贡献。",
                    watch=answer.get("watch") or "逐只核对保护价与可用预算。",lessons=[m.model_dump() for r in (answer.get("lessons") or [])[:3] if isinstance(r,dict) and isinstance(r.get("text"),str) and r["text"] for m in [Memory.model_validate({k:str(r.get(k) or "") for k in Memory.model_fields})]])
        with store.db() as db:db.execute("INSERT OR REPLACE INTO daily_reviews VALUES(?,?)",(day,json.dumps(body,ensure_ascii=False)))
        return body
    return api
