"""Private holdings, preview-only imports and point-in-time portfolio diagnostics."""

from datetime import date,timedelta
import base64, csv, io, json
from decimal import ROUND_CEILING
from urllib.parse import urlsplit
from fastapi import APIRouter, UploadFile, File, Request
from fastapi.responses import Response, JSONResponse
from pydantic import Field, ValidationError
from PIL import Image, UnidentifiedImageError
from ..store import now, uid
from ..model import complete
from . import ledger
from .quant import load_sample
from .news_factors import trace_event
from .factors import point_in_time_technicals
from .rules import StrictModel, D, fees, instrument, RiskPolicy

DISCLAIMER = "基于历史数据与规则计算，不构成投资建议"


class Holding(StrictModel):
    id: str | None = None
    account_name: str = Field(default="个人账户", min_length=1, max_length=80)
    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=100)
    shares: int = Field(gt=0, le=1000000000)
    avg_cost: float = Field(gt=0, le=1000000000)
    trade_time: str | None = None
    commission_rate: float = Field(default=.0005,ge=0,le=1)
    stamp_duty_rate: float = Field(default=0,ge=0,le=1)


class Profile(StrictModel):
    total_cash: float = Field(default=100000, ge=0, le=1e12)
    max_single_trade_risk: float = Field(default=1000, gt=0, le=1e10)
    max_single_position_pct: float = Field(default=0.25, gt=0, le=1)


class Watch(StrictModel):
    id: str | None = None
    group_id: str | None = None
    symbol: str | None = Field(default=None, pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=500)


def init(store):
    with store.db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS watchlist_groups(id TEXT PRIMARY KEY,name TEXT NOT NULL,sort_order INTEGER,created_at TEXT);
        CREATE TABLE IF NOT EXISTS watchlist_items(id TEXT PRIMARY KEY,group_id TEXT,symbol TEXT,name TEXT,note TEXT,created_at TEXT,UNIQUE(group_id,symbol));
        CREATE TABLE IF NOT EXISTS user_positions(id TEXT PRIMARY KEY,account_name TEXT,symbol TEXT,name TEXT,shares INTEGER,avg_cost REAL,updated_at TEXT,UNIQUE(account_name,symbol));
        CREATE TABLE IF NOT EXISTS user_risk_profile(id INTEGER PRIMARY KEY,total_cash REAL,max_single_trade_risk REAL,max_single_position_pct REAL,updated_at TEXT);
        """)
        if not db.execute("SELECT 1 FROM user_risk_profile").fetchone():
            db.execute(
                "INSERT INTO user_risk_profile VALUES(1,100000,1000,.25,?)", (now(),)
            )
            for i, name in enumerate(["核心持仓关注", "自选观察池"]):
                db.execute(
                    "INSERT INTO watchlist_groups VALUES(?,?,?,?)",
                    (uid(), name, i, now()),
                )


def snapshot(store, begin=True):
    with store.db() as db:
        if begin: db.execute("BEGIN")
        return dict(
            positions=[
                dict(r)
                for r in db.execute("SELECT * FROM user_positions ORDER BY symbol")
            ],
            profile=dict(
                db.execute("SELECT * FROM user_risk_profile WHERE id=1").fetchone()
            ),
            groups=[
                dict(r)
                for r in db.execute(
                    "SELECT * FROM watchlist_groups ORDER BY sort_order,created_at"
                )
            ],
            items=[dict(r) for r in db.execute("SELECT * FROM watchlist_items")],
        )


def save_rows(store, rows):
    if not rows:
        raise ValueError("请先录入持仓")
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        for row in rows:
            existing = db.execute(
                "SELECT id FROM user_positions WHERE account_name=? AND symbol=?",
                (row.account_name, row.symbol),
            ).fetchone()
            old_symbol=None
            if row.id:
                prior=db.execute("SELECT symbol FROM user_positions WHERE id=?",(row.id,)).fetchone()
                old_symbol=prior[0] if prior else None
                if not db.execute(
                    "SELECT 1 FROM user_positions WHERE id=?", (row.id,)
                ).fetchone():
                    raise ValueError("原持仓不存在")
                if existing and existing[0] != row.id:
                    raise ValueError("该账户已有同标的持仓")
            ident = row.id or (existing[0] if existing else uid())
            db.execute(
                "INSERT INTO user_positions VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET account_name=excluded.account_name,symbol=excluded.symbol,name=excluded.name,shares=excluded.shares,avg_cost=excluded.avg_cost,updated_at=excluded.updated_at",
                (
                    ident,
                    row.account_name,
                    row.symbol,
                    row.name,
                    row.shares,
                    row.avg_cost,
                    now(),
                ),
            )
            if old_symbol and old_symbol!=row.symbol:ledger.checkpoint(db,old_symbol)
            ledger.checkpoint(db,row.symbol,trade_time=row.trade_time,commission_rate=row.commission_rate,stamp_duty_rate=row.stamp_duty_rate)
            if row.trade_time:
                ledger.project(db,ledger.REAL)
    return {"saved": len(rows)}


def protection(price, shares, budget, symbol, support=None):
    rule = instrument(symbol)
    policy = RiskPolicy().model_dump()
    entry = D(price) * shares
    buy_fee = fees(entry, "buy", rule, policy)

    def loss(stop):
        return (
            entry
            - D(stop) * shares
            + buy_fee
            + fees(D(stop) * shares, "sell", rule, policy)
        )

    # Establish price invalidation first. Position size, not the stop, absorbs budget constraints.
    tick = D(rule["tick"])
    level = D(support) if support and 0 < support < price else D(price) * D("0.92")
    stop = (level / tick).to_integral_value(rounding=ROUND_CEILING) * tick
    return float(stop) if 0 < stop < D(price) else None, loss


def health(store, state=None):
    state = state if state is not None else snapshot(store)
    profile = state["profile"]
    packages = [(None, load_sample())] + [
        (r["id"], r["bundle"]) for r in store.list("quant_datasets")
    ]
    latest = {}
    for dataset_id, bundle in sorted(
        packages, key=lambda item: item[1]["calendar"][-1]
    ):
        bundle_day = bundle["calendar"][-1]
        graph = trace_event(bundle["event"], bundle["edges"], bundle_day + "T15:00:00+08:00")
        for ticker in bundle["markets"]:
            latest[ticker] = (dataset_id, bundle, bundle_day, graph)
    day = max(bundle["calendar"][-1] for _, bundle in packages)
    assets = {}
    for p in state["positions"]:
        a = assets.setdefault(p["symbol"], dict(name=p["name"], shares=0, cost=0))
        a["shares"] += p["shares"]
        a["cost"] += p["shares"] * p["avg_cost"]
    for w in state["items"]:
        assets.setdefault(w["symbol"], dict(name=w["name"], shares=0, cost=0))
    from .market_providers import LocalCacheFallbackProvider
    cache = LocalCacheFallbackProvider(store)
    live_prices = {}
    for symbol in assets:
        raw = cache.bars(symbol, "raw")
        if raw and (symbol not in latest or raw[-1]["date"] >= latest[symbol][2]):
            bars = cache.bars(symbol) or raw
            latest[symbol] = (None, {"markets": {symbol: {"bars": bars}}, "actions": []}, bars[-1]["date"], {"values": {}, "paths": []})
            live_prices[symbol] = raw[-1]
            day = max(day, raw[-1]["date"])
    known = {
        s: latest[s][1]["markets"][s]["bars"][-1]["close"]
        for s in assets
        if s in latest
    }
    known.update({s: b["close"] for s,b in live_prices.items()})
    with store.db() as db:
        saved_stops = dict(db.execute("SELECT symbol,stop FROM position_protection WHERE ledger_id='real_synced'"))
        for symbol in assets:
            row=db.execute("SELECT latest_price,price_updated_at FROM security_master WHERE symbol=?",(symbol,)).fetchone()
            if row and row[0] and row[1] and (symbol not in latest or row[1][:10]>=latest[symbol][2]):
                known[symbol]=row[0]
                day = max(day, row[1][:10])
    value = sum(a["shares"] * known.get(s, 0) for s, a in assets.items())
    total = profile["total_cash"] + value
    complete_value = all(s in known or not a["shares"] for s, a in assets.items())
    cards = []
    for symbol, a in assets.items():
        evidence = []
        links = []
        risk = False
        planned_excess = 0
        ratio = stop = excess = None
        factors = {}
        if symbol in latest:
            dataset_id, data, quote_day, graph = latest[symbol]
            market = data["markets"][symbol]
            price = known[symbol]
            q = a["shares"]
            ratio = q * price / total if total and complete_value else None
            if q:
                limit = profile["max_single_position_pct"]
                risk = ratio is not None and ratio > limit
                evidence.append(
                    f"单票仓位 {ratio:.1%}，个人上限 {limit:.1%}"
                    if ratio is not None
                    else "其他持仓缺少估值，仓位占比待核对"
                )
                lows = [b["low"] for b in market["bars"][-20:] if b.get("low")]
                support = max(min(lows), price * .92) if lows and min(lows) < price else None
            tech = point_in_time_technicals(
                market["bars"], [x for x in data["actions"] if x["ticker"] == symbol]
            )[quote_day]
            factors = {k: tech[k] for k in ("tech.return_20d", "tech.volatility_20d")}
            impact = graph["values"].get(symbol, {}).get("news.event_impact")
            factors["news.event_impact"] = impact
            if symbol in live_prices:
                evidence.append(f"{live_prices[symbol]['date']} 同步收盘价 {price:.2f} 元")
                if q:
                    evidence.append(f"持仓浮动盈亏 {q*price-a['cost']:+,.2f} 元")
            else:
                evidence.append(f"{quote_day} 冻结收盘价 {price:.2f} 元")
            for path in graph["paths"]:
                if path["ticker"] == symbol:
                    for edge in path["edges"]:
                        link = {
                            "title": data["event"]["title"],
                            "page": edge["page"],
                            "url": (
                                f"/api/v1/finance/quant/datasets/{dataset_id}/source"
                                if dataset_id
                                else "/api/v1/finance/quant/source"
                            )
                            + "#page="
                            + str(edge["page"]),
                        }
                        if link not in links:
                            links.append(link)
            if impact is not None:
                evidence.append(f"已公开公告影响因子 {impact:.6f}")
        else:
            evidence.append("本地冻结行情面板未覆盖此标的，估值与因子待补充")
        if a["shares"] and symbol in known:
            price = known[symbol]
            q = a["shares"]
            if symbol not in latest:
                support = None
            try:
                stop, loss = protection(
                    price, q, profile["max_single_trade_risk"], symbol, support
                )
                if saved_stops.get(symbol):
                    stop = max(stop or 0, saved_stops[symbol])
                # Cost-to-current drawdown estimates fee-inclusive loss already incurred.
                _, cost_loss = protection(
                    a["cost"] / q, q, profile["max_single_trade_risk"], symbol
                )
                excess = round(
                    max(0, float(cost_loss(price)) - profile["max_single_trade_risk"]),
                    2,
                )
                planned_excess=max(0,float(loss(stop))-profile["max_single_trade_risk"]) if stop else 0
                risk |= excess > 0 or stop is None or (stop is not None and loss(stop) > D(profile["max_single_trade_risk"]))
                if stop is not None:
                    evidence.append(f"价格失效位 {stop:.2f}，按该价退出的预算损失 {float(loss(stop)):.2f} 元；超预算应减仓，不抬高止损位")
                evidence.append(
                    f"含费用单笔预算 {profile['max_single_trade_risk']:,.2f} 元，超出单笔风险预算敞口 {excess:,.2f} 元（成本至收盘亏损含费用）"
                )
            except ValueError:
                risk = True
                stop = excess = None
                evidence.append("该品种交易规则尚未接入：保留人民币估值，保护价与含费风险预算暂不可计算")
        cards.append(
            dict(
                symbol=symbol,
                name=a["name"],
                shares=a["shares"],latest_price=known.get(symbol),pnl=a["shares"]*known[symbol]-a["cost"] if symbol in known else None,
                status="风险提示" if risk else "持有观察" if a["shares"] else "关注",
                position_pct=(a["shares"]*known[symbol]/total if complete_value and symbol in known and total else None),
                budget_excess=max(excess or 0,planned_excess),
                stop_price=stop,
                excess_risk=excess,
                factors=factors,
                evidence=evidence,
                links=links,
                disclaimer=DISCLAIMER,
            )
        )
    held={s for s,a in assets.items() if a["shares"]}
    notices={}
    adverse={}
    cutoff=(date.today()-timedelta(days=6)).isoformat()
    with store.db() as db:
        for symbol in held:
            row=db.execute("SELECT body FROM stock_fact_cache WHERE symbol=?",(symbol,)).fetchone()
            for n in json.loads(row[0]).get("news",[]) if row else []:
                if cutoff<=str(n.get("published_at",""))[:10]<=str(date.today()) and "公告" in str(n.get("source","")):
                    notices[n["url"]]=n
                    if any(k in n["title"] for k in ("被立案调查","重大违法","退市决定","债务违约")):
                        adverse.setdefault(symbol,[]).append(n["title"])
    from .holding_health import diagnose
    positions=[c for c in cards if c["shares"]]
    for c in positions:c.update(diagnose(c,profile["max_single_position_pct"],adverse.get(c["symbol"],[])))
    penalties={"healthy":0,"watch":18,"alert":45}
    score=round(100-sum(penalties[c["risk_level"]] for c in positions)/len(positions)) if positions else None
    near=sum(c["stop_loss_cushion_pct"] is not None and c["stop_loss_cushion_pct"]<3 for c in positions)
    exceeded=[c["name"] for c in cards if c["shares"] and c["budget_excess"]>0]
    missing=sum(c["stop_price"] is None for c in cards if c["shares"])
    budget=(str(len(exceeded))+" 只超出止损预算（"+"、".join(exceeded)+"）" if exceeded else "全部在预算内" if not missing else "已确认超预算 0 只")
    if near:budget+=f" · {near} 只接近止损线"
    if missing:budget+=f" · {missing} 只缺少保护价"
    return dict(
        notices=list(notices.values()),budget_summary=budget,health_score=score,checked_at=now(),
        health_label=("暂无持仓" if score is None else "整体稳健" if score>=85 else "需要留意" if score>=70 else "优先复核"),
        date=day,
        max_position_pct=max((a["shares"]*known[s]/total for s,a in assets.items() if s in known and a["shares"] and total),default=None),
        total_equity=total if complete_value else None,
        market_value=value if complete_value else None,
        unrealized_pnl=value-sum(a["cost"] for a in assets.values()) if complete_value else None,
        cash=profile["total_cash"],
        cash_ratio=profile["total_cash"] / total if total and complete_value else None,
        concentrated=any(
            (c["position_pct"] or 0) > profile["max_single_position_pct"] for c in cards
        ),
        budget_covered=all(
            c["stop_price"] is not None and not c["budget_excess"]
            for c in cards
            if c["shares"]
        ),
        event_alerts=sum(bool(c["links"]) for c in cards),
        cards=sorted(cards, key=lambda c: {"alert": 0, "watch": 1, "healthy": 2}.get(c.get("risk_level"), 3)),
        disclaimer=DISCLAIMER,
    )


def router(store):
    init(store)
    api = APIRouter(prefix="/api/v1/finance")

    @api.get("/watchlist")
    def watch():
        return snapshot(store)

    @api.post("/watchlist")
    def save(body: Watch):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            ident = body.id or uid()
            if body.symbol:
                if not db.execute(
                    "SELECT 1 FROM watchlist_groups WHERE id=?", (body.group_id,)
                ).fetchone():
                    raise ValueError("请选择分组")
                other = db.execute(
                    "SELECT id FROM watchlist_items WHERE symbol=? AND group_id=?",
                    (body.symbol, body.group_id),
                ).fetchone()
                if other and other[0] != ident:
                    raise ValueError("分组中已有该标的")
                db.execute(
                    "INSERT INTO watchlist_items VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,note=excluded.note,symbol=excluded.symbol,group_id=excluded.group_id",
                    (ident, body.group_id, body.symbol, body.name, body.note, now()),
                )
            else:
                db.execute(
                    "INSERT INTO watchlist_groups VALUES(?,?,2,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name",
                    (ident, body.name, now()),
                )
        return {"id": ident}

    @api.delete("/watchlist/{ident}")
    @api.delete("/watchlist")
    def remove(ident: str):
        with store.db() as db:
            db.execute(
                "DELETE FROM watchlist_items WHERE id=? OR group_id=?", (ident, ident)
            )
            db.execute("DELETE FROM watchlist_groups WHERE id=?", (ident,))
        return {"deleted": ident}

    @api.get("/portfolio/positions")
    def positions():
        return snapshot(store)["positions"]

    @api.post("/portfolio/positions")
    @api.put("/portfolio/positions")
    def write(body: Holding):
        return save_rows(store, [body])

    @api.delete("/portfolio/positions/{ident}")
    @api.delete("/portfolio/positions")
    def delete(ident: str):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT symbol FROM user_positions WHERE id=?",(ident,)).fetchone()
            db.execute("DELETE FROM user_positions WHERE id=?", (ident,))
            if row:ledger.checkpoint(db,row[0])
        return {"deleted": ident}

    @api.get("/portfolio/risk-profile")
    def profile():
        return snapshot(store)["profile"]

    @api.put("/portfolio/risk-profile")
    def update(body: Profile):
        with store.db() as db:
            db.execute(
                "UPDATE user_risk_profile SET total_cash=?,max_single_trade_risk=?,max_single_position_pct=?,updated_at=? WHERE id=1",
                (
                    body.total_cash,
                    body.max_single_trade_risk,
                    body.max_single_position_pct,
                    now(),
                ),
            )
            db.execute("INSERT INTO ledger_events(id,ledger_id,day,kind,amount) VALUES(?,?,?,'BALANCE',?)",(uid(),ledger.REAL,str(date.today()),body.total_cash))
        return profile()

    @api.get("/portfolio/template.csv")
    def template():
        return Response(
            "\ufeffsymbol,name,shares,avg_cost\r\n000001,平安银行,100,10.00\r\n",
            media_type="text/csv",
            headers={"Content-Disposition": "attachment; filename=positions.csv"},
        )

    @api.post("/portfolio/import-csv")
    async def parse(request: Request):
        if "multipart" in request.headers.get("content-type", ""):
            form = await request.form()
            file = form.get("file")
            if not hasattr(file, "read"):
                raise ValueError("请上传 CSV 文件")
            raw = await file.read(1000001)
            if len(raw) > 1000000:
                raise ValueError("CSV 文件超过 1 MB")
            content = raw.decode("utf-8-sig")
        else:
            content = (await request.json()).get("content", "")
        reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
        errors = []
        rows = []
        seen = set()
        for k in {"symbol", "name", "shares", "avg_cost"} - set(
            reader.fieldnames or []
        ):
            errors.append({"field": k, "reason": "缺少必填列"})
        for i, r in enumerate(reader, 2):
            try:
                row = Holding.model_validate(r)
                if row.symbol in seen:
                    errors.append({"field": f"{i}.symbol", "reason": "重复持仓代码"})
                seen.add(row.symbol)
                rows.append(row.model_dump(exclude_none=True))
            except ValidationError as e:
                for x in e.errors():
                    errors.append(
                        {
                            "field": f'{i}.{x["loc"][0]}',
                            "reason": "请核对代码、名称和正数股数及成本",
                        }
                    )
        if errors:
            return JSONResponse(
                {
                    "code": "POSITION_VALIDATION_FAILED",
                    "message": "请修正持仓字段",
                    "field_errors": errors,
                },
                422,
            )
        return {"status": "preview", "rows": rows}

    @api.post("/portfolio/confirm-import")
    def confirm(rows: list[Holding]):
        return save_rows(store, rows)

    @api.post("/portfolio/parse-screenshot")
    async def screenshot(file: UploadFile = File(...)):
        raw = await file.read(8000001)
        if len(raw) > 8000000:
            raise ValueError("截图超过 8 MB")
        try:
            image = Image.open(io.BytesIO(raw))
            fmt = image.format
            if (
                fmt not in ("PNG", "JPEG", "WEBP")
                or image.width * image.height > 20000000
            ):
                raise ValueError("请使用 PNG/JPG/WEBP 截图")
            image.verify()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            raise ValueError("截图无法读取") from None
        models = [
            c
            for c in store.list("connections")
            if c.get("kind") == "model"
            and urlsplit(c.get("base_url", "")).hostname
            in ("localhost", "127.0.0.1", "::1")
            and (
                c.get("vision")
                or any(
                    k in c.get("model", "").lower()
                    for k in ("vision", "vl", "llava", "4o")
                )
            )
        ]
        if not models:
            return {
                "status": "vision_model_unavailable",
                "user_message": "当前本机未配置视觉识别模型，无法自动读取截图。可配置本地视觉模型，或使用 CSV 导入 / 手动录入。",
            }
        msg, _ = complete(
            models[0],
            [
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": "只返回 JSON 数组，每行含 symbol,name,shares,avg_cost,confidence。看不清的字段留空。",
                        },
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": "data:image/"
                                + fmt.lower()
                                + ";base64,"
                                + base64.b64encode(raw).decode()
                            },
                        },
                    ],
                }
            ],
        )
        try:
            rows = json.loads(msg["content"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("截图未能识别，请使用 CSV 或手动录入") from None
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ValueError("截图识别草稿无效")
        return {
            "status": "preview",
            "rows": [
                {
                    k: r.get(k)
                    for k in ("symbol", "name", "shares", "avg_cost", "confidence")
                }
                for r in rows
            ],
        }

    @api.post("/portfolio/health-check")
    def check():
        return health(store)

    @api.post("/portfolio/account")
    def account():
        state = snapshot(store)
        report = health(store)
        profile = state["profile"]
        if not report["total_equity"]:
            raise ValueError("持仓缺少本地估值，无法核对账户预算")
        positions = [
            dict(
                ticker=c["symbol"],
                quantity=c["shares"],
                sellable=0,
                cost=sum(
                    p["avg_cost"] * p["shares"]
                    for p in state["positions"]
                    if p["symbol"] == c["symbol"]
                )
                / c["shares"],
            )
            for c in report["cards"]
            if c["shares"]
        ]
        return store.save(
            "accounts",
            {
                "account": dict(
                    name="个人持仓账户",
                    cash=profile["total_cash"],
                    positions=positions,
                    policy=RiskPolicy(
                        max_position_pct=profile["max_single_position_pct"] * 100,
                        risk_per_trade_pct=min(
                            10,
                            profile["max_single_trade_risk"]
                            / report["total_equity"]
                            * 100,
                        ),
                    ).model_dump(),
                )
            },
            "personal-holdings",
        )

    return api
