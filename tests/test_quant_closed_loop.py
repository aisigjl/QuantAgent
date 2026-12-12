"""Financial invariants across research, risk, frozen paper portfolios and drafts."""
from copy import deepcopy
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import contracts
from platform_app.finance.portfolio import backtest, StrategySpec, PortfolioLimits
from platform_app.finance.execution import Options, target_weights
from platform_app.finance.personal import protection
from platform_app.finance.quant import load_sample
from platform_app.finance.simulations import PaperService, PaperConfig
from platform_app.finance.workshop import bundle_for


def market_case():
    days = [(date(2026, 1, 1) + timedelta(days=i)).isoformat() for i in range(45)]
    markets = {s: dict(name=s, sector='bank', source='fixture', price_basis='raw',
        bars=[dict(date=d, open=10, high=10.1, low=9.9, close=10, volume=10000000) for d in days])
        for s in ['600000', '000001']}
    data = dict(markets=markets, calendar=days, actions=[], edges=[], event=None)
    panel = {d: {'600000': 2., '000001': 1.} for d in days}
    news = {d: {'values': {}} for d in days}
    return data, panel, news


@pytest.mark.parametrize('constrained', [False, True])
def test_sector_risk_cannot_be_bypassed(constrained):
    data, panel, news = market_case()
    if constrained:
        data['execution_options'] = {'execution_constraints': {}}
    result = backtest(data, panel, news, StrategySpec(mode='rank'),
                      data['calendar'][1:2]*2, limits=PortfolioLimits(sector_pct=5))
    assert sum(result['equity'][-1]['positions'].values()) <= 500
    assert any('行业集中度' in str(row['constraints']) for row in result['ledger'])
    assert result['equity'][-1]['equity'] == pytest.approx(
        100000-sum(row['fee']+(row['price']-10)*row['quantity'] for row in result['ledger']), abs=.01)


def test_adjusted_execution_and_unresolved_corporate_action_are_blocked():
    data, panel, news = market_case()
    window = [data['calendar'][1], data['calendar'][-1]]
    data['markets']['600000']['price_basis'] = 'hfq'
    with pytest.raises(ValueError, match='原始价格'):
        backtest(data, panel, news, StrategySpec(mode='rank'), window)
    data['markets']['600000']['price_basis'] = 'raw'
    data['markets']['600000']['adjustment_checks'] = [
        {'date': data['calendar'][1], 'ratio': 2}, {'date': data['calendar'][2], 'ratio': 4}]
    with pytest.raises(ValueError, match='公司行动'):
        backtest(data, panel, news, StrategySpec(mode='rank'), window)
    later = [data['calendar'][3], window[1]]
    assert backtest(data, panel, news, StrategySpec(mode='rank'), later)['equity']


@pytest.mark.parametrize('constrained', [False, True])
def test_missing_day_is_not_deleted_and_cannot_fill(constrained):
    data, panel, news = market_case()
    day = data['calendar'][1]
    data['markets']['600000']['bars'] = [b for b in data['markets']['600000']['bars'] if b['date'] != day]
    if constrained:
        data['execution_options'] = {'execution_constraints': {}}
    result = backtest(data, panel, news, StrategySpec(mode='rank'), [day, day])
    assert result['equity'][0]['date'] == day
    assert all(r['quantity'] == 0 for r in result['ledger'] if r['ticker'] == '600000')


def test_risk_budget_does_not_move_price_invalidation():
    low, _ = protection(10, 1000, 50, '600000', support=8)
    high, _ = protection(10, 1000, 2000, '600000', support=8)
    assert low == high == 8


def test_cache_uses_raw_prices_and_union_calendar(tmp_path):
    store = create_app(tmp_path/'db').state.store
    with store.db() as db:
        for symbol, days in [('600000', ['2026-01-02','2026-01-05']), ('000001',['2026-01-02'])]:
            for day in days:
                for basis, price in [('raw',10),('hfq',40)]:
                    db.execute('INSERT INTO market_bars_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                               (symbol,day,price,price,price,price,1000000,None,None,basis,'fixture',day))
    data = bundle_for(store, 'selected', symbols=['600000','000001'])
    assert data['calendar'] == ['2026-01-02','2026-01-05']
    assert data['markets']['600000']['bars'][0]['open'] == 10
    assert len(data['markets']['000001']['bars']) == 1


@pytest.mark.parametrize('template', ['score_weighted_long_only','inv_vol_weighting','drawdown_guard_defensive'])
def test_experiment_reused_without_recomputing_and_draft_keeps_weights(tmp_path, monkeypatch, template):
    app = create_app(tmp_path/'db'); store = app.state.store
    body = contracts.Request(pool_id='builtin_pingan_frozen', sessions=20, top_k=3,
                             strategy_template=template, max_weight=.4,
                             execution_constraints={})
    study = contracts.technical(store, body, deepcopy(load_sample()))
    bt = study['backtest']; ident = bt['experiment_id']
    assert study['metrics']['window'] == bt['window']
    assert all(r['date'] >= bt['window'][0] for r in study['metrics']['daily'])
    assert all(r.get('reason') == '收益标签跨越窗口' for r in study['metrics']['daily'][-5:])
    frozen = store.get('strategy_experiments', ident, 1)
    assert len(frozen['content_hash']) == 64
    from platform_app.finance import simulations
    monkeypatch.setattr(simulations, 'scores', lambda *a: pytest.fail('must reuse frozen panel'))
    svc = PaperService(store)
    paper = svc.create(PaperConfig(experiment_id=ident))
    with store.db() as db:
        cfg = json.loads(db.execute('SELECT strategy_config_json FROM paper_portfolios WHERE id=?',(paper['id'],)).fetchone()[0])
    assert cfg['panel'] == frozen['panel'] and cfg['data'] == frozen['data']
    assert cfg['spec'] == frozen['spec']
    with pytest.raises(ValueError, match='覆盖'):
        svc.create(PaperConfig(experiment_id=ident, max_weight=.1))
    with TestClient(app) as client:
        response = client.post('/api/v1/finance/rebalance-plans/generate', json={'portfolio_id':paper['id']})
    assert response.status_code == 200, response.text
    audit = response.json()['audit']
    assert audit['experiment_id'] == ident
    assert audit['target_weights'] == study['candidates']
    assert audit['residual_cash_weight'] == pytest.approx(1-sum(study['candidates'].values()))
    # A cache mutation cannot change the stored experiment or its hash.
    frozen['panel'].clear()
    assert store.get('strategy_experiments', ident, 1)['panel']


def test_split_changes_signals_only_from_effective_date():
    from platform_app.finance.workshop import scores
    from platform_app.finance.execution import signal_history
    data, _, _ = market_case()
    day = data['calendar'][22]
    parts = [dict(id='split-test', expression='ts_return(close,1)', weight=1)]
    before = scores(data, parts)
    for b in data['markets']['600000']['bars']:
        if b['date'] >= day:
            for field in ('open', 'high', 'low', 'close'):
                b[field] /= 2
    data['actions'] = [dict(ticker='600000', kind='distribution', effective_date=day,
                           cash_per_share=0, share_multiplier=2, pay_date=day, source_url='fixture')]
    after = scores(data, parts)
    assert all(after[d] == before[d] for d in data['calendar'][:22])
    assert after[day]['600000'] == pytest.approx(0)
    assert signal_history(data, day)['600000'][data['calendar'][0]]['close'] == 5
    assert data['markets']['600000']['bars'][0]['close'] == 10


def test_split_cash_book_conserves_equity_without_artificial_stop():
    data, panel, news = market_case()
    day = data['calendar'][3]
    for b in data['markets']['600000']['bars']:
        if b['date'] >= day:
            for field in ('open','high','low','close'):
                b[field] /= 2
    data['actions'] = [dict(ticker='600000', kind='distribution', effective_date=day,
                           cash_per_share=0, share_multiplier=2, pay_date=day, source_url='fixture')]
    out = backtest(data, panel, news, StrategySpec(mode='rank', count=1, rebalance=60),
                   [data['calendar'][1], data['calendar'][5]])
    assert out['equity'][2]['positions']['600000'] == 2*out['equity'][1]['positions']['600000']
    assert out['equity'][2]['equity'] == out['equity'][1]['equity']
    assert all(r['side'] == 'buy' for r in out['ledger'])


@pytest.mark.parametrize('stress', [False, True])
@pytest.mark.parametrize('delta', [100,-100])
def test_budget_and_fill_use_identical_fee_contract(stress, delta):
    from platform_app.finance.execution import Constraints, fee_policy, match
    from platform_app.finance.rules import fees, instrument, D
    cfg = Constraints(buy_commission_rate=.001, sell_commission_rate=.002,
                      min_commission=1, stamp_duty_rate=.001, transfer_fee_rate=.00002)
    px, fill, costs = match('600000','test',delta,
        dict(open=10,close=10,volume=100000),10,D(10000),cfg,stress)
    expected = fees(px*100,'buy' if delta>0 else 'sell',instrument('600000'),fee_policy(cfg,stress))
    assert fill['calculation']['estimated_fees'] == float(expected)
    assert float(expected) == pytest.approx(costs['commission']+costs['stamp_duty']+costs['transfer_fee'])


def test_imported_corporate_actions_enter_frozen_bundle(tmp_path):
    store = create_app(tmp_path/'db').state.store
    action = dict(ticker='600000', kind='distribution', announced_at='2026-01-01',
                  effective_date='2026-01-05', pay_date='2026-01-07',cash_per_share=1,
                  share_multiplier=1,source='reviewed',source_url='https://example.org/action')
    store.save('corporate_actions', action)
    with store.db() as db:
        for day, price in [('2026-01-02',10),('2026-01-05',9)]:
            db.execute('INSERT INTO market_bars_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                       ('600000',day,price,price,price,price,1000000,None,None,'raw','fixture',day))
    data = bundle_for(store,'selected',symbols=['600000'])
    assert data['actions'][0]['cash_per_share'] == 1


def test_sizing_compares_an_explicit_request_and_discloses_gap_risk():
    from platform_app.finance.stock_room import size, Sizing
    pack = dict(symbol='600000', quote={'price':10}, technical={})
    acct = dict(equity=100000, max_single_position_pct=.25, max_total_position_pct=.8,
                max_single_trade_risk=1000, account={'cash':100000}, holdings=[])
    capacity = size(pack,acct,Sizing())
    assert capacity['sizing_kind'] == 'capacity_estimate'
    assert capacity['status'] == 'APPROVED'
    limited = size(pack,acct,Sizing(requested_shares=10000))
    assert limited['status'] == 'CLAMPED' and limited['shares'] < 10000
    assert limited['stress_losses'][0]['loss'] > limited['loss']
    assert size(pack,acct,Sizing(requested_shares=100))['shares'] == 100


def test_low_volatility_default_direction_is_explicit(tmp_path):
    from platform_app.finance.workshop import Selection, resolve
    store = create_app(tmp_path/'db').state.store
    assert resolve(store, Selection(factor_id='vol_nd'))[0]['weight'] == -1
    assert resolve(store, Selection(composite_factors={'vol_nd':1}))[0]['weight'] == 1


def test_frozen_paper_replays_the_exact_research_equity(tmp_path):
    from platform_app.finance.execution import Constraints
    app = create_app(tmp_path/'db'); store=app.state.store
    study = contracts.technical(store, contracts.Request(
        pool_id='builtin_pingan_frozen', sessions=20, strategy_template='inv_vol_weighting',
        execution_constraints={},capital=120000), deepcopy(load_sample()))
    bt = study['backtest']; svc=PaperService(store)
    paper=svc.create(PaperConfig(experiment_id=bt['experiment_id']))
    with pytest.raises(ValueError, match='冻结'):
        svc.run_paper_portfolio_step(paper['id'],paper['next_date'],Constraints(slippage_bps=50))
    for expected in bt['equity']:
        actual=svc.run_paper_portfolio_step(paper['id'],expected['date'])
        assert actual['history'][-1]['total_equity'] == expected['equity']
        assert actual['history'][-1]['cash'] == expected['cash']
    with TestClient(app) as client:
        result=client.get('/api/v1/finance/strategies/experiments/'+bt['experiment_id'])
        assert result.status_code == 200
        assert result.json()['content_hash'] == bt['content_hash']
