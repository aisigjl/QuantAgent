"""Local signed relationship graph; event paths are frozen when the contract is recorded."""

from collections import defaultdict
from datetime import date
from hashlib import sha256
import json
from typing import Literal
from fastapi import APIRouter, Query
from pydantic import Field
from ..store import now
from .rules import StrictModel

# Industry memberships and comparable issuers. Signs and weights are scenario assumptions.
SECTORS = {
    "银行": "000001:平安银行 600036:招商银行 601398:工商银行 601288:农业银行 601939:建设银行 601988:中国银行",
    "白酒": "600519:贵州茅台 000858:五粮液 000568:泸州老窖 600809:山西汾酒",
    "锂电": "300750:宁德时代 002594:比亚迪 300014:亿纬锂能 002466:天齐锂业 002460:赣锋锂业",
    "半导体": "688981:中芯国际 688012:中微公司 002371:北方华创 603501:豪威集团",
    "消费电子": "002475:立讯精密 002241:歌尔股份 000725:京东方Ａ 300433:蓝思科技",
    "医药": "600276:恒瑞医药 000538:云南白药 600436:片仔癀 000963:华东医药",
}
NAMES = {
    pair.split(":")[0]: pair.split(":")[1]
    for group in SECTORS.values()
    for pair in group.split()
}


class Edge(StrictModel):
    source_entity: str = Field(min_length=1, max_length=80)
    target_entity: str = Field(min_length=1, max_length=80)
    relation_type: Literal[
        "upstream", "downstream", "competitor", "same_sector", "policy_exposed"
    ]
    transmission_sign: Literal[-1, 1] = 1
    weight: float = Field(0.6, ge=0.2, le=1)
    evidence_note: str = Field(min_length=1, max_length=500)


class Event(StrictModel):
    text: str = Field("", max_length=5000)
    event_id: str | None = None
    publish_date: date | None = None
    as_of_date: date | None = None
    primary_entities: list[str] = Field(default_factory=list, max_length=20)
    event_polarity: float | None = Field(None, ge=-1, le=1)
    event_magnitude: float = Field(0.7, ge=0, le=1)
    half_life_days: int = Field(5, ge=1, le=252)


def edge_id(a, b, kind):
    return sha256(f"{a}|{b}|{kind}".encode()).hexdigest()[:20]


def save_edge(db, e):
    key = edge_id(e.source_entity, e.target_entity, e.relation_type)
    if e.source_entity == e.target_entity:
        raise ValueError("关系边不能指向自身")
    db.execute(
        "INSERT OR REPLACE INTO company_graph_edges VALUES(?,?,?,?,?,?,?,?)",
        (key, *e.model_dump().values(), now()),
    )
    return key


def init(store):
    with store.db() as db:
        db.executescript(
            """CREATE TABLE IF NOT EXISTS company_graph_edges(edge_id TEXT PRIMARY KEY,source_entity TEXT,target_entity TEXT,relation_type TEXT,transmission_sign INTEGER,weight REAL,evidence_note TEXT,updated_at TEXT);
        CREATE TABLE IF NOT EXISTS graph_events(id TEXT PRIMARY KEY,publish_date TEXT,contract TEXT,paths TEXT);"""
        )
        if db.execute("SELECT count(*) FROM company_graph_edges").fetchone()[0]:
            return
        for sector, group in SECTORS.items():
            symbols = [x.split(":")[0] for x in group.split()]
            for s in symbols:
                save_edge(
                    db,
                    Edge(
                        source_entity=sector,
                        target_entity=s,
                        relation_type="same_sector",
                        evidence_note=f"{NAMES[s]}主营业务所属板块：{sector}。权重为研究假设。",
                    ),
                )
            for a, b in zip(symbols, symbols[1:]):
                save_edge(
                    db,
                    Edge(
                        source_entity=a,
                        target_entity=b,
                        relation_type="same_sector",
                        weight=0.4,
                        evidence_note=f"{NAMES[a]}、{NAMES[b]}的{sector}业务具有行业共同敞口。",
                    ),
                )
        for a, b, kind, sign in [
            ("货币政策", "银行", "policy_exposed", 1),
            ("集采政策", "医药", "policy_exposed", -1),
            ("新能源汽车政策", "锂电", "policy_exposed", 1),
            ("300750", "300014", "competitor", -1),
            ("002371", "688981", "downstream", 1),
            ("300750", "002460", "upstream", 1),
        ]:
            save_edge(
                db,
                Edge(
                    source_entity=a,
                    target_entity=b,
                    relation_type=kind,
                    transmission_sign=sign,
                    evidence_note="按主营业务与政策适用行业建模；方向和权重为情景参数。",
                ),
            )


def normalize(entity):
    return next((s for s, n in NAMES.items() if entity == n), entity)


def paths(db, entities, depth):
    adjacency = defaultdict(list)
    for r in db.execute("SELECT * FROM company_graph_edges ORDER BY edge_id"):
        adjacency[r["source_entity"]].append(dict(r))
    frontier = [
        dict(nodes=[normalize(s)], edges=[], multiplier=1.0)
        for s in dict.fromkeys(entities)
    ]
    result = list(frontier)
    for hop in range(depth):
        following = []
        for p in frontier:
            for e in adjacency[p["nodes"][-1]]:
                t = e["target_entity"]
                if t not in p["nodes"]:
                    following.append(
                        dict(
                            nodes=[*p["nodes"], t],
                            edges=[*p["edges"], e],
                            multiplier=p["multiplier"]
                            * e["weight"]
                            * e["transmission_sign"]
                            * (0.5 if hop else 1),
                        )
                    )
        result.extend(following)
        frontier = following
    return result


def calendar(db):
    from .quant import load_sample

    return sorted(
        set(load_sample()["calendar"])
        | {
            r[0]
            for r in db.execute("SELECT DISTINCT trade_date FROM market_bars_daily")
        }
    )


def propagate(db, body, persist=True):
    text = body.text
    stamp = body.publish_date
    given = body.primary_entities
    polarity = body.event_polarity
    if body.event_id:
        saved = db.execute(
            "SELECT contract,paths FROM graph_events WHERE id=?", (body.event_id,)
        ).fetchone()
        if saved:
            contract = json.loads(saved[0])
            trace = json.loads(saved[1])
            return summarize(db, contract, trace, str(body.as_of_date or date.today()))
    if body.event_id and not text:
        row = db.execute(
            "SELECT * FROM event_ingests WHERE id=?", (body.event_id,)
        ).fetchone()
        if not row:
            raise KeyError("事件不存在")
        if not row["published_at_verified"] or not row["published_at"]:
            raise ValueError("事件缺少可核验发布日期")
        text = row["title"] + " " + row["summary"]
        stamp = date.fromisoformat(row["published_at"][:10])
        given = json.loads(row["related_symbols_json"])
        polarity = row["sentiment_score"]
    if not text.strip():
        raise ValueError("请输入事件文本")
    stamp = str(stamp or date.today())
    known = (
        set(NAMES)
        | set(NAMES.values())
        | set(SECTORS)
        | {
            r[0]
            for r in db.execute(
                "SELECT DISTINCT source_entity FROM company_graph_edges"
            )
        }
    )
    entities = list(
        dict.fromkeys(
            normalize(x) for x in (given or sorted(k for k in known if k in text))
        )
    )
    if not entities:
        raise ValueError("文本没有匹配到本地图谱实体")
    if polarity is None:
        pos = sum(w in text for w in ("增长", "利好", "提升", "扩产", "降准", "改善"))
        neg = sum(w in text for w in ("下降", "下滑", "亏损", "处罚", "下跌", "收紧"))
        polarity = (pos - neg) / max(1, pos + neg)
    contract = dict(
        text=text,
        publish_date=stamp,
        primary_entities=entities,
        event_polarity=polarity,
        event_magnitude=body.event_magnitude,
        half_life_days=body.half_life_days,
    )
    key = (
        body.event_id
        or sha256(
            json.dumps(contract, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:24]
    )
    contract["event_id"] = key
    trace = paths(db, entities, 2)
    if persist:
        db.execute(
            "INSERT OR IGNORE INTO graph_events VALUES(?,?,?,?)",
            (key, stamp, json.dumps(contract), json.dumps(trace)),
        )
    return summarize(db, contract, trace, str(body.as_of_date or date.today()))


def summarize(db, c, trace, day):
    age = sum(c["publish_date"] < d <= day for d in calendar(db))
    base = (
        c["event_polarity"] * c["event_magnitude"] * 0.5 ** (age / c["half_life_days"])
    )
    weights = defaultdict(float)
    output = []
    if c["publish_date"] <= day:
        for p in trace:
            score = base * p["multiplier"]
            output.append({**p, "score": score})
            if p["nodes"][-1].isdigit():
                weights[p["nodes"][-1]] += score
    return dict(
        names={s: NAMES.get(s, s) for s in weights},
        event=c,
        paths=output,
        scores=dict(weights),
        as_of_date=day,
    )


def align(store, data):
    from bisect import bisect_right

    with store.db() as db:
        rows = db.execute(
            "SELECT publish_date,contract,paths FROM graph_events ORDER BY publish_date"
        ).fetchall()
        days = sorted(set(calendar(db)) | set(data["calendar"]))
    events = defaultdict(list)
    for published, contract, trace in rows:
        c = json.loads(contract)
        for p in json.loads(trace):
            events[p["nodes"][-1]].append(
                (
                    published,
                    c["half_life_days"],
                    c["event_polarity"] * c["event_magnitude"] * p["multiplier"],
                )
            )
    from .sentiment import historical_many
    for s, m in data["markets"].items():
        tones=historical_many(store,s,[b["date"]+"T15:00:00+08:00" for b in m["bars"]])
        for b in m["bars"]:
            day = b["date"]
            b["news_sentiment_score"] = tones[day+"T15:00:00+08:00"]
            b["news_driven_score"] = b["news_sentiment_score"] + sum(
                v * 0.5 ** ((bisect_right(days, day) - bisect_right(days, t)) / h)
                for t, h, v in events[s]
                if t <= day
            )


def router(store):
    init(store)
    from .market import init as init_market

    init_market(store)
    seed_disclosure(store)
    api = APIRouter(prefix="/knowledge-graph")

    @api.get("/subgraph")
    def graph(entity: str, depth: int = Query(2, ge=1, le=2)):
        with store.db() as db:
            trace = paths(db, [entity], depth)
        nodes = sorted({n for p in trace for n in p["nodes"]})
        return dict(
            nodes=[dict(id=n, name=NAMES.get(n, n)) for n in nodes],
            edges=list({e["edge_id"]: e for p in trace for e in p["edges"]}.values()),
        )

    @api.post("/edges")
    def update(e: Edge):
        with store.db() as db:
            return {"edge_id": save_edge(db, e)}

    @api.post("/propagate")
    def calc(body: Event):
        with store.db() as db:
            return propagate(db, body)

    return api


def seed_disclosure(store):
    from .quant import load_sample

    sample = load_sample()
    event = sample["event"]
    stamp = event["available_at"]
    day = next(d for d in sample["calendar"] if d + "T15:00:00+08:00" >= stamp)
    change = event["current_revenue"] / event["previous_revenue"] - 1
    with store.db() as db:
        if not db.execute(
            "SELECT 1 FROM graph_events WHERE id=?", (event["id"],)
        ).fetchone():
            propagate(
                db,
                Event(
                    event_id=event["id"],
                    text=event["title"],
                    primary_entities=[event["origin"]],
                    publish_date=day,
                    event_polarity=1 if change > 0 else -1,
                    event_magnitude=abs(change),
                ),
            )
