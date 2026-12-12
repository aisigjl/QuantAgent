"""Regression tests for public-data preparation and actionable backtest failures."""
from datetime import date,timedelta
import json

import pytest
from fastapi.testclient import TestClient

from platform_app.api import create_app
from platform_app.finance import corporate_actions as actions, deep_market
from platform_app.finance.backtest_data import warmup
from platform_app.finance.execution import Constraints
from platform_app.finance.portfolio import backtest, StrategySpec
from platform_app.finance.market_providers import LocalCacheFallbackProvider


def event(**overrides):
    return dict(SECURITY_CODE='300750',ASSIGN_PROGRESS='实施分配',
                NOTICE_DATE='2024-04-23 00:00:00',EX_DIVIDEND_DATE='2024-04-30 00:00:00',
                REPORT_DATE='2023-12-31',IMPL_PLAN_PROFILE='10派20.11元(含税)',
                PRETAX_BONUS_RMB=20.11,BONUS_IT_RATIO=None,**overrides)


def test_implemented_distribution_units_and_unknown_payment():
    rows=actions.stock_actions('300750',[event(),event()])
    assert len(rows)==1
    assert rows[0]['cash_per_share']==pytest.approx(2.011)
    assert rows[0]['share_multiplier']==1
    assert rows[0]['pay_date'] is None
    invalid=event();invalid['ASSIGN_PROGRESS']='董事会预案'
    assert actions.stock_actions('300750',[invalid])==[]


def test_affine_adjustment_does_not_create_fake_actions():
    raw=[dict(date=f'2024-01-{i:02}',open=10+i,high=12+i,low=9+i,close=11+i) for i in range(1,7)]
    hfq={b['date']:{k:(b[k]*2+20 if k!='date' else b[k]) for k in b} for b in raw}
    assert actions.adjustment_breaks(raw,hfq)==[]
    # A real change of additive adjustment must be detected exactly once.
    for b in raw[3:]:
        for k in ('open','high','low','close'):hfq[b['date']][k]+=2
    breaks=actions.adjustment_breaks(raw,hfq)
    assert [b['date'] for b in breaks]==['2024-01-04']


def test_raw_tencent_uses_empty_flag_and_day_key(monkeypatch):
    class Response:
        def json(self):return {'data':{'sz300750':{'day':[['2024-04-30','205.76','202.6','205.76','202','1000']]}}}
    calls=[]
    def get(*args,**kw):calls.append(kw['params']['param']);return Response()
    monkeypatch.setattr(deep_market.requests,'get',get)
    rows=deep_market.tencent('300750',date(2024,4,30),date(2024,4,30),'raw')
    assert calls[0].endswith(',640,') and rows[0][4]=='202.6'


def test_raw_akshare_never_receives_literal_raw(monkeypatch):
    import akshare
    import pandas as pd
    calls=[]
    def read(**kw):
        calls.append(kw)
        return pd.DataFrame([['2024-04-30',205.76,205.76,202.,202.6,1000,10000,1]],
            columns=['日期','开盘','最高','最低','收盘','成交量','成交额','换手率'])
    name='stock_zh_a_hist_em' if hasattr(akshare,'stock_zh_a_hist_em') else 'stock_zh_a_hist'
    monkeypatch.setattr(akshare,name,read)
    deep_market.collect('adjusted','300750','2024-04-01','2024-04-30','raw')
    assert calls[0]['adjust']==''


def test_warmup_counts_nested_windows():
    assert warmup([dict(id='draft',expression='ts_mean(ts_return(close,252),252)')])==503


@pytest.fixture
def market(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');store=app.state.store
    days=[];day=date(2023,1,1)
    while len(days)<600:
        if day.weekday()<5:days.append(day.isoformat())
        day+=timedelta(days=1)
    with store.db() as db:
        for s in ('300750','000001','600519','601398','601318'):
            for i,d in enumerate(days):
                p=20+i*.01
                for adj,scale,offset in [('raw',1,0),('hfq',2,10)]:
                    o,h,l,c=[v*scale+offset for v in (p,p+.5,p-.5,p+.1)]
                    db.execute('INSERT INTO market_bars_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               (s,d,o,h,l,c,1000000,20000000,1,adj,'fixture',d))
    calls=[]
    def read(store,s,adj,*args,**kw):
        calls.append(dict(symbol=s,adjust=adj,**kw))
        return LocalCacheFallbackProvider(store).bars(s,adj)
    monkeypatch.setattr(deep_market,'adjusted',read)
    monkeypatch.setattr(deep_market,'snapshot',lambda *a:({},False))
    monkeypatch.setattr(actions,'fetch',lambda symbol:[])
    return TestClient(app),store,days,calls


@pytest.mark.parametrize('idea', ['mom_nd','rev_short_nd','vol_nd','draft'])
@pytest.mark.parametrize('real', [False,True])
def test_technical_strategy_matrix(market,idea,real):
    client,_,days,_=market
    body=dict(symbols=['300750'],idea=idea,real=real,capital=1000000,
              start_date=days[300],end_date=days[399])
    if idea=='draft':body['dsl_expression']='ts_mean(close,5)/ts_mean(close,20)-1'
    response=client.post('/api/v1/finance/strategies/beginner',json=body)
    assert response.status_code==200,response.text
    data=response.json()
    assert data['window']==[days[300],days[399]] and data['sessions']==100
    assert data['data_quality']['warmup_sessions']==21


def test_unused_old_action_does_not_block_recent_experiment(market):
    client,store,days,_=market
    with store.db() as db:
        db.execute("UPDATE market_bars_daily SET open=open+10,high=high+10,low=low+10,close=close+10 WHERE adjust_type='hfq' AND trade_date>=?",(days[100],))
    response=client.post('/api/v1/finance/strategies/beginner',json=dict(symbols=['300750'],idea='mom_nd',start_date=days[300],end_date=days[399]))
    assert response.status_code==200,response.text


def test_custom_historical_range_drives_fetch(market):
    client,_,days,calls=market
    response=client.post('/api/v1/finance/strategies/beginner',json=dict(symbols=['300750'],idea='mom_nd',start_date=days[100],end_date=days[200]))
    assert response.status_code==200,response.text
    assert calls[0]['end_date'].isoformat()==days[200]
    assert calls[0]['start_date'].isoformat()<days[100]


def test_missing_fundamentals_are_not_a_zero_trade_success(market):
    client,store,days,_=market
    with store.db() as db:db.execute('DELETE FROM security_fundamentals_pit')
    response=client.post('/api/v1/finance/strategies/beginner',json=dict(symbols=['300750'],idea='dividend_yield_pit',start_date=days[100],end_date=days[200]))
    assert response.status_code==422
    assert 'PIT' in response.json()['detail'] and '动量' in response.json()['detail']


def test_unknown_payment_is_receivable_not_spendable_cash():
    days=['2024-04-26','2024-04-29','2024-04-30','2024-05-06']
    bars=[dict(date=d,open=p,high=p,low=p,close=p,volume=1000000) for d,p in zip(days,[10,10,9,9])]
    data=dict(calendar=days,markets={'300750':dict(bars=bars,sector='industry',source='fixture')},
              actions=[dict(ticker='300750',kind='distribution',effective_date=days[2],pay_date=None,
                            cash_per_share=1,share_multiplier=1,source_url='https://example.org')])
    panel={d:{'300750':1} for d in days};news={d:{'values':{}} for d in days}
    out=backtest(data,panel,news,StrategySpec(mode='rank',count=1,rebalance=60),days[1::2])
    initial=out['equity'][0];last=out['equity'][-1]
    assert last['receivables']==initial['positions']['300750']
    assert last['cash']==initial['cash'] and last['equity']==initial['equity']


def test_reviewed_payment_overrides_public_record(market):
    _,store,_,_=market
    public=actions.stock_actions('300750',[event()])[0]
    store.save('market_corporate_actions',dict(fetched_at=0,actions=[public]),'300750')
    store.save('corporate_actions',{**public,'pay_date':'2024-04-30'})
    rows=actions.records(store,['300750'])
    assert len(rows)==1 and rows[0]['pay_date']=='2024-04-30'


def test_etf_per_ten_units_and_payment_date(monkeypatch):
    class Response:
        text='<table><tr><th>除息日</th><th>每10份分红</th><th>分红发放日</th></tr><tr><td>2026-01-19</td><td>每10份派现金1.2300元</td><td>2026-01-27</td></tr></table>'
        def raise_for_status(self):pass
    monkeypatch.setattr(actions.requests,'get',lambda *a,**k:Response())
    row=actions.fetch('510300')[0]
    assert row['cash_per_share']==pytest.approx(.123)
    assert row['pay_date']=='2026-01-27'


def test_tencent_shanghai_etf_and_partial_download(monkeypatch):
    calls=[]
    class Response:
        def json(self):return {'data':{'sh510300':{'day':[['2024-01-02','4','4','4.1','3.9','1000']]}}}
    def get(url,**kwargs):
        calls.append(kwargs['params']['param'])
        if len(calls)>1:raise deep_market.requests.Timeout()
        return Response()
    monkeypatch.setattr(deep_market.requests,'get',get)
    rows=deep_market.tencent('510300',date(2024,1,1),date(2026,1,1),'raw')
    assert len(rows)==1 and all(s.startswith('sh510300,') for s in calls)


def test_no_trade_reason_for_lot_size(market):
    client,_,days,_=market
    response=client.post('/api/v1/finance/strategies/beginner',json=dict(symbols=['300750'],idea='mom_nd',capital=100,start_date=days[300],end_date=days[399]))
    assert response.status_code==200,response.text
    assert not response.json()['trades']
    assert any('一手' in w for w in response.json()['warnings'])


def test_special_dividend_supplement_preserves_primary(market,monkeypatch):
    _,store,_,_=market
    public=actions.stock_actions('300750',[event()])[0]
    store.save('market_corporate_actions',dict(fetched_at=0,actions=[public]),'300750')
    class Response:
        text='''<table><thead><tr><th colspan="6">分红</th></tr><tr><th>公告日期</th><th>除权除息日</th><th>派息(税前)(元)</th><th>进度</th><th>送股(股)</th><th>转增(股)</th></tr></thead><tbody><tr><td>2025-01-17</td><td>2025-01-24</td><td>12.3</td><td>实施</td><td>0</td><td>0</td></tr><tr><td>2024-04-23</td><td>2024-04-30</td><td>20.11</td><td>实施</td><td>0</td><td>0</td></tr></tbody></table>'''
        def raise_for_status(self):pass
    monkeypatch.setattr(actions.requests,'get',lambda *a,**k:Response())
    assert actions.supplement(store,'300750')==1
    rows=actions.records(store,['300750'])
    assert rows[0]==public
    assert rows[1]['cash_per_share']==pytest.approx(1.23)
    assert actions.supplement(store,'300750')==0


@pytest.mark.parametrize('start,end,phrase', [('2024-05-01','2024-01-01','起止日期'),('2023-01-02','2023-03-01','预热'),('2024-01-01','2099-01-01','不能晚于今天')])
def test_invalid_or_unwarmed_range_is_actionable(market,start,end,phrase):
    client,_,_,_=market
    response=client.post('/api/v1/finance/strategies/beginner',json=dict(symbols=['300750'],idea='mom_nd',start_date=start,end_date=end))
    assert response.status_code==422
    assert phrase in response.json()['detail']


def test_unverified_action_still_blocks(market,monkeypatch):
    client,store,days,_=market
    monkeypatch.setattr(actions,'supplement',lambda *args:0)
    with store.db() as db:
        db.execute("UPDATE market_bars_daily SET open=open+10,high=high+10,low=low+10,close=close+10 WHERE adjust_type='hfq' AND trade_date>=?",(days[350],))
    response=client.post('/api/v1/finance/strategies/beginner',json=dict(symbols=['300750'],idea='mom_nd',start_date=days[300],end_date=days[399]))
    assert response.status_code==422 and '公司行动尚未核实' in response.json()['detail']
