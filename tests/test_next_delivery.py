import json
from datetime import date,datetime,timedelta
import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.store import Store
from platform_app.runtime import process
from platform_app.finance.evidence import save_evidence
from platform_app.finance.quality import fingerprint


def history(store,count=160):
    day=date(2026,1,5);bars=[]
    while len(bars)<count:
        if day.weekday()<5:
            i=len(bars);p=10+(i%30)*.03
            bars.append({'date':day.isoformat(),'open':p,'close':p,'high':p+.2,'low':p-.2,'volume':100000})
        day+=timedelta(days=1)
    return save_evidence(store,'history','测试冻结数据','https://example.test/history',bars,{'ticker':'600000','bars':bars},'verified'),bars


def study_payload(e,b):
    return {'name':'test','history_id':e['id'],'configuration':{'kind':'ma_cross','fast':3,'slow':10},'train_start':b[15]['date'],'train_end':b[64]['date'],
        'validation_start':b[65]['date'],'validation_end':b[114]['date'],'test_start':b[115]['date'],'test_end':b[159]['date'],
        'fast_values':[3,5],'slow_values':[10,12],'walk_train_sessions':40,'walk_test_sessions':20}


def test_oos_complete_trials_and_holdout_does_not_choose_parameters(tmp_path):
    app=create_app(tmp_path/'db');s=app.state.store;e,b=history(s)
    with TestClient(app) as c:
        spec=study_payload(e,b);d=c.post('/api/v1/finance/research',json=spec);assert d.status_code==200,d.text
        study=d.json();r=c.post('/api/v1/finance/research/'+study['id']+'/runs',json={'request_key':'one'}).json();process(s,s.claim())
        assert s.run(r['id'])['status']=='succeeded',s.run(r['id']).get('error')
        result=c.get('/api/v1/finance/research/'+study['id']+'/results').json()['results'][0]
        assert len(result['attempts'])==4 and len(result['walk_forward'])==3
        assert all(t['train']['status']==t['validation']['status']=='completed' for t in result['attempts'])
        assert result['test']['equity'][0]['date']==b[115]['date']
        for bar in b[115:]:
            for key in ('open','close','high','low'):bar[key]*=1.4
        e2=save_evidence(s,'history','perturbed','https://example.test/history',b,{'ticker':'600000','bars':b},'verified')
        fork=c.post('/api/v1/finance/research',json={**spec,'history_id':e2['id'],'parent_id':study['id']}).json()
        r2=c.post('/api/v1/finance/research/'+fork['id']+'/runs',json={}).json();process(s,s.claim())
        second=s.get('research_results',r2['id'])
        assert result['selected']==second['selected']
        assert [x['result']['metrics'] for x in result['walk_forward']]==[x['result']['metrics'] for x in second['walk_forward']]
        assert s.get('research_studies',study['id'])['history_snapshot']['normalized']['bars'][115]['close']!=b[115]['close']
        assert c.put('/api/v1/finance/research/'+study['id'],json=spec).status_code==405
        assert c.post('/api/v1/finance/research',json={**spec,'test_start':spec['train_end']}).status_code==422


def setup_book(store,bars):
    account=store.save('accounts',{'account':{'name':'paper','cash':100000,'positions':[],'policy':{'max_position_pct':25,'max_exposure_pct':80,'risk_per_trade_pct':1,'commission_rate':.0003,'minimum_commission':5}}})
    cal={'source':'测试','source_url':'https://example.test','source_note':'fixture','start':bars[0]['date'],'end':bars[-1]['date'],'sessions':[b['date'] for b in bars]}
    store.save('market_calendars',{**cal,'content_hash':fingerprint(cal)},'CN')
    return account


def test_forward_ledgers_t1_independent_branches_and_idempotency(tmp_path):
    app=create_app(tmp_path/'db');s=app.state.store;e,b=history(s);a=setup_book(s,b)
    with TestClient(app) as c:
        book=c.post('/api/v1/finance/forward',json={'name':'replay','account_id':a['id'],'mode':'replay','initial_date':b[0]['date']}).json();url='/api/v1/finance/forward/'+book['id']
        proposal={'ticker':'600000','action':'buy','quantity':100,'stop_price':9,'reason':'test'}
        assert c.post(url+'/orders',json={'branch':'agent','proposal':proposal,'request_key':'bad'}).status_code==422
        for key,p in [('buy',proposal),('sell',{**proposal,'action':'sell','stop_price':None})]:
            assert c.post(url+'/orders',json={'branch':'user','proposal':p,'request_key':key}).status_code==200
        payload={'market_date':b[1]['date'],'history_ids':[e['id']],'request_key':'day1'}
        settled=c.post(url+'/advance',json=payload);assert settled.status_code==200,settled.text
        first=settled.json();again=c.post(url+'/advance',json=payload).json()
        assert first['version']==again['version']
        assert [o['status'] for o in first['orders']]==['filled','rejected']
        assert first['branches']['agent']['cash']==100000
        assert first['branches']['user']['positions'][0]['sellable']==0
        c.post(url+'/orders',json={'branch':'user','proposal':{**proposal,'action':'sell','stop_price':None},'request_key':'sell2'})
        next_day=c.post(url+'/advance',json={**payload,'market_date':b[2]['date'],'request_key':'day2'});assert next_day.status_code==200,next_day.text
        assert next_day.json()['branches']['user']['positions'][0]['quantity']==0
        state=c.get(url).json();assert state['reconciliation']['balanced'] and state['reconciliation']['observed_calendar_days']==0
        assert 'fill' in c.get(url+'/export').text
        assert c.post(url+'/advance',json={**payload,'market_date':b[5]['date'],'request_key':'skip'}).status_code==422


def test_real_forward_disallows_backfill(tmp_path,monkeypatch):
    from platform_app.finance import forward
    from zoneinfo import ZoneInfo
    s=Store(tmp_path/'db');e,b=history(s);a=setup_book(s,b)
    monkeypatch.setattr(forward,'clock',lambda:datetime.fromisoformat(b[2]['date']+'T17:00:00').replace(tzinfo=ZoneInfo('Asia/Shanghai')))
    with pytest.raises(ValueError,match='回填'): forward.create_book(s,forward.Book(name='real',account_id=a['id'],mode='forward',initial_date=b[0]['date']))


def entity(key,kind,name,ticker=None):
    return {'id':key,'kind':kind,'name':name,'ticker':ticker,'valid_from':'2026-01-01','source_url':'https://example.test/mapping','note':'人工核对'}


def test_dated_association_ambiguity_and_correction(tmp_path):
    app=create_app(tmp_path/'db');s=app.state.store
    a=s.save('accounts',{'account':{'name':'test','cash':1000,'positions':[{'ticker':'510300','quantity':100,'sellable':100,'cost':4}]}})
    ev=save_evidence(s,'news','source','https://example.test/article','共同名称发布公告。',{'title':'公告','text':'共同名称发布公告。'},'collected',published_at='2026-02-01T09:00:00+08:00')
    from platform_app.finance.events import extract_materials
    event=extract_materials(s,[{'evidence_id':ev['id']}])['events'][0]
    with TestClient(app) as c:
        prefix='/api/v1/finance/associations'
        for item in [entity('a','company','公司甲','600000')|{'aliases':['共同名称']},entity('b','company','公司乙','600001')|{'aliases':['共同名称']},entity('idx','index','沪深指数'),entity('fund','etf','沪深ETF','510300')]:
            assert c.post(prefix+'/entities',json=item).status_code==200
        mapping={'source_id':'a','target_id':'idx','valid_from':'2026-01-01','source_url':'https://example.test','note':'入选指数'}
        m=c.post(prefix+'/mappings',json=mapping).json()
        c.post(prefix+'/mappings',json={**mapping,'source_id':'fund'})
        payload={'event_id':event['id'],'account_id':a['id']}
        r=c.post(prefix+'/impacts',json=payload).json();assert r['matches'][0]['classification']=='needs_review'
        resolved=c.post(prefix+'/impacts',json={**payload,'resolved_entity_ids':['a'],'resolution_note':'核对原文公司主体'}).json()
        assert resolved['matches'][0]['classification']=='indirect'
        c.post(prefix+'/mappings',json={**mapping,'id':m['id'],'valid_to':'2026-01-31','note':'更正退出日期'})
        records=c.get(prefix).json();old=next(r for r in records['reports'] if r['id']==resolved['id'])
        assert old['needs_recompute'] and old['matches'][0]['classification']=='indirect'
        new=c.post(prefix+'/impacts',json={**payload,'resolved_entity_ids':['a'],'resolution_note':'重新核对'}).json()
        assert new['matches'][0]['classification']!='indirect'


def test_evaluation_shared_evidence_and_honest_metrics(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');s=app.state.store;e,b=history(s);a=setup_book(s,b)
    docs=[save_evidence(s,'news','test','https://example.test/'+str(i),'公司发布经营公告。',{'title':'公告'+str(i),'text':'公司发布经营公告。'},'collected',published_at='2026-01-05T09:00:00+08:00') for i in range(2)]
    seen=[]
    answer={'claims':[{'evidence_id':docs[0]['id'],'quote':'公司发布经营公告。'}],'groups':[[d['id'] for d in docs]],'fresh_ids':[docs[0]['id']],'proposals':[{'ticker':'600000','action':'buy','quantity':100,'stop_price':9}]}
    def complete(connection,messages,tools):
        value=json.loads(messages[-1]['content'])['input'];seen.append(value)
        assert 'labels' not in json.dumps(value) and len(value['documents'])==2
        return {'content':json.dumps(answer,ensure_ascii=False)},{'prompt_tokens':10,'completion_tokens':20}
    monkeypatch.setattr('platform_app.model.complete',complete)
    with TestClient(app) as c:
        model=c.post('/api/v1/connections',json={'name':'test','kind':'model','base_url':'https://example.test/v1','model':'test'}).json()
        spec={'name':'benchmark','evidence_ids':[d['id'] for d in docs],'account_id':a['id'],'connection_id':model['id'],'as_of':'2026-01-06',
            'labels':[{'evidence_id':d['id'],'fact_group':str(i),'is_new':False,'note':'人工核对为不同事实旧闻'} for i,d in enumerate(docs)]}
        response=c.post('/api/v1/finance/evaluations',json=spec);assert response.status_code==200,response.text
        benchmark=response.json();r=c.post('/api/v1/finance/evaluations/'+benchmark['id']+'/runs',json={}).json();process(s,s.claim())
        assert s.run(r['id'])['status']=='succeeded',s.run(r['id']).get('error')
        result=s.get('evaluation_results',r['id']);assert len(result['arms'])==3 and len(seen)==4
        assert seen[0]['documents']==seen[-1]['documents']
        single=result['arms'][1];assert single['metrics']['false_merges']==1 and single['metrics']['old_as_new']==1
        assert single['metrics']['violations']==1 and single['cost'] is None
        from platform_app.finance.evaluation import score
        assert score(benchmark,{'claims':[],'groups':[],'fresh_ids':[],'proposals':[]})['evidence_validity'] is None

def test_book_corporate_actions_dividends_and_transaction_rollback(tmp_path):
    app=create_app(tmp_path/'db');s=app.state.store;e,b=history(s);a=setup_book(s,b)
    account={**a['account'],'positions':[{'ticker':'600000','quantity':100,'sellable':100,'cost':10}]}
    a=s.save('accounts',{'account':account},a['id'])
    action={'ticker':'600000','kind':'distribution','announced_at':b[0]['date'],'effective_date':b[1]['date'],'pay_date':b[2]['date'],
        'cash_per_share':1,'share_multiplier':2,'source':'test','source_url':'https://example.test'}
    s.save('corporate_actions',{**action,'content_hash':fingerprint(action)},'distribution')
    for bar in b[1:]:
        for k in ('open','close','high','low'): bar[k]=(bar[k]-1)/2
    e=save_evidence(s,'history','test','https://example.test',b,{'ticker':'600000','bars':b},'verified')
    with TestClient(app) as c:
        book=c.post('/api/v1/finance/forward',json={'name':'actions','account_id':a['id'],'mode':'replay','initial_date':b[0]['date']}).json();url='/api/v1/finance/forward/'+book['id']
        first=c.post(url+'/advance',json={'market_date':b[1]['date'],'history_ids':[e['id']],'request_key':'one'});assert first.status_code==200,first.text
        assert first.json()['branches']['user']['positions'][0]['quantity']==200
        assert first.json()['branches']['user']['cash']==100000
        assert first.json()['equity'][-1]['receivable']==100
        before=first.json()['version']
        bad=c.post(url+'/advance',json={'market_date':b[3]['date'],'history_ids':[e['id']],'request_key':'skip'})
        assert bad.status_code==422 and c.get(url).json()['version']==before
        second=c.post(url+'/advance',json={'market_date':b[2]['date'],'history_ids':[e['id']],'request_key':'two'}).json()
        assert second['branches']['user']['cash']==100100 and second['equity'][-1]['receivable']==0
        assert c.get(url).json()['reconciliation']['balanced']
        s.save('corporate_actions',{**action,'cash_per_share':2,'content_hash':'changed'},'distribution')
        assert c.post(url+'/references',json={}).status_code==422
        assert c.get(url).json()['version']==second['version']


def test_real_forward_only_elapsed_sessions_count(tmp_path,monkeypatch):
    from platform_app.finance import forward
    from zoneinfo import ZoneInfo
    s=Store(tmp_path/'db');e,b=history(s);a=setup_book(s,b)
    current=[datetime.fromisoformat(b[0]['date']+'T17:00:00').replace(tzinfo=ZoneInfo('Asia/Shanghai'))]
    monkeypatch.setattr(forward,'clock',lambda:current[0]);monkeypatch.setattr(forward,'now',lambda:current[0].isoformat())
    book=forward.create_book(s,forward.Book(name='forward',account_id=a['id']))
    order=forward.Order(branch='user',proposal={'ticker':'600000','action':'buy','quantity':100,'stop_price':9},request_key='buy')
    forward.submit(s,book['id'],order)
    settle=forward.Advance(market_date=b[1]['date'],history_ids=[e['id']],request_key='next')
    with pytest.raises(ValueError,match='真实经过'): forward.advance(s,book['id'],settle)
    current[0]=datetime.fromisoformat(b[1]['date']+'T17:00:00').replace(tzinfo=ZoneInfo('Asia/Shanghai'))
    result=forward.advance(s,book['id'],settle)
    checks=forward.reconcile(result)
    assert checks['observed_calendar_days']==1 and checks['observed_sessions']==1
    assert result['orders'][0]['status']=='filled'


def test_forward_concurrent_same_request_commits_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from platform_app.finance.forward import create_book,Book,submit,Order
    s=Store(tmp_path/'db');e,b=history(s);a=setup_book(s,b)
    book=create_book(s,Book(name='concurrency',account_id=a['id'],mode='replay',initial_date=b[0]['date']))
    order=Order(branch='user',proposal={'ticker':'600000','action':'hold'},request_key='same')
    with ThreadPoolExecutor(max_workers=2) as pool: results=list(pool.map(lambda _:submit(s,book['id'],order),range(2)))
    assert len(s.get('forward_books',book['id'])['orders'])==1
    assert results[0]['version']==results[1]['version']
    with pytest.raises(ValueError,match='不同订单'): submit(s,book['id'],order.model_copy(update={'note':'changed'}))


def test_temporal_versions_do_not_rewrite_old_entity_name(tmp_path):
    from platform_app.finance.associations import dated_records,published_day
    s=Store(tmp_path/'db');old=entity('company','company','原公司','600000')
    s.save('entities',old,'company')
    s.save('entities',{**old,'name':'新公司','valid_from':'2026-06-01'},'company')
    assert dated_records(s,'entities','2026-03-01')[0]['name']=='原公司'
    assert dated_records(s,'entities','2026-07-01')[0]['name']=='新公司'
    s.save('entities',{**old,'name':'新公司','valid_from':'2026-06-01','valid_to':'2026-08-01'},'company')
    assert dated_records(s,'entities','2026-09-01')==[]
    assert published_day('2026-01-01T20:00:00Z')=='2026-01-02'


def test_evaluation_model_failure_is_visible_not_zero_cost(tmp_path,monkeypatch):
    from platform_app.finance.evaluation import prepare,Benchmark,execute
    from platform_app.tools import seed
    from platform_app.runtime import snapshot
    s=Store(tmp_path/'db');seed(s);e,b=history(s);a=setup_book(s,b)
    docs=[save_evidence(s,'news','test','https://example.test/'+str(i),'原文',{'title':'title','text':'这是一份测试公告原文。'},'collected') for i in range(2)]
    model=s.save('connections',{'name':'test','kind':'model','base_url':'https://example.test/v1','model':'test'})
    benchmark=prepare(s,Benchmark(name='failure',evidence_ids=[d['id'] for d in docs],account_id=a['id'],connection_id=model['id'],as_of='2026-01-05',labels=[{'evidence_id':d['id'],'fact_group':str(i),'is_new':False,'note':'缺少日期不算新消息'} for i,d in enumerate(docs)]))
    monkeypatch.setattr('platform_app.model.complete',lambda *a:(_ for _ in ()).throw(ValueError('provider unavailable')))
    run=s.new_run({'evaluation_id':benchmark['id'],'tool_id':'research.evaluate','input':{'benchmark_id':benchmark['id'],'version':1},'snapshot':snapshot(s,'research.evaluate')});process(s,s.claim())
    result=s.get('evaluation_results',run['id'])
    assert all(a['status']=='failed' and a['cost'] is None for a in result['arms'][1:])
    assert s.run(run['id'])['usage']['unknown_calls']==2
    with pytest.raises(ValueError,match='显式发起'):
        execute(s,{'id':run['id']},{'benchmark_id':benchmark['id'],'version':1})
