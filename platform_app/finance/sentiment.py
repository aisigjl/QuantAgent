"""Deterministic, auditable news tone; popularity is not a return forecast."""
import hashlib
import json
import re
from datetime import datetime, timezone
from time import time

WORDS={"回购":18,"增持":20,"预增":25,"扭亏":25,"增长":12,"突破":10,"中标":15,"分红":12,
       "减持":-20,"预亏":-25,"亏损":-18,"下滑":-15,"违约":-35,"处罚":-25,"立案":-30,"退市":-40,"暴跌":-25}


def init(store):
    with store.db() as db:
        db.executescript("""CREATE TABLE IF NOT EXISTS sentiment_cache(symbol TEXT PRIMARY KEY,fetched REAL,body TEXT);
        CREATE TABLE IF NOT EXISTS sentiment_observations(id TEXT PRIMARY KEY,symbol TEXT,title TEXT,published_at TEXT,available_at TEXT,score REAL);""")


def heat(symbol):
    if not re.fullmatch(r"\d{6}",symbol):
        return None
    import akshare as ak
    code=("SH" if symbol.startswith(("5","6")) else "SZ")+symbol
    rows=ak.stock_hot_rank_detail_em(symbol=code).to_dict("records")
    if not rows: return None
    row=rows[-1]
    return dict(as_of=str(row.get("时间") or ""),rank=str(row.get("排名") or ""),
                new_fans=str(row.get("新晋粉丝") or ""),loyal_fans=str(row.get("铁杆粉丝") or ""),
                source="AKShare/东方财富人气榜",basis="关注热度，不是讨论全文或多空方向")


def historical_many(store, symbol, cutoffs):
    """Only text already observed by the research system may enter a backtest."""
    from datetime import timedelta
    with store.db() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='sentiment_observations'").fetchone():
            return dict.fromkeys(cutoffs,0.0)
        rows=db.execute("SELECT available_at,score FROM sentiment_observations WHERE symbol=?",(symbol,)).fetchall()
    observations=[(datetime.fromisoformat(stamp),value) for stamp,value in rows]
    result={}
    for cutoff in cutoffs:
        at=datetime.fromisoformat(cutoff)
        if at.tzinfo is None: at=at.replace(tzinfo=timezone.utc)
        values=[(value/100)*0.5**((at-known).total_seconds()/86400/5) for known,value in observations if at-timedelta(days=30)<=known<=at]
        result[cutoff]=sum(values)/len(values) if values else 0.0
    return result


def historical(store, symbol, cutoff):
    return historical_many(store,symbol,[cutoff])[cutoff]


def score(text):
    text=str(text or "")[:10000]
    hits=[]
    for word,weight in WORDS.items():
        for match in list(re.finditer(re.escape(word),text))[:3]:
            prefix=text[max(0,match.start()-6):match.start()]
            negated=bool(re.search(r"(?:未|没有|无|否认|不涉及|不再|并非|不存在)(?:发生|出现|计划|进行)?$",prefix))
            # A denial removes evidence for a polarity; it does not prove its opposite.
            hits.append(dict(word=word,weight=0 if negated else weight,negated=negated))
    value=max(-100,min(100,sum(h["weight"] for h in hits)))
    return dict(sentiment_score=value,sentiment_label="利多" if value>0 else "利空" if value<0 else "中性",
                sentiment_method="金融词典 v1（规则，不代表价格预测）",sentiment_hits=hits)


def enrich(items):
    return [{**row,**score(row.get("title", ""))} for row in items]


def aggregate(items, cutoff=None):
    seen=set(); values=[]
    for row in items:
        key=row.get("url") or row.get("title")
        if not key or key in seen:
            continue
        if cutoff:
            try:
                known=datetime.fromisoformat(row.get("available_at") or row.get("published_at") or "")
                at=datetime.fromisoformat(cutoff)
                if known.tzinfo is None: known=known.replace(tzinfo=timezone.utc)
                if at.tzinfo is None: at=at.replace(tzinfo=timezone.utc)
                if known>at: continue
            except (ValueError,TypeError):
                continue
        seen.add(key); values.append(score(row.get("title", ""))["sentiment_score"])
    value=round(sum(values)/len(values),2) if values else None
    return dict(score=value,count=len(values),label="暂无样本" if value is None else "利多" if value>0 else "利空" if value<0 else "中性",
                basis="去重新闻标题的词典得分均值；不等于全网社媒情绪")


def fetch(symbol):
    if not re.fullmatch(r"\d{6}",symbol):
        return []
    import akshare as ak
    frame=ak.stock_news_em(symbol=symbol)
    items=[]
    for row in frame.to_dict("records")[:20]:
        title=str(row.get("新闻标题") or "")
        url=str(row.get("新闻链接") or "")
        if title and url.startswith(("https://","http://")):
            items.append(dict(title=title,snippet=str(row.get("新闻内容") or "")[:1000],url=url,
                              published_at=str(row.get("发布时间") or ""),source="AKShare/东方财富资讯"))
    return items


def supplement(store,symbol):
    from .multi_asset import bounded
    init(store)
    with store.db() as db:
        saved=db.execute("SELECT fetched,body FROM sentiment_cache WHERE symbol=?",(symbol,)).fetchone()
    old=json.loads(saved[1]) if saved else None
    if old and time()-saved[0]<900:
        return old
    rows=bounded("sentiment:"+symbol,lambda:fetch(symbol),seconds=3)
    status="available" if rows else "empty" if rows==[] else "unreachable"
    if rows is None and old:
        rows=old["items"]; status="stale"
    popularity=bounded("heat:"+symbol,lambda:heat(symbol),seconds=2)
    result=dict(heat=popularity or (old or {}).get("heat"), heat_status="available" if popularity else "stale" if (old or {}).get("heat") else "unavailable", items=[dict(row,id="S"+hashlib.sha256(row["url"].encode()).hexdigest()[:8]) for row in (rows or [])],
                status=status,source="公开资讯补充（非社媒全文）",social_status="unavailable",
                social_note="暂无可核验社媒讨论源，不将资讯热度冒充社媒情感",fetched_at=datetime.now(timezone.utc).isoformat())
    with store.db() as db:
        db.execute("INSERT OR REPLACE INTO sentiment_cache VALUES(?,?,?)",(symbol,time(),json.dumps(result,ensure_ascii=False)))
        for row in result["items"]:
            stamp=datetime.now(timezone.utc).isoformat()
            try:
                published=datetime.fromisoformat(row.get("published_at") or "")
                if published.tzinfo is None:
                    from zoneinfo import ZoneInfo
                    published=published.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
                if published>datetime.now(timezone.utc): continue
            except (ValueError,TypeError):
                continue
            ident=hashlib.sha256((symbol+row["url"]).encode()).hexdigest()
            db.execute("INSERT OR IGNORE INTO sentiment_observations VALUES(?,?,?,?,?,?)",
                       (ident,symbol,row["title"],published.isoformat(),stamp,score(row["title"])["sentiment_score"]))
    return result
