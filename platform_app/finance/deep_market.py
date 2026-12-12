"""Optional AKShare adapters, bounded subprocess calls and dated SQLite fallbacks."""

from datetime import date, timedelta
from time import time
import json
import requests
import pandas as pd
from ..store import now
from .market_providers import LocalCacheFallbackProvider, optional_ak, number


def ak_rows(kind, *args):
    return optional_ak(kind, *args)


def collect(kind, *args):
    import akshare as ak

    if kind == "benchmark":
        method = getattr(ak, "index_zh_daily_sina", None) or ak.stock_zh_index_daily
        frame = method(symbol="sh000300")
        return {
            str(r.date)[:10]: float(r.close)
            for r in frame.itertuples()
            if args[0] <= str(r.date)[:10] <= args[1] and r.close > 0
        }
    if kind == "breadth":
        frame = ak.stock_zh_a_spot_em().drop_duplicates("代码")
        moves = pd.to_numeric(frame["涨跌幅"], errors="coerce").dropna()
        return (
            [
                dict(
                    up=int((moves > 0).sum()),
                    down=int((moves < 0).sum()),
                    flat=int((moves == 0).sum()),
                    total=len(moves),
                    as_of=now(),
                    scope="全 A 股有效报价",
                )
            ]
            if len(moves)
            else []
        )
    if kind == "futures":
        frame = ak.futures_zh_daily_sina(symbol=args[0]).sort_values("date")
        return [
            [str(r.date)[:10], float(r.close)]
            for r in frame.tail(30).itertuples()
            if r.close > 0
        ]
    symbol, start, end, adj = args
    try:
        method = getattr(ak, "stock_zh_a_hist_em", None) or ak.stock_zh_a_hist
        df = method(
            symbol=symbol,
            period="daily",
            start_date=start.replace("-", ""),
            end_date=end.replace("-", ""),
            adjust="" if adj == "raw" else adj,
        )
        if not df.empty:
            return [
                [str(d)[:10], o, h, l, c, v, a, t, "AKShare 东方财富"]
                for d, o, h, l, c, v, a, t in df[
                    [
                        "日期",
                        "开盘",
                        "最高",
                        "最低",
                        "收盘",
                        "成交量",
                        "成交额",
                        "换手率",
                    ]
                ].itertuples(index=False, name=None)
            ]
    except (ValueError, KeyError, requests.RequestException, TypeError):
        pass
    df = ak.stock_zh_a_hist_tx(
        symbol=("sh" if symbol.startswith(("5", "6")) else "sz") + symbol,
        start_date=start.replace("-", ""),
        end_date=end.replace("-", ""),
        adjust="" if adj == "raw" else adj,
    )
    return [
        [
            str(r.date)[:10],
            r.open,
            r.high,
            r.low,
            r.close,
            r.volume / 100 if hasattr(r, "volume") else r.amount,
            r.amount if hasattr(r, "volume") else None,
            100 * r.turnover if hasattr(r, "turnover") else None,
            "AKShare 腾讯日线",
        ]
        for r in df.itertuples()
    ]


def snapshot(store, key, ttl, fetch):
    with store.db() as db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS market_source_snapshots(id TEXT PRIMARY KEY,fetched REAL,body TEXT)"
        )
        row = db.execute(
            "SELECT fetched,body FROM market_source_snapshots WHERE id=?", (key,)
        ).fetchone()
    if row and time() - row[0] < ttl:
        return json.loads(row[1]), False
    rows = fetch()
    if rows:
        with store.db() as db:
            db.execute(
                "INSERT OR REPLACE INTO market_source_snapshots VALUES(?,?,?)",
                (key, time(), json.dumps(rows)),
            )
        return rows, False
    return (json.loads(row[1]), True) if row else ([], True)


def breadth(store, moves):
    found, stale = snapshot(store, "a_share_spot", 240, lambda: ak_rows("breadth"))
    if found:
        return {**found[0], "scope": "全 A 股最近快照" if stale else found[0]["scope"]}
    return dict(
        up=sum(x > 0 for x in moves),
        down=sum(x < 0 for x in moves),
        flat=sum(x == 0 for x in moves),
        total=len(moves),
        scope="本地已覆盖报价",
        as_of=None,
    )


def futures(store, industry):
    pairs = []
    if any(w in (industry or "") for w in ("金属", "黄金", "矿业", "贵金")):
        pairs = [("AU0", "沪金主连"), ("CU0", "沪铜主连")]
    elif any(w in (industry or "") for w in ("石油", "化工", "煤炭")):
        pairs = [("SC0", "原油主连")]
    result = []
    for s, n in pairs:
        rows, stale = snapshot(store, s, 3600, lambda: ak_rows("futures", s))
        if len(rows) >= 21:
            result.append(
                dict(
                    symbol=s,
                    name=n,
                    date=rows[-1][0],
                    return_5d=round(100 * (rows[-1][1] / rows[-6][1] - 1), 2),
                    return_20d=round(100 * (rows[-1][1] / rows[-21][1] - 1), 2),
                    cached=stale,
                )
            )
    return result


def tencent(symbol, start, end, adj):
    key = ("sh" if symbol.startswith(("5", "6")) else "sz") + symbol
    rows = []
    flag = "" if adj == "raw" else adj
    while start <= end:
        finish = min(start + timedelta(days=650), end)
        # The public proxy is also used by AKShare; the legacy host can return
        # an HTML firewall page instead of JSON. Keep successful chunks.
        for url in ("https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
                    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"):
            try:
                r = requests.get(url, params={"param": f"{key},day,{start},{finish},640,{flag}"}, timeout=(3, 10))
                data = r.json()["data"][key]
                bars = data.get(flag + "day", [])
                if not bars:
                    continue
                rows.extend([b[0], b[1], b[3], b[4], b[2], b[5], None, None, "腾讯财经"]
                            for b in bars if str(start) <= b[0] <= str(finish))
                break
            except (requests.RequestException, ValueError, KeyError, TypeError):
                continue
        start = finish + timedelta(days=1)
    return rows


def adjusted(store, symbol, adj, days=1250, *, start_date=None, end_date=None):
    end = end_date or date.today()
    start = start_date or end - timedelta(days=days)
    days = (end-start).days
    cache = LocalCacheFallbackProvider(store)
    existing = cache.bars(symbol, adj)

    def enough(rows):
        return (
            rows
            and rows[0]["date"] <= (start + timedelta(days=10)).isoformat()
            and rows[-1]["date"] >= (end - timedelta(days=3)).isoformat()
            and len(rows) >= days * 0.58
        )

    if enough(existing) and existing[-1]["source"] != "AKShare 腾讯":
        return existing
    rows = ak_rows("adjusted", symbol, str(start), str(end), adj)
    if len(rows) < days * 0.58:
        try:
            alternative = tencent(symbol, start, end, adj)
            if len(alternative) > len(rows):
                rows = alternative
        except (requests.RequestException, ValueError, KeyError, TypeError):
            pass
    clean = []
    for day, o, h, l, c, v, a, t, source in rows:
        vals = list(map(number, (o, h, l, c, v)))
        if (
            all(x is not None for x in vals)
            and min(vals[:4]) > 0
            and vals[4] >= 0
            and str(start) <= day <= str(end)
        ):
            clean.append((symbol, day, *vals, number(a), number(t), adj, source, now()))
    if clean:
        # Replace the overlapping adjusted series together to keep its adjustment base consistent.
        with store.db() as db:
            db.executemany(
                "INSERT OR REPLACE INTO market_bars_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                clean,
            )
    return cache.bars(symbol, adj)


def performance(curve, capital):
    import math

    if not curve or capital <= 0:
        return dict(annual_return=None, sharpe=None, total_return=None, sortino=None, cvar95=None, win_rate=None, payoff=None)
    series = pd.Series(
        [r["equity"] for r in curve],
        index=pd.to_datetime([r["date"] for r in curve]),
        dtype=float,
    )
    daily = series.pct_change()
    daily.iloc[0] = series.iloc[0] / capital - 1
    losses = daily[daily < 0]
    wins = daily[daily > 0]
    downside = (daily.clip(upper=0).pow(2).mean()) ** 0.5
    volatility = daily.std(ddof=1)
    result = dict(
        total_return=float(series.iloc[-1]/capital-1),
        annual_return=float((series.iloc[-1]/capital)**(252/len(series))-1),
        sharpe=float(daily.mean()/volatility*252**0.5) if len(daily)>1 and volatility>0 else None,
        sharpe_basis="252 交易日年化，日收益样本标准差，无风险利率 0",
        sortino=float(daily.mean() / downside * 252**0.5) if downside else None,
        cvar95=float(daily[daily <= daily.quantile(0.05)].mean()),
        win_rate=float((daily > 0).mean()),
        payoff=(
            float(wins.mean() / -losses.mean()) if len(wins) and len(losses) else None
        ),
    )
    try:
        from quantstats import stats

        for k, fn in (
            ("sortino", stats.sortino),
            ("cvar95", stats.conditional_value_at_risk),
            ("win_rate", stats.win_rate),
            ("payoff", stats.payoff_ratio),
        ):
            value = float(fn(daily))
            if math.isfinite(value):
                result[k] = value
    except (ImportError, ValueError, ZeroDivisionError, AttributeError):
        pass
    return result
