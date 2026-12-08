"""Explicit coverage and immutable provenance for market reference data."""
from contextvars import ContextVar
REFERENCE_DATA = ContextVar("reference_data", default=None)

def reference_snapshot(store):
    return {"calendar":latest_calendar(store), "corporate_actions":store.list("corporate_actions")}

import hashlib
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator

class Calendar(BaseModel):
    source: str = Field(min_length=1, max_length=300)
    source_url: str = Field(pattern=r'^https://')
    start: date
    end: date
    sessions: list[date] = Field(min_length=1, max_length=20000)
    source_note: str = Field(min_length=1, max_length=4000)
    @model_validator(mode='after')
    def valid(self):
        if self.start>self.end or self.sessions!=sorted(set(self.sessions)) or any(not self.start<=d<=self.end for d in self.sessions):
            raise ValueError('交易日须唯一、升序且位于声明覆盖区间')
        if any(d.weekday()>4 for d in self.sessions): raise ValueError('当前沪深市场日历不接受周末交易日')
        return self

class Action(BaseModel):
    ticker: str = Field(pattern=r'^\d{6}$')
    kind: str = Field(pattern='^(distribution|listing|delisting)$')
    announced_at: date
    effective_date: date
    pay_date: date | None = None
    cash_per_share: float = Field(default=0, ge=0, allow_inf_nan=False)
    share_multiplier: float = Field(default=1, gt=0, allow_inf_nan=False)
    source: str = Field(min_length=1)
    source_url: str = Field(pattern=r'^https://')
    @model_validator(mode='after')
    def valid(self):
        if self.announced_at>self.effective_date: raise ValueError('公告日期不能晚于生效日期')
        if self.cash_per_share and (not self.pay_date or self.pay_date<self.effective_date): raise ValueError('现金分红需要不早于除权日的到账日')
        if self.kind!='distribution' and (self.cash_per_share or self.share_multiplier!=1): raise ValueError('上市状态记录不能附带分红或股数调整')
        return self


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def market_date(calendar, at=None):
    local=at or datetime.now(ZoneInfo('Asia/Shanghai'))
    if local.tzinfo is None: local=local.replace(tzinfo=ZoneInfo('Asia/Shanghai'))
    local=local.astimezone(ZoneInfo('Asia/Shanghai'))
    day=local.date() if local.hour>=16 else local.date()-timedelta(days=1)
    if not calendar or not calendar['start']<=day.isoformat()<=calendar['end']:
        raise ValueError('交易日历未覆盖目标日期；请在设置的数据来源中导入已核对的日历')
    sessions=[d for d in calendar['sessions'] if d<=day.isoformat()]
    if not sessions: raise ValueError('日历缺少此前交易日，无法确定盘后时效')
    return sessions[-1]


def latest_calendar(store):
    values=store.list('market_calendars')
    return values[0] if values else None


def parse_sina(text, ticker):
    from .evidence import market_code
    import re
    match=re.search(r'hq_str_'+market_code(ticker)+r'="([^"]*)"',text)
    if not match: raise ValueError('新浪缺少目标证券')
    fields=match[1].split(',')
    if len(fields)<32: raise ValueError('新浪报价字段不足')
    price=float(fields[3]);previous=float(fields[2])
    if price<=0 or previous<=0: raise ValueError('新浪价格无效')
    return {'ticker':ticker,'name':fields[0],'price':price,'prev_close':previous,'volume':float(fields[8]),
            'market_date':date.fromisoformat(fields[30]).isoformat(),'market_time':fields[30]+'T'+fields[31]+'+08:00','basis':'raw','currency':'CNY'}


def compare_quotes(primary, secondary):
    from decimal import Decimal
    from .rules import instrument
    if primary['ticker']!=secondary['ticker'] or primary['market_date']!=secondary['market_date'] or secondary.get('basis')!='raw':
        return 'incomparable'
    tick=Decimal(str(instrument(primary['ticker'])['tick']))
    if any(abs(Decimal(str(primary[k]))-Decimal(str(secondary[k])))>tick for k in ('price','prev_close')):
        return 'conflict'
    return 'consistent'


def check_sina(store, quotes):
    from .evidence import market_code, save_evidence
    import httpx
    raw=None
    url='https://hq.sinajs.cn/list='+','.join(market_code(k) for k in quotes)
    normalized={};errors=[]
    try:
        with httpx.Client(timeout=12,follow_redirects=False) as client:
            response=client.get(url,headers={'Referer':'https://finance.sina.com.cn/'})
            response.raise_for_status();raw=response.content.decode('gb18030')
        for ticker, quote in quotes.items():
            try:
                secondary=parse_sina(raw,ticker)
                normalized[ticker]={**secondary,'comparison':compare_quotes(quote,secondary)}
            except (ValueError,IndexError) as exc: errors.append(ticker+': '+str(exc))
    except (httpx.HTTPError,UnicodeError) as exc:
        errors.append('新浪报价核验未完成：'+type(exc).__name__)
    item=save_evidence(store,'source_validation','新浪独立来源核验',url,raw,normalized,'collected',errors=errors)
    return {'evidence_id':item['id'],'quotes':normalized,'errors':errors,'enabled':False,
            'scope':'仅本次标的及日期的报价口径核验；不证明历史数据覆盖，尚未自动启用第二来源'}


def router(store):
    api=APIRouter(prefix='/api/v1/finance/data-quality')
    @api.get('')
    def status():
        return {'calendar':latest_calendar(store),'actions':store.list('corporate_actions'),
            'sources':[{'name':'腾讯','quotes':'已有接入','history':'未复权日线'},
                       {'name':'新浪','quotes':'核验候选，未启用','history':'未核验'}],
            'validations':store.list('source_validations'),
            'note':'导入记录表示用户已核对来源，不等同完整市场覆盖；缺少日历时阻断实时数值方案。'}
    @api.post('/calendar')
    def calendar(body:Calendar):
        value=body.model_dump(mode='json')
        return store.save('market_calendars',{**value,'content_hash':fingerprint(value),'provenance':'user_reviewed_import'},'CN')
    @api.post('/actions')
    def action(body:Action):
        value=body.model_dump(mode='json')
        key=body.ticker+':'+body.kind+':'+body.effective_date.isoformat()
        return store.save('corporate_actions',{**value,'content_hash':fingerprint(value),'provenance':'user_reviewed_import'},key)
    @api.post('/validate-sina')
    def validate(body:dict):
        from .evidence import collect_quotes
        tickers=body.get('tickers',[])
        result=collect_quotes(store,tickers)
        if not result['quotes']: raise ValueError('主来源缺少报价，无法进行同口径核验')
        result=check_sina(store,result['quotes'])
        return store.save('source_validations',result)
    return api
