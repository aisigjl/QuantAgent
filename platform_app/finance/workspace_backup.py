import hashlib,json,sqlite3
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from ..store import now
from .rules import Account

TABLES=("watchlist_groups","watchlist_items","user_positions","user_risk_profile","research_accounts","custom_factors","user_skills","paper_portfolios","paper_positions","paper_orders","paper_nav_history","trade_journals")


PACK_TABLES=("manual_ledgers","ledger_events","ledger_marks","rebalance_plans","rebalance_items")


def checksum(payload):
    def normalize(v):
        if isinstance(v,float) and v.is_integer():return int(v)
        if isinstance(v,list):return [normalize(x) for x in v]
        if isinstance(v,dict):return {k:normalize(x) for k,x in v.items()}
        return v
    return hashlib.sha256(json.dumps(normalize(payload),sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def export(store):
    with store.db() as db:
        db.execute("BEGIN")
        tables={t:[dict(r) for r in db.execute(f"SELECT * FROM {t}")] for t in TABLES+PACK_TABLES}
        # Versioned account bodies live in objects alongside credentials and connections.
        tables["account_versions"]=[{"id":r["id"],"version":r["version"],"account":Account.model_validate(json.loads(r["body"])["account"]).model_dump()}
                                    for r in db.execute("SELECT * FROM objects WHERE kind='accounts' ORDER BY id,version")]
    body=dict(version=1,created_at=now(),tables=tables)
    return {**body,"checksum":checksum(body)}


def restore(store,archive,preview=False):
    if not isinstance(archive,dict):raise ValueError("备份须为 JSON 对象")
    body={k:v for k,v in archive.items() if k!="checksum"}
    if body.get("version")!=1 or set(body)!={"version","created_at","tables"} or checksum(body)!=archive.get("checksum"):
        raise ValueError("备份版本或校验和无效")
    tables=body["tables"]
    if not isinstance(tables,dict) or set(tables) not in (set(TABLES)|{"account_versions"},set(TABLES+PACK_TABLES)|{"account_versions"}):raise ValueError("备份表结构不完整")
    counts={}
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        for t in TABLES+PACK_TABLES:
            if t not in tables:continue
            columns=[r["name"] for r in db.execute(f"PRAGMA table_info({t})")]
            rows=tables[t]
            if not isinstance(rows,list) or not all(isinstance(r,dict) and set(r)==set(columns) for r in rows):raise ValueError(t+" 字段不匹配")
            defaults_restored=0
            if t=="user_risk_profile":
                # A fresh installation already contains the factory profile. Preserve edited profiles.
                for r in rows:
                    current=db.execute("SELECT * FROM user_risk_profile WHERE id=?",(r["id"],)).fetchone()
                    if current and (current["total_cash"],current["max_single_trade_risk"],current["max_single_position_pct"])==(100000,1000,.25) and (r["total_cash"],r["max_single_trade_risk"],r["max_single_position_pct"])!=(100000,1000,.25):
                        db.execute("UPDATE user_risk_profile SET total_cash=?,max_single_trade_risk=?,max_single_position_pct=?,updated_at=? WHERE id=?",
                                   (r["total_cash"],r["max_single_trade_risk"],r["max_single_position_pct"],r["updated_at"],r["id"]))
                        defaults_restored+=1
            try:
                cursor=db.executemany(f"INSERT INTO {t} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) ON CONFLICT DO NOTHING",
                                      [tuple(r[k] for k in columns) for r in rows])
            except (sqlite3.Error,TypeError) as exc:raise ValueError(t+" 行数据无效") from exc
            counts[t]=cursor.rowcount+defaults_restored
        n=0
        for r in tables["account_versions"]:
            if not isinstance(r,dict) or set(r)!={"id","version","account"} or not isinstance(r["id"],str) or type(r["version"])!=int or r["version"]<1:raise ValueError("账户版本无效")
            value={**r,"account":Account.model_validate(r["account"]).model_dump(),"updated_at":body["created_at"]}
            n+=db.execute("INSERT INTO objects VALUES('accounts',?,?,?) ON CONFLICT DO NOTHING",(r["id"],r["version"],json.dumps(value))).rowcount
        counts["account_versions"]=n
        if preview:db.rollback()
    return dict(mode="merge",preview=preview,inserted=counts,total=sum(counts.values()),checksum=archive["checksum"])


def router(store):
    api=APIRouter(prefix="/api/v1/finance/workspace")
    @api.get("/backup")
    def backup():return JSONResponse(export(store),headers={"Content-Disposition":'attachment; filename="TradeAI-workspace.json"'})
    @api.post("/restore")
    def load(body:dict):
        if body.get("mode","merge")!="merge":raise ValueError("仅支持合并恢复")
        return restore(store,body.get("backup",body),body.get("preview",False))
    return api
