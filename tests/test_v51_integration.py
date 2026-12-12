"""Cross-feature contracts after combining PWA, cross-asset research and DAGs."""
import json
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import fact_pack, stock_room


def test_foreign_dag_completes_but_cannot_allocate_cny(tmp_path,monkeypatch):
    pack=dict(symbol='NVDA',name='英伟达',currency='USD',execution_supported=False,
              quote={'price':100},technical={'low_20d':92,'ma60':95},anchors=[],news=[],
              facts=[dict(id=f'F{i}',value=i) for i in range(1,7)],confidence=0,
              analogues={'sample_count':0},breakdown=[])
    monkeypatch.setattr(fact_pack,'get_pack',lambda *_:pack)
    monkeypatch.setattr(stock_room,'generate',lambda *_:None)
    client=TestClient(create_app(tmp_path/'integration.db'))
    response=client.post('/api/v1/stock/NVDA/decision',json={})
    events=[json.loads(line[6:]) for line in response.text.splitlines() if line.startswith('data: ')]
    report=events[-1]['report']
    assert len(report['pipeline']['nodes'])==4
    assert report['pipeline']['nodes']['risk']['verdict']=='REJECTED'
    assert report['pipeline']['nodes']['risk']['sizing'] is None
    assert report['mode']=='facts'


def test_future_formula_rejected_before_data_fetch(tmp_path,monkeypatch):
    def forbidden(*a,**kw):
        raise AssertionError('Invalid formula must not start fetching market data')
    monkeypatch.setattr(fact_pack,'get_pack',forbidden)
    client=TestClient(create_app(tmp_path/'integration.db'))
    response=client.post('/api/v1/finance/strategies/beginner',json=dict(
        symbols=['600519'],idea='draft',dsl_expression='close.shift(-1) / close - 1',capital=100000,sessions=250))
    assert response.status_code==422
    assert response.json()['code']=='LOOKAHEAD_BIAS_BLOCKED'
