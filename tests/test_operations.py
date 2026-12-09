import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from platform_app.api import create_app
from platform_app.execution import usage_summary
from platform_app.migration import migrate_one
from platform_app.recovery import worker_lock, mark_interrupted
from platform_app.runtime import process
from platform_app.store import Store
from tests.test_agents import make_agent, model_service
from tests.test_workflows import publish, parallel_graph, start


def worker(db, script=None):
    args=[sys.executable,'-c',script] if script else [sys.executable,'-m','platform_app.worker','--once']
    return subprocess.run(args,env={**os.environ,'TRADEAI_DB':str(db),'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=15)


@pytest.mark.parametrize('workflow',[False,True])
def test_process_death_recovers_completed_model_calls_without_new_billing(tmp_path,model_service,workflow):
    db=tmp_path/'db';app=create_app(db);c=TestClient(app);store=app.state.store
    conn=c.post('/api/v1/connections',json={'name':'test','kind':'model','base_url':model_service[0],'model':'test',
        'pricing':{'currency':'CNY','input_per_million':2,'output_per_million':6}}).json()
    agent=make_agent(c,conn)
    if workflow:
        _,version=publish(c,parallel_graph(1,kind='agent',agent_id=agent['id']))
        run=start(c,version)
    else:run=c.post(f'/api/v1/agents/{agent["id"]}/runs',json={}).json()
    script="""import os,sys
from platform_app.store import Store
Store.artifact=lambda *args,**kwargs:os._exit(77)
from platform_app.worker import main
sys.argv=['worker','--once']
main()
"""
    assert worker(db,script).returncode==77
    assert store.run(run['id'])['status']=='running'
    assert len(model_service[1])==2
    assert worker(db).returncode==0
    assert store.run(run['id'])['status']=='interrupted'
    # Changing current prices cannot retroactively change billed run estimates.
    c.post('/api/v1/connections',json={**conn,'pricing':{'currency':'USD','input_per_million':999,'output_per_million':999}})
    assert c.post(f'/api/v1/runs/{run["id"]}/resume').status_code==200
    assert worker(db).returncode==0
    recovered=store.run(run['id'])
    assert recovered['status']=='succeeded',recovered
    assert len(model_service[1])==2
    assert len(store.artifacts(run['id']))==1
    assert recovered['usage']['calls']==3
    assert recovered['usage']['cost']==pytest.approx(.00024)
    assert recovered['usage']['currency']=='CNY'
    assert recovered['usage']['prompt_tokens']==60
    assert recovered['usage']['completion_tokens']==20
    if not workflow:
        assert len([e for e in store.events(run['id']) if e['type']=='model_reused'])==2


def test_unknown_model_request_blocks_resume_and_requires_rerun_ack(tmp_path):
    db=tmp_path/'db';app=create_app(db);c=TestClient(app);store=app.state.store
    agent=make_agent(c)
    run=c.post(f'/api/v1/agents/{agent["id"]}/runs',json={}).json()
    script="""import os,sys
from platform_app import model
model.complete=lambda *args,**kwargs:os._exit(78)
from platform_app.worker import main
sys.argv=['worker','--once']
main()
"""
    assert worker(db,script).returncode==78
    assert worker(db).returncode==0
    assert store.run(run['id'])['status']=='interrupted'
    assert store.run(run['id'])['usage']['unknown_calls']==1
    assert c.post(f'/api/v1/runs/{run["id"]}/resume').status_code==422
    assert c.post(f'/api/v1/runs/{run["id"]}/rerun',json={}).status_code==422
    assert c.post(f'/api/v1/runs/{run["id"]}/rerun',json={'acknowledge_unknown':True}).status_code==201


def test_single_worker_lock_and_idempotent_artifact(tmp_path):
    db=tmp_path/'db';app=create_app(db);c=TestClient(app);store=app.state.store
    with worker_lock(store):
        assert worker(db).returncode!=0
        assert c.get('/api/v1/system/status').json()['worker_active'] is True
    assert c.get('/api/v1/system/status').json()['worker_active'] is False
    run=c.post('/api/v1/runs',json={}).json()
    a=store.artifact(run['id'],'one',{'saved':1})
    assert store.artifact(run['id'],'two',{'saved':2})==a
    assert len(store.artifacts(run['id']))==1


def test_migration_is_repeat_safe_redacted_and_does_not_enable_skills(tmp_path,monkeypatch):
    old=tmp_path/'old';old.mkdir()
    credential='private-value-for-fixture-only'
    (old/'settings.json').write_text(json.dumps({'llm_base_url':'https://example.test/v1','llm_model':'model','llm_api_key':credential}))
    (old/'chat_history.json').write_text(json.dumps({'messages':[{'role':'assistant','content':'old answer '+credential}]}))
    skill=old/'uploaded_skills'/'sample';skill.mkdir(parents=True);(skill/'SKILL.md').write_text('# legacy instructions')
    store=Store(tmp_path/'db')
    receipts=[migrate_one(store,old,name) for name in ('settings.json','chat_history.json','uploaded_skills/sample/SKILL.md')]
    assert all(r['status']=='imported' for r in receipts)
    assert migrate_one(store,old,'chat_history.json')['status']=='already_imported'
    assert len(store.list('legacy_records'))==1
    assert store.list('legacy_records')[0]['classification']=='historical_unverified'
    assert credential not in str(store.list('legacy_records'))+str(store.list('connections'))
    assert store.list('connections')[0]['migration_status']=='credential_required'
    assert store.list('skills')[0]['status']=='draft'
    assert not store.list('skills')[0]['confirmed']
    assert len(store.list('skills'))==1
    assert credential in (old/'settings.json').read_text() # Original is untouched.
    with pytest.raises(ValueError):migrate_one(store,old,'../outside')
    saved=[]
    monkeypatch.setattr('platform_app.migration.set_secret',lambda ref,value:saved.append((ref,value)))
    second=Store(tmp_path/'otherdb')
    migrate_one(second,old,'settings.json',include_credentials=True)
    assert saved[0][1]==credential
    assert second.list('connections')[0]['credential_ref']==saved[0][0]
    assert credential not in str(second.list('connections'))


def test_missing_usage_is_unknown_not_free(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');c=TestClient(app)
    conn=c.post('/api/v1/connections',json={'name':'test','kind':'model','base_url':'http://localhost:1','model':'test',
         'pricing':{'currency':'USD','input_per_million':0,'output_per_million':0}}).json()
    agent=make_agent(c,conn)
    monkeypatch.setattr('platform_app.model.complete',lambda *a:({'content':'done'},{}))
    run=c.post(f'/api/v1/agents/{agent["id"]}/runs',json={}).json()
    process(app.state.store,app.state.store.claim())
    assert app.state.store.run(run['id'])['usage']['cost'] is None


def test_mixed_currencies_are_not_added_together(tmp_path):
    from platform_app.execution import begin,finish
    store=Store(tmp_path/'db');run=store.new_run({})
    for currency in ('CNY','USD'):
        call=begin(store,run['id'],'node',currency,{'kind':'model'})
        finish(store,call,currency,{'kind':'model','usage':{'prompt_tokens':1000000,'completion_tokens':0},
              'pricing':{'currency':currency,'input_per_million':2,'output_per_million':6}})
    usage=usage_summary(store,run['id'])
    assert usage['cost'] is None and usage['known_cost'] is None and usage['currency'] is None
    assert usage['cost_breakdown']=={'CNY':2,'USD':2}


@pytest.mark.parametrize('failure',['rate','invalid','timeout'])
def test_http_failure_is_audited_not_retried_or_leaked(tmp_path,failure):
    import threading,time
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    from platform_app.tools import execute
    from platform_app.runtime import snapshot
    calls=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            calls.append(self.path)
            if failure=='timeout':time.sleep(.1)
            self.send_response(429 if failure=='rate' else 200)
            self.end_headers()
            try:self.wfile.write(b'PRIVATE PROVIDER BODY')
            except BrokenPipeError:pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        store=Store(tmp_path/'db')
        conn=store.save('connections',{'kind':'http','base_url':f'http://127.0.0.1:{server.server_port}','timeout':.02})
        tool=store.save('tools',{'kind':'http','enabled':True,'connection_id':conn['id'],'tested_connection_version':conn['version'],
            'method':'POST','path':'/failure','input_schema':{'type':'object'}})
        run=store.new_run({'snapshot':snapshot(store,tool['id'])})
        result=execute(store,run,'tool',tool['id'],{})
        assert result['success'] is False
        assert 'PRIVATE' not in str(result)
        with pytest.raises(ValueError,match='结果不明'):execute(store,run,'tool',tool['id'],{})
        assert len(calls)==1
        assert usage_summary(store,run['id'])['unknown_calls']==1
    finally:
        server.shutdown();server.server_close();thread.join()


def test_ai_draft_uses_worker_and_worker_recovery_leaves_live_api_tests_alone(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    connection=c.post('/api/v1/connections',json={'name':'draft','kind':'model','base_url':'http://localhost:1','model':'test'}).json()
    requests=[]
    def complete(*args):requests.append(1);return {'content':'待确认的步骤与依赖'}, {'prompt_tokens':2,'completion_tokens':3}
    monkeypatch.setattr('platform_app.model.complete',complete)
    run=c.post('/api/v1/capabilities/ai-draft',json={'connection_id':connection['id'],'content':'文档'}).json()
    assert run['status']=='queued' and not requests
    live_test=store.new_run({'title':'live API test'},status='running')
    with worker_lock(store):mark_interrupted(store)
    assert store.run(live_test['id'])['status']=='running'
    process(store,store.claim())
    assert requests==[1]
    assert store.run(run['id'])['status']=='succeeded'
    assert store.run(run['id'])['usage']['prompt_tokens']==2


def test_launcher_starts_and_stops_both_processes(tmp_path):
    import socket,time
    import httpx
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    db=tmp_path/'launch.db'
    proc=subprocess.Popen([sys.executable,'main.py','--web','--db',str(db),'--port',str(port)],
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','QUANTAGENT_DATA_DIR':str(tmp_path/'classic-data'),'LLM_API_KEY':''},stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    client=httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=1,trust_env=False)
    try:
        deadline=time.monotonic()+30
        while True:
            assert proc.poll() is None
            try:
                status=client.get('/api/v1/system/status')
                if status.status_code==200 and status.json()['worker_active']:break
            except httpx.HTTPError:pass
            assert time.monotonic()<deadline
            time.sleep(.05)
        assert client.get('/', follow_redirects=True).url.path == '/studio/research'
        run=client.post('/api/v1/runs',json={'input':{'test':'launcher'}},headers={'Origin':f'http://127.0.0.1:{port}'}).json()
        while client.get('/api/v1/runs/'+run['id']).json()['status']!='succeeded':
            assert time.monotonic()<deadline
            time.sleep(.05)
        assert client.get('/api/v1/artifacts').json()[0]['data']['input']['test']=='launcher'
    finally:
        proc.terminate()
        try:proc.communicate(timeout=12)
        except subprocess.TimeoutExpired:proc.kill();proc.communicate()
        client.close()
    assert proc.returncode==0
    store=Store(db)
    with worker_lock(store):pass
    with worker_lock(store,owner='api'):pass
    # Recently closed HTTP connections must not prevent immediate reuse of the same port.
    restarted=subprocess.Popen([sys.executable,'main.py','--web','--db',str(db),'--port',str(port)],
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','QUANTAGENT_DATA_DIR':str(tmp_path/'classic-data'),'LLM_API_KEY':''},stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        deadline=time.monotonic()+30
        with httpx.Client(base_url=f'http://127.0.0.1:{port}',timeout=1,trust_env=False) as retry_client:
            while True:
                assert restarted.poll() is None
                try:
                    response=retry_client.get('/api/v1/system/status')
                    if response.status_code==200 and response.json()['worker_active']:break
                except httpx.HTTPError:pass
                assert time.monotonic()<deadline
                time.sleep(.05)
    finally:
        restarted.terminate()
        try:restarted.communicate(timeout=12)
        except subprocess.TimeoutExpired:restarted.kill();restarted.communicate()
    assert restarted.returncode==0


def test_large_results_are_referenced_and_resolved_with_run_scope(tmp_path):
    from platform_app.tools import execute
    from platform_app.runtime import snapshot
    from platform_app.workflows import resolve
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    run=store.new_run({'snapshot':snapshot(store,'builtin.echo')})
    payload={'text':'大结果'*30000}
    result=execute(store,run,'tool','builtin.echo',payload)
    assert result['data']['complete_in_context'] is False
    artifact_id=result['data']['artifact_ref']
    assert len(json.dumps(result,ensure_ascii=False))<10000
    assert store.read_artifact(artifact_id,run['id'])['data']['input']==payload
    resolved=resolve({'$ref':'nodes.first.data.input.text'},{'nodes':{'first':result}},store,run['id'])
    assert resolved==payload['text']
    assert execute(store,run,'tool','builtin.echo',payload)==result
    assert len(store.artifacts(run['id']))==1
    # Full records stay available, but list responses contain only bounded previews.
    assert len(json.dumps(c.get('/api/v1/artifacts').json()))<20000
    assert c.get('/api/v1/artifacts/'+artifact_id).json()['data']['input']==payload
    reader=store.new_run({'snapshot':snapshot(store,'builtin.read_artifact')})
    denied=execute(store,reader,'read','builtin.read_artifact',{'artifact_id':artifact_id})
    assert denied['success'] is False


def test_legacy_technical_modules_are_adapted_to_evidence(tmp_path):
    from datetime import datetime,timedelta
    from platform_app.finance.evidence import save_evidence
    from platform_app.finance.service import execute_financial
    store=Store(tmp_path/'db')
    bars=[];day=datetime(2026,1,5)
    for i in range(100):
        while day.weekday()>=5:day+=timedelta(days=1)
        price=10+i*.01
        bars.append({'date':day.date().isoformat(),'open':price,'close':price,'high':price+.1,'low':price-.1,'volume':10000+i})
        day+=timedelta(days=1)
    item=save_evidence(store,'history','test','https://example.test',bars,{'ticker':'600000','bars':bars},'verified')
    run=store.new_run({})
    report=execute_financial(store,run,'finance.technical',{'evidence_id':item['id']})
    assert report['indicators']['ma']['ma_200'] is None
    assert report['indicators']['ma']['ma_20']>10
    assert report['price_action']['success']
    assert report['currency']=='CNY'
    assert '$' not in report['price_action']['summary']
    assert '历史收盘价' in report['price_action']['summary']
    assert report['evidence_ids']==[item['id']]
    assert store.list('technical_reports')[0]['id']==report['id']


def test_legacy_model_runs_without_trace_are_not_reported_free(tmp_path):
    store=Store(tmp_path/'db')
    run=store.new_run({'snapshot':{'model':{'model':'old'}}},status='succeeded')
    assert store.run(run['id'])['usage']['cost'] is None
    assert store.run(run['id'])['usage']['cost_status']=='legacy_untracked'


def test_workflow_large_node_outputs_stay_references(tmp_path):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    graph={'name':'large','nodes':[{'id':'input','type':'input'},{'id':'output','type':'output','config':{'value':{'$ref':'nodes.input.text'}}}],
           'edges':[{'source':'input','target':'output'}]}
    _,version=publish(c,graph)
    run=start(c,version,text='大结果'*30000)
    process(store,store.claim())
    current=store.run(run['id'])
    assert current['status']=='succeeded'
    assert current['outputs']['input']['storage']=='tradeai_artifact_v1'
    ref=current['outputs']['output']['artifact_ref']
    assert store.read_artifact(ref,run['id'])['data']=='大结果'*30000
    assert len(json.dumps(current['outputs'],ensure_ascii=False))<15000


def test_builtin_schema_upgrade_preserves_old_versions(tmp_path):
    from platform_app.tools import seed
    store=Store(tmp_path/'db')
    old=store.save('tools',{'id':'finance.report','name':'old','kind':'financial','enabled':True,
        'input_schema':{'type':'object','properties':{'articles':{'type':'array'}},'additionalProperties':False}},'finance.report')
    seed(store)
    current=store.get('tools','finance.report')
    assert current['version']==old['version']+1
    assert 'extraction' in current['input_schema']['properties']
    assert store.get('tools','finance.report',old['version'])==old
    seed(store)
    assert store.get('tools','finance.report')['version']==current['version']


def test_schema_errors_do_not_persist_the_entire_input(tmp_path):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    run=c.post('/api/v1/runs',json={'tool_id':'finance.history','input':{'secret_material':'private-value'}}).json()
    process(store,store.claim())
    failed=store.run(run['id'])
    assert failed['status']=='failed'
    assert 'private-value' not in failed['error']
    assert len(failed['error'])<150
