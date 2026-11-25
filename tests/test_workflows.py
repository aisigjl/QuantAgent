import copy
import threading

import pytest
from fastapi.testclient import TestClient

from platform_app.api import create_app
from platform_app.runtime import process
from tests.test_agents import make_agent


def node(key, kind, **config):
    return {'id': key, 'type': kind, 'config': config, 'position': {'x': 100, 'y': 100}}


def edge(source, target, branch=None):
    value = {'source': source, 'target': target}
    if branch:
        value['branch'] = branch
    return value


def branch_graph():
    return {'name': '分支与汇总', 'nodes': [node('input', 'input'),
        node('condition', 'condition', left={'$ref': 'input.score'}, op='gte', right=5),
        node('yes', 'tool', tool_id='builtin.echo', arguments={'side': 'yes'}),
        node('no', 'tool', tool_id='builtin.echo', arguments={'side': 'no'}),
        node('join', 'join'), node('review', 'approval', prompt='核对分析后继续？'),
        node('output', 'output', value={'$ref': 'nodes.join'})],
        'edges': [edge('input', 'condition'), edge('condition', 'yes', 'true'), edge('condition', 'no', 'false'),
                  edge('yes', 'join'), edge('no', 'join'), edge('join', 'review'), edge('review', 'output')]}


def publish(client, graph):
    response = client.post('/api/v1/workflows', json=graph)
    assert response.status_code == 200, response.text
    draft = response.json()
    response = client.post(f'/api/v1/workflows/{draft["id"]}/publish')
    assert response.status_code == 200, response.text
    return draft, response.json()


def start(client, version, **input):
    response = client.post(f'/api/v1/workflow-versions/{version["id"]}/runs', json={'input': input})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize('score,selected,skipped', [(7, 'yes', 'no'), (2, 'no', 'yes')])
def test_branch_join_approval_resume_frozen_and_rerun(tmp_path, score, selected, skipped):
    app = create_app(tmp_path/'db')
    c, store = TestClient(app), app.state.store
    draft, version = publish(c, branch_graph())
    run = start(c, version, score=score)
    changed = copy.deepcopy(draft)
    changed['nodes'][1]['config']['right'] = 999
    c.post('/api/v1/workflows', json=changed)
    process(store, store.claim())
    current = store.run(run['id'])
    assert current['status'] == 'waiting_approval', current
    assert current['nodes'][skipped]['status'] == 'skipped'
    assert set(current['outputs']['join']) == {selected}
    assert current['usage']['calls'] == 1
    assert c.post(f'/api/v1/runs/{run["id"]}/approvals/output', json={'approved': True}).status_code == 422
    approval = f'/api/v1/runs/{run["id"]}/approvals/review'
    assert c.post(approval, json={'approved': True}).json()['status'] == 'queued'
    process(store, store.claim())
    assert store.run(run['id'])['status'] == 'succeeded'
    assert c.post(approval, json={'approved': True}).status_code == 200
    assert c.post(approval, json={'approved': False}).status_code == 422
    trace = c.get(f'/api/v1/runs/{run["id"]}/trace').json()['calls']
    assert len(trace) == 1  # Approval never repeats upstream calls.
    assert selected in store.artifacts(run['id'])[0]['data']['output']
    rerun = c.post(f'/api/v1/runs/{run["id"]}/rerun', json={'request_key': 'again'}).json()
    assert rerun['snapshot'] == run['snapshot']
    assert rerun['input'] == run['input']
    assert c.post(f'/api/v1/runs/{run["id"]}/rerun', json={'request_key': 'again'}).json()['id'] == rerun['id']
    process(store, store.claim())
    assert store.run(rerun['id'])['nodes'][skipped]['status'] == 'skipped'
    assert c.post(f'/api/v1/runs/{rerun["id"]}/approvals/review', json={'approved': False}).json()['status'] == 'cancelled'
    assert store.claim() is None
    assert not store.artifacts(rerun['id'])


@pytest.mark.parametrize('defect', ['cycle', 'unreachable', 'unknown_tool', 'future_ref', 'branch', 'schema'])
def test_publish_rejects_bad_graph(tmp_path, defect):
    c = TestClient(create_app(tmp_path/'db'))
    graph = branch_graph()
    if defect == 'cycle':
        graph['edges'].append(edge('join', 'condition'))
    elif defect == 'unreachable':
        graph['nodes'].append(node('alone', 'output'))
    elif defect == 'unknown_tool':
        graph['nodes'][2]['config']['tool_id'] = 'missing'
    elif defect == 'future_ref':
        graph['nodes'][2]['config']['arguments'] = {'$ref': 'nodes.join'}
    elif defect == 'branch':
        del graph['edges'][1]['branch']
    elif defect == 'schema':
        graph['nodes'][2]['config']['arguments'] = []
    draft = c.post('/api/v1/workflows', json=graph).json()
    response = c.post(f'/api/v1/workflows/{draft["id"]}/publish')
    assert response.status_code in (404, 422), response.text
    assert c.get('/api/v1/workflow-versions').json() == []


def parallel_graph(count=3, kind='tool', **config):
    return {'name': '并行隔离', 'nodes': [node('input', 'input')] +
        [node(f'worker{i}', kind, **config) for i in range(count)] + [node('output', 'output')],
        'edges': [e for i in range(count) for e in (edge('input', f'worker{i}'), edge(f'worker{i}', 'output'))]}


def test_parallel_execution_is_bounded_and_inputs_are_private(tmp_path, monkeypatch):
    app = create_app(tmp_path/'db')
    c, store = TestClient(app), app.state.store
    graph = parallel_graph(tool_id='builtin.echo', arguments={'nested': {'$ref': 'input.values'}})
    _, version = publish(c, graph)
    run = start(c, version, values=[])
    barrier = threading.Barrier(3)
    lock = threading.Lock()
    active, maximum = 0, 0
    original = __import__('platform_app.workflows', fromlist=['execute']).execute

    def instrument(store, local, key, tool_id, arguments, **kwargs):
        nonlocal active, maximum
        with lock:
            active += 1
            maximum = max(maximum, active)
        arguments['nested'].append(key)
        barrier.wait(timeout=4)  # Fails if execution is merely serial.
        result = original(store, local, key, tool_id, arguments, **kwargs)
        with lock:
            active -= 1
        return result

    monkeypatch.setattr('platform_app.workflows.execute', instrument)
    process(store, store.claim())
    current = store.run(run['id'])
    assert current['status'] == 'succeeded', current
    assert maximum == 3
    assert current['input']['values'] == []
    assert current['usage']['calls'] == 3
    for i in range(3):
        key = f'worker{i}'
        assert current['outputs'][key]['data']['input']['nested'] == [key]


def test_parallel_agents_share_budget_not_tool_permissions(tmp_path, monkeypatch):
    app = create_app(tmp_path/'db')
    c, store = TestClient(app), app.state.store
    agent = make_agent(c)
    graph = parallel_graph(kind='agent', agent_id=agent['id'])
    graph['max_calls'] = 2
    _, version = publish(c, graph)
    run = start(c, version)
    monkeypatch.setattr('platform_app.model.complete', lambda *args: ({'content': '报告'}, {'prompt_tokens': 5, 'completion_tokens': 2}))
    process(store, store.claim())
    current = store.run(run['id'])
    assert current['status'] == 'paused_budget', current
    assert current['usage']['calls'] == 2
    assert current['usage']['model_calls'] == 2
    assert current['usage']['prompt_tokens'] == 10
    assert len(c.get(f'/api/v1/runs/{run["id"]}/trace').json()['calls']) == 2
    assert not store.artifacts(run['id'])


def test_cancel_during_parallel_work_cannot_be_overwritten(tmp_path, monkeypatch):
    app = create_app(tmp_path/'db')
    c, store = TestClient(app), app.state.store
    _, version = publish(c, parallel_graph(1, tool_id='builtin.echo'))
    run = start(c, version)

    def cancel(*args, **kwargs):
        c.post(f'/api/v1/runs/{run["id"]}/cancel')
        return {'success': True, 'data': {}}
    monkeypatch.setattr('platform_app.workflows.execute', cancel)
    process(store, store.claim())
    assert store.run(run['id'])['status'] == 'cancelled'
    assert not store.artifacts(run['id'])


def test_multiple_approvals_do_not_repeat_work(tmp_path):
    app = create_app(tmp_path/'db')
    c, store = TestClient(app), app.state.store
    graph = parallel_graph(2, kind='approval', prompt='确认')
    _, version = publish(c, graph)
    run = start(c, version, text='证据')
    process(store, store.claim())
    for key in ('worker0', 'worker1'):
        current = store.run(run['id'])
        assert current['status'] == 'waiting_approval'
        assert current['nodes'][key]['input']['input']['text'] == '证据'
        assert c.post(f'/api/v1/runs/{run["id"]}/approvals/{key}', json={'approved': True}).status_code == 200
        process(store, store.claim())
    assert store.run(run['id'])['status'] == 'succeeded'
    assert len([e for e in store.events(run['id']) if e['type'] == 'node_started' and e['node_id'] == 'input']) == 1


def test_published_workflow_uses_agent_permissions_and_original_version(tmp_path, monkeypatch):
    app = create_app(tmp_path/'db')
    c, store = TestClient(app), app.state.store
    agent = make_agent(c)
    _, version = publish(c, parallel_graph(1, kind='agent', agent_id=agent['id']))
    c.post('/api/v1/agents', json={**agent, 'tool_ids': [], 'instructions': 'new instructions'})
    run = start(c, version, question='test')
    seen = []

    def model(connection, messages, tools):
        seen.append((messages, tools))
        if messages[-1]['role'] == 'tool':
            return {'content': '根据证据回答'}, {'prompt_tokens': 2}
        return {'tool_calls': [{'id': 'one', 'type': 'function', 'function': {'name': 'tool_0', 'arguments': '{}'}}]}, {'prompt_tokens': 3}
    monkeypatch.setattr('platform_app.model.complete', model)
    process(store, store.claim())
    current = store.run(run['id'])
    assert current['status'] == 'succeeded', current
    assert current['usage']['model_calls'] == 2
    assert current['usage']['tool_calls'] == 1
    assert current['usage']['prompt_tokens'] == 5
    assert len(seen[0][1]) == 1
    assert 'new instructions' not in str(seen)
    assert '根据证据回答' in str(store.artifacts(run['id']))


def test_agent_receives_reference_for_large_whole_result(tmp_path,monkeypatch):
    app=create_app(tmp_path/'db');c=TestClient(app);store=app.state.store
    agent=make_agent(c,tool_ids=[])
    graph=parallel_graph(1,kind='agent',agent_id=agent['id'],arguments={'source':{'$ref':'nodes.input'}})
    _,version=publish(c,graph)
    run=start(c,version,text='大量来源资料'*20000)
    seen=[]
    def complete(connection,messages,tools):
        seen.append(messages[-1]['content'])
        return {'content':'只看到有限预览，全文尚未读取。'},{}
    monkeypatch.setattr('platform_app.model.complete',complete)
    process(store,store.claim())
    assert store.run(run['id'])['status']=='succeeded'
    assert 'artifact_ref' in seen[0]
    assert len(seen[0])<10000
