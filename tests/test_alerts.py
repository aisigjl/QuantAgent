from datetime import datetime, timedelta
import json
from zoneinfo import ZoneInfo
import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import alerts


@pytest.fixture
def setup(tmp_path, monkeypatch):
    app=create_app(tmp_path/'alerts.db')
    monkeypatch.setattr(alerts.fact_pack,'quotes',lambda symbols:{})
    return app.state.store,TestClient(app)


def seed(store, clock, *, price=9, stale=False, missing_second=False):
    at=(clock-timedelta(days=4) if stale else clock).isoformat()
    with store.db() as db:
        db.execute("INSERT INTO user_positions VALUES('one','账户','600519','贵州茅台',1000,10,?)",(at,))
        if missing_second:
            db.execute("INSERT INTO user_positions VALUES('two','账户','000001','平安银行',1000,10,?)",(at,))
        db.execute('UPDATE user_risk_profile SET total_cash=0,max_single_position_pct=.25')
        db.execute("INSERT INTO position_protection VALUES('real_synced','600519',10,12)")
        pack=dict(quote=dict(price=price,as_of=at),technical={},news=[
            dict(title='贵州茅台减持公告',published_at=(clock-timedelta(hours=2)).isoformat(),url='https://example.com/a'),
            dict(title='贵州茅台重大重组',published_at=(clock-timedelta(hours=25)).isoformat()),
            dict(title='贵州茅台立案公告',published_at=(clock+timedelta(hours=1)).isoformat()),
            dict(title='贵州茅台日期不详重大公告',published_at=clock.date().isoformat())])
        db.execute('INSERT OR REPLACE INTO stock_fact_cache VALUES(?,?,?)',('600519',0,json.dumps(pack)))


def test_scan_price_news_weight_and_stable_id(setup):
    store,_=setup
    clock=datetime(2026,12,12,10,tzinfo=ZoneInfo('Asia/Shanghai'))
    seed(store,clock)
    r=alerts.scan(store,clock)
    assert {a['kind'] for a in r['items']}=={'price','news','weight'}
    assert len([a for a in r['items'] if a['kind']=='news'])==2
    assert any('发布时间未核验' in a['reason'] for a in r['items'])
    assert all(not a['demo'] for a in r['items'])
    assert [a['id'] for a in r['items']]==[a['id'] for a in alerts.scan(store,clock)['items']]


def test_stale_and_incomplete_quotes_do_not_create_false_risk(setup):
    store,_=setup
    clock=datetime.now(ZoneInfo('Asia/Shanghai'))
    seed(store,clock,stale=True)
    result=alerts.scan(store,clock)
    assert all(a['kind']=='news' for a in result['items'])
    assert any('近期报价' in n for n in result['notes'])


def test_incomplete_denominator_disables_weight(setup):
    store,_=setup
    clock=datetime.now(ZoneInfo('Asia/Shanghai'))
    seed(store,clock,missing_second=True)
    assert not any(a['kind']=='weight' for a in alerts.scan(store,clock)['items'])


def test_configuration_is_private_and_validated(setup):
    store,client=setup
    secret='https://open.feishu.cn/open-apis/bot/v2/hook/private-token'
    r=client.put('/api/v1/alerts/config',json=dict(webhook_url=secret,desktop_enabled=True))
    assert r.status_code==200 and r.json()['webhook_configured']
    assert 'private-token' not in r.text
    assert secret not in client.get('/api/v1/alerts/config').text
    client.put('/api/v1/alerts/config',json={'desktop_enabled':False})
    assert alerts.config(store,True)['webhook_url']==secret
    for url in ['http://open.feishu.cn/open-apis/bot/v2/hook/a','https://localhost/test','https://open.feishu.cn.evil.test/open-apis/bot/v2/hook/a','https://oapi.dingtalk.com/robot/send']:
        assert client.put('/api/v1/alerts/config',json={'webhook_url':url}).status_code==422
    assert client.put('/api/v1/alerts/config',json={'webhook_url':''}).json()['webhook_configured'] is False


def test_webhook_editor_requires_local_origin_and_disables_caching(setup):
    _, client = setup
    path = "/api/v1/alerts/config"
    editor = path + "/webhook"
    secret = "https://open.feishu.cn/open-apis/bot/v2/hook/private-token"
    client.put(path, json={"webhook_url": secret})
    assert client.post(editor).status_code == 403
    assert client.post(editor, headers={"origin": "https://example.org"}).status_code == 403
    origin = {"origin": "http://127.0.0.1:5173"}
    assert client.post(editor, headers={**origin, "sec-fetch-site": "cross-site"}).status_code == 403
    response = client.post(editor, headers=origin)
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"webhook_url": secret}
    client.put(path, json={"webhook_url": ""})
    assert not client.post(editor, headers=origin).json()["webhook_url"]


@pytest.mark.parametrize("enabled", [False, True])
def test_saving_webhook_preserves_auto_push_preference(setup, enabled):
    store, client = setup
    path = "/api/v1/alerts/config"
    hook = "https://open.feishu.cn/open-apis/bot/v2/hook/private-one"
    replacement = "https://open.feishu.cn/open-apis/bot/v2/hook/private-two"
    client.put(path, json={"webhook_url": hook})
    client.put(path, json={"auto_enabled": enabled})
    for value in (hook, replacement, "", hook):
        response = client.put(path, json={"webhook_url": value})
        assert response.status_code == 200
        public = response.json()
        assert public["auto_enabled"] is enabled
        assert public["webhook_configured"] is bool(value)
        assert public["webhook_length"] == len(value)
        assert "webhook_url" not in public and "private-" not in response.text
        assert client.get(path).json() == public
        assert alerts.config(store, True)["webhook_url"] == value
    assert client.put(path, json={"webhook_url": "•" * len(hook)}).status_code == 422
    assert client.get(path).json() == public
    assert alerts.config(store, True)["webhook_url"] == hook


def test_demo_no_webhook_and_scan_no_send(setup,monkeypatch):
    store,client=setup
    monkeypatch.setattr(alerts,'deliver',lambda *a:pytest.fail('scan must not send'))
    assert client.get('/api/v1/alerts').status_code==200
    result=client.post('/api/v1/alerts/test-push',json={}).json()
    assert result['alert']['demo'] and result['delivery']['status']=='not_configured'
    assert '非真实行情' in result['alert']['reason']


def test_auto_push_opt_in_and_dedup(setup, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    store, client = setup
    path = '/api/v1/alerts'
    seed(store, datetime.now(ZoneInfo('Asia/Shanghai')))
    sent = []

    class Provider:
        def __init__(self, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def post(self, url, json):
            sent.append(json)
            return self
        def raise_for_status(self): pass
        def json(self): return {"code": 0}

    monkeypatch.setattr(alerts.httpx, "Client", Provider)
    assert not client.get(path + "/config").json()["auto_enabled"]
    assert client.put(path + "/config", json={"auto_enabled": True}).status_code == 422
    hook = 'https://open.feishu.cn/open-apis/bot/v2/hook/one'
    assert not client.put(path + "/config", json={"webhook_url": hook}).json()["auto_enabled"]
    assert client.post(path + "/scan").json()["delivery"] is None
    assert client.put(path + "/config", json={"auto_enabled": True}).json()["auto_enabled"]
    assert client.put(path + "/config", json={"desktop_enabled": False}).json()["auto_enabled"]
    assert client.get(path).json()["items"] and not sent
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: client.post(path + "/scan").json(), range(2)))
    assert sum(bool(r["delivery"]) for r in results) == len(sent) == 1
    text = sent[0]["content"]["text"]
    assert all(word in text for word in ("风险预警", "保护价", "仓位", "减持公告"))
    assert not any(word in text for word in ("演示", "建议", "现金", "1000股", hook))
    assert not client.put(path + "/config", json={"auto_enabled": False}).json()["auto_enabled"]
    replacement = 'https://oapi.dingtalk.com/robot/send?access_token=two'
    client.put(path + "/config", json={"auto_enabled": True})
    assert client.put(path + "/config", json={"webhook_url": replacement}).json()["auto_enabled"]
    assert client.post(path + "/scan").json()["delivery"]
    assert len(sent) == 2 and "风险预警" in sent[1]["text"]["content"]
    assert client.put(path + "/config", json={"webhook_url": ""}).json()["auto_enabled"]
    assert client.post(path + "/scan").json()["delivery"] is None
    assert not client.put(path + "/config", json={"auto_enabled": False}).json()["auto_enabled"]


def test_auto_failure_cooldown_and_cancel(setup, monkeypatch):
    from fastapi import BackgroundTasks
    import asyncio
    store, client = setup
    path = '/api/v1/alerts'
    seed(store, datetime.now(ZoneInfo('Asia/Shanghai')))
    client.put(path + "/config", json={"webhook_url": 'https://open.feishu.cn/open-apis/bot/v2/hook/one'})
    client.put(path + "/config", json={"auto_enabled": True})
    tasks = BackgroundTasks()
    queued = alerts.queue_alerts(store, tasks, alerts.scan(store)["items"])
    client.put(path + "/config", json={"auto_enabled": False})
    asyncio.run(tasks())
    assert client.get(path + "/deliveries/" + queued["id"]).json()["status"] == "cancelled"
    client.put(path + "/config", json={"auto_enabled": True})
    def offline(**kwargs):
        raise OSError('offline')
    monkeypatch.setattr(alerts.httpx, "Client", offline)
    for _ in range(2):
        delivery = client.post(path + "/scan").json()["delivery"]
        assert client.get(path + "/deliveries/" + delivery["id"]).json()["status"] == "failed"
        assert not client.post(path + "/scan").json()["delivery"]
        with store.db() as db:
            db.execute("UPDATE alert_auto_events SET attempted_at=attempted_at-301")
    assert not client.post(path + "/scan").json()["delivery"]


@pytest.mark.parametrize('response,expected', [({'code':0},'sent'),({'errcode':0},'sent'),({'code':19024},'failed'),({},'failed'),(None,'failed')])
def test_delivery_failure_is_visible_and_secret_not_leaked(setup,monkeypatch,response,expected):
    store,client=setup
    class FakeClient:
        def __init__(self,**kw): assert kw['follow_redirects'] is False
        def __enter__(self): return self
        def __exit__(self,*a): pass
        def post(self,url,json):
            if response is None: raise OSError('secret-url-must-not-leak')
            class Result:
                def raise_for_status(self): pass
                def json(self): return response
            return Result()
    monkeypatch.setattr(alerts.httpx,'Client',FakeClient)
    client.put('/api/v1/alerts/config',json={'webhook_url':'https://open.feishu.cn/open-apis/bot/v2/hook/private-token'})
    result=client.post('/api/v1/alerts/test-push',json={})
    assert result.status_code==200
    delivery=client.get('/api/v1/alerts/deliveries/'+result.json()['delivery']['id'])
    assert delivery.json()['status']==expected
    assert 'private-token' not in delivery.text and 'secret-url' not in delivery.text


def test_resistance_above_baseline_is_not_stop_redline(setup):
    store,_=setup
    clock=datetime.now(ZoneInfo('Asia/Shanghai'))
    seed(store,clock,price=9)
    with store.db() as db:
        db.execute('DELETE FROM position_protection')
        pack=json.loads(db.execute('SELECT body FROM stock_fact_cache').fetchone()[0])
        pack['technical']={'ma60':12,'low_20d':10}
        db.execute('UPDATE stock_fact_cache SET body=?',(json.dumps(pack),))
    assert not any(a['kind']=='price' for a in alerts.scan(store,clock)['items'])


def test_quote_received_during_scan_tolerates_small_clock_skew(setup,monkeypatch):
    store,_=setup
    clock=datetime.now(ZoneInfo('Asia/Shanghai'))
    seed(store,clock)
    monkeypatch.setattr(alerts.fact_pack,'quotes',lambda symbols:{'600519':dict(price=9,as_of=(clock+timedelta(seconds=2)).isoformat())})
    assert any(a['kind']=='price' for a in alerts.scan(store,clock)['items'])
