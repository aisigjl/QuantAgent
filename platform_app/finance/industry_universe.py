"""Dated Eastmoney A-share industry universe and local quantitative screening."""
import gzip
import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Literal

import requests
from fastapi import APIRouter, HTTPException, Query

from .fundamentals import fetch_table

SEED = Path(__file__).with_name("industry_snapshot.json.gz")
DAY = 86400
COLUMNS = "symbol,name,industry,mcap,pe,roe,dividend,return20,suspended,avg_amount"
logger = logging.getLogger(__name__)


def compile_snapshot(day, directory, valuations, earlier, reports, dividends, suspensions):
    industries = {r["SECURITY_CODE"]: r for r in directory if r["BOARD_NAME_LEVEL"]}
    previous = {r["SECURITY_CODE"]: r["CLOSE_PRICE"] for r in earlier}
    pit = {}
    for row in reports:
        available = max(str(row["NOTICE_DATE"] or "")[:10], str(row["UPDATE_DATE"] or "")[:10])
        if not available or available > day:
            continue
        key = (row["REPORTDATE"], available)
        symbol = row["SECURITY_CODE"]
        if symbol not in pit or key > pit[symbol][0]:
            pit[symbol] = (key, row["WEIGHTAVG_ROE"])
    payouts = {}
    for row in dividends:
        code = row["SECURITY_CODE"]
        payouts[code] = payouts.get(code, 0) + (row["PRETAX_BONUS_RMB"] or 0) / 10
    halted = {r["SECURITY_CODE"] for r in suspensions if str(r["SUSPEND_START_TIME"])[:10] <= day
              and (not r["SUSPEND_END_TIME"] or str(r["SUSPEND_END_TIME"])[:10] >= day)}
    rows = []
    for quote in valuations:
        symbol = quote["SECURITY_CODE"]
        org = industries.get(symbol)
        if not org:
            continue
        close = quote["CLOSE_PRICE"]
        dividend = round(100 * payouts.get(symbol, 0) / close, 4) if close else None
        prior = previous.get(symbol)
        change = round(100 * (close / prior - 1), 4) if close and prior else None
        rows.append([symbol, org["STR_NAMEA"], org["BOARD_NAME_LEVEL"].split("-")[0],
                     quote["TOTAL_MARKET_CAP"], quote["PE_TTM"], pit.get(symbol, (None,None))[1],
                     dividend, change, int(symbol in halted), None])
    return {"as_of": day, "rows": rows}


def fetch_snapshot():
    # A liquid listed security supplies actual session dates (including holidays).
    anchor = requests.get("https://datacenter-web.eastmoney.com/api/data/v1/get", params={
        "reportName": "RPT_VALUEANALYSIS_DET", "columns": "TRADE_DATE",
        "filter": "(SECURITY_CODE=\"000001\")", "sortColumns": "TRADE_DATE",
        "sortTypes": "-1", "pageSize": 21, "pageNumber": 1}, timeout=8)
    anchor.raise_for_status()
    dates = anchor.json()["result"]["data"]
    day, prior = dates[0]["TRADE_DATE"][:10], dates[20]["TRADE_DATE"][:10]
    cutoff = date.fromisoformat(day)
    calls = [
        ("RPT_F10_BASIC_ORGINFO", "SECURITY_CODE,STR_NAMEA,BOARD_NAME_LEVEL", '(SECURITY_TYPEE="A股")'),
        ("RPT_VALUEANALYSIS_DET", "SECURITY_CODE,TOTAL_MARKET_CAP,PE_TTM,CLOSE_PRICE", f"(TRADE_DATE='{day}')"),
        ("RPT_VALUEANALYSIS_DET", "SECURITY_CODE,CLOSE_PRICE", f"(TRADE_DATE='{prior}')"),
        ("RPT_LICO_FN_CPD", "SECURITY_CODE,NOTICE_DATE,UPDATE_DATE,REPORTDATE,WEIGHTAVG_ROE",
         f"(REPORTDATE>='{cutoff-timedelta(days=370)}')(NOTICE_DATE<='{day}')"),
        ("RPT_SHAREBONUS_DET","SECURITY_CODE,PRETAX_BONUS_RMB",
         f"(EX_DIVIDEND_DATE>'{cutoff-timedelta(days=365)}')(EX_DIVIDEND_DATE<='{day}')(NOTICE_DATE<='{day}')"),
        ("RPT_CUSTOM_SUSPEND_DATA_INTERFACE", "SECURITY_CODE,SUSPEND_START_TIME,SUSPEND_END_TIME",
         f"""(MARKET="全部")(DATETIME='{day}')""")
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda args: fetch_table(*args), calls))
    return compile_snapshot(day, *results)


def install(db, snapshot, checked):
    if len(snapshot["rows"]) < 4000:
        raise ValueError("全市场行业快照不完整")
    db.execute("DELETE FROM industry_members")
    db.executemany("INSERT INTO industry_members VALUES(?,?,?,?,?,?,?,?,?,?)", snapshot["rows"])
    db.execute("INSERT OR REPLACE INTO industry_version VALUES(1,?,?)", (snapshot["as_of"], checked))


def amount20(symbol, day):
    response = requests.get(f"https://d.10jqka.com.cn/v6/line/hs_{symbol}/00/last180.js",
                            headers={"Referer":"https://stockpage.10jqka.com.cn/","User-Agent":"Mozilla/5.0"},timeout=6)
    response.raise_for_status()
    payload = json.loads(response.content.decode("gb18030").split("(",1)[1].rsplit(")",1)[0])
    bars = [s.split(",") for s in payload["data"].split(";") if s and s[:8]<=day.replace("-","")][-20:]
    if len(bars)!=20 or bars[-1][0]!=day.replace("-",""):
        return None
    return round(sum(float(b[6]) for b in bars)/20,2)


class Universe:
    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self.loading = set()
        self.retry_after = {}
        with store.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS industry_members(symbol TEXT PRIMARY KEY,name TEXT,industry TEXT,
                    mcap REAL,pe REAL,roe REAL,dividend REAL,return20 REAL,suspended INTEGER,avg_amount REAL);
                CREATE INDEX IF NOT EXISTS industry_members_name ON industry_members(industry);
                CREATE TABLE IF NOT EXISTS industry_version(id INTEGER PRIMARY KEY,as_of TEXT,checked REAL);
            """)

    def background(self, key, fn):
        with self.lock:
            if key in self.loading or self.retry_after.get(key,0)>time.time():
                return
            self.loading.add(key)
        def run():
            try:
                fn()
            except Exception as err:
                logger.warning("行业缓存更新失败（%s）: %s", key, type(err).__name__)
            finally:
                with self.lock:
                    self.loading.discard(key)
                    self.retry_after[key] = time.time()+300
        threading.Thread(target=run,daemon=True).start()

    def ready(self):
        with self.store.db() as db:
            version = db.execute("SELECT * FROM industry_version WHERE id=1").fetchone()
            if not version:
                with self.lock:
                    db.execute("BEGIN IMMEDIATE")
                    version = db.execute("SELECT * FROM industry_version WHERE id=1").fetchone()
                    if not version:
                        with gzip.open(SEED,"rt",encoding="utf-8") as f:
                            seed = json.load(f)
                        install(db,seed,seed["fetched"])
                        version = db.execute("SELECT * FROM industry_version WHERE id=1").fetchone()
        if time.time()-version["checked"]>=DAY:
            self.background("全市场", self.refresh)
        return version["as_of"]

    def refresh(self):
        snapshot=fetch_snapshot()
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("SELECT as_of FROM industry_version WHERE id=1").fetchone()
            if old and old[0]==snapshot["as_of"]:
                db.execute("UPDATE industry_version SET checked=?",(time.time(),))
            else:
                install(db,snapshot,time.time())

    def hydrate(self, symbols, day):
        def fetch(symbol):
            try:
                return amount20(symbol,day),symbol
            except (KeyError,IndexError,ValueError,requests.RequestException):
                return None,symbol
        with ThreadPoolExecutor(max_workers=4) as pool:
            batch=[row for row in pool.map(fetch,symbols) if row[0] is not None]
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT as_of FROM industry_version WHERE id=1").fetchone()[0]==day:
                db.executemany("UPDATE industry_members SET avg_amount=? WHERE symbol=?",batch)


SORTS={"mcap_desc":"mcap DESC","return_desc":"return20 DESC","pe_asc":"pe ASC","div_desc":"dividend DESC"}


def router(store):
    api=APIRouter()
    cache=Universe(store)

    @api.get("/industries")
    def industries():
        day=cache.ready()
        with store.db() as db:
            rows=[dict(r) for r in db.execute("SELECT industry AS name,count(*) AS total_count FROM industry_members GROUP BY industry ORDER BY industry")]
            market_count=db.execute("SELECT COUNT(*) FROM security_master").fetchone()[0]
        return dict(industries=rows,total_count=len(rows),market_count=market_count,as_of=day)

    @api.get("/industry/{name}")
    def members(name:str, exclude_st:bool=True,min_mcap:float|None=Query(None,ge=0),
                max_mcap:float|None=Query(None,ge=0),max_pe:float|None=Query(None,ge=0),
                min_roe:float|None=None,min_div:float|None=Query(None,ge=0), min_amount:float|None=Query(None,ge=0),
                trend:Literal["all","strong","oversold"]="all",
                sort_by:Literal["mcap_desc","return_desc","pe_asc","div_desc"]="mcap_desc",q:str=Query("",max_length=80)):
        day=cache.ready()
        token=q.strip().lower()
        with store.db() as db:
            total=db.execute("SELECT COUNT(*) FROM industry_members WHERE industry=?",(name,)).fetchone()[0]
            if not total:raise HTTPException(404,"未知行业")
            predicates=["industry=?"]
            params=[name]
            if exclude_st:
                predicates.extend(["suspended=0","upper(name) NOT GLOB 'ST*'","upper(name) NOT GLOB '*[*]ST*'","upper(name) NOT GLOB 'SST*'"])
            for condition,val in [("mcap>=?",min_mcap),("mcap<?",max_mcap),("pe>0 AND pe<=?",max_pe),
                                  ("roe>=?",min_roe),("dividend>=?",min_div),("avg_amount>=?",min_amount)]:
                if val is not None:
                    predicates.append(condition)
                    params.append(val)
            if trend!="all":predicates.append("return20>0" if trend=="strong" else "return20 < -10")
            if token:
                predicates.append("(instr(symbol,?) OR instr(lower(name),?) OR instr(lower(pinyin_initials),?))")
                params.extend([token]*3)
            # A snapshot freezes all metric timestamps to the last verified market session.
            sql="""WITH universe AS (
                  SELECT u.*,coalesce(s.pinyin_initials,'') AS pinyin_initials
                  FROM industry_members u LEFT JOIN security_master s ON s.symbol=u.symbol)
                  SELECT * FROM universe WHERE """ + " AND ".join(predicates)
            rows=[dict(r) for r in db.execute(sql+" ORDER BY "+SORTS[sort_by]+" NULLS LAST,symbol",params)]
            missing=[]
            if min_amount is not None:
                missing=[r[0] for r in db.execute("SELECT symbol FROM industry_members WHERE industry=? AND avg_amount IS NULL AND suspended=0",(name,))]
            fallback=[]
            market_count=db.execute("SELECT count(*) FROM security_master").fetchone()[0]
            if token and not rows:
                fallback=[dict(r) for r in db.execute("""SELECT symbol,name,pinyin_initials,industry FROM security_master
                    WHERE instr(symbol,?) OR instr(lower(name),?) OR instr(lower(pinyin_initials),?)
                    ORDER BY CASE WHEN symbol=? THEN 0 WHEN name=? THEN 1 ELSE 2 END, symbol LIMIT 50""",
                    (token,token,token,token,token))]
        task="成交额:"+day+":"+name
        if missing:
            cache.background(task,lambda:cache.hydrate(missing,day))
        return dict(rows=rows,total_count=total,filtered_count=len(rows),fallback=fallback,market_count=market_count,
                    as_of=day,missing_amount_count=len(missing),updating=task in cache.loading)
    return api
