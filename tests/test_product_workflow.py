from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from platform_app.api import create_app
from platform_app.finance.article import parse_article
from platform_app.finance.events import extract_materials
from platform_app.finance.evidence import save_evidence
from platform_app.runtime import process


def test_event_preview_does_not_run_and_review_retains_account_version(tmp_path):
    app = create_app(tmp_path / 'workspace.db')
    store = app.state.store
    original = '样例公司公告披露其临时会议已结束，具体经营数据将以后续正式公告为准。'
    record = save_evidence(store, 'news', '隔离样例', 'https://example.test/article', original,
                           {'title': '样例公司公告', 'text': original, 'text_complete': True,
                            'tickers': ['600000']}, 'collected')
    event = extract_materials(store, [{'evidence_id': record['id']}])['events'][0]
    with TestClient(app) as client:
        url = '/api/v1/product/events/' + event['id']
        assert client.get(url).json()['materials'][0]['published_at'] is None
        assert store.runs() == []
        body = {'event_version': event['version'], 'ticker': '600000'}
        with ThreadPoolExecutor(2) as pool:
            runs = list(pool.map(lambda _: client.post(url+'/runs', json=body).json(), range(2)))
        assert runs[0]['id'] == runs[1]['id']
        process(store, store.claim())
        run = store.run(runs[0]['id'])
        assert run['status'] == 'succeeded'
        report = store.read_artifact(run['artifact_id'])['data']
        assert all(original[c['start']:c['end']] == c['quote'] for c in report['citations'])
        accounts = '/api/v1/finance/accounts'
        first = client.post(accounts, json={'account': {'name': '空仓样例', 'cash': 50000}}).json()
        second = client.post(accounts, json={'account': {'name': '持仓样例', 'cash': 100000, 'positions': [
            {'ticker': '600000', 'quantity': 100, 'sellable': 0, 'cost': 10}]}}).json()
        for account in (first, second):
            client.post(accounts, json={'id': account['id'], 'account': {**account['account'], 'cash': 45000}})
            versions = client.get('/api/v1/product/accounts/'+account['id']+'/versions').json()
            assert [v['version'] for v in versions] == [2, 1]
            assert versions[0]['changes'] == ['cash']
        saved = client.post('/api/v1/product/reviews', json={
            'run_id': run['id'], 'account_id': second['id'], 'account_version': 1,
            'choice': '继续跟踪', 'note': '隔离样例复盘'}).json()
        assert saved['account_version'] == 1
        assert client.get('/api/v1/product/reviews').json()[0]['id'] == saved['id']


def test_article_cleans_markup_and_ignores_unverified_time():
    text = '样例公司公告披露其临时会议已经结束。董事会将根据后续公开信息决定下一步安排，具体经营数据以后续正式公告为准。' * 2
    raw = f'<meta property="article:published_time" content="错误"><nav>导航</nav><article><p>{text}</p><script>FAKEFACT</script><aside>广告</aside></article>'
    parsed, complete, published = parse_article(raw)
    assert parsed == text and complete and published is None
    assert parse_article('<script>仅有脚本的坏正文</script>')[0] == ''


def test_quote_preview_distinguishes_source_timeout_invalid_code_and_stale_data(tmp_path, monkeypatch):
    import httpx
    from platform_app.finance import evidence
    from platform_app.finance.product import quote_preview

    store = create_app(tmp_path / 'quotes.db').state.store

    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout('fixture')

    monkeypatch.setattr(evidence, 'request', timeout)
    with TestClient(create_app(tmp_path / 'app.db')) as client:
        assert client.get('/api/v1/product/securities/bad').status_code == 422
        assert client.get('/api/v1/product/securities/000001').json()['status'] == 'unavailable'

    monkeypatch.setattr(evidence, 'request', lambda url: httpx.Response(200, content=b'fixture'))
    monkeypatch.setattr(evidence, 'parse_tencent_quote',
                        lambda raw, ticker: {'ticker':ticker,'name':'样例证券','market_date':'2026-11-25',
                                             'price':10,'prev_close':10})
    monkeypatch.setattr(evidence, 'expected_market_date', lambda **kwargs: '2026-11-26')
    quote = quote_preview(store, '000001')
    assert quote['ticker'] == '000001' and quote['status'] == 'stale'
