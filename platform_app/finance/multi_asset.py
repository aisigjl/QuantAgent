"""Dated cross-market research data and native-currency manual records.

Foreign holdings are deliberately not added to the CNY ledger: no FX valuation or
foreign-market order matching is implied by a research quote.
"""
import hashlib
import json
import math
import re
import threading
from datetime import datetime, timedelta
from time import time
from typing import Annotated
from zoneinfo import ZoneInfo
from fastapi import APIRouter
from pydantic import BaseModel, Field, StringConstraints
from ..store import now

AssetSymbol = Annotated[str, StringConstraints(pattern=r"^(?:[0-9]{6}|[0-9]{5}\.HK|[A-Z]{1,6}(?:\.[A-Z])?)$")]
SEEDS = {
    "518880": ("黄金ETF", "CN_ETF", "CNY", 100, "T+0"),
    "510880": ("红利ETF", "CN_ETF", "CNY", 100, "T+1"),
    "513100": ("纳指ETF", "CN_ETF", "CNY", 100, "T+0"),
    "512400": ("有色ETF", "CN_ETF", "CNY", 100, "T+1"),
    "510300": ("沪深300ETF", "CN_ETF", "CNY", 100, "T+1"),
    "00700.HK": ("腾讯控股", "HK", "HKD", 100, "T+0"),
    "09988.HK": ("阿里巴巴", "HK", "HKD", 100, "T+0"),
    "NVDA": ("英伟达", "US", "USD", 1, "依账户结算与日内交易规则"),
    "AAPL": ("苹果", "US", "USD", 1, "依账户结算与日内交易规则"),
    "MSFT": ("微软", "US", "USD", 1, "依账户结算与日内交易规则"),
}
_RUNNING = {}
_LOCK = threading.Lock()


def bounded(key, fn, seconds=8):
    """Bound caller latency and deduplicate stuck provider calls per key."""
    with _LOCK:
        job = _RUNNING.get(key)
        if job is None:
            job = {"done": threading.Event(), "value": None}
            _RUNNING[key] = job
            def work():
                try:
                    job["value"] = fn()
                except Exception:
                    pass
                finally:
                    job["done"].set()
                    with _LOCK:
                        _RUNNING.pop(key, None)
            threading.Thread(target=work, daemon=True).start()
    return job["value"] if job["done"].wait(seconds) else None


def metadata(symbol):
    if symbol in SEEDS:
        name, market, currency, lot, settlement = SEEDS[symbol]
    elif re.fullmatch(r"\d{6}", symbol):
        from .rules import ETF_RULES
        name, market, currency, lot, settlement = symbol, "CN_ETF" if symbol in ETF_RULES else "CN_A", "CNY", 100, "T+1"
    else:
        raise ValueError("当前跨市场字典尚未收录该标的")
    from .rules import instrument
    try:
        instrument(symbol)
        supported = currency == "CNY"
    except ValueError:
        supported = False
    return dict(symbol=symbol, name=name, market=market, currency=currency,
                currency_label={"CNY":"元", "HKD":"港元", "USD":"美元"}[currency],
                lot_size=lot, settlement=settlement,
                rules_label=(f"{settlement} · {lot} 股/份每手 · 免印花税" if market == "CN_ETF" else
                             f"{settlement} · 每手 {lot} 股 · 无 A 股固定涨跌停限制" if market == "HK" else
                             f"{settlement} · 可按 1 股记录 · 无 A 股固定涨跌停限制" if market == "US" else
                             "T+1 · 100 股起买 · 涨跌幅依板块规则"),
                research_only=currency != "CNY", execution_supported=supported)


def init(store):
    with store.db() as db:
        db.executescript("""CREATE TABLE IF NOT EXISTS multi_asset_cache(symbol TEXT PRIMARY KEY,fetched REAL,body TEXT);
        CREATE TABLE IF NOT EXISTS foreign_positions(symbol TEXT PRIMARY KEY,name TEXT,currency TEXT,shares REAL,avg_cost REAL,updated_at TEXT);""")
        for symbol in SEEDS:
            m = metadata(symbol)
            db.execute("INSERT OR IGNORE INTO security_master(symbol,exchange,name,pinyin_initials,industry,updated_at) VALUES(?,?,?,?,?,?)",
                       (symbol, m["market"], m["name"], symbol.lower(), "ETF" if m["market"]=="CN_ETF" else "港美股", now()))


def fetch_history(symbol):
    # Reuse provider adapters, never the public helper's synthetic-demo fallback.
    from skills import data_fetcher as source
    end = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    start = str(end-timedelta(days=600))
    if symbol.endswith(".HK"):
        data, _ = source._fetch_via_akshare(symbol, start, str(end), "1d")
    else:
        data = None
    if not data:
        code = f"{int(symbol[:5]):04d}.HK" if symbol.endswith(".HK") else symbol
        data, _ = source._fetch_via_yfinance(code, start, str(end), "1d")
    if not data or not data.get("success"):
        return None
    rows = []
    for row in data.get("data", []):
        try:
            bar = {k:float(row[k]) for k in ("open","high","low","close","volume")}
            if not all(math.isfinite(x) for x in bar.values()) or min(bar[k] for k in ("open","high","low","close"))<=0:
                continue
            rows.append(dict(bar,date=str(row["date"])[:10],amount=None,turnover_rate=None,source=data["metadata"].get("source_name","公开行情")))
        except (KeyError,ValueError,TypeError):
            continue
    return sorted(rows,key=lambda r:r["date"]) or None


def pack(store, symbol, refresh=False):
    from . import fact_pack as fp
    from .confidence import confidence
    from .sentiment import enrich, aggregate, supplement
    meta = metadata(symbol)
    with store.db() as db:
        row = db.execute("SELECT fetched,body FROM multi_asset_cache WHERE symbol=?",(symbol,)).fetchone()
    previous = json.loads(row[1]) if row else None
    if previous and not refresh and time()-row[0]<900:
        return previous
    bars = bounded("bars:"+symbol, lambda:fetch_history(symbol))
    stale = not bars
    if stale:
        bars = (previous or {}).get("bars", [])
    price = bars[-1]["close"] if bars else None
    quote = dict(price=price,change_pct=(100*(price/bars[-2]["close"]-1) if len(bars)>1 else None),
                 as_of=bars[-1]["date"] if bars else None,source=(bars[-1]["source"] if bars else "暂无可核验行情"),
                 data_status="stale" if stale and bars else "unavailable" if not bars else "historical",currency=meta["currency"])
    tech=fp.technical(bars)
    conf=confidence([],None,[None,None,None],[quote["as_of"],None,None],str(datetime.now(ZoneInfo("Asia/Shanghai")).date()))
    social=supplement(store,symbol)
    news=[{**row,"id":f"N{i}"} for i,row in enumerate(enrich(social["items"]),1)]
    analog=dict(sample_count=0,win_rate_10d=None,max_drawdown_10d=None,reason="跨市场历史类比尚未验证")
    dims=dict.fromkeys(("macro_chain_score","fundamental_pit_score","price_volume_score","event_catalyst_score"))
    facts=[dict(id=f"F{i}",label=k,value=v) for i,(k,v) in enumerate([
        ("收盘报价",quote),("技术参考位",tech),("产业锚点",[]),("截面维度",dims),("历史样本",analog),("确定性置信度",conf["confidence_score"])],1)]
    result=dict(**meta,industry="港美股研究",quote=quote,technical=tech,anchors=[],dimensions=dims,analogues=analog,
                candles=bars[-120:],bars=bars,chart_basis="供应商调整价（日线）",news=news,news_status=social["status"],
                sentiment=aggregate(news),social_status=social["status"],facts=facts,confidence=round(conf["confidence_score"]),
                breakdown=conf["confidence_breakdown"],formula=conf["formula"],refreshed_at=now(),
                limitation="按原币记录；未接入外汇换算及港美股撮合，人民币仓位试算和调仓暂不可用。")
    with store.db() as db:
        # Timestamp is attempt time; stale/source timestamps remain explicit in body.
        db.execute("INSERT OR REPLACE INTO multi_asset_cache VALUES(?,?,?)",(symbol,time(),json.dumps(result,ensure_ascii=False)))
        db.execute("INSERT OR REPLACE INTO stock_fact_cache VALUES(?,?,?)",(symbol,time(),json.dumps(result,ensure_ascii=False)))
    return result


class Position(BaseModel):
    symbol: AssetSymbol
    shares: int = Field(gt=0,le=1000000000)
    avg_cost: float = Field(gt=0,le=1e9,allow_inf_nan=False)


def router(store):
    init(store)
    api=APIRouter(prefix="/api/v1/finance/multi-asset")
    @api.get("/positions")
    def positions():
        with store.db() as db:
            rows=[dict(r) for r in db.execute("SELECT * FROM foreign_positions ORDER BY symbol")]
        return dict(items=rows,valuation_basis="原币成本分币种记录，未计入人民币资产合计")
    @api.post("/positions")
    def save(body:Position):
        meta=metadata(body.symbol)
        if meta["currency"]=="CNY":
            raise ValueError("人民币标的请使用现有持仓入口")
        with store.db() as db:
            db.execute("INSERT OR REPLACE INTO foreign_positions VALUES(?,?,?,?,?,?)",
                       (body.symbol,meta["name"],meta["currency"],body.shares,body.avg_cost,now()))
        return dict(saved=True,currency=meta["currency"],message="原币持仓已保存，未计入人民币资产合计")
    return api
