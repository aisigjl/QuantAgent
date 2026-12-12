"""Review receipts linked one-to-one to the real ledger's accounting events."""
import csv
import hashlib
import io
import json
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator

from ..store import uid
from . import ledger
from .market import Symbol
from .multi_asset import metadata

SH = ZoneInfo("Asia/Shanghai")
DEFAULT_RATE = Decimal("0.0005")
CENT = Decimal(".01")


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def local_minute(value=None):
    value = value or datetime.now(SH)
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if value.tzinfo:
        value = value.astimezone(SH).replace(tzinfo=None)
    if value.replace(second=0,microsecond=0) > datetime.now(SH).replace(tzinfo=None,second=0,microsecond=0):
        raise ValueError("成交时间不可晚于当前时间")
    return value.isoformat(sep=" ", timespec="minutes")


class Discipline(BaseModel):
    discipline_tag: str = Field(min_length=1,max_length=80)
    note: str = Field(default="",max_length=1500)


class Fill(BaseModel):
    symbol: Symbol
    account_name: str | None = Field(default=None,min_length=1,max_length=80)
    note: str = Field(default="",max_length=1500)
    side: Literal["BUY", "SELL"]
    shares: int = Field(strict=True,gt=0,le=1_000_000_000)
    price: Decimal = Field(gt=0,le=1_000_000,decimal_places=4)
    trade_time: str = Field(default_factory=local_minute)
    commission_rate: Decimal = Field(default=DEFAULT_RATE,ge=0,le=1,decimal_places=8)
    stamp_duty_rate: Decimal | None = Field(default=None,ge=0,le=1,decimal_places=8)
    discipline_tag: str = Field(default="按计划执行",max_length=80)
    sync_ledger: bool = True
    client_request_id: str | None = Field(default=None,max_length=160)

    @field_validator("trade_time")
    @classmethod
    def valid_time(cls, value):
        return local_minute(value)


def init(db):
    migrated=db.execute("SELECT 1 FROM sqlite_master WHERE name='ledger_allocations'").fetchone()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS trade_journal(
            id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE,
            symbol TEXT NOT NULL,name TEXT NOT NULL,side TEXT NOT NULL,
            shares INTEGER NOT NULL,price REAL NOT NULL,trade_time TEXT NOT NULL,
            commission_rate REAL,stamp_duty_rate REAL,total_fee REAL NOT NULL,
            discipline_tag TEXT NOT NULL,sync_ledger INTEGER NOT NULL,
            realized_pnl REAL,avg_cost REAL,cash_delta REAL NOT NULL,
            client_request_id TEXT UNIQUE,request_hash TEXT);
        CREATE TABLE IF NOT EXISTS ledger_allocations(event_id TEXT, account_name TEXT, shares INTEGER,avg_cost REAL,PRIMARY KEY(event_id,account_name));
        CREATE INDEX IF NOT EXISTS journal_by_time ON trade_journal(trade_time,id);
        CREATE INDEX IF NOT EXISTS journal_by_symbol ON trade_journal(symbol,sync_ledger);
        CREATE TABLE IF NOT EXISTS ledger_event_clock(event_id TEXT PRIMARY KEY, stamp TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS stamp_real_event AFTER INSERT ON ledger_events
        WHEN NEW.ledger_id='real_synced' BEGIN
          INSERT INTO ledger_event_clock VALUES(NEW.id, NEW.day || ' ' || strftime('%H:%M','now','+8 hours'));
        END;
    """)
    columns={r[1] for r in db.execute("PRAGMA table_info(trade_journal)")}
    for field in ("account_name","note"):
        if field not in columns:
            db.execute(f"ALTER TABLE trade_journal ADD COLUMN {field} TEXT DEFAULT '' NOT NULL")
    # Earlier aggregate checkpoints omitted account names. Mark the verified current
    # split once before accepting a new fill that could otherwise merge broker accounts.
    if not migrated and db.execute("SELECT 1 FROM manual_ledgers WHERE id=?",(ledger.REAL,)).fetchone():
        for (symbol,) in db.execute("SELECT symbol FROM user_positions GROUP BY symbol HAVING count(*)>1 OR min(account_name)!='个人账户'").fetchall():
            ledger.checkpoint(db,symbol)


def snapshot_values(db, symbol, account):
    row=db.execute("SELECT coalesce(sum(total_fee),0),coalesce(sum(realized_pnl),0) FROM trade_journal WHERE symbol=? AND sync_ledger=1 AND coalesce(nullif(account_name,''),'个人账户')=?",(symbol,account)).fetchone()
    return dict(total_fee=round(row[0],2),realized_pnl=round(row[1],2))


def receipt(db, ident):
    r=dict(db.execute("SELECT * FROM trade_journal WHERE id=?",(ident,)).fetchone())
    return {**r,"ref":"T"+str(ident)}


def index_row(db,ident):
    # During first-time migration, notebook initialization backfills these receipts.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='review_search'").fetchone():
        return
    from .review_rag import index_trade
    index_trade(db,receipt(db,ident))


def capture(db, event_id, stamp=None, commission=None, duty=None):
    """Capture a fill or a position checkpoint once; no balance is changed."""
    row=db.execute("SELECT e.*,coalesce(s.name,e.symbol) AS name,coalesce(c.stamp,e.day||' 00:00') AS stamp FROM ledger_events e LEFT JOIN security_master s ON s.symbol=e.symbol LEFT JOIN ledger_event_clock c ON c.event_id=e.id WHERE e.id=?",(event_id,)).fetchone()
    if row["ledger_id"]!=ledger.REAL or row["kind"] not in ("BUY","SELL","HOLDING"):
        return None
    fee=Decimal(str(row["fee"] or 0))
    gross=money(Decimal(str(row["price"]))*row["shares"])
    delta={"BUY":-gross-fee,"SELL":gross-fee,"HOLDING":Decimal(0)}[row["kind"]]
    if stamp:
        db.execute("INSERT OR REPLACE INTO ledger_event_clock VALUES(?,?)",(event_id,stamp))
    cursor=db.execute("""INSERT OR IGNORE INTO trade_journal(
      event_id,symbol,name,side,shares,price,trade_time,commission_rate,stamp_duty_rate,total_fee,
      discipline_tag,sync_ledger,cash_delta,avg_cost)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
      (event_id,row["symbol"],row["name"],row["kind"],row["shares"],row["price"],stamp or row["stamp"],
       commission,duty,float(fee),row["reason_tag"] or ("持仓校正" if row["kind"]=="HOLDING" else "未标注"),
       float(delta),row["price"] if row["kind"]=="HOLDING" else None))
    if cursor.rowcount:
        accounts=db.execute("SELECT account_name FROM user_positions WHERE symbol=? ORDER BY account_name",(row["symbol"],)).fetchall()
        account=accounts[0][0] if len(accounts)==1 else ""
        db.execute("UPDATE trade_journal SET account_name=?,note=? WHERE id=?",(account,row["note"] or "",cursor.lastrowid))
        index_row(db,cursor.lastrowid)
        return cursor.lastrowid
    return None


def sync_basis(db,view):
    for event in view["trades"]:
        if "basis_after" not in event:
            continue
        row=db.execute("""UPDATE trade_journal SET realized_pnl=?,avg_cost=? WHERE event_id=?
                      AND (realized_pnl IS NOT ? OR avg_cost IS NOT ?) RETURNING id""",
                       (event["realized_pnl"],event["basis_after"],event["id"],event["realized_pnl"],event["basis_after"])).fetchone()
        if row:index_row(db,row[0])


def quote(db, fill):
    stock=db.execute("SELECT name FROM security_master WHERE symbol=?",(fill.symbol,)).fetchone()
    if not stock:raise ValueError("证券字典中找不到此标的")
    accounts=[r[0] for r in db.execute("SELECT account_name FROM user_positions WHERE symbol=?",(fill.symbol,))]
    if fill.sync_ledger and len(accounts)>1 and not fill.account_name:
        raise ValueError("此股分属多个账户，请选择成交账户")
    account=fill.account_name or (accounts[0] if len(accounts)==1 else "个人账户")
    duty=fill.stamp_duty_rate
    if duty is None:
        is_etf="ETF" in stock[0].upper() or metadata(fill.symbol)["market"]=="CN_ETF"
        duty=DEFAULT_RATE if fill.side=="SELL" and not is_etf else Decimal(0)
    gross=money(fill.price*fill.shares)
    total_fee=money(fill.price*fill.shares*(fill.commission_rate+duty))
    return dict(account_name=account,note=fill.note,symbol=fill.symbol,name=stock[0],side=fill.side,price=float(fill.price),
        shares=fill.shares,trade_time=fill.trade_time,commission_rate=float(fill.commission_rate),
        stamp_duty_rate=float(duty),total_fee=float(total_fee),discipline_tag=fill.discipline_tag,
        sync_ledger=fill.sync_ledger,cash_delta=float((-gross if fill.side=="BUY" else gross)-total_fee))


def update_offbook(db,symbol,account):
    # Keep diary-only inventory independent. Sales without observed basis remain unpriced.
    qty=0
    basis=Decimal(0)
    for row in db.execute("SELECT * FROM trade_journal WHERE symbol=? AND account_name=? AND sync_ledger=0 ORDER BY trade_time,id",(symbol,account)).fetchall():
        count=row["shares"]
        gross=Decimal(str(row["cash_delta"]))
        pnl=None
        if row["side"]=="BUY":
            basis-=gross
            qty+=count
        else:
            if qty>=count:
                sold=basis*count/qty
                pnl=float(money(gross-sold))
                basis-=sold
            else:
                basis=Decimal(0)
            qty=max(0,qty-count)
        avg=float(basis/qty) if qty else 0
        if row["avg_cost"]!=avg or row["realized_pnl"]!=pnl:
            db.execute("UPDATE trade_journal SET avg_cost=?,realized_pnl=? WHERE id=?",(avg,pnl,row["id"]))
            index_row(db,row["id"])


def write(db,fill,*,defer_projection=False):
    signature=hashlib.sha256(fill.model_dump_json(exclude={"client_request_id"}).encode()).hexdigest()
    if fill.client_request_id:
        old=db.execute("SELECT id,request_hash FROM trade_journal WHERE client_request_id=?",(fill.client_request_id,)).fetchone()
        if old:
            if old[1]!=signature:raise HTTPException(409,"同一请求编号已对应其他成交")
            return receipt(db,old[0]),False
    row=quote(db,fill)
    event_id=uid() if fill.sync_ledger else None
    if event_id:
        db.execute("""INSERT INTO ledger_events(id,ledger_id,day,kind,symbol,shares,price,fee,reason_tag)
                  VALUES(?,?,?,?,?,?,?,?,?)""",(event_id,ledger.REAL,fill.trade_time[:10],fill.side,fill.symbol,
                  fill.shares,row["price"],row["total_fee"],fill.discipline_tag))
        db.execute("UPDATE ledger_event_clock SET stamp=? WHERE event_id=?",(fill.trade_time,event_id))
    keys=list(row)
    cursor=db.execute("INSERT INTO trade_journal(event_id,client_request_id,request_hash,"+
        ",".join(keys)+") VALUES("+",".join("?" for _ in range(len(keys)+3))+")",
        (event_id,fill.client_request_id,signature,*row.values()))
    ident=cursor.lastrowid
    if not defer_projection:
        if event_id:ledger.project(db,ledger.REAL)
        else:update_offbook(db,fill.symbol,row["account_name"])
    index_row(db,ident)
    return receipt(db,ident),True


CSV_COLUMNS={"证券代码":"symbol","股票代码":"symbol","成交方向":"side","买卖方向":"side",
             "成交股数":"shares","成交数量":"shares","成交价":"price","成交价格":"price","成交时间":"trade_time",
             "交易时间":"trade_time","佣金率":"commission_rate","印花税率":"stamp_duty_rate","纪律标签":"discipline_tag",
             "账户":"account_name","券商账户":"account_name","备注":"note","成交编号":"client_request_id"}
def parse_csv(data,sync):
    try:text=data.decode("utf-8-sig")
    except UnicodeDecodeError:text=data.decode("gb18030")
    reader=csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:raise ValueError("交割单缺少表头")
    reader.fieldnames=[CSV_COLUMNS.get(k.strip(),k.strip()) for k in reader.fieldnames]
    if not {"symbol","side","shares","price","trade_time"}<=set(reader.fieldnames):
        raise ValueError("CSV 需包含证券代码、买卖方向、成交股数、成交价、成交时间")
    result=[]
    occurrences={}
    for i,raw in enumerate(reader,2):
        try:
            r={k:v.strip() for k,v in raw.items() if k and v and v.strip()}
            r["side"]={"买入":"BUY","卖出":"SELL"}.get(r["side"],r["side"].upper())
            r["shares"]=int(r["shares"])
            r["sync_ledger"]=sync
            item=Fill.model_validate(r)
            fingerprint=hashlib.sha256(item.model_dump_json(exclude={"client_request_id"}).encode()).hexdigest()
            occurrences[fingerprint]=occurrences.get(fingerprint,0)+1
            item.client_request_id="csv:"+(item.client_request_id or fingerprint+":"+str(occurrences[fingerprint]))
            result.append(item)
        except (KeyError,ValueError) as e:raise ValueError(f"CSV 第 {i} 行无效：{e}") from e
    if not 1<=len(result)<=5000:raise ValueError("请上传 1 至 5,000 笔成交")
    return sorted(result,key=lambda f:f.trade_time)


def router(store):
    api=APIRouter(prefix="/review/trades")

    @api.get("")
    def trades():
        with store.db() as db:
            return [{**dict(r),"ref":f"T{r['id']}"} for r in db.execute("SELECT *,round(sum(total_fee) OVER (PARTITION BY symbol,account_name,sync_ledger ORDER BY trade_time,id),2) AS cumulative_fee FROM trade_journal ORDER BY trade_time DESC,id DESC")]

    @api.post("/preview")
    def preview(body:Fill):
        with store.db() as db:
            return quote(db,body)

    @api.post("")
    def create(body:Fill):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            return write(db,body)[0]

    @api.patch("/{ident}")
    def amend_discipline(ident:int,body:Discipline):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            item=db.execute("SELECT event_id FROM trade_journal WHERE id=?",(ident,)).fetchone()
            if not item:raise HTTPException(404,"成交记录不存在")
            db.execute("UPDATE trade_journal SET discipline_tag=?,note=? WHERE id=?",(body.discipline_tag,body.note,ident))
            if item[0]:db.execute("UPDATE ledger_events SET reason_tag=?,note=? WHERE id=?",(body.discipline_tag,body.note,item[0]))
            index_row(db,ident)
            return receipt(db,ident)

    @api.post("/import-account")
    def import_account():
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            # Some imported historical databases contain a snapshot before the first
            # checkpoint. Record that opening position once, without transferring cash.
            for (symbol,) in db.execute("SELECT DISTINCT symbol FROM user_positions").fetchall():
                if not db.execute("SELECT 1 FROM ledger_events WHERE ledger_id=? AND symbol=?",(ledger.REAL,symbol)).fetchone():
                    ledger.checkpoint(db,symbol)
            events=db.execute("SELECT id FROM ledger_events WHERE ledger_id=? AND kind IN ('HOLDING','BUY','SELL') ORDER BY day,rowid",(ledger.REAL,)).fetchall()
            count=sum(capture(db,e[0]) is not None for e in events)
            sync_basis(db,ledger.details(db,ledger.REAL))
            return {"imported":count,"skipped":len(events)-count}

    @api.post("/import-csv")
    def import_csv(file:UploadFile=File(...),sync_ledger:bool=Form(True)):
        raw=file.file.read(2_000_001)
        if len(raw)>2_000_000:raise ValueError("CSV 超过 2 MB")
        rows=parse_csv(raw,sync_ledger)
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            count=0
            changed=set()
            for fill in rows:
                entry,created=write(db,fill,defer_projection=True)
                if created:
                    count+=1
                    changed.add((fill.symbol,entry["account_name"]))
            if changed and sync_ledger:
                ledger.project(db,ledger.REAL)
            elif changed:
                for symbol,account in changed:update_offbook(db,symbol,account)
        return {"imported":count,"skipped":len(rows)-count}

    return api
