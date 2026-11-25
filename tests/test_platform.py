from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.runtime import process


def test_run_survives_refresh_and_idempotency(tmp_path):
    app = create_app(tmp_path / 'test.db')
    client = TestClient(app)
    body = {'input': {'text': '研究问题'}, 'request_key': 'once'}
    first = client.post('/api/v1/runs', json=body).json()
    assert client.post('/api/v1/runs', json=body).json()['id'] == first['id']
    assert client.get('/api/v1/runs').json()[0]['status'] == 'queued'
    store = app.state.store
    process(store, store.claim())
    run = client.get('/api/v1/runs/' + first['id']).json()
    assert run['status'] == 'succeeded'
    assert client.get('/api/v1/artifacts').json()[0]['data']['input'] == body['input']
    events = store.events(first['id'])
    assert len(store.events(first['id'], events[-2]['seq'])) == 1
    assert len(client.get('/api/v1/runs/' + first['id'] + '/trace').json()['calls']) == 1


def test_local_access_and_permissions(tmp_path):
    client = TestClient(create_app(tmp_path / 'test.db'))
    assert client.post('/api/v1/runs', json={}, headers={'Origin': 'https://evil.test'}).status_code == 403
    assert client.post('/api/v1/runs', json={'tool_id': 'missing'}).status_code == 404
    assert client.get('/api/v1/runs/missing').status_code == 404
