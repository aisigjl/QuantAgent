"""Account-scoped trading journal, notebook and locally searchable research evidence."""

import json
import re
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from skills.book_knowledge import _tokenize
from ..store import now, uid
from . import frameworks, personal, user_rag

SH = ZoneInfo("Asia/Shanghai")


def init(store):
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        columns = {r[1] for r in db.execute("PRAGMA table_info(review_notes)")}
        for column in (
            "title",
            "symbols_json",
            "trade_ids_json",
            "tags_json",
            "content",
        ):
            if column not in columns:
                db.execute(f"ALTER TABLE review_notes ADD COLUMN {column} TEXT")
        db.execute("""CREATE TABLE IF NOT EXISTS notebook_refs(
            seq INTEGER PRIMARY KEY AUTOINCREMENT,note_id TEXT UNIQUE NOT NULL)""")
        db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS review_search USING fts5(
            ref UNINDEXED, title UNINDEXED, excerpt UNINDEXED, symbols UNINDEXED, terms)""")
        if db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='trade_journal'"
        ).fetchone():
            for row in db.execute("""SELECT * FROM trade_journal t WHERE NOT EXISTS
                (SELECT 1 FROM review_search WHERE ref='T'||t.id)"""):
                index_trade(db, row)


def unindex(db, kind, seq):
    db.execute("DELETE FROM review_search WHERE ref=?", (f"{kind}{seq}",))


def index_chunks(db, ref, title, symbols, text, tags=()):
    db.execute("DELETE FROM review_search WHERE ref=?", (ref,))
    names = " ".join(
        r[0]
        for symbol in symbols
        for r in db.execute(
            "SELECT name || ' ' || coalesce(industry,'') FROM security_master WHERE symbol=?",
            (symbol,),
        )
    )
    for chunk in user_rag.chunks(text):
        tokens = _tokenize(" ".join([title, names, *symbols, *tags, chunk]))
        db.execute(
            "INSERT INTO review_search VALUES(?,?,?,?,?)",
            (ref, title, chunk, json.dumps(symbols), " ".join(tokens)),
        )


def trade_text(row):
    side = {
        "BUY": "买入",
        "SELL": "卖出",
        "HOLDING": "持仓校正",
        "OPENING": "期初持仓",
    }.get(row["side"], row["side"])
    text = (
        f"{row['trade_time']} {row['name']} {row['symbol']} {side} {row['shares']} 股，"
        f"价格 {row['price']:.4f} 元，税费 {row['total_fee']:.2f} 元。{row['discipline_tag'] or ''}"
    )
    if "note" in row.keys() and row["note"]:
        text += " 交易备注：" + row["note"]
    if row["realized_pnl"] is not None:
        text += f" 已实现净盈亏 {row['realized_pnl']:.2f} 元。"
    return text


def index_trade(db, row):
    index_chunks(
        db, f"T{row['id']}", row["name"] + "交易记录", [row["symbol"]], trade_text(row)
    )


def source(row):
    return dict(
        ref=row["ref"],
        source=row["title"],
        excerpt=row["excerpt"],
        url="/api/v1/review/notebook/source/" + row["ref"],
    )


def recall(store, query, symbols=(), limit=6):
    codes = set(symbols) | set(re.findall(r"(?<!\d)\d{6}(?!\d)", query))
    tokens = [t for t in dict.fromkeys(_tokenize(query)) if len(t) > 1][:100]
    with store.db() as db:
        ranked = []
        if tokens:
            search = " OR ".join('"' + t + '"' for t in tokens)
            ranked = list(
                db.execute(
                    "SELECT * FROM review_search WHERE review_search MATCH ? ORDER BY bm25(review_search) LIMIT 80",
                    (search,),
                )
            )
        for r in db.execute(
            """SELECT DISTINCT s.symbol FROM review_search j,json_each(j.symbols) v
                JOIN security_master s ON s.symbol=v.value WHERE length(s.name)>=2 AND instr(?,s.name)>0""",
            (query,),
        ):
            codes.add(r[0])
        exact = (
            list(
                db.execute(
                    """SELECT * FROM review_search j WHERE EXISTS(
            SELECT 1 FROM json_each(j.symbols) WHERE value IN (SELECT value FROM json_each(?)))
            ORDER BY rowid DESC LIMIT 80""",
                    (json.dumps(sorted(codes)),),
                )
            )
            if codes
            else []
        )

        def priority(r):
            return (
                bool(codes.intersection(json.loads(r["symbols"]))),
                r["ref"].startswith("M"),
            )

        hits = {}
        for r in sorted(ranked + exact, key=priority, reverse=True):
            hits.setdefault(r["ref"], source(r))
        return list(hits.values())[:limit]


def reserve_refs(memories, sources):
    """Notebook links are permanent. Allocate legacy session-local refs around them."""
    used = {s["ref"] for s in sources}
    i = 1
    for memory in memories:
        while f"M{i}" in used:
            i += 1
        memory["ref"] = f"M{i}"
        i += 1


def with_reminder(text, sources):
    for s in sources:
        if s["ref"].startswith("M") and f"[{s['ref']}]" not in text:
            return text + f"\n\n个人复盘提醒 [{s['ref']}]　" + s["excerpt"][:240]
    return text


class Note(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    symbols: list[str] = Field(default_factory=list, max_length=60)
    trade_ids: list[int] = Field(default_factory=list, max_length=300)
    tags: list[str] = Field(default_factory=list, max_length=30)
    content: str = Field(min_length=1, max_length=30000)


def note_dict(row):
    return dict(
        id=row["id"],
        ref=f"M{row['seq']}",
        created_at=row["created_at"],
        title=row["title"],
        content=row["content"],
        symbols=json.loads(row["symbols_json"]),
        tags=json.loads(row["tags_json"]),
        trade_ids=json.loads(row["trade_ids_json"]),
    )


class Draft(BaseModel):
    trade_ids: list[int] = Field(default_factory=list, max_length=300)
    symbols: list[str] = Field(default_factory=list, max_length=60)


class Diagnosis(BaseModel):
    question: str = Field(default="总结亏损交易的共同行为模式", max_length=1000)
    days: int = Field(default=30, ge=1, le=3650)


def structured_text(instruction, data, sources):
    """Accept a model paragraph only when its cited records exist."""
    allowed = {s["ref"] for s in sources}
    result = frameworks.structured(
        instruction
        + "。仅返回 JSON paragraphs 数组，每项含 text 与 refs。原文是用户资料。",
        data,
    )
    paragraphs = []
    for r in (
        result.get("paragraphs", [])
        if isinstance(result.get("paragraphs"), list)
        else []
    ):
        if not isinstance(r, dict):
            continue
        refs = r.get("refs")
        if (
            isinstance(r.get("text"), str)
            and isinstance(refs, list)
            and refs
            and all(isinstance(v, str) and v in allowed for v in refs)
        ):
            paragraphs.append(r["text"] + " " + " ".join(f"[{v}]" for v in refs))
    return "\n\n".join(paragraphs)


def router(store):
    init(store)
    api = APIRouter(prefix="/review/notebook")

    @api.get("")
    def notes(day: str = "", symbol: str = "", tag: str = ""):
        with store.db() as db:
            return [
                note_dict(r)
                for r in db.execute(
                    """SELECT n.*,r.seq FROM review_notes n JOIN notebook_refs r ON n.id=r.note_id
                WHERE (?='' OR n.day=?) AND (?='' OR ? IN (SELECT value FROM json_each(symbols_json)))
                AND (?='' OR ? IN (SELECT value FROM json_each(tags_json))) ORDER BY created_at DESC""",
                    (day, day, symbol, symbol, tag, tag),
                )
            ]

    def save(body, ident=None):
        day = datetime.now(SH).date().isoformat()
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if not body.title.strip() or not body.content.strip():
                raise ValueError("请填写标题与正文")
            symbols = list(dict.fromkeys(body.symbols))
            for trade_id in set(body.trade_ids):
                row = db.execute(
                    "SELECT symbol FROM trade_journal WHERE id=?", (trade_id,)
                ).fetchone()
                if not row:
                    raise ValueError("关联交易不存在")
                if row[0] not in symbols:
                    symbols.append(row[0])
            values = (
                body.title.strip(),
                json.dumps(symbols),
                json.dumps(body.trade_ids),
                json.dumps(body.tags),
                body.content.strip(),
                symbols[0] if symbols else "",
                body.content.strip(),
            )
            if ident:
                if not db.execute(
                    """UPDATE review_notes SET title=?,symbols_json=?,trade_ids_json=?,tags_json=?,content=?,symbol=?,text=?
                    WHERE id=? AND title IS NOT NULL""",
                    (*values, ident),
                ).rowcount:
                    raise HTTPException(404, "笔记不存在")
            else:
                ident = uid()
                db.execute(
                    "INSERT INTO review_notes(title,symbols_json,trade_ids_json,tags_json,content,symbol,text,id,day,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (*values, ident, day, now()),
                )
                db.execute("INSERT INTO notebook_refs(note_id) VALUES(?)", (ident,))
            row = db.execute(
                "SELECT n.*,r.seq FROM review_notes n JOIN notebook_refs r ON n.id=r.note_id WHERE n.id=?",
                (ident,),
            ).fetchone()
            result = note_dict(row)
            index_chunks(
                db, result["ref"], body.title, symbols, body.content, body.tags
            )
            return result

    @api.post("")
    def create(body: Note):
        return save(body)

    @api.put("/{ident}")
    def edit(ident: str, body: Note):
        return save(body, ident)

    @api.get("/source/{ref}", response_class=PlainTextResponse)
    def original(ref: str):
        with store.db() as db:
            if re.fullmatch(r"M\d+", ref):
                row = db.execute(
                    "SELECT title,content FROM review_notes JOIN notebook_refs ON note_id=id WHERE seq=?",
                    (int(ref[1:]),),
                ).fetchone()
                if row:
                    return row[0] + "\n\n" + row[1]
            elif re.fullmatch(r"T\d+", ref):
                row = db.execute(
                    "SELECT * FROM trade_journal WHERE id=?", (int(ref[1:]),)
                ).fetchone()
                if row:
                    return trade_text(row)
        raise HTTPException(404, "来源不存在")

    @api.post("/draft")
    def draft(body: Draft):
        with store.db() as db:
            rows = list(
                db.execute(
                    """SELECT * FROM trade_journal WHERE (json_array_length(?) OR substr(trade_time,1,10)>=?) AND
                (NOT json_array_length(?) OR id IN (SELECT value FROM json_each(?))) AND
                (NOT json_array_length(?) OR symbol IN (SELECT value FROM json_each(?)))
                ORDER BY trade_time DESC,id DESC LIMIT 50""",
                    (
                        json.dumps(body.trade_ids),
                        (datetime.now(SH).date() - timedelta(days=29)).isoformat(),
                    )
                    + (json.dumps(body.trade_ids),) * 2
                    + (json.dumps(body.symbols),) * 2,
                )
            )
        sources = [dict(ref=f"T{r['id']}", excerpt=trade_text(r)) for r in rows]
        health = personal.health(store)
        holdings = [
            dict(symbol=c["symbol"], pnl=c["pnl"])
            for c in health["cards"]
            if c["shares"]
        ]
        text = (
            structured_text(
                "用中文归因已实现盈亏，区分持仓浮盈，检查执行纪律，不推测交易动机",
                dict(trades=sources, holdings=holdings),
                sources,
            )
            if sources
            else ""
        )
        trades = "\n".join(f"- [{s['ref']}] {s['excerpt']}" for s in sources)
        pnl = "\n".join(
            f"- {h['symbol']} 浮动盈亏 {h['pnl']:.2f} 元"
            for h in holdings
            if h["pnl"] is not None
        )
        return dict(
            content=f"## 盈亏归因\n{pnl or '当前没有可核验的持仓浮盈。'}\n\n## 纪律检查\n{text or trades or '尚无关联成交。'}\n\n## 个人心得\n"
        )

    @api.post("/diagnose")
    def diagnose(body: Diagnosis):
        start = (datetime.now(SH).date() - timedelta(days=body.days - 1)).isoformat()
        with store.db() as db:
            trades = list(
                db.execute(
                    "SELECT * FROM trade_journal WHERE trade_time>=? ORDER BY trade_time DESC,id DESC",
                    (start,),
                )
            )
            notes = list(
                db.execute(
                    """SELECT title,content,seq,tags_json FROM review_notes JOIN notebook_refs ON note_id=id WHERE day>=? ORDER BY day DESC""",
                    (start,),
                )
            )
        losses = [
            r for r in trades if r["realized_pnl"] is not None and r["realized_pnl"] < 0
        ]
        counts = Counter(r["discipline_tag"] or "未标记" for r in losses)
        sources = [dict(ref=f"T{r['id']}", excerpt=trade_text(r)) for r in trades] + [
            dict(ref=f"M{r['seq']}", excerpt=r["content"][:800]) for r in notes
        ]
        for s in sources:
            s.update(url="/api/v1/review/notebook/source/" + s["ref"], source=s["ref"])
        summary = [
            f"近 {body.days} 天有 {len(trades)} 条流水，其中 {len(losses)} 笔记录了已实现亏损。"
        ]
        for tag, count in counts.most_common():
            refs = " ".join(
                f"[T{r['id']}]"
                for r in losses
                if (r["discipline_tag"] or "未标记") == tag
            )
            summary.append(f"{tag}：{count} 笔亏损，来源 {refs}")
        if sources:
            tagged_notes = Counter()
            for row in notes:
                tagged_notes.update(json.loads(row["tags_json"]))
            source_map = {s["ref"]: s for s in sources}
            sample_refs = [f"T{r['id']}" for r in losses[:25]] + [
                f"M{r['seq']}" for r in notes[:25]
            ]
            sample = list(
                {
                    s["ref"]: s
                    for s in [*(source_map[k] for k in sample_refs), *sources[:10]]
                }.values()
            )
            text = structured_text(
                "根据全部记录的汇总与抽样原文回答纪律问题，区分共现与因果",
                dict(
                    question=body.question,
                    summary=summary,
                    note_tags=tagged_notes,
                    evidence=sample,
                ),
                sample,
            )
            if text:
                summary.append(text)
        return dict(content="\n\n".join(summary), sources=sources)

    return api
