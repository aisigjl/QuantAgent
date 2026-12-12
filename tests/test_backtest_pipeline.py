"""Strategy semantics, execution evidence and useful failure stages."""
import pytest
from tests.test_backtest_data import market


def run(market, strategy, symbols=None):
    client, _, days, _ = market
    return client.post('/api/v1/finance/strategies/beginner',json=dict(strategy_id=strategy,
        symbols=symbols or ['300750'],capital=1000000,start_date=days[300],end_date=days[399]))


@pytest.mark.parametrize('strategy,mode', [('crossover','timing'),('momentum','timing'),('reversal','timing'),('low_vol','rank'),('defensive','rank')])
def test_strategies_freeze_actual_semantics_and_pipeline(market,strategy,mode):
    response=run(market,strategy)
    assert response.status_code==200,response.text
    result=response.json()
    frozen=market[1].get('strategy_experiments',result['experiment_id'])
    assert frozen['spec']['mode']==mode
    assert all(s['status']=='complete' for s in result['pipeline'])
    assert any(result['experiment_id'] in line for line in result['pipeline'][-1]['details'])
    assert any(f"成交{len(result['trades'])}笔" in line for line in result['pipeline'][2]['details'])
    if strategy in ('low_vol','defensive'):
        assert result['trades'], 'Negative low-volatility scores must not be filtered by timing'


def test_momentum_and_reversal_make_different_decisions(market):
    symbols=['300750','000001','600519','601398','601318']
    momentum=run(market,'momentum',symbols).json()
    reversal=run(market,'reversal',symbols).json()
    assert momentum['trades'] and not reversal['trades']
    frozen=market[1].get('strategy_experiments',momentum['experiment_id'])
    assert frozen['config']['winsorize_mad'] is False
    assert all(v>0 for v in momentum['scores'].values())


def test_fundamental_failure_marks_simulation_and_keeps_future_pending(market):
    response=run(market,'dividend',['300750','000001','600519','601398','601318'])
    assert response.status_code==422
    assert 'PIT' in response.json()['message']
    assert [s['status'] for s in response.json()['pipeline']]==['complete','complete','failed','pending']


def test_configuration_failure_does_not_fetch(market):
    response=run(market,'dividend')
    assert response.status_code==422
    assert response.json()['pipeline'][0]['status']=='failed'
    assert not market[3]


def test_data_failure_identifies_stage(market):
    client,_,days,_=market
    response=client.post('/api/v1/finance/strategies/beginner',json=dict(strategy_id='momentum',symbols=['300750'],start_date=days[0],end_date=days[100]))
    assert response.status_code==422
    assert [s['status'] for s in response.json()['pipeline']]==['complete','failed','pending','pending']


def test_catalog_is_single_source_and_unknown_strategy_rejected(market):
    client,_,_,_=market
    catalog=client.get('/api/v1/finance/strategies/catalog').json()
    assert len(catalog)==6 and len({s['id'] for s in catalog})==6
    assert run(market,'does-not-exist').status_code==422
