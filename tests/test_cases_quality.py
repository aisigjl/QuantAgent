from datetime import datetime
import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.runtime import process
from platform_app.finance.quality import market_date, compare_quotes

@pytest.mark.parametrize('case',['stock','portfolio','daily','team'])
def test_offline_case_uses_queue_and_no_network(tmp_path,monkeypatch,case):
    def forbidden(*a,**k): raise AssertionError('offline must not access network')
    import httpx
    monkeypatch.setattr(httpx.HTTPTransport,'handle_request',forbidden)
    app=create_app(tmp_path/'db');store=app.state.store
    with TestClient(app) as client:
        d=client.post('/api/v1/cases/'+case+'/instantiate',json={}).json()
        assert store.runs()==[]
        r=client.post('/api/v1/cases/drafts/'+d['id']+'/runs',json={'version':d['version'],'request_key':'case'});assert r.status_code==200,r.text
        run=r.json();process(store,store.claim())
        result=store.run(run['id'])
        if result['status']=='waiting_approval':
            reply=client.post('/api/v1/runs/'+run['id']+'/approvals/review',json={'approved':True});assert reply.status_code==200,reply.text
            process(store,store.claim());result=store.run(run['id'])
        assert result['status']=='succeeded',result.get('error',result)
        assert result['demo']
        assert store.artifacts(run['id'])
        assert all(e['quality']=='demo' for e in store.list('evidence'))
        rerun=client.post('/api/v1/runs/'+run['id']+'/rerun',json={'title':'再次演示'}).json()
        assert rerun['demo'] and rerun['case_version']==1 and rerun['case_id']==d['id']
        assert rerun['snapshot']==run['snapshot']
        assert client.post('/api/v1/cases/drafts/'+d['id']+'/runs',json={'version':d['version'],'request_key':'case'}).json()['id']==run['id']

def test_live_case_requires_explicit_permissions(tmp_path):
    with TestClient(create_app(tmp_path/'db')) as c:
        d=c.post('/api/v1/cases/stock/instantiate',json={'mode':'live'}).json()
        r=c.post('/api/v1/cases/drafts/'+d['id']+'/runs',json={'version':1})
        assert r.status_code==422 and '授权' in r.text

def test_calendar_holiday_and_coverage():
    c={'start':'2026-09-30','end':'2026-10-09','sessions':['2026-09-30','2026-10-09']}
    assert market_date(c,datetime(2026,10,8,17))=='2026-09-30'
    assert market_date(c,datetime(2026,10,9,15))=='2026-09-30'
    assert market_date(c,datetime(2026,10,9,16))=='2026-10-09'
    with pytest.raises(ValueError):market_date(c,datetime(2026,10,10,17))

def test_source_conflict_and_wrong_date():
    a={'ticker':'600000','market_date':'2026-11-25','price':10,'prev_close':10}
    b={**a,'basis':'raw'}
    assert compare_quotes(a,b)=='consistent'
    assert compare_quotes(a,{**b,'price':10.02})=='conflict'
    assert compare_quotes(a,{**b,'market_date':'2026-11-24'})=='incomparable'

def test_corporate_action_cash_and_shares_and_no_future_leak():
    from platform_app.finance.strategy import simulate, Strategy, action_adjusted_signals
    from datetime import date,timedelta
    bars=[];day=date(2026,6,1)
    while len(bars)<35:
        if day.weekday()<5: bars.append({'date':day.isoformat(),'open':10,'high':11,'low':9,'close':10,'volume':100000})
        day+=timedelta(days=1)
    ex=bars[27]['date'];pay=bars[29]['date']
    action={'ticker':'600000','kind':'distribution','announced_at':bars[20]['date'],'effective_date':ex,'pay_date':pay,'cash_per_share':1,'share_multiplier':2,'source':'test','source_url':'https://example.test'}
    for b in bars[27:]: b.update(open=4.5,close=4.5,high=5,low=4)
    config=Strategy(kind='ma_cross').model_dump()
    r=simulate('600000',bars,config,'fixture',baseline=True,corporate_actions=[action])
    pre=r['equity'][26];post=r['equity'][27];paid=r['equity'][29]
    assert pre['quantity']>0
    assert post['quantity']==pre['quantity']*2
    assert post['cash']==pre['cash']
    assert post['dividend_receivable']==pre['quantity']
    assert post['equity']==pre['equity']
    assert paid['cash']==pre['cash']+pre['quantity']
    assert paid['dividend_receivable']==0
    modified={**action,'cash_per_share':2}
    assert action_adjusted_signals(bars,config,[action])[:27]==action_adjusted_signals(bars,config,[modified])[:27]
    with pytest.raises(ValueError,match='退市'):
        simulate('600000',bars,config,'fixture',corporate_actions=[{**action,'kind':'delisting','cash_per_share':0,'share_multiplier':1}])

def test_calendar_import_versions_and_missing_calendar_blocks_quotes(tmp_path,monkeypatch):
    from platform_app.finance.evidence import collect_quotes
    app=create_app(tmp_path/'db');s=app.state.store
    monkeypatch.setattr('platform_app.finance.evidence.request',lambda *a,**k:pytest.fail('missing calendar must stop before fetching'))
    assert collect_quotes(s,['600000'])['quotes']=={}
    with TestClient(app) as c:
        payload={'source':'核对样例','source_url':'https://example.test/calendar','source_note':'测试长假','start':'2026-09-30','end':'2026-10-09','sessions':['2026-09-30','2026-10-09']}
        first=c.post('/api/v1/finance/data-quality/calendar',json=payload).json()
        second=c.post('/api/v1/finance/data-quality/calendar',json=payload).json()
        assert first['version']==1 and second['version']==2
        assert s.get('market_calendars','CN',1)['content_hash']==first['content_hash']

def test_dashboard_refresh_does_not_call_model(tmp_path,monkeypatch):
    from web.services import market_service as m
    monkeypatch.setattr(m,'CACHE_FILE',tmp_path/'cache.json')
    monkeypatch.setattr(m,'_ensure_data_dir',lambda:None)
    monkeypatch.setattr(m,'fetch_market_data',lambda:{'indices':[{'name':'sample'}]})
    monkeypatch.setattr(m,'generate_ai_analysis',lambda data:pytest.fail('refresh must not call model'))
    monkeypatch.setattr(m,'_atomic_write',lambda path,data:path.write_text(__import__('json').dumps(data)))
    assert m.get_cached_market_analysis(force_refresh=True,analyze=False)['analysis_at'] is None

def test_real_stock_case_calls_selected_model_without_demo(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');store=app.state.store
    from platform_app.cases import demo_data
    fixture=demo_data(store,{'snapshot':{'demo':{'ticker':'600000','market_date':'2026-11-25'}}},'history',{})
    e=store.get('evidence',fixture['evidence_id'])
    e=store.save('evidence',{**e,'quality':'verified'})
    monkeypatch.setattr('platform_app.finance.evidence.collect_history',lambda *a,**k:{'evidence_id':e['id']})
    calls=[]
    def complete(connection,messages,tools):
        calls.append(connection['model']);return {'content':'来自真实运行分支的测试回复'}, {'prompt_tokens':10,'completion_tokens':5}
    monkeypatch.setattr('platform_app.model.complete',complete)
    with TestClient(app) as c:
        model=c.post('/api/v1/connections',json={'name':'test','kind':'model','base_url':'https://example.test/v1','model':'chosen-model'}).json()
        d=c.post('/api/v1/cases/stock/instantiate',json={'mode':'live','connection_id':model['id'],'authorized_tools':['finance.history','finance.technical']}).json()
        r=c.post('/api/v1/cases/drafts/'+d['id']+'/runs',json={'version':1}).json()
        process(store,store.claim())
        assert store.run(r['id'])['status']=='succeeded'
        assert calls==['chosen-model']
        assert 'demo' not in r['snapshot']

def test_binding_is_opt_in_and_queued_chat_is_audited(tmp_path,monkeypatch):
    from platform_app.classic_bridge import chat_adapter
    from tests.test_agents import make_agent
    app=create_app(tmp_path/'db');store=app.state.store
    monkeypatch.setenv('TRADEAI_DB',str(tmp_path/'db'))
    with TestClient(app) as c:
        assert chat_adapter([]) is None
        agent=make_agent(c,tool_ids=[])
        c.post('/api/v1/classic-bindings',json={'agent_id':agent['id']})
        adapter=chat_adapter([{'role':'user','content':'previous'}])
        stream=adapter.chat_stream('new question')
        assert next(stream)['type']=='tool_call'
        monkeypatch.setattr('platform_app.model.complete',lambda *a:({'content':'answer'},{}))
        process(store,store.claim())
        events=list(stream)
        assert events[-1]['type']=='final' and 'answer' in events[-1]['content']
        assert store.runs()[0]['origin']=='classic_chat'
