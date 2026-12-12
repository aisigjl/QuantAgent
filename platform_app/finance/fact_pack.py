"""Dated, refreshable stock observations and reproducible cross-sectional statistics."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from statistics import mean
from threading import Lock
from time import time
from zoneinfo import ZoneInfo
import json
import re

import pandas as pd
import requests

from ..store import now
from . import market, event_sources, fundamentals
from .market_providers import LocalCacheFallbackProvider, number
from .confidence import confidence

SH = ZoneInfo("Asia/Shanghai")
ANCHORS = [
    (("金属", "黄金", "矿业", "贵金"), [("518880", "黄金ETF"), ("512400", "有色ETF")]),
    (("证券", "券商"), [("512880", "证券ETF")]),
    (("能源", "锂", "电池"), [("159755", "电池ETF")]),
    (("半导体", "芯片"), [("512480", "半导体ETF")]),
    (("银行", "红利"), [("510880", "红利ETF")]),
    (("白酒", "消费", "食品", "饮料"), [("159928", "消费ETF")]),
]
LOCKS = [Lock() for _ in range(64)]
SOURCE_FAILURES = {}
SOURCE_LOCK = Lock()


def read_news_source(fn, query):
    with SOURCE_LOCK:
        failures, until = SOURCE_FAILURES.get(fn.__name__, (0, 0))
        if until > time():
            return None
    result = safe(fn, query)
    with SOURCE_LOCK:
        SOURCE_FAILURES[fn.__name__] = (
            (0, 0)
            if result is not None
            else (failures + 1, time() + 60 if failures >= 2 else 0)
        )
    return result


def init(store):
    with store.db() as db:
        db.executescript(
            """CREATE TABLE IF NOT EXISTS stock_fact_cache(symbol TEXT PRIMARY KEY, fetched REAL, body TEXT);
            CREATE TABLE IF NOT EXISTS position_protection(ledger_id TEXT,symbol TEXT,stop REAL,peak REAL,PRIMARY KEY(ledger_id,symbol));
            CREATE TABLE IF NOT EXISTS stock_plan_receipts(id TEXT PRIMARY KEY,request TEXT,result TEXT);"""
        )


def anchor_list(industry):
    return next(
        (v for words, v in ANCHORS if any(w in (industry or "") for w in words)), []
    )


def ticker(symbol):
    return (
        "sh"
        if symbol.startswith(("5", "6", "9"))
        else "bj" if symbol.startswith(("4", "8")) else "sz"
    ) + symbol


def quotes(symbols):
    response = requests.get(
        "https://qt.gtimg.cn/q=" + ",".join(map(ticker, symbols)), timeout=5
    )
    response.raise_for_status()
    result = {}
    for line in response.content.decode("gbk", errors="replace").splitlines():
        f = line.partition("=")[2].strip('";').split("~")
        if len(f) < 46 or not number(f[3]) or not f[30].isdigit():
            continue
        result[f[2]] = dict(
            name=f[1],
            price=float(f[3]),
            change_pct=number(f[32]),
            amount=(number(f[37]) or 0) * 10000,
            turnover=number(f[38]),
            as_of=datetime.strptime(f[30], "%Y%m%d%H%M%S")
            .replace(tzinfo=SH)
            .isoformat(),
            source="腾讯财经",
        )
    return result


def industry_source(symbol):
    r = requests.get(
        "https://emweb.securities.eastmoney.com/PC_HSF10/CompanySurvey/PageAjax",
        params={"code": ticker(symbol).upper()},
        timeout=5,
    )
    data = r.json()["jbzl"][0]
    labels = [v for v in (data.get("INDUSTRYCSRC1"), data.get("EM2016")) if v]
    return " / ".join(labels) or None


def announcements(symbol):
    r = requests.get(
        "https://np-anotice-stock.eastmoney.com/api/security/ann",
        params=dict(
            stock_list=symbol, page_size=15, page_index=1, ann_type="A", sr=-1, sort=1
        ),
        timeout=5,
    )
    return [
        dict(
            title=x["title"],
            snippet=x["title"],
            source="东方财富公告",
            published_at=x["notice_date"][:10],
            url=f"https://data.eastmoney.com/notices/detail/{symbol}/{x['art_code']}.html",
        )
        for x in r.json()["data"]["list"]
        if any(c["stock_code"] == symbol for c in x["codes"])
    ]


def select_news(symbol, name, rows, day):
    lo = (day - timedelta(days=30)).isoformat()
    found = {}
    for r in sorted(rows, key=lambda r: str(r.get("published_at") or ""), reverse=True):
        stamp = str(r.get("published_at") or "")[:10]
        title = r.get("title", "").strip()
        url = r.get("url", "")
        if not lo <= stamp <= day.isoformat() or not url.startswith(
            ("https://", "http://")
        ):
            continue
        if symbol not in title + " " + url and not (
            name and name in title + " " + r.get("snippet", "")[:150]
        ):
            continue
        found.setdefault(
            title, {k: r.get(k) for k in ("title", "published_at", "url", "source")}
        )
    return [dict(id=f"N{i}", **r) for i, r in enumerate(list(found.values())[:15], 1)]


def safe(fn, *args, default=None):
    try:
        return fn(*args)
    except (
        requests.RequestException,
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        OSError,
    ):
        return default


def history(store, symbol, days=1120):
    end = datetime.now(SH).date()
    start = (end - timedelta(days=days)).isoformat()
    cache = LocalCacheFallbackProvider(store)
    existing = cache.bars(symbol, "raw")
    since = (
        max(start, existing[-1]["date"])
        if existing and existing[0]["date"] <= start[:10]
        else start
    )
    key = ticker(symbol)

    def fetch():
        r = requests.get(
            "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
            params={"param": f"{key},day,{since},{end},1000,"},
            timeout=6,
        )
        return [
            [b[0], b[1], b[3], b[4], b[2], b[5], None, None, "腾讯财经"]
            for b in r.json()["data"][key]["day"]
        ]

    rows = safe(fetch, default=[]) or safe(
        market.provider.bars, symbol, since, end.isoformat(), "raw", default=[]
    )
    clean = [
        (symbol, b[0], *map(number, b[1:8]), "raw", b[8], now())
        for b in rows
        if len(b) >= 9
        and min(number(x) or 0 for x in b[1:5]) > 0
        and b[0] <= end.isoformat()
    ]
    with store.db() as db:
        db.executemany(
            "INSERT OR REPLACE INTO market_bars_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            clean,
        )
    return cache.bars(symbol, "raw")


def technical(rows):
    if not rows:
        return {}
    last = rows[-20:]
    return dict(
        ma20=round(mean(b["close"] for b in last), 2) if len(last) == 20 else None,
        ma60=(
            round(mean(b["close"] for b in rows[-60:]), 2) if len(rows) >= 60 else None
        ),
        low_20d=min(b["low"] for b in last),
        high_20d=max(b["high"] for b in last),
        atr_14=(
            round(
                mean(
                    max(
                        b["high"] - b["low"],
                        abs(b["high"] - a["close"]),
                        abs(b["low"] - a["close"]),
                    )
                    for a, b in zip(rows[-15:-1], rows[-14:])
                ),
                3,
            )
            if len(rows) >= 15
            else None
        ),
    )


def percentile(v, values):
    valid = [x for x in values if x is not None and pd.notna(x)]
    if v is None or pd.isna(v) or len(valid) < 2:
        return None
    return round(
        100
        * (sum(x < v for x in valid) + 0.5 * sum(x == v for x in valid))
        / len(valid)
    )


def analogues(bars, pit):
    """Match trailing momentum and the last disclosed ROE regime; outcomes must have matured."""
    out = dict(
        sample_count=0, win_rate_10d=None, avg_return_10d=None, max_drawdown_10d=None
    )
    if len(bars) < 41:
        return out

    def state(i):
        seen = [
            r["roe"]
            for r in pit
            if r["available_date"] <= bars[i]["date"] and r["roe"] is not None
        ]
        if not seen:
            return None
        mom = bars[i]["close"] / bars[i - 20]["close"] - 1
        return (int(mom // 0.05), int(seen[-1] // 5))

    target = state(len(bars) - 1)
    lower = (date.fromisoformat(bars[-1]["date"]) - timedelta(days=1095)).isoformat()

    def matches(width):
        selected = []
        for i in range(20, len(bars) - 10):
            if bars[i]["date"] < lower or selected and i - selected[-1] < 10:
                continue
            hist = state(i)
            if (
                target
                and hist
                and max(abs(x - y) for x, y in zip(target, hist)) <= width
            ):
                selected.append(i)
        return selected

    indices = matches(0)
    out["relaxed"] = len(indices) < 5
    if out["relaxed"]:
        indices = matches(1)
    out["dates"] = [bars[i]["date"] for i in indices]
    returns = []
    downs = []
    for i in indices:
        price = bars[i]["close"]
        peak = price
        dd = 0
        for b in bars[i + 1 : i + 11]:
            dd = min(dd, b["low"] / peak - 1)
            peak = max(peak, b["high"])
        returns.append(bars[i + 10]["close"] / price - 1)
        downs.append(dd)
    if returns:
        out.update(
            sample_count=len(returns),
            win_rate_10d=round(100 * mean(x > 0 for x in returns)),
            avg_return_10d=round(100 * mean(returns), 2),
            max_drawdown_10d=round(100 * min(downs), 2),
        )
    return out


def anchor(store, pair):
    s, name = pair
    rows = history(store, s, 60)
    if len(rows) < 21:
        return dict(symbol=s, name=name, return_5d=None, return_20d=None)
    return dict(
        symbol=s,
        name=name,
        return_5d=round(100 * (rows[-1]["close"] / rows[-6]["close"] - 1), 2),
        return_20d=round(100 * (rows[-1]["close"] / rows[-21]["close"] - 1), 2),
        date=rows[-1]["date"],
    )


def get_pack(store, symbol, refresh=False):
    from .multi_asset import metadata, pack as foreign_pack
    from .sentiment import enrich, aggregate, supplement
    meta = metadata(symbol)
    if meta["currency"] != "CNY":
        return foreign_pack(store, symbol, refresh)
    with LOCKS[int(symbol) % len(LOCKS)]:
        with store.db() as db:
            saved = db.execute(
                "SELECT fetched,body FROM stock_fact_cache WHERE symbol=?", (symbol,)
            ).fetchone()
            if (
                saved
                and not refresh
                and time() - saved[0] < 900
                and "candles" in json.loads(saved[1])
            ):
                return {**json.loads(saved[1]), **{k:v for k,v in meta.items() if k != "name"}}
            security = db.execute(
                "SELECT * FROM security_master WHERE symbol=?", (symbol,)
            ).fetchone()
        prev = json.loads(saved[1]) if saved else {}
        with ThreadPoolExecutor(max_workers=8) as pool:
            q = pool.submit(safe, quotes, [symbol], default={})
            series = pool.submit(history, store, symbol)
            filings = pool.submit(read_news_source, announcements, symbol)
            industry = (security and security["industry"]) or safe(
                industry_source, symbol
            )
            quote = q.result().get(symbol) or {}
            name = quote.get("name") or (security and security["name"]) or symbol
            if not security and not quote:
                raise ValueError("公开证券字典与报价源未能确认该代码")
            articles = pool.submit(read_news_source, event_sources.search_public, name)
            anchors = list(pool.map(lambda a: anchor(store, a), anchor_list(industry)))
            bars = series.result()
            if not quote and bars:
                b = bars[-1]
                quote = dict(
                    name=name,
                    price=b["close"],
                    change_pct=(
                        round(100 * (b["close"] / bars[-2]["close"] - 1), 2)
                        if len(bars) > 1
                        else None
                    ),
                    amount=b["amount"],
                    turnover=b["turnover_rate"],
                    as_of=b["date"],
                    source=b["source"] + "收盘",
                )
            if prev.get("quote", {}).get("as_of", "") > quote.get("as_of", ""):
                quote = prev["quote"]
            announcements_found, news_found = filings.result(), articles.result()
        day = datetime.now(SH).date()
        with store.db() as db:
            db.execute(
                """INSERT INTO security_master(symbol,exchange,name,industry,latest_price,change_pct,price_updated_at,updated_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(symbol) DO UPDATE SET industry=coalesce(excluded.industry,industry),name=excluded.name,latest_price=coalesce(excluded.latest_price,latest_price),change_pct=coalesce(excluded.change_pct,change_pct),price_updated_at=coalesce(excluded.price_updated_at,price_updated_at)""",
                (
                    symbol,
                    market.exchange(symbol),
                    name,
                    industry,
                    quote.get("price"),
                    quote.get("change_pct"),
                    quote.get("as_of"),
                    now(),
                ),
            )
            local = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM finance_news_cache WHERE instr(title,?) OR instr(title,?)",
                    (name, symbol),
                )
            ]
            pit = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM security_fundamentals_pit WHERE symbol=? AND available_date<=? ORDER BY available_date",
                    (symbol, day.isoformat()),
                )
            ]
            peers = [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM security_master WHERE change_pct IS NOT NULL AND substr(price_updated_at,1,10)=?",
                    (quote.get("as_of", "")[:10],),
                )
            ]
            fundamental_rows = [
                r[0]
                for r in db.execute(
                    "WITH ranked AS (SELECT roe,row_number() OVER(PARTITION BY symbol ORDER BY available_date DESC) n FROM security_fundamentals_pit WHERE available_date<=?) SELECT roe FROM ranked WHERE n=1",
                    (day.isoformat(),),
                )
            ]
        from . import deep_market

        with ThreadPoolExecutor(max_workers=2) as pool:
            adjusted_bars, _ = list(
                pool.map(
                    lambda adj: deep_market.adjusted(store, symbol, adj), ("qfq", "hfq")
                )
            )
        anchors.extend(deep_market.futures(store, industry))
        chart_bars = adjusted_bars or bars
        if chart_bars and (not pit or pit[0]["available_date"] > chart_bars[0]["date"]):
            hist = safe(
                fundamentals.fetch_table,
                "RPT_LICO_FN_CPD",
                "SECURITY_CODE,REPORTDATE,NOTICE_DATE,UPDATE_DATE,WEIGHTAVG_ROE",
                f"""(SECURITY_CODE="{symbol}")(REPORTDATE>='{bars[0]["date"][:4]}-01-01')""",
                default=[],
            )
            observations = [
                dict(
                    roe=v["WEIGHTAVG_ROE"],
                    available_date=max(
                        v["NOTICE_DATE"][:10], (v.get("UPDATE_DATE") or "")[:10]
                    ),
                )
                for v in hist
                if v.get("NOTICE_DATE") and v.get("WEIGHTAVG_ROE") is not None
            ]
            analog_pit = sorted(pit + observations, key=lambda v: v["available_date"])
        else:
            analog_pit = pit
        social = supplement(store, symbol)
        news = select_news(
            symbol,
            name,
            [
                *(announcements_found or []),
                *(news_found or []),
                *social["items"],
                *local,
                *prev.get("news", []),
            ],
            day,
        )
        news = enrich(news)
        closes = pd.Series([b["close"] for b in chart_bars], dtype=float)
        ma5, ma10 = closes.rolling(5).mean(), closes.rolling(10).mean()
        ma20, ma60 = closes.rolling(20).mean(), closes.rolling(60).mean()
        candles = [
            {
                **{k: b[k] for k in ("date", "open", "high", "low", "close", "volume")},
                "ma5": None if pd.isna(ma5[i]) else round(ma5[i],3),
                "ma10": None if pd.isna(ma10[i]) else round(ma10[i],3),
                "ma20": None if pd.isna(ma20[i]) else round(ma20[i], 3),
                "ma60": None if pd.isna(ma60[i]) else round(ma60[i], 3),
            }
            for i, b in enumerate(chart_bars)
            if i >= len(chart_bars) - 120
        ]
        tech = technical(chart_bars)
        if not pit and analog_pit:
            published = [
                v for v in analog_pit if v["available_date"] <= day.isoformat()
            ]
            if published:
                pit = [published[-1]]
        peer_changes = [r["change_pct"] for r in peers]
        # Anchor and stock returns are compared at the same horizon.
        anchor_returns = [a["return_5d"] for a in anchors if a["return_5d"] is not None]
        with store.db() as db:
            universe = [
                tuple(r)
                for r in db.execute(
                    "SELECT symbol,trade_date,close FROM market_bars_daily WHERE adjust_type='raw' AND trade_date<=? ORDER BY trade_date",
                    (quote.get("as_of", "")[:10],),
                )
            ]

        series = {}
        for s, d, c in universe:
            series.setdefault(s, []).append((d, c))
        recent = [
            v
            for v in series.values()
            if len(v) >= 21 and bars and v[-1][0] == bars[-1]["date"]
        ]

        def mom(v):
            prices = [x[1] for x in v[-21:]]
            daily = [b / a - 1 for a, b in zip(prices, prices[1:])]
            return (
                prices[-1] / prices[0]
                - 1
                + (prices[-1] / mean(prices[-20:]) - 1)
                - pd.Series(daily).std()
            )

        momentum = (
            percentile(mom(series[symbol]), [mom(v) for v in recent])
            if len(series.get(symbol, [])) >= 21 and bars and len(bars) >= 21
            else None
        )
        macro = (
            percentile(
                mean(anchor_returns), [100 * (v[-1][1] / v[-6][1] - 1) for v in recent]
            )
            if anchor_returns
            else None
        )
        strength = lambda title: sum(
            w in title for w in ("增持", "增长", "回购", "突破", "利好")
        ) - sum(w in title for w in ("减持", "亏损", "下滑", "处罚", "下跌"))
        with store.db() as db:
            graphs = [
                (json.loads(c), json.loads(p))
                for c, p in db.execute(
                    "SELECT contract,paths FROM graph_events WHERE publish_date BETWEEN ? AND ?",
                    ((day - timedelta(days=30)).isoformat(), day.isoformat()),
                )
            ]
        from .company_graph import summarize

        scores = {}
        with store.db() as db:
            for c, p in graphs:
                for s, v in summarize(db, c, p, day.isoformat())["scores"].items():
                    scores[s] = scores.get(s, 0) + v
        for s, v in series.items():
            if bars and v[-1][0] == bars[-1]["date"]:
                scores.setdefault(s, 0)
        for r in peers:
            scores.setdefault(r["symbol"], 0)
        scores[symbol] = scores.get(symbol, 0) + sum(strength(n["title"]) for n in news)
        dimensions = dict(
            macro_chain_score=macro,
            fundamental_pit_score=(
                percentile(pit[-1]["roe"], fundamental_rows) if pit else None
            ),
            price_volume_score=(
                momentum
                if momentum is not None
                else percentile(quote.get("change_pct"), peer_changes)
            ),
            event_catalyst_score=(
                percentile(scores[symbol], scores.values()) if news or graphs else None
            ),
        )
        analog = analogues(chart_bars, analog_pit)
        from .stock_decision import decision, Request

        # Stock decision shares the deterministic four-part IC/OOS score with the research report.
        if bars and len(LocalCacheFallbackProvider(store).bars(symbol)) >= 21:
            conf = decision(store, Request(symbol=symbol, use_model=False))
        else:
            conf = confidence(
                [],
                None,
                [
                    (v - 50 if v is not None else None)
                    for v in list(dimensions.values())[1:]
                ],
                [
                    quote.get("as_of"),
                    pit[-1]["available_date"] if pit else None,
                    news[0]["published_at"] if news else None,
                ],
                day.isoformat(),
            )
        facts = [
            dict(id=f"F{i}", label=k, value=v)
            for i, (k, v) in enumerate(
                [
                    ("现价及报价时间", quote),
                    ("技术参考位", tech),
                    ("产业锚点", anchors),
                    ("四维截面百分位", dimensions),
                    ("历史相似样本", analog),
                    ("确定性置信度", round(conf["confidence_score"])),
                ],
                1,
            )
        ]
        result = dict(
            **{k:v for k,v in meta.items() if k not in ("symbol","name")},
            sentiment=aggregate(news), social_status=social["social_status"], social_heat=social.get("heat"), social_heat_status=social.get("heat_status"),
            symbol=symbol,
            name=name,
            industry=industry,
            quote=quote,
            technical=tech,
            anchors=anchors,
            dimensions=dimensions,
            factor_inputs={
                "macro_chain_score": {"formula":"锚点近 5 日收益均值在同期股票收益中的百分位","raw":mean(anchor_returns) if anchor_returns else None,"samples":len(recent)},
                "fundamental_pit_score":{"formula":"最新已披露 ROE 在可比财报中的百分位","raw":pit[-1]["roe"] if pit else None,"samples":len(fundamental_rows)},
                "price_volume_score":{"formula":"20 日收益 + 收盘价相对 MA20 偏离 − 日收益样本标准差" if momentum is not None else "同业当日报价涨跌幅百分位","raw":mom(series[symbol]) if momentum is not None else quote.get("change_pct"),"samples":len(recent) if momentum is not None else len(peer_changes)},
                "event_catalyst_score":{"formula":"产业链传播分 + 利多标题词命中数 − 利空标题词命中数","raw":scores[symbol],"samples":len(scores)}
            },
            analogues=analog,
            candles=candles,
            chart_basis="前复权" if adjusted_bars else "不复权",
            news=news,
            facts=facts,
            confidence=round(conf["confidence_score"]),
            breakdown=conf["confidence_breakdown"],
            formula=conf["formula"],
            refreshed_at=now(),
            news_status=(
                "ok"
                if news
                else (
                    "unreachable"
                    if news_found is None and announcements_found is None
                    else "empty"
                )
            ),
        )
        with store.db() as db:
            db.execute(
                "INSERT OR REPLACE INTO stock_fact_cache VALUES(?,?,?)",
                (symbol, time(), json.dumps(result, ensure_ascii=False)),
            )
        return result
