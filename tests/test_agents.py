"""Local protocol servers exercise the actual model transport and worker process."""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from platform_app.api import create_app
from platform_app.runtime import process
from tests.test_capabilities import service


@pytest.fixture
def model_service():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append(payload)
            if payload['messages'][-1]['role'] == 'tool':
                evidence = json.loads(payload['messages'][-1]['content'])
                message = {'role': 'assistant', 'content': '根据工具证据：' + json.dumps(evidence['data'], ensure_ascii=False)}
            else:
                message = {'role': 'assistant', 'content': None, 'tool_calls': [
                    {'id': 'selection', 'type': 'function', 'function': {
                        'name': payload['tools'][0]['function']['name'], 'arguments': '{"q":"银行"}'}}]}
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'choices': [{'message': message}], 'usage': {
                'prompt_tokens': 30, 'completion_tokens': 10, 'total_tokens': 40}}).encode())

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}/v1', requests
    server.shutdown()
    server.server_close()
    thread.join()


def make_agent(client, connection=None, **options):
    connection = connection or client.post('/api/v1/connections', json={
        'name': '本地模拟模型', 'kind': 'model', 'base_url': 'http://127.0.0.1:1', 'model': 'test'}).json()
    response = client.post('/api/v1/agents', json={
        'name': '研究员', 'connection_id': connection['id'], 'tool_ids': ['builtin.echo'], **options})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize('kind', ['http', 'mcp'])
def test_agent_calls_imported_tool_in_separate_worker(tmp_path, service, model_service, kind):
    db_path = tmp_path/'platform.db'
    app = create_app(db_path)
    client = TestClient(app)
    conn = client.post('/api/v1/connections', json={'name': '模拟选股', 'kind': kind, 'base_url': service}).json()
    if kind == 'http':
        tool = client.post('/api/v1/tools', json={'name': 'guoxin.search', 'kind': 'http',
            'connection_id': conn['id'], 'method': 'GET', 'path': '/search',
            'input_schema': {'type': 'object', 'properties': {'q': {'type': 'string'}}, 'required': ['q']},
            'query_params': {'q': 'q'}}).json()
    else:
        tool = client.post(f'/api/v1/connections/{conn["id"]}/discover', json={}).json()[0]
    for action, body in [('confirm', {}), ('test', {'q': '测试'}), ('enable', {})]:
        response = client.post(f'/api/v1/tools/{tool["id"]}/{action}', json=body)
        assert response.status_code == 200, response.text
    skill = client.post('/api/v1/skills/import', json={'name': '选股流程', 'content': '# 选股\n用工具获取事实，再解释结果。'}).json()
    for action, body in [('confirm', {'required_tools': [tool['id']]}), ('test', {}), ('enable', {})]:
        assert client.post(f'/api/v1/skills/{skill["id"]}/{action}', json=body).status_code == 200
    connection = client.post('/api/v1/connections', json={'name': '模拟模型', 'kind': 'model',
        'base_url': model_service[0], 'model': 'test'}).json()
    agent = make_agent(client, connection, tool_ids=[tool['id']], skill_ids=[skill['id']])
    body = {'input': {'question': '筛选银行'}, 'request_key': 'single-run'}
    run = client.post(f'/api/v1/agents/{agent["id"]}/runs', json=body).json()
    assert client.post(f'/api/v1/agents/{agent["id"]}/runs', json=body).json()['id'] == run['id']
    # Editing all live definitions cannot change an already queued task.
    client.post('/api/v1/agents', json={**agent, 'instructions': '后续新版本', 'max_model_calls': 1})
    client.post('/api/v1/connections', json={**connection, 'base_url': 'http://127.0.0.1:1'})
    client.post('/api/v1/connections', json={**conn, 'base_url': 'http://127.0.0.1:1'})
    client.post(f'/api/v1/skills/{skill["id"]}/confirm', json={'required_tools': ['missing']})
    result = subprocess.run([sys.executable, '-m', 'platform_app.worker', '--once'],
        env={**os.environ, 'TRADEAI_DB': str(db_path)}, capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    finished = client.get(f'/api/v1/runs/{run["id"]}').json()
    assert finished['status'] == 'succeeded', finished
    assert finished['usage']['model_calls'] == 2
    assert finished['usage']['tool_calls'] == 1
    assert finished['usage']['prompt_tokens'] == 60
    assert finished['usage']['completion_tokens'] == 20
    assert finished['usage']['cost'] is None
    trace = client.get(f'/api/v1/runs/{run["id"]}/trace').json()['calls']
    assert len(trace) == 3 and all(call['status'] == 'completed' for call in trace)
    artifact = client.get('/api/v1/artifacts', params={'run_id': run['id']}).json()[0]
    assert '根据工具证据' in artifact['data']['answer']
    assert artifact['data']['evidence']['agent.1']['success']
    requests = model_service[1]
    assert len(requests) == 2
    assert requests[1]['messages'][-1]['role'] == 'tool'
    assert '用工具获取事实' in requests[0]['messages'][1]['content']
    assert '后续新版本' not in str(requests)


@pytest.mark.parametrize('mode', ['unauthorized', 'invalid', 'budget', 'cancel', 'unknown', 'model_budget'])
def test_agent_permissions_budgets_and_cancellation(tmp_path, monkeypatch, mode):
    app = create_app(tmp_path/'db')
    client = TestClient(app)
    agent = make_agent(client, max_tool_calls=0 if mode == 'budget' else 2, max_model_calls=1)
    run = client.post(f'/api/v1/agents/{agent["id"]}/runs', json={}).json()

    def complete(*args):
        if mode == 'cancel':
            client.post(f'/api/v1/runs/{run["id"]}/cancel')
        if mode == 'unknown':
            raise ValueError('provider failure')
        return {'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'call', 'type': 'function', 'function': {
            'name': 'unauthorized' if mode == 'unauthorized' else 'tool_0',
            'arguments': 'not json' if mode == 'invalid' else '{}'}}]}, {}

    monkeypatch.setattr('platform_app.model.complete', complete)
    process(app.state.store, app.state.store.claim())
    finished = client.get(f'/api/v1/runs/{run["id"]}').json()
    expected = 'cancelled' if mode == 'cancel' else 'paused_budget' if mode in ('budget', 'model_budget') else 'failed'
    assert finished['status'] == expected
    trace = client.get(f'/api/v1/runs/{run["id"]}/trace').json()['calls']
    assert len(trace) == (2 if mode == 'model_budget' else 1)
    assert not app.state.store.artifacts(run['id'])
    if mode == 'unknown':
        assert trace[0]['status'] == 'unknown'


def test_skill_cannot_grant_agent_permissions(tmp_path):
    app = create_app(tmp_path/'db')
    client = TestClient(app)
    skill = app.state.store.save('skills', {'name': 'requires tool', 'status': 'enabled', 'required_tools': ['builtin.echo']})
    agent = make_agent(client)
    response = client.post('/api/v1/agents', json={**agent, 'tool_ids': [], 'skill_ids': [skill['id']]})
    assert response.status_code == 422
    assert len(app.state.store.list('agents')) == 1
