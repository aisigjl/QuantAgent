"""Read-only alert queries, manual tests and opt-in delivery on visible-page scans."""
from datetime import datetime, timedelta
from hashlib import sha256
import json
import math
from urllib.parse import urlsplit, parse_qs
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from . import personal, fact_pack
from ..store import uid, now

SH = ZoneInfo("Asia/Shanghai")
NEGATIVE = ("立案", "处罚", "亏损", "违约", "减持", "退市", "下调", "暴跌", "诉讼")
IMPORTANT = NEGATIVE + ("重大", "停牌", "重组", "回购", "业绩预告", "增持")


def init(store):
    with store.db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS alert_config(id INTEGER PRIMARY KEY, webhook_url TEXT, desktop_enabled INTEGER);
        CREATE TABLE IF NOT EXISTS alert_deliveries(id TEXT PRIMARY KEY, status TEXT, message TEXT, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS alert_auto_events(
            target TEXT, alert_id TEXT, delivery_id TEXT, attempts INTEGER, attempted_at INTEGER,
            PRIMARY KEY(target, alert_id));
        """)
        db.execute("BEGIN IMMEDIATE")
        if 'auto_enabled' not in {row[1] for row in db.execute("PRAGMA table_info(alert_config)")}:
            db.execute("ALTER TABLE alert_config ADD COLUMN auto_enabled INTEGER NOT NULL DEFAULT 0")
        db.execute("INSERT OR IGNORE INTO alert_config(id,webhook_url,desktop_enabled) VALUES(1,'',0)")


def config(store, private=False):
    with store.db() as db:
        r = dict(db.execute("SELECT * FROM alert_config WHERE id=1").fetchone())
    public = dict(desktop_enabled=bool(r['desktop_enabled']), auto_enabled=bool(r['auto_enabled']), webhook_configured=bool(r['webhook_url']),
                  webhook_length=len(r['webhook_url'] or ''),
                  webhook_provider="飞书" if "open.feishu.cn" in r['webhook_url'] else "钉钉" if r['webhook_url'] else None)
    if private:
        public['webhook_url'] = r['webhook_url']
    return public


def validate_webhook(value):
    if not value:
        return ""
    p = urlsplit(value.strip())
    allowed = (p.hostname == "open.feishu.cn" and p.path.startswith("/open-apis/bot/v2/hook/") and bool(p.path.removeprefix("/open-apis/bot/v2/hook/"))) or (
        p.hostname == "oapi.dingtalk.com" and p.path == "/robot/send" and bool(parse_qs(p.query).get('access_token')))
    if p.scheme != "https" or p.username or p.password or p.port not in (None,443) or p.fragment or not allowed:
        raise ValueError("仅支持 HTTPS 飞书或钉钉群机器人 Webhook 地址")
    return value.strip()


class Config(BaseModel):
    webhook_url: str | None = Field(None, max_length=2048)
    desktop_enabled: bool | None = None
    auto_enabled: bool | None = None

    @field_validator('webhook_url')
    @classmethod
    def valid_url(cls, value):
        return validate_webhook(value) if value is not None else None


def stamp(value):
    try:
        result = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result.replace(tzinfo=SH) if result.tzinfo is None else result
    except (ValueError, TypeError):
        return None


def positive(value):
    return isinstance(value, (int, float)) and math.isfinite(value) and value > 0


def make_alert(kind, symbol, name, reason, action, *, key="", level="warning", as_of=None, demo=False):
    # Stable identity across polls; changes in market price alone don't notify repeatedly.
    ident = sha256(f'{kind}|{symbol}|{key}'.encode()).hexdigest()[:24]
    return dict(id=ident, kind=kind, symbol=symbol, name=name, reason=reason, action=action,
                level=level, as_of=as_of, demo=demo, href='/stock/' + symbol)


def scan(store, clock=None):
    clock = clock or datetime.now(SH)
    state = personal.snapshot(store)
    positions = state['positions']
    names = {r['symbol']: r['name'] for r in [*state['items'], *positions] if r.get('symbol')}
    supported = [s for s in names if len(s) == 6 and s.isdigit()]
    notes = []
    try:
        quotes = fact_pack.quotes(supported) if supported else {}
    except Exception:
        quotes = {}
        notes.append('报价源暂不可用，使用有时间标记的本地缓存。')
    packs, stops, news = {}, {}, {}
    with store.db() as db:
        for s in supported:
            row = db.execute('SELECT body FROM stock_fact_cache WHERE symbol=?', (s,)).fetchone()
            try:
                packs[s] = json.loads(row[0]) if row else {}
            except (ValueError, TypeError):
                packs[s] = {}
            q = quotes.get(s) or packs[s].get('quote') or {}
            if not positive(q.get('price')):
                row = db.execute('SELECT latest_price,price_updated_at FROM security_master WHERE symbol=?', (s,)).fetchone()
                q = dict(price=row[0], as_of=row[1], source='证券缓存') if row else {}
            quotes[s] = q
            row = db.execute("SELECT stop FROM position_protection WHERE ledger_id='real_synced' AND symbol=?", (s,)).fetchone()
            stops[s] = row[0] if row else None
            local = [dict(r) for r in db.execute('SELECT title,published_at,url FROM finance_news_cache WHERE instr(title,?) OR instr(title,?)', (s,names[s]))]
            news[s] = [*packs[s].get('news', []), *local]
    alerts, usable = [], {}
    for s in supported:
        q = quotes[s]
        at = stamp(q.get('as_of'))
        fresh = at is not None and -timedelta(minutes=5) <= clock-at <= timedelta(hours=36)
        if not positive(q.get('price')) or not fresh:
            notes.append(f'{names[s]} {s} 缺少近期报价，未计算价格红线与仓位预警。')
        else:
            price = q['price']
            usable[s] = price
            levels = []
            if positive(stops[s]):
                levels.append(('止损保护价', stops[s]))
            tech = packs[s].get('technical', {})
            # Only inspect dated cached evidence, never invent a new redline from today's price.
            pack_at = stamp(packs[s].get('quote', {}).get('as_of'))
            if pack_at and -timedelta(minutes=5) <= clock-pack_at <= timedelta(hours=36):
                baseline = packs[s].get('quote', {}).get('price')
                levels += [(label,tech[k]) for k,label in [('low_20d','近期低点红线'),('ma60','中期均线红线')]
                           if positive(tech.get(k)) and positive(baseline) and tech[k] < baseline]
            for label, limit in levels:
                if price <= limit * 1.02:
                    crossed = price <= limit
                    alerts.append(make_alert('price',s,names[s],f'现价 {price:.2f} 元{"跌破或触及" if crossed else "逼近"}{label} {limit:.2f} 元',
                        '核对最新报价与原研究条件，再决定是否调整仓位。',key=f'{label}|{limit:.4f}|{clock.date()}|{crossed}',level='danger' if crossed else 'warning',as_of=q['as_of']))
        seen = set()
        if not news[s]:
            notes.append(f'{names[s]} {s} 尚无已同步资讯，不能据此判断近期没有重要事件。')
        for item in news[s]:
            published = str(item.get('published_at') or '')
            at = stamp(published)
            title = item.get('title') or ''
            # Date-only primary announcements are useful, but must disclose their precision.
            date_only = len(published) == 10 and published == clock.date().isoformat()
            if not at or (not date_only and (len(published) <= 10 or not timedelta(0) <= clock-at <= timedelta(hours=24))) or not any(w in title for w in IMPORTANT):
                continue
            if title in seen:
                continue
            seen.add(title)
            reason = ('今日重要公告（发布时间未核验）：' if date_only else '') + title
            alerts.append(make_alert('news',s,names[s],reason,'核对公告原文和影响范围，勿将情绪标签视为交易指令。',key=title+'|'+published,
                level='danger' if any(w in title for w in NEGATIVE) else 'info',as_of=published))
    totals = {}
    for r in positions:
        if r['symbol'] in usable:
            totals[r['symbol']] = totals.get(r['symbol'],0) + r['shares']*usable[r['symbol']]
    # Partial/mixed currency valuations would misstate the denominator.
    complete = all(r['symbol'] in usable for r in positions)
    if positions and complete:
        equity = state['profile']['total_cash'] + sum(totals.values())
        cap = state['profile']['max_single_position_pct']
        for s, value in totals.items():
            weight = value/equity if equity > 0 else 0
            if weight > cap:
                alerts.append(make_alert('weight',s,names[s],f'单票仓位 {weight:.1%}，超过风险预算上限 {cap:.1%}',
                    '复核人民币账户资产和仓位上限，评估分散或减仓。',key=f'{clock.date()}|{cap}',level='danger',as_of=quotes[s]['as_of']))
    elif positions:
        notes.append('持仓报价不完整，暂不计算单票仓位比例，避免错误估值。')
    if len(supported) < len(names):
        notes.append('跨币种标的需独立账户估值，当前人民币预警不混算港元或美元。')
    unique = {r['id']:r for r in alerts}
    return dict(items=sorted(unique.values(),key=lambda r:(r['level']!='danger',r['symbol'])), scanned_at=clock.isoformat(),
                notes=notes, scope='持仓与自选；近期报价及本地已同步新闻', polling_seconds=60)


def queue_alerts(store, tasks, items):
    """Reserve a bounded batch before dispatch so concurrent tabs cannot claim it twice."""
    if not items:
        return None
    delivery_id = uid()
    batch = []
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        webhook, enabled = db.execute("SELECT webhook_url,auto_enabled FROM alert_config WHERE id=1").fetchone()
        if not webhook or not enabled:
            return None
        target = sha256(webhook.encode()).hexdigest()
        for item in items:
            if item.get("demo") or item["kind"] not in ("price", "weight", "news"):
                continue
            # Retry a failed event once, after five minutes and only if it is still active.
            claimed = db.execute("""
                INSERT INTO alert_auto_events VALUES(?,?,?,1,unixepoch())
                ON CONFLICT(target,alert_id) DO UPDATE SET
                  delivery_id=excluded.delivery_id, attempts=attempts+1, attempted_at=unixepoch()
                WHERE attempts<2 AND attempted_at<=unixepoch()-300 AND delivery_id IN
                  (SELECT id FROM alert_deliveries WHERE status='failed')
            """, (target, item["id"], delivery_id))
            if claimed.rowcount:
                batch.append(item)
            if len(batch) == 8:
                break
        if not batch:
            return None
        message = "群预警发送中…"
        db.execute("INSERT INTO alert_deliveries VALUES(?,?,?,?)",
                   (delivery_id, "queued", message, now()))
    tasks.add_task(deliver, store, delivery_id, webhook, batch)
    return dict(id=delivery_id, status="queued", message=message)


def deliver(store, delivery_id, webhook, alert):
    automatic = isinstance(alert, list)
    if automatic:
        current = config(store, private=True)
        if not current["auto_enabled"] or current["webhook_url"] != webhook:
            with store.db() as db:
                db.execute("DELETE FROM alert_auto_events WHERE delivery_id=?", (delivery_id,))
                db.execute("UPDATE alert_deliveries SET status='cancelled',message=?,updated_at=? WHERE id=?",
                           ("群推送配置已变更，本次发送已取消", now(), delivery_id))
            return
        text = "【QuantAgent 风险预警】\n" + "\n\n".join(
            f"{item['name']} {item['symbol']}\n{item['reason'][:160]}\n{item['as_of']}"
            for item in alert
        )
    else:
        text = f"【QuantAgent 演示预警】{alert['name']} {alert['symbol']}\n{alert['reason']}\n建议：{alert['action']}"
    payload = {'msg_type':'text','content':{'text':text}} if 'open.feishu.cn' in webhook else {'msgtype':'text','text':{'content':text}}
    status, message = 'sent', '机器人已接受风险预警' if automatic else '机器人已接受演示预警'
    try:
        with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
            response = client.post(webhook,json=payload)
            response.raise_for_status()
            body = response.json()
            code = body.get('code',body.get('errcode',body.get('StatusCode')))
            if code != 0:
                raise ValueError('provider rejected')
    except Exception:
        # Never return exception text: it can include the secret webhook URL.
        status, message = 'failed', '推送未成功，请核对网络、机器人地址及群机器人安全设置。'
    with store.db() as db:
        db.execute('UPDATE alert_deliveries SET status=?,message=?,updated_at=? WHERE id=?', (status,message,now(),delivery_id))


def router(store):
    init(store)
    api = APIRouter(prefix='/api/v1/alerts')

    @api.get('')
    def listing():
        return scan(store)

    @api.post('/scan')
    def scan_and_notify(tasks: BackgroundTasks):
        result = scan(store)
        result['delivery'] = queue_alerts(store, tasks, result['items'])
        return result

    @api.get('/config')
    def read_config():
        return config(store)

    @api.post('/config/webhook')
    def edit_webhook(request: Request):
        # Only the local editor requests the secret. Never include it in config responses.
        if not request.headers.get("origin") or request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
            raise HTTPException(403, "请在本机工作台查看地址")
        return JSONResponse({"webhook_url": config(store, private=True)["webhook_url"]},
                            headers={"Cache-Control": "no-store"})

    @api.put('/config')
    def save_config(body:Config):
        with store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if body.webhook_url is not None:
                db.execute('UPDATE alert_config SET webhook_url=? WHERE id=1',(body.webhook_url,))
            if body.auto_enabled is not None:
                if body.auto_enabled and not db.execute("SELECT webhook_url FROM alert_config WHERE id=1").fetchone()[0]:
                    raise ValueError("请先保存群机器人地址")
                db.execute('UPDATE alert_config SET auto_enabled=? WHERE id=1',(int(body.auto_enabled),))
            if body.desktop_enabled is not None:
                db.execute('UPDATE alert_config SET desktop_enabled=? WHERE id=1',(int(body.desktop_enabled),))
        return config(store)

    @api.post('/test-push')
    def test_push(tasks:BackgroundTasks):
        state = personal.snapshot(store)
        row = next((r for r in [*state['positions'],*state['items']] if r.get('symbol')),{'symbol':'600519','name':'演示标的'})
        alert = make_alert('demo',row['symbol'],row['name'],'演示：价格触及预设保护位（非真实行情触发）',
                           '这是演示消息，可打开个股分析核对证据。',key=uid(),demo=True,as_of=now())
        webhook = config(store,private=True)['webhook_url']
        delivery_id = uid()
        status = 'queued' if webhook else 'not_configured'
        message = '已排队，稍后查看发送结果' if webhook else '未配置机器人，仅在浏览器展示'
        with store.db() as db:
            db.execute('INSERT INTO alert_deliveries VALUES(?,?,?,?)',(delivery_id,status,message,now()))
        if webhook:
            tasks.add_task(deliver,store,delivery_id,webhook,alert)
        return dict(alert=alert,delivery=dict(id=delivery_id,status=status,message=message))

    @api.get('/deliveries/{delivery_id}')
    def delivery(delivery_id:str):
        with store.db() as db:
            row = db.execute('SELECT * FROM alert_deliveries WHERE id=?',(delivery_id,)).fetchone()
        if not row:
            raise KeyError('推送记录不存在')
        return dict(row)

    return api
