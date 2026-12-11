"""Local daily job with a transactional claim and per-step audit trail."""
import asyncio,json,time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from . import ledger
from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import APIRouter,HTTPException,Query
from pydantic import BaseModel,Field
from ..store import now,uid
from .market import personal_symbols,sync_one
from .live_events import briefing,Brief
from .simulations import PaperService


class Config(BaseModel):
    enabled:bool=False
    run_time_local:str=Field(default="15:30",pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    sync_bars_enabled:bool=True
    step_paper_enabled:bool=True
    generate_briefing_enabled:bool=True


def init(store):
    with store.db() as db:
        db.executescript("""CREATE TABLE IF NOT EXISTS scheduler_config(id INTEGER PRIMARY KEY,enabled INTEGER,run_time_local TEXT,
        sync_bars_enabled INTEGER,step_paper_enabled INTEGER,generate_briefing_enabled INTEGER,updated_at TEXT);
        INSERT OR IGNORE INTO scheduler_config VALUES(1,0,'15:30',1,1,1,NULL);
        CREATE TABLE IF NOT EXISTS scheduler_runs(id TEXT PRIMARY KEY,trigger_type TEXT,started_at TEXT,finished_at TEXT,status TEXT,summary_json TEXT,scheduled_date TEXT UNIQUE);""")


def config(store):
    with store.db() as db:return Config.model_validate(dict(db.execute("SELECT * FROM scheduler_config").fetchone())).model_dump()


def execute(store,trigger="manual",day=None,force_refresh=False):
    config_row=config(store)
    ident=uid()
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        if day and db.execute("SELECT id FROM scheduler_runs WHERE scheduled_date=?",(day,)).fetchone():return
        if db.execute("SELECT id FROM scheduler_runs WHERE status='running'").fetchone():
            if day:return
            raise HTTPException(409,"已有收盘任务在运行")
        db.execute("INSERT INTO scheduler_runs VALUES(?,?,?,NULL,'running','{}',?)",(ident,trigger,now(),day))
    summary=dict(synced_count=0,skipped_count=0,symbols=[],portfolios=[],errors=[],steps=[])
    started=time.monotonic()
    def stage(name,succeeded,skipped,failed):
        nonlocal started
        summary["steps"].append(dict(name=name,duration_ms=round((time.monotonic()-started)*1000),succeeded=succeeded,skipped=skipped,failed=failed))
        started=time.monotonic()
        with store.db() as db:db.execute("UPDATE scheduler_runs SET summary_json=? WHERE id=?",(json.dumps(summary,ensure_ascii=False),ident))
    try:
        if config_row["sync_bars_enabled"]:
            local=datetime.now(ZoneInfo("Asia/Shanghai"))
            target=local.date() if local.hour>=15 else local.date()-timedelta(days=1)
            while target.weekday()>=5:target-=timedelta(days=1)
            with store.db() as db:
                ledger_symbols=[r[0] for r in db.execute("SELECT DISTINCT symbol FROM ledger_events WHERE symbol IS NOT NULL")]
            symbols=list(dict.fromkeys([*personal_symbols(store),*ledger_symbols]))
            def sync(symbol):
                with store.db() as db:
                    rows=db.execute("SELECT adjust_type,max(trade_date) FROM market_bars_daily WHERE symbol=? GROUP BY adjust_type",(symbol,)).fetchall()
                latest=dict(rows)
                if not force_refresh and all(latest.get(k,"")>=str(target) for k in ("raw","hfq")):
                    return dict(symbol=symbol,latest_trade_date=latest["raw"],data_freshness="current")
                try:return sync_one(store,symbol,120)
                except Exception as exc:return dict(symbol=symbol,data_freshness="failed",error=str(exc))
            with ThreadPoolExecutor(max_workers=4) as pool:summary["symbols"]=list(pool.map(sync,symbols))
            summary["synced_count"]=sum(r["data_freshness"]=="live" for r in summary["symbols"])
            summary["skipped_count"]=sum(r["data_freshness"]=="current" for r in summary["symbols"])
        stage("market_sync",summary["synced_count"],summary["skipped_count"],len(summary["symbols"])-summary["synced_count"]-summary["skipped_count"])
        if config_row["step_paper_enabled"]:
            service=PaperService(store)
            with store.db() as db:ids=[r[0] for r in db.execute("SELECT id FROM paper_portfolios WHERE status='active'")]
            for portfolio in ids:
                try:
                    previous=service.detail(portfolio)
                    if previous["next_date"]:
                        before=previous["history"][-1]["nav"] if previous["history"] else 1
                        after=service.run_paper_portfolio_step(portfolio,previous["next_date"])["history"][-1]
                        summary["portfolios"].append(dict(id=portfolio,name=previous["name"],date=after["date"],nav=after["nav"],change=after["nav"]-before))
                except Exception as exc:summary["errors"].append(f"组合 {portfolio}：{exc}")
        with store.db() as db:
            lids=[r[0] for r in db.execute("SELECT id FROM manual_ledgers")]
            for lid in lids:ledger.refresh(db,lid)
        stage("portfolio_refresh",len(lids)+len(summary["portfolios"]),0,len(summary["errors"]))
        summary["rebalance_plan_hint"]="可在每日调仓清单中生成信号"
        stage("rebalance_plan_hint",1,0,0)
        if config_row["generate_briefing_enabled"]:
            with store.db() as db:
                cached=db.execute("SELECT id,headline FROM market_briefings WHERE scene='post_market' AND substr(as_of_time,1,10)=? ORDER BY as_of_time DESC LIMIT 1",(now()[:10],)).fetchone()
            result=dict(cached) if cached and not summary["synced_count"] and not force_refresh else briefing(store,Brief(scene="post_market",refresh_market=bool(summary["synced_count"] or force_refresh)))
            summary.update(briefing_id=result["id"],headline=result["headline"])
    except Exception as exc:summary["errors"].append(str(exc))
    status="partial" if summary["errors"] or any(r["data_freshness"] not in ("live","current") for r in summary["symbols"]) else "succeeded"
    with store.db() as db:
        db.execute("UPDATE scheduler_runs SET status=?,finished_at=?,summary_json=? WHERE id=?",(status,now(),json.dumps(summary,ensure_ascii=False),ident))
    return dict(id=ident,status=status,summary=summary)


async def watch(store):
    with store.db() as db:
        db.execute("UPDATE scheduler_runs SET status='interrupted',finished_at=? WHERE status='running'",(now(),))
    while True:
        cfg=config(store)
        local=datetime.now(ZoneInfo("Asia/Shanghai"))
        if cfg["enabled"] and local.strftime("%H:%M")>=cfg["run_time_local"]:
            await asyncio.to_thread(execute,store,"scheduled",str(local.date()))
        await asyncio.sleep(30)


def router(store):
    init(store)
    api=APIRouter(prefix="/api/v1/finance/scheduler")
    @api.get("/config")
    def read():return config(store)
    @api.put("/config")
    def save(body:Config):
        with store.db() as db:db.execute("UPDATE scheduler_config SET enabled=?,run_time_local=?,sync_bars_enabled=?,step_paper_enabled=?,generate_briefing_enabled=?,updated_at=? WHERE id=1",(*body.model_dump().values(),now()))
        return config(store)
    @api.post("/run-now")
    def manual(body:dict|None=None):return execute(store,force_refresh=(body or {}).get("force_refresh") is True)
    @api.get("/runs")
    def runs(limit:int=Query(10,ge=1,le=100)):
        with store.db() as db:return [{**dict(r),"summary":json.loads(r["summary_json"])} for r in db.execute("SELECT * FROM scheduler_runs ORDER BY started_at DESC LIMIT ?",(limit,))]
    return api
