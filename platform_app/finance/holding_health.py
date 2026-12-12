"""Explainable holding diagnostics and atomic edits of the existing position ledger."""
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from ..store import now, uid
from . import ledger


def diagnose(card, cap, adverse=()):
    hard, soft = [], []
    pct, stop, price = card["position_pct"], card["stop_price"], card["latest_price"]
    cushion = 100 * (price - stop) / price if price and stop else None
    if pct is not None and pct > cap:
        hard.append(f"仓位 {pct:.1%} 超过上限 {cap:.1%}")
    if cushion is not None and round(cushion, 8) < 3:
        hard.append(f"已触及保护价，安全垫 {cushion:.2f}%" if cushion <= 0 else f"距保护价仅 {cushion:.2f}%")
    if card.get("budget_excess",0)>0:
        hard.append(f"含费止损损失超预算 {card['budget_excess']:.2f} 元")
    hard.extend("重大公告："+title for title in adverse)
    trend=card["factors"].get("tech.return_20d")
    vol=card["factors"].get("tech.volatility_20d")
    if trend is not None and trend<=-.10:soft.append(f"近 20 日回调 {trend:.2%}")
    if vol is not None and vol>.025:soft.append(f"日均波动 {vol:.2%}")
    if cushion is None:soft.append("缺少可核验保护价")
    if trend is None or vol is None:soft.append("近 20 日技术观测不完整")
    if pct is None:soft.append("组合估值不完整")
    level="alert" if hard else "watch" if soft else "healthy"
    hint=("先复核公告、仓位上限与剩余止损空间，再确定减仓数量。" if hard else
          "复核支撑位与波动，待风险条件改善再考虑加仓。" if soft else
          "仓位和保护价均在规则范围内，继续跟踪价格与公告。")
    return dict(risk_level=level,trigger_reasons=hard+soft,stop_loss_cushion_pct=cushion,
        action_hint=hint,status={"healthy":"健康持有","watch":"波动留意","alert":"风控警戒"}[level])


class Adjustment(BaseModel):
    id:str|None=None
    symbol:str=Field(pattern=r"^\d{6}$")
    name:str=Field(min_length=1,max_length=100)
    account_name:str=Field(default="个人账户",min_length=1,max_length=80)
    shares:int=Field(strict=True,ge=0,le=1_000_000_000)
    avg_cost:float=Field(gt=0,le=1e9,allow_inf_nan=False)
    updated_at:str=""
    log_review:bool=True


def append_note(db,symbol,text):
    day=datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
    db.execute("INSERT INTO review_notes(id,day,symbol,text,created_at) VALUES(?,?,?,?,?)",(uid(),day,symbol,text,now()))


def router(store):
    from . import personal
    api=APIRouter(prefix="/api/v1/assets")
    with store.db() as db:
        db.execute("CREATE TABLE IF NOT EXISTS review_notes(id TEXT PRIMARY KEY,day TEXT,symbol TEXT,text TEXT,created_at TEXT)")
    def apply(db,a):
        prior=db.execute("SELECT * FROM user_positions WHERE account_name=? AND symbol=?",(a.account_name,a.symbol)).fetchone()
        if prior and (prior["id"]!=a.id or prior["updated_at"]!=a.updated_at) or a.id and not prior:
            raise HTTPException(409,"账本已更新，请重新体检后调整")
        if not prior and not a.shares:raise ValueError("新增持仓股数须大于零")
        if not a.shares:db.execute("DELETE FROM user_positions WHERE id=?",(a.id,))
        elif prior:db.execute("UPDATE user_positions SET shares=?,avg_cost=?,updated_at=? WHERE id=?",(a.shares,a.avg_cost,now(),a.id))
        else:db.execute("INSERT INTO user_positions VALUES(?,?,?,?,?,?,?)",(uid(),a.account_name,a.symbol,a.name,a.shares,a.avg_cost,now()))
        return prior
    @api.post("/adjust/preview")
    def preview(a:Adjustment):
        # Overlay on a copy. No financial record or checkpoint is created.
        state=personal.snapshot(store)
        positions=state["positions"]
        if a.id and not any(r["id"]==a.id and r["updated_at"]==a.updated_at for r in positions):
            raise HTTPException(409,"账本已更新，请重新体检后调整")
        if not a.id and any(r["account_name"]==a.account_name and r["symbol"]==a.symbol for r in positions):
            raise HTTPException(409,"该账户已有此持仓，请选择原记录")
        state["positions"]=[r for r in positions if r["id"]!=a.id]
        if a.shares:state["positions"].append(a.model_dump())
        return personal.health(store,state)
    @api.post("/adjust/confirm")
    def confirm(a:Adjustment):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            prior=apply(db,a)
            ledger.checkpoint(db,a.symbol)
            if a.log_review:
                append_note(db,a.symbol,f"{a.name} 持仓校正：{prior['shares'] if prior else 0} → {a.shares} 股，成本 {a.avg_cost:.2f} 元")
        return {"saved":True}
    @api.post("/health/note/{symbol}")
    def note(symbol:str):
        h=personal.health(store)
        card=next((v for v in h["cards"] if v["symbol"]==symbol and v["shares"]),None)
        if not card:raise HTTPException(404,"持仓不存在")
        with store.db() as db:append_note(db,symbol,card["name"]+" · "+card["status"]+" · "+card["action_hint"])
        return {"ok":True}
    return api
