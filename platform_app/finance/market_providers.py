"""Bounded public market adapters. Price series and unadjusted quotes stay distinct."""
import json
import math
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Protocol

import requests

INDICES = {
    "000001.SS": ("CN_INDEX", "上证指数"), "399001.SZ": ("CN_INDEX", "深证成指"),
    "399006.SZ": ("CN_INDEX", "创业板指"), "000688.SS": ("CN_INDEX", "科创50"),
    "^GSPC": ("US_INDEX", "标普500"), "^IXIC": ("US_INDEX", "纳斯达克综合"),
    "^DJI": ("US_INDEX", "道琼斯工业"), "^HXC": ("HK_CN_ADR", "纳斯达克中国金龙指数"),
    "^HSTECH": ("HK_CN_ADR", "恒生科技指数"),
}


class MarketDataProvider(Protocol):
    def securities(self): ...
    def bars(self, symbol, start, end, adjust): ...
    def overview(self): ...


def get(url, **params):
    r = requests.get(url, params=params, timeout=8, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return r.json()


def optional_ak(operation, *args):
    # Some optional library methods lack a timeout or retry indefinitely.
    try:
        run = subprocess.run([sys.executable, "-m", __name__, operation, *args],
                             capture_output=True, timeout=8, check=True)
        return json.loads(run.stdout)
    except (ValueError, OSError, subprocess.SubprocessError):
        return []


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


class PublicMarketProvider:
    def securities(self):
        rows = optional_ak("securities")
        if rows:
            return rows
        try:
            listed = get("https://www.cninfo.com.cn/new/data/szse_stock.json")["stockList"]
            rows = [(r["code"], r["zwjc"], None) for r in listed if r["category"] == "A股"]
            if rows:
                return rows
        except (KeyError, ValueError, requests.RequestException):
            pass
        rows = []
        for page in range(1, 101):
            data = get("https://push2.eastmoney.com/api/qt/clist/get", pn=page, pz=100,
                       fs="m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048",
                       fields="f12,f14,f100", fid="f12", po=1, fltt=2)["data"]
            batch = data["diff"]
            rows.extend((r["f12"], r["f14"], r.get("f100")) for r in batch)
            if len(rows) >= data["total"]:
                return rows
            if not batch:
                break
        raise ValueError("证券列表不完整")

    def bars(self, symbol, start, end, adjust="hfq"):
        rows = optional_ak("bars", symbol, start, end, adjust)
        if rows:
            return rows
        prefix = "sh" if symbol.startswith("6") else "sz" if symbol.startswith(("0","3")) else "bj"
        ticker = prefix + symbol
        flag = "" if adjust == "raw" else "hfq"
        try:
            data = get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                       param=f"{ticker},day,{start},{end},2000,{flag}")["data"][ticker]
            series = data.get(flag+"day", [])
            if series:
                return [[r[0],r[1],r[3],r[4],r[2],r[5],None,None,"腾讯财经"] for r in series]
        except (KeyError, ValueError, TypeError, requests.RequestException):
            pass
        data = get("https://push2his.eastmoney.com/api/qt/stock/kline/get",
                   secid=f"{int(symbol.startswith('6'))}.{symbol}", klt=101,
                   fqt=2 if adjust == "hfq" else 0, beg=start.replace("-", ""),
                   end=end.replace("-", ""), fields1="f1,f2,f3,f4,f5,f6",
                   fields2="f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61")["data"]
        result = []
        for line in data["klines"]:
            day, op, close, hi, lo, vol, amount, _, _, _, turnover = line.split(",")
            result.append([day, op, hi, lo, close, vol, amount, turnover, "东方财富"])
        return result

    def overview(self):
        from zoneinfo import ZoneInfo
        identifiers = dict(zip(("sh000001","sz399001","sz399006","sh000688","usINX","usIXIC","usDJI","usHXC","hkHSTECH"), INDICES))
        batch = {}
        try:
            resp = requests.get("https://qt.gtimg.cn/q="+",".join(identifiers),timeout=8)
            resp.raise_for_status()
            for line in resp.content.decode("gbk",errors="replace").splitlines():
                key, _, payload = line.partition("=")
                symbol = key.removeprefix("v_")
                fields = payload.strip('";').split("~")
                if symbol not in identifiers or len(fields)<33:
                    continue
                fmt = "%Y%m%d%H%M%S" if fields[30].isdigit() else "%Y-%m-%d %H:%M:%S"
                local = datetime.strptime(fields[30].replace("/","-"),fmt)
                tz = ZoneInfo("America/New_York" if symbol.startswith("us") else "Asia/Shanghai")
                code = identifiers[symbol]
                batch[code] = dict(code=code,latest_value=float(fields[3]),change_pct=float(fields[32]),
                                   volume_or_turnover=number(fields[6]),as_of_time=local.replace(tzinfo=tz).isoformat(),source="腾讯财经")
        except (ValueError, requests.RequestException):
            pass
        def quote(code):
            if code in batch:
                return batch[code]
            try:
                r = get("https://query1.finance.yahoo.com/v8/finance/chart/" + code,
                        interval="1d", range="5d")["chart"]["result"][0]
                m = r["meta"]
                stamp = datetime.fromtimestamp(m["regularMarketTime"], timezone.utc)
                latest = float(m["regularMarketPrice"])
                dates = r["timestamp"]
                closes = r["indicators"]["quote"][0]["close"]
                from zoneinfo import ZoneInfo
                tz = ZoneInfo(m["exchangeTimezoneName"])
                previous = next(v for t, v in reversed(list(zip(dates, closes)))
                                if v and datetime.fromtimestamp(t, tz).date() < stamp.astimezone(tz).date())
                return dict(code=code, latest_value=latest, change_pct=round((latest/previous-1)*100, 3),
                            volume_or_turnover=m.get("regularMarketVolume"), as_of_time=stamp.isoformat(),
                            source="Yahoo Finance")
            except (ValueError, KeyError, IndexError, TypeError, StopIteration, requests.RequestException):
                return None
        with ThreadPoolExecutor(max_workers=9) as pool:
            return [r for r in pool.map(quote, INDICES) if r]


class LocalCacheFallbackProvider:
    def __init__(self, store):
        self.store = store

    def bars(self, symbol, adjust="hfq"):
        with self.store.db() as db:
            return [dict(r) for r in db.execute(
                "SELECT *,trade_date AS date FROM market_bars_daily WHERE symbol=? AND adjust_type=? ORDER BY trade_date",
                (symbol, adjust))]

    def overview(self, live=()):
        with self.store.db() as db:
            cache = {r["code"]: dict(r) for r in db.execute("SELECT * FROM macro_market_snapshots")}
        groups = {}
        for code, (region, name) in INDICES.items():
            row = cache.get(code, dict(code=code, name=name, region=region, latest_value=None,
                                       change_pct=None, as_of_time=None, source="暂无报价"))
            row["data_freshness"] = "live" if code in live else "cached" if code in cache else "fallback"
            groups.setdefault(region, []).append(row)
        return {k: dict(items=v, as_of_time=min((r["as_of_time"] for r in v if r["as_of_time"]), default=None),
                        data_freshness=weakest(r["data_freshness"] for r in v)) for k, v in groups.items()}


def weakest(states):
    return min(states, key=("fallback", "cached", "live").index, default="fallback")


if __name__ == "__main__":
    import akshare as ak
    if sys.argv[1] in ("adjusted","breadth","futures","benchmark"):
        from .deep_market import collect
        rows=collect(*sys.argv[1:])
    elif sys.argv[1] == "securities":
        df = ak.stock_info_a_code_name()
        rows = [[str(r.code).zfill(6), r.name, None] for r in df.itertuples()]
    else:
        symbol, start, end, adjust = sys.argv[2:]
        method = getattr(ak, "stock_zh_a_hist_em", None) or ak.stock_zh_a_hist
        df = method(symbol=symbol, start_date=start.replace("-", ""), end_date=end.replace("-", ""),
                    adjust="" if adjust == "raw" else adjust)
        rows = [[str(day), op, hi, lo, close, vol, amount, turnover, "AKShare"]
                for day, op, hi, lo, close, vol, amount, turnover in
                df[["日期","开盘","最高","最低","收盘","成交量","成交额","换手率"]].itertuples(index=False, name=None)]
    print(json.dumps(rows, default=str))
