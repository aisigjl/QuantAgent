import json
import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.runtime import process
from tests.test_capabilities import service


def draft_payload(**tool):
    return {'base_url':'https://document.example','connection_requirements':'无认证或在连接中配置凭据引用','missing':[],
        'tools':[{'name':'ai.search','method':'GET','path':'/search','query_params':{'q':'query'},
                  'input_schema':{'type':'object','properties':{'query':{'type':'string'}},'required':['query']},**tool}]}


def generate(c,store,monkeypatch,payload):
    model=c.post('/api/v1/connections',json={'name':'draft','kind':'model','base_url':'http://localhost:1','model':'test'}).json()
    monkeypatch.setattr('platform_app.model.complete',lambda *a:({'content':json.dumps(payload)},{}))
    run=c.post('/api/v1/capabilities/ai-draft',json={'connection_id':model['id'],'format':'http','content':'接口文档'}).json()
    assert run['status']=='queued'
    process(store,store.claim())
    return run


def test_document_draft_import_requires_review_test_and_enable(tmp_path,monkeypatch,service):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    run=generate(c,store,monkeypatch,draft_payload())
    conn=c.post('/api/v1/connections',json={'name':'local','kind':'http','base_url':service}).json()
    path=f'/api/v1/capabilities/http-drafts/{run["id"]}'
    assert c.get(path).json()['tools'][0]['path']=='/search'
    assert c.post(path+'/import',json={'connection_id':conn['id']}).status_code==422
    imported=c.post(path+'/import',json={'connection_id':conn['id'],'reviewed_connection':True}).json()
    tool=imported[0]
    assert not tool['enabled'] and not tool['confirmed']
    assert c.post('/api/v1/runs',json={'tool_id':tool['id'],'input':{'query':'银行'}}).status_code==422
    for action,body in [('confirm',{}),('test',{'query':'银行'}),('enable',{})]:
        assert c.post(f'/api/v1/tools/{tool["id"]}/{action}',json=body).status_code==200
    retry=c.post(path+'/import',json={'connection_id':conn['id'],'reviewed_connection':True}).json()[0]
    assert retry['id']==tool['id'] and retry['enabled'] is True
    launched=c.post('/api/v1/runs',json={'tool_id':tool['id'],'input':{'query':'ETF'}}).json()
    process(store,store.claim())
    assert store.run(launched['id'])['status']=='succeeded'


@pytest.mark.parametrize('defect',['missing','duplicate','secret','bad_schema'])
def test_invalid_ai_draft_cannot_partially_import(tmp_path,monkeypatch,defect):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    payload=draft_payload()
    if defect=='missing':payload['missing']=['缺少参数说明']
    if defect=='duplicate':payload['tools']*=2
    if defect=='secret':payload['tools'].append({'name':'secret','api_key':'do-not-store'})
    if defect=='bad_schema':payload['tools'][0]['input_schema']={'type':'not_a_type'}
    run=generate(c,store,monkeypatch,payload)
    conn=c.post('/api/v1/connections',json={'name':'local','kind':'http','base_url':'http://localhost:1'}).json()
    before=len(store.list('tools'))
    result=c.post(f'/api/v1/capabilities/http-drafts/{run["id"]}/import',json={'connection_id':conn['id'],'reviewed_connection':True})
    assert result.status_code==422
    assert len(store.list('tools'))==before


def test_document_credentials_are_not_sent_to_model_or_saved_in_skill(tmp_path,monkeypatch):
    from platform_app.security import redact_document
    assert 'secret-value' not in redact_document('{"api_key":"secret-value","completion_tokens":30}')
    assert 'completion_tokens' in redact_document('{"api_key":"secret-value","completion_tokens":30}')
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    model=c.post('/api/v1/connections',json={'name':'draft','kind':'model','base_url':'http://localhost:1','model':'test'}).json()
    seen=[]
    def complete(connection,messages,tools):seen.extend(messages);return {'content':'说明'},{}
    monkeypatch.setattr('platform_app.model.complete',complete)
    c.post('/api/v1/capabilities/ai-draft',json={'connection_id':model['id'],'content':'Authorization: Bearer private-value\napi_key=another-private-value'})
    process(store,store.claim())
    assert 'private-value' not in str(seen)
    imported=c.post('/api/v1/skills/import',json={'name':'doc','content':'# 文档\nAuthorization: Bearer private-value'}).json()
    assert 'private-value' not in imported['content']


def test_rerun_preserves_http_draft_type_and_validation_does_not_echo_secret(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    original=generate(c,store,monkeypatch,draft_payload())
    again=c.post(f'/api/v1/runs/{original["id"]}/rerun',json={}).json()
    process(store,store.claim())
    assert c.get('/api/v1/capabilities/http-drafts/'+again['id']).status_code==200
    secret='not-for-error-output-'*500
    response=c.put('/api/v1/credentials/test',json={'value':secret})
    assert response.status_code==422
    assert 'not-for-error-output' not in response.text
