from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import re
from typing import Annotated
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, StringConstraints
from ..store import now
from .market_providers import INDICES, PublicMarketProvider, LocalCacheFallbackProvider, number, weakest

provider = PublicMarketProvider()
POOLS = {
    "my_watchlist_and_positions": ("我的持仓与自选池", []),
    "hs300_core_sample": ("沪深 300 跨行业代表池", "000001 600519 300750 600036 601318 000333 600900 600276 601899 000063 600030 600887 000651 601888 600809 601166 600031 601398".split()),
    "dividend_low_vol": ("红利低波代表池", "601088 600900 601398 601006 601288 600028 601939 601988 601328 601166 600036 600011 601225 600188 601857 601985".split()),
    "builtin_pingan_frozen": ("平安银行年报冻结包", []),
}


def exchange(symbol):
    return "SH" if symbol.startswith("6") else "SZ" if symbol.startswith(("0","3")) else "BJ"


def init(store):
    with store.db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS security_master(symbol TEXT PRIMARY KEY,exchange TEXT,name TEXT,pinyin_initials TEXT,
        industry TEXT,latest_price REAL,change_pct REAL,price_updated_at TEXT,updated_at TEXT);
        CREATE INDEX IF NOT EXISTS securities_name ON security_master(name);
        CREATE INDEX IF NOT EXISTS securities_pinyin ON security_master(pinyin_initials);
        CREATE INDEX IF NOT EXISTS securities_industry ON security_master(industry);
        CREATE TABLE IF NOT EXISTS market_bars_daily(symbol TEXT,trade_date TEXT,open REAL,high REAL,low REAL,
        close REAL,volume REAL,amount REAL,turnover_rate REAL,adjust_type TEXT DEFAULT 'hfq',source TEXT,updated_at TEXT,
        PRIMARY KEY(symbol,trade_date,adjust_type));
        CREATE TABLE IF NOT EXISTS macro_market_snapshots(code TEXT PRIMARY KEY,region TEXT,name TEXT,latest_value REAL,
        change_pct REAL,volume_or_turnover REAL,as_of_time TEXT,source TEXT,data_freshness TEXT,updated_at TEXT);
        """)
        for line in Path(__file__).with_name("security_seeds.txt").read_text().splitlines():
            industry, *stocks = line.split()
            for stock in stocks:
                name, initials = stock[6:].split(":")
                db.execute("INSERT OR IGNORE INTO security_master VALUES(?,?,?,?,?,NULL,NULL,NULL,?)",
                           (stock[:6], exchange(stock[:6]), name, initials, industry, now()))

        import csv
        with Path(__file__).with_name("security_directory.tsv").open(encoding="utf-8") as directory:
            db.executemany("INSERT OR IGNORE INTO security_master(symbol,exchange,name,pinyin_initials,industry,updated_at) VALUES(?,?,?,?,?,?)",
                           ((code, exchange(code), name, initials, sector or None, now())
                            for code,name,initials,sector in csv.reader(directory, delimiter="\t")))


def personal_symbols(store):
    with store.db() as db:
        return [r[0] for r in db.execute("SELECT symbol FROM user_positions UNION SELECT symbol FROM watchlist_items")]


def pool_symbols(store, pool):
    if pool == "my_watchlist_and_positions":
        return personal_symbols(store)
    if pool == "builtin_pingan_frozen":
        from .quant import load_sample
        return load_sample()["universe"]
    return POOLS[pool][1]


def refresh_overview(store):
    try:
        rows = provider.overview()
    except Exception:
        rows = []
    with store.db() as db:
        for r in rows:
            db.execute("INSERT OR REPLACE INTO macro_market_snapshots VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (r["code"], *INDICES[r["code"]], r["latest_value"], r["change_pct"], r.get("volume_or_turnover"),
                        r["as_of_time"], r["source"], "live", now()))
    return LocalCacheFallbackProvider(store).overview({r["code"] for r in rows})


Symbol = Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]


class Sync(BaseModel):
    symbols: list[Symbol] = Field(default_factory=list, max_length=200)
    lookback_days: int = Field(default=120, ge=1, le=1800)


def sync_one(store, symbol, days):
    end = date.today()
    start = end - timedelta(days=days)
    states = []
    for adj in ("hfq", "raw"):
        cache = LocalCacheFallbackProvider(store).bars(symbol, adj)
        since = start
        if cache and date.fromisoformat(cache[0]["date"]) <= start + timedelta(days=6):
            since = max(start, date.fromisoformat(cache[-1]["date"]))
        try:
            fetched = provider.bars(symbol, since.isoformat(), end.isoformat(), adj)
            clean = []
            for day, op, hi, lo, close, vol, amt, turnover, source in fetched:
                prices = [number(x) for x in (op, hi, lo, close, vol)]
                if None in prices or min(prices[:4]) <= 0 or prices[4] < 0 or not since <= date.fromisoformat(day) <= end:
                    continue
                clean.append((symbol, day, *prices, number(amt), number(turnover), adj, source, now()))
            with store.db() as db:
                db.executemany("INSERT OR REPLACE INTO market_bars_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", clean)
            states.append("live" if clean else "cached" if cache else "fallback")
        except Exception:
            states.append("cached" if cache else "fallback")
    with store.db() as db:
        rows = db.execute("SELECT close,trade_date FROM market_bars_daily WHERE symbol=? AND adjust_type='raw' ORDER BY trade_date DESC LIMIT 2",(symbol,)).fetchall()
        if rows:
            change = round((rows[0][0]/rows[1][0]-1)*100, 3) if len(rows)>1 else None
            db.execute("UPDATE security_master SET latest_price=?,change_pct=?,price_updated_at=?,updated_at=? WHERE symbol=?",
                       (rows[0][0], change, rows[0][1], now(), symbol))
        latest = db.execute("SELECT MAX(trade_date) FROM market_bars_daily WHERE symbol=? AND adjust_type='hfq'", (symbol,)).fetchone()[0]
    return dict(symbol=symbol, latest_trade_date=latest, as_of_time=latest, data_freshness=weakest(states))


def router(store):
    init(store)
    api = APIRouter(prefix="/api/v1/finance")

    @api.get("/securities/search")
    def search(q: str="", industry: str="", asset_market: str="ALL", limit: int=Query(15, ge=1, le=10000)):
        from .multi_asset import metadata, SEEDS
        from .rules import ETF_RULES
        etfs="("+",".join("'"+symbol+"'" for symbol in sorted(set(ETF_RULES)|{s for s,r in SEEDS.items() if r[1]=="CN_ETF"}))+ ")"
        if asset_market not in ("ALL", "CN_A", "CN_ETF", "FOREIGN"):
            raise ValueError("未知市场筛选")
        q = q.strip().lower()
        with store.db() as db:
            rows = db.execute(f"""SELECT s.*, EXISTS(SELECT 1 FROM watchlist_items w WHERE w.symbol=s.symbol) in_watchlist,
            (EXISTS(SELECT 1 FROM user_positions p WHERE p.symbol=s.symbol) OR EXISTS(SELECT 1 FROM foreign_positions f WHERE f.symbol=s.symbol)) in_positions FROM security_master s
            WHERE (?='' OR industry=?) AND (instr(symbol,?)=1 OR instr(name,?)>0 OR instr(pinyin_initials,?)=1)
            AND (?='ALL' OR (?='CN_ETF' AND symbol IN {etfs}) OR (?='CN_A' AND length(symbol)=6 AND symbol NOT IN {etfs}) OR (?='FOREIGN' AND length(symbol)<>6))
            ORDER BY CASE WHEN symbol=? THEN 0 WHEN instr(symbol,?)=1 THEN 1 WHEN instr(name,?)=1 THEN 2
            WHEN instr(name,?)>0 THEN 3 ELSE 4 END,symbol LIMIT ?""",(industry,industry,*([q]*3),*([asset_market]*4),*([q]*4),limit)).fetchall()
            if not rows and re.fullmatch(r"[0-9]{6}",q) and asset_market == "ALL":
                from .fact_pack import get_pack
                try:get_pack(store,q)
                except ValueError:return []
                row=db.execute("SELECT *,0 in_watchlist,0 in_positions FROM security_master WHERE symbol=?",(q,)).fetchone()
                rows=[row] if row else []
            return [{**dict(r),**{k:v for k,v in metadata(r["symbol"]).items() if k != "name"},"in_watchlist":bool(r["in_watchlist"]),"in_positions":bool(r["in_positions"])} for r in rows]

    @api.get("/securities/count")
    def securities_count():
        with store.db() as db:
            return {"total_count": db.execute("SELECT count(*) FROM security_master").fetchone()[0]}

    @api.post("/market/sync-securities")
    def securities():
        count = 0
        try:
            from pypinyin import lazy_pinyin, Style
            rows = provider.securities()
            with store.db() as db:
                for symbol,name,industry in rows:
                    if not re.fullmatch(r"[0-9]{6}", symbol) or not name:
                        continue
                    initials = "".join(lazy_pinyin(name,style=Style.FIRST_LETTER)).lower()
                    db.execute("""INSERT INTO security_master(symbol,exchange,name,pinyin_initials,industry,updated_at)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET name=excluded.name,
                    pinyin_initials=CASE WHEN name=excluded.name THEN pinyin_initials ELSE excluded.pinyin_initials END,
                    industry=coalesce(excluded.industry,industry),updated_at=excluded.updated_at""",
                               (symbol, exchange(symbol), name, initials, industry, now()))
                    count += 1
        except Exception:
            count = 0
        with store.db() as db:
            total, stamp = db.execute("SELECT count(*),max(updated_at) FROM security_master").fetchone()
        return dict(status="live" if count else "fallback", synced_count=count,total_count=total,
                    data_freshness="live" if count else "fallback",as_of_time=stamp,
                    message=f"已同步 {count} 只证券" if count else "来源暂不可用，已保留本地证券库")

    @api.post("/market/sync-bars")
    def sync(body: Sync):
        symbols = list(dict.fromkeys(body.symbols or personal_symbols(store)))
        with ThreadPoolExecutor(max_workers=4) as pool:
            items = list(pool.map(lambda s: sync_one(store,s,body.lookback_days), symbols))
        return dict(items=items, data_freshness=weakest(r["data_freshness"] for r in items),
                    as_of_time=max((r["as_of_time"] for r in items if r["as_of_time"]),default=None))

    @api.get("/market/overview")
    def overview():
        return LocalCacheFallbackProvider(store).overview()

    @api.post("/market/refresh-overview")
    def refresh():
        return refresh_overview(store)

    @api.post("/market/sync-fundamentals")
    def sync_fundamentals(body:Sync=Sync()):
        from .fundamentals import public_snapshots,write,SEEDS
        import json
        symbols=body.symbols or sorted({r["symbol"] for r in json.loads(SEEDS.read_text())})
        day=date.today()
        try:
            rows=public_snapshots(symbols,[(day-timedelta(days=i)).isoformat() for i in range(4)])
            with store.db() as db:write(db,rows)
        except Exception:
            rows=[]
        with store.db() as db:
            cutoff=db.execute("SELECT MAX(available_date) FROM security_fundamentals_pit").fetchone()[0]
        return dict(synced_count=len(rows),data_freshness="live" if rows else "cached",as_of_time=cutoff)
    @api.get("/industries")
    def industries():
        with store.db() as db:
            return [r[0] for r in db.execute("SELECT DISTINCT industry FROM security_master WHERE industry IS NOT NULL ORDER BY industry")]

    @api.get("/pools")
    def pools():
        with store.db() as db:
            names=dict(db.execute("SELECT symbol,name FROM security_master"))
        return [dict(id=k,name=v[0],symbols=pool_symbols(store,k),members=[dict(symbol=s,name=names.get(s,s)) for s in pool_symbols(store,k)]) for k,v in POOLS.items()]

    return api
