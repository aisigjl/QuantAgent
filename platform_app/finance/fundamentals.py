"""Dated valuations, disclosed financials and trailing cash dividends."""
import json
from datetime import date,timedelta
from pathlib import Path
import requests
from ..store import now

FIELDS=("pe_ttm","pb","dividend_yield","roe","revenue_yoy","profit_yoy")
PRESETS={
    "fundamental.dividend_low_vol":("红利低波复合因子","cs_rank(dividend_yield) - cs_rank(ts_std(close, 20))","寻找股息率较高、过去20天价格波动较小的标的。"),
    "fundamental.growth_momentum":("业绩成长动量因子","cs_rank(revenue_yoy) + cs_rank(ts_return(close, 10))","结合营收同比增长与近10日股价动量。"),
}
SEEDS=Path(__file__).with_name("fundamentals_seed.json")
SOURCE="东方财富数据中心 · 业绩报表 / 历史估值 / 实施分红"


def fetch_table(name,columns,where):
    rows=[]
    for page in range(1,101):
        response=requests.get("https://datacenter-web.eastmoney.com/api/data/v1/get",params={
            "reportName":name,"columns":columns,"filter":where,"pageSize":500,"pageNumber":page},timeout=8)
        response.raise_for_status()
        body=response.json()
        if not body.get("result"):
            if body.get("code")==9201:return []
            raise ValueError("公开源未返回有效数据")
        result=body["result"]
        rows.extend(result["data"])
        if page>=result["pages"]:return rows
    raise ValueError("数据超过分页上限")


def public_snapshots(symbols,dates):
    records=[]
    for start in range(0,len(symbols),30):
        group=symbols[start:start+30]
        where="(SECURITY_CODE in ("+",".join(json.dumps(s) for s in group)+"))"
        earliest=(date.fromisoformat(min(dates))-timedelta(days=550)).isoformat()
        reports=fetch_table("RPT_LICO_FN_CPD","SECURITY_CODE,REPORTDATE,NOTICE_DATE,UPDATE_DATE,WEIGHTAVG_ROE,YSTZ,SJLTZ",where+f"(REPORTDATE>='{earliest}')")
        dividends=fetch_table("RPT_SHAREBONUS_DET","SECURITY_CODE,EX_DIVIDEND_DATE,PRETAX_BONUS_RMB,NOTICE_DATE",where+f"(EX_DIVIDEND_DATE>='{earliest}')")
        for day in dates:
            prices=fetch_table("RPT_VALUEANALYSIS_DET","SECURITY_CODE,TRADE_DATE,PE_TTM,PB_MRQ,CLOSE_PRICE",where+f"(TRADE_DATE='{day}')")
            lower=(date.fromisoformat(day)-timedelta(days=365)).isoformat()
            for q in prices:
                s=q["SECURITY_CODE"]
                eligible=[r for r in reports if r["SECURITY_CODE"]==s and r["NOTICE_DATE"] and
                          max(r["NOTICE_DATE"][:10],(r["UPDATE_DATE"] or "")[:10])<=day]
                if not eligible:continue
                r=max(eligible,key=lambda x:x["REPORTDATE"])
                cash=sum((v["PRETAX_BONUS_RMB"] or 0)/10 for v in dividends if v["SECURITY_CODE"]==s and
                         v["EX_DIVIDEND_DATE"] and lower<v["EX_DIVIDEND_DATE"][:10]<=day and v["NOTICE_DATE"] and v["NOTICE_DATE"][:10]<=day)
                records.append(dict(symbol=s,report_date=r["REPORTDATE"][:10],available_date=day,pe_ttm=q["PE_TTM"],pb=q["PB_MRQ"],
                                    dividend_yield=round(cash/q["CLOSE_PRICE"]*100,6),roe=r["WEIGHTAVG_ROE"],revenue_yoy=r["YSTZ"],profit_yoy=r.get("SJLTZ"),source=SOURCE))
    return records


def write(db,rows):
    db.executemany("""INSERT OR REPLACE INTO security_fundamentals_pit (symbol,report_date,available_date,pe_ttm,pb,dividend_yield,roe,revenue_yoy,profit_yoy,source,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                   [(r["symbol"],r["report_date"],r["available_date"],*(r.get(k) for k in FIELDS),r["source"],now()) for r in rows])


def init(store):
    with store.db() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS security_fundamentals_pit(symbol TEXT,report_date TEXT,available_date TEXT,
        pe_ttm REAL,pb REAL,dividend_yield REAL,roe REAL,revenue_yoy REAL,source TEXT,updated_at TEXT,
        PRIMARY KEY(symbol,available_date,report_date))""")
        if "profit_yoy" not in {r[1] for r in db.execute("PRAGMA table_info(security_fundamentals_pit)")}:db.execute("ALTER TABLE security_fundamentals_pit ADD COLUMN profit_yoy REAL")
        if not db.execute("SELECT 1 FROM security_fundamentals_pit LIMIT 1").fetchone():
            write(db,json.loads(SEEDS.read_text()))
        elif db.execute("SELECT 1 FROM security_fundamentals_pit WHERE profit_yoy IS NULL AND source=? LIMIT 1",(SOURCE,)).fetchone():
            rows=json.loads(SEEDS.read_text())
            db.executemany("""UPDATE security_fundamentals_pit SET profit_yoy=?
                WHERE symbol=? AND report_date=? AND available_date=? AND source=? AND profit_yoy IS NULL""",
                [(r["profit_yoy"],r["symbol"],r["report_date"],r["available_date"],r["source"]) for r in rows if r.get("profit_yoy") is not None])


def align(store,data):
    with store.db() as db:
        for s,m in data["markets"].items():
            rows=iter(db.execute("SELECT * FROM security_fundamentals_pit WHERE symbol=? ORDER BY available_date, report_date",(s,)))
            latest=None
            following=next(rows,None)
            for bar in m["bars"]:
                while following and following["available_date"]<=bar["date"]:
                    latest=following
                    following=next(rows,None)
                bar["fundamental_available_date"]=latest["available_date"] if latest else None
                bar.update({f:latest[f] if latest else None for f in FIELDS})
