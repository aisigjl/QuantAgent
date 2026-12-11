import copy
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from platform_app.api import create_app
from platform_app.finance import evidence
from platform_app.finance.rules import evaluate, Account, instrument, fees, D
from platform_app.finance.strategy import Strategy, parse_description, signals_for, simulate
from platform_app.runtime import process
from platform_app.store import Store
from tests.test_agents import make_agent


def test_default_research_accounts_are_seeded_once(tmp_path):
    path=tmp_path/'db'
    with TestClient(create_app(path)) as client:
        accounts=client.get('/api/v1/finance/accounts').json()
        assert [item['account']['name'] for item in accounts]==['我的真实账户（同步资产与自选）','进取研究账户（示例）','平衡研究账户（示例）','稳健研究账户（示例）']
        policies={item['account']['name']:item['account']['policy'] for item in accounts}
        assert policies['稳健研究账户（示例）']['max_position_pct']==15
        assert policies['平衡研究账户（示例）']['risk_per_trade_pct']==1
        assert policies['进取研究账户（示例）']['max_exposure_pct']==90
    with TestClient(create_app(path)) as client:
        assert len(client.get('/api/v1/finance/accounts').json())==4


def quote(ticker='600000', price=10):
    return {'ticker':ticker,'name':'普通股票','price':price,'prev_close':10,'limit_up':11,'limit_down':9,
            'volume':100000,'quality':'verified','market_date':'2026-11-25','evidence_id':'e1'}


def account(cash=100000, quantity=0, sellable=0):
    return {'cash':cash,'positions':[{'ticker':'600000','quantity':quantity,'sellable':sellable,'cost':2}]}


@pytest.mark.parametrize('cash',[100000,300000,500000])
def test_size_respects_personal_account_constraints(cash):
    value = evaluate(account(cash), {'ticker':'600000','action':'buy','quantity':100000,'stop_price':9}, {'600000':quote()}, '2026-11-25')
    assert value['status'] == 'eligible', value
    assert value['quantity'] % 100 == 0
    assert value['quantity'] * 10 <= cash * .25
    assert -value['cash_change'] <= cash
    assert value['planned_loss'] <= cash * .01
    assert value['evidence_ids'] == ['e1']


@pytest.mark.parametrize('scenario', ['cash','concentration','sellable','upper','lower','stale','missing','wrong_ticker','special_etf'])
def test_risk_cannot_emit_size_without_valid_inputs(scenario):
    a, q = account(), quote()
    p = {'ticker':'600000','action':'buy','quantity':10000,'stop_price':9}
    if scenario == 'cash': a = account(100)
    if scenario == 'concentration': a = account(1000,quantity=10000,sellable=10000)
    if scenario == 'sellable': a=account(quantity=1000);p['action']='sell'
    if scenario == 'upper': q['price']=11
    if scenario == 'lower': q['price']=9;p['action']='sell';a=account(quantity=1000,sellable=1000)
    if scenario == 'stale': q['market_date']='2026-11-24'
    if scenario == 'missing': q['quality']='unavailable'
    if scenario == 'wrong_ticker': q['ticker']='600001'
    if scenario == 'special_etf': q['ticker']='513100';p['ticker']='513100';a={'cash':100000,'positions':[]}
    value=evaluate(a,p,{p['ticker']:q},'2026-11-25')
    assert value['status']=='no_trade' and value['quantity']==0, value


def test_sellable_units_and_valuation_use_market_not_cost():
    value=evaluate(account(10000,quantity=1050,sellable=150), {'ticker':'600000','action':'sell','quantity':1050}, {'600000':quote()}, '2026-11-25')
    assert value['quantity']==150
    assert value['valuation']['equity']==20500
    assert value['estimated_fees']>5
    etf=instrument('510300')
    assert etf['settlement']=='T+1'
    policy=Account(cash=100000).policy.model_dump()
    assert fees(10000,'sell',etf,policy)==D(5)
    assert fees(10000,'sell',instrument('600000'),policy)==D('10.10')
    with pytest.raises(ValueError):instrument('513100')
    with pytest.raises(ValueError):instrument('600000','*ST 测试')


def sample_bars():
    prices = [10]*22+[11,12,13,12,11,10,9,8,9,10,11,12,11,10,9,8,9,10,11,12]
    day=datetime(2026,1,5)
    bars=[]
    for price in prices:
        while day.weekday()>=5:day+=timedelta(days=1)
        # Small moves plus broad high/low make constrained fills possible.
        value=10+(price-10)*.1
        bars.append({'date':day.date().isoformat(),'open':value,'close':value,'high':value+.2,'low':value-.2,'volume':100000})
        day+=timedelta(days=1)
    return bars


def test_strategy_future_invariance_costs_and_next_day_execution():
    bars=sample_bars()
    strategy=parse_description('5日均线上穿20日均线买入，下穿卖出')
    old=signals_for(bars,strategy)
    changed=copy.deepcopy(bars)
    for b in changed[30:]:b['close']+=100
    assert signals_for(changed,strategy)[:30]==old[:30]
    result=simulate('600000',bars,strategy,'history')
    assert result['trades']
    assert all(t['signal_date']<t['date'] for t in result['trades'])
    assert all(t['quantity']%100==0 for t in result['trades'])
    assert all(t['cash_after']>=0 for t in result['trades'])
    assert all(t['fees']>=5 for t in result['trades'])
    assert result['final_equity']==pytest.approx(result['cash']+result['open_quantity']*bars[-1]['close'],abs=.01)
    assert result==simulate('600000',bars,strategy,'history')
    assert len(result['equity'])==len(bars)
    with pytest.raises(ValueError):parse_description('随便写 Python 执行买入')
    with pytest.raises(ValueError):parse_description('5日均线上穿20日均线买入，下穿卖出，同时加十倍杠杆')


def test_evidence_raw_snapshot_and_conflicting_quote_refusal(tmp_path):
    store=Store(tmp_path/'db')
    q=quote()
    first=evidence.save_evidence(store,'quotes','测试','https://example.test',{'raw':'retained'},{'600000':q},'verified')
    second=evidence.save_evidence(store,'quotes','测试','https://example.test',{}, {'600000':{**q,'price':10.1}},'verified')
    assert store.get('evidence',first['id'])['raw']=={'raw':'retained'}
    with pytest.raises(ValueError,match='冲突'):evidence.get_quotes(store,[first['id'],second['id']])


def history_stub(store,ticker,start,end):
    normalized={'ticker':ticker,'bars':sample_bars(),'adjustment':'none'}
    item=evidence.save_evidence(store,'history','模拟公开日线','https://example.test',normalized,normalized,'verified')
    return {'evidence_id':item['id'],**normalized,'quality':'verified'}


def test_strategy_workflow_requires_review_and_saves_results(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    monkeypatch.setattr(evidence,'collect_history',history_stub)
    run=c.post('/api/v1/finance/runs',json={'kind':'strategy','tickers':['600000'],'description':'5日均线上穿20日均线买入，下穿卖出','start':'2026-01-01','end':'2026-03-01'}).json()
    process(store,store.claim())
    current=store.run(run['id'])
    assert current['status']=='waiting_approval',current
    assert store.list('experiment_results')==[]
    experiment_id=current['outputs']['draft']['data']['experiment_id']
    # Calling the same tool directly cannot bypass review.
    direct=c.post('/api/v1/runs',json={'tool_id':'finance.backtest','input':{'experiment_id':experiment_id}}).json()
    process(store,store.claim())
    assert store.run(direct['id'])['status']=='failed'
    c.post(f'/api/v1/runs/{run["id"]}/approvals/review',json={'approved':True})
    process(store,store.claim())
    current=store.run(run['id'])
    assert current['status']=='succeeded',current
    results=store.list('experiment_results')[0]['results']
    assert results['validation_status']=='research_only'
    assert results['stress']['stress'] is True
    assert results['base']['trades']
    assert len([e for e in store.events(run['id']) if e['type']=='tool_started' and e['tool_id']=='finance.history'])==1


def test_portfolio_workflow_runs_expert_then_irreversible_risk_gate(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    saved=c.post('/api/v1/finance/accounts',json={'account':account(1000,quantity=10000,sellable=0)}).json()
    agent=make_agent(c,tool_ids=[])
    def quotes(store,tickers):
        q=quote();item=evidence.save_evidence(store,'quotes','模拟行情','https://example.test',{}, {'600000':q},'verified')
        return {'quotes':{'600000':{**q,'evidence_id':item['id']}},'evidence_ids':[item['id']]}
    monkeypatch.setattr(evidence,'collect_quotes',quotes)
    monkeypatch.setattr(evidence,'expected_market_date',lambda **kwargs:'2026-11-25')
    monkeypatch.setattr('platform_app.model.complete',lambda *args:({'content':'{"proposals":[{"ticker":"600000","action":"buy","quantity":100000,"stop_price":9},{"ticker":"600000","action":"sell","quantity":10000},{"ticker":"600000","action":"hold"}]}'},{}))
    run=c.post('/api/v1/finance/runs',json={'kind':'portfolio','account_id':saved['id'],'agent_id':agent['id']}).json()
    # Account edits after enqueue must not alter the valuation or sellable shares.
    c.post('/api/v1/finance/accounts',json={'id':saved['id'],'account':account(500000,quantity=0)})
    process(store,store.claim())
    current=store.run(run['id'])
    assert current['status']=='waiting_approval',current
    decision=store.list('decisions')[0]
    assert decision['account_version']==1
    assert all(d['quantity']==0 for d in decision['proposals'])
    assert c.post(f'/api/v1/finance/decisions/{decision["id"]}/choice',json={'alternative':0}).status_code==422
    assert c.post(f'/api/v1/finance/decisions/{decision["id"]}/choice',json={'alternative':2}).status_code==200
    assert c.post(f'/api/v1/finance/decisions/{decision["id"]}/review',json={'note':'因已有重仓且新购不可卖，维持现状'}).status_code==200


def test_daily_report_only_uses_persisted_sources(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    def news(store,query,tickers):
        item=evidence.save_evidence(store,'news','模拟来源','https://example.test/story','原始材料',{'title':'原始标题','text':'600000 发布公告'},'collected')
        return {'articles':[{'evidence_id':item['id'],'title':'伪造标题'}]}
    monkeypatch.setattr(evidence,'collect_news',news)
    saved=c.post('/api/v1/finance/accounts',json={'account':account(quantity=100,sellable=100)}).json()
    run=c.post('/api/v1/finance/runs',json={'kind':'daily','account_id':saved['id']}).json()
    process(store,store.claim())
    assert store.run(run['id'])['status']=='succeeded'
    material=store.list('financial_reports')[0]['materials'][0]
    assert material['title']=='原始标题'
    assert material['published_at'] is None
    assert material['related_holdings']==['600000']
    assert store.get('evidence',material['evidence_id'])['raw']=='原始材料'


def test_account_import_rejects_invalid_sellable_and_keeps_leading_zero(tmp_path):
    c=TestClient(create_app(tmp_path/'db'))
    assert c.post('/api/v1/finance/accounts',json={'account':account(quantity=100,sellable=200)}).status_code==422
    result=c.post('/api/v1/finance/accounts/import-csv',json={'cash':100000,'csv':'ticker,quantity,sellable,cost\n000001,100,0,10\n'}).json()
    assert result['account']['positions'][0]['ticker']=='000001'


def test_public_article_adapter_preserves_time_and_groups_copies(tmp_path,monkeypatch):
    import json
    from skills import web_sources
    store=Store(tmp_path/'db')
    article={'props':{'pageProps':{'articleDetail':{'title':'公告原题','content':'<p>600000 发布公告</p>','ctime':1795612403}}}}
    raw='<html>网站导航<script id="__NEXT_DATA__" type="application/json">'+json.dumps(article)+'</script></html>'
    monkeypatch.setattr(web_sources,'search_financial_web',lambda *a,**k:{'results':[{'title':'链接标题','url':'https://www.cls.cn/detail/123','source':'财联社'}]})
    monkeypatch.setattr(web_sources,'_fetch_text',lambda *a,**k:raw)
    first=evidence.collect_news(store,'公告',['600000'])
    second=evidence.collect_news(store,'公告',['600000'])
    assert first['articles'][0]['excerpt']=='600000 发布公告'
    assert first['articles'][0]['published_at'].startswith('2026-11-25')
    from platform_app.finance.events import extract_materials
    extracted_first=extract_materials(store,first['articles'])
    extracted_second=extract_materials(store,second['articles'])
    assert extracted_first['events'][0]['id']==extracted_second['events'][0]['id']
    assert len(store.list('financial_events'))==1
    assert len(store.list('financial_events')[0]['evidence_ids'])==2
    assert store.get('evidence',first['articles'][0]['evidence_id'])['raw']==raw


def test_public_quote_parser_and_expected_date():
    from zoneinfo import ZoneInfo
    fields=['']*50
    for index,value in {1:'普通股票',2:'600000',3:'10',4:'10',6:'1000',30:'20261125160000',47:'11',48:'9'}.items():fields[index]=value
    result=evidence.parse_tencent_quote('v_sh600000="'+'~'.join(fields)+'";','600000')
    assert result['market_date']=='2026-11-25'
    fields[47]='20'
    with pytest.raises(ValueError):evidence.parse_tencent_quote('v_sh600000="'+'~'.join(fields)+'";','600000')
    assert evidence.expected_market_date(datetime(2026,11,23,9,tzinfo=ZoneInfo('Asia/Shanghai')))=='2026-11-20'


def test_failed_data_collection_never_returns_demo(tmp_path,monkeypatch):
    import httpx
    store=Store(tmp_path/'db')
    def fail(*a,**k):raise httpx.ConnectError('offline')
    monkeypatch.setattr(evidence,'request',fail)
    assert evidence.collect_quotes(store,['600000'])['quotes']=={}
    history=evidence.collect_history(store,'600000','2026-01-01','2026-03-01')
    assert history['bars']==[] and history['quality']=='unavailable'
    assert all(e['quality']=='unavailable' for e in store.list('evidence'))


def test_position_limit_applies_after_fees_and_large_request_is_bounded():
    a=account(100000)
    a['policy']={'max_position_pct':25,'risk_per_trade_pct':10}
    result=evaluate(a,{'ticker':'600000','action':'buy','quantity':1000000000,'stop_price':9.9999},{'600000':quote()},'2026-11-25')
    assert result['status']=='eligible'
    assert result['quantity']*10 <= (100000-result['estimated_fees'])*.25
    assert result['quantity']==2400
