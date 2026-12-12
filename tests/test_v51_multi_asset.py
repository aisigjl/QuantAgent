from datetime import date, timedelta
import json
import math
import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import multi_asset as ma, sentiment, fact_pack, deep_market
from platform_app.finance.factor_dsl import validate, FormulaError
from platform_app.finance.factors import evaluate_factor

@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path/'v51.db'))


def test_market_dictionary_filters_and_native_currency(client):
    for symbol,currency,market in [('NVDA','USD','US'),('00700.HK','HKD','HK'),('518880','CNY','CN_ETF')]:
        rows=client.get('/api/v1/finance/securities/search',params={'q':symbol}).json()
        assert rows[0]['currency']==currency and rows[0]['market']==market
    assert client.get('/api/v1/finance/securities/search?q=NVDA&asset_market=CN_A').json()==[]
    assert all(r['market']=='CN_ETF' for r in client.get('/api/v1/finance/securities/search?q=ETF&asset_market=CN_ETF').json())
    assert ma.metadata('513100')['settlement']=='T+0'
    assert ma.metadata('510880')['settlement']=='T+1'
    assert ma.metadata('NVDA')['lot_size']==1


def test_foreign_position_never_enters_cny_ledger(client):
    r=client.post('/api/v1/finance/multi-asset/positions',json={'symbol':'NVDA','shares':3,'avg_cost':121.2})
    assert r.status_code==200 and r.json()['currency']=='USD'
    assert client.get('/api/v1/finance/multi-asset/positions').json()['items'][0]['shares']==3
    assert client.get('/api/v1/finance/watchlist').json()['positions']==[]
    assert client.post('/api/v1/finance/multi-asset/positions',json={'symbol':'600519','shares':3,'avg_cost':121.2}).status_code==422


def test_factpack_foreign_real_data_fallback_and_currency(client,monkeypatch):
    store=client.app.state.store
    bars=[dict(date=str(date(2026,1,1)+timedelta(days=i)),open=100+i,high=102+i,low=98+i,close=101+i,volume=100,source='test',amount=None,turnover_rate=None) for i in range(65)]
    monkeypatch.setattr(ma,'fetch_history',lambda _:bars)
    monkeypatch.setattr(sentiment,'supplement',lambda *_:dict(items=[],status='unreachable'))
    p=fact_pack.get_pack(store,'NVDA',True)
    assert p['currency']=='USD' and p['quote']['price']==165
    assert p['execution_supported'] is False and len(p['candles'])==65
    monkeypatch.setattr(ma,'fetch_history',lambda _:None)
    fallback=fact_pack.get_pack(store,'NVDA',True)
    assert fallback['quote']['price']==165 and fallback['quote']['data_status']=='stale'
    from platform_app.finance.stock_room import size,Sizing
    with pytest.raises(ValueError): size(p,{},Sizing())


def test_missing_foreign_quote_is_not_synthetic(client,monkeypatch):
    monkeypatch.setattr(ma,'fetch_history',lambda _:None)
    monkeypatch.setattr(sentiment,'supplement',lambda *_:dict(items=[],status='unreachable'))
    p=fact_pack.get_pack(client.app.state.store,'AAPL',True)
    assert p['candles']==[] and p['quote']['price'] is None


def test_sentiment_negation_dedup_and_future_guard(client):
    assert sentiment.score('公司回购并增持')['sentiment_score']>0
    assert sentiment.score('公司因违约被立案处罚')['sentiment_label']=='利空'
    assert sentiment.score('公司否认违约，未发生亏损')['sentiment_score']==0
    assert -100<=sentiment.score('退市处罚违约'*20)['sentiment_score']<=100
    row=dict(title='公司回购',url='https://example.com/1',published_at='2026-12-11T10:00:00+08:00')
    assert sentiment.aggregate([row,row])['count']==1
    assert sentiment.aggregate([row],cutoff='2026-12-10T10:00:00+08:00')['score'] is None
    store=client.app.state.store; sentiment.init(store)
    with store.db() as db:
        db.execute("INSERT INTO sentiment_observations VALUES(?,?,?,?,?,?)",('a','NVDA','回购','2026-01-01','2026-12-11T10:00:00+08:00',50))
    assert sentiment.historical(store,'NVDA','2026-12-10T15:00:00+08:00')==0
    assert sentiment.historical(store,'NVDA','2026-12-11T15:00:00+08:00')>0


def test_sharpe_and_annual_return_from_actual_daily_returns():
    daily=[.01,-.02,.03,-.01]
    capital=100.; equity=capital; curve=[]
    for i,r in enumerate(daily):
        equity*=1+r;curve.append(dict(date=str(date(2026,1,1)+timedelta(days=i)),equity=equity))
    import statistics
    result=deep_market.performance(curve,capital)
    assert result['sharpe']==pytest.approx(statistics.mean(daily)/statistics.stdev(daily)*math.sqrt(252))
    assert result['annual_return']==pytest.approx((equity/capital)**(252/4)-1)
    assert deep_market.performance([dict(date='2026-01-01',equity=100)],100)['sharpe'] is None


def test_factor_quintiles_and_icir():
    days=[str(date(2026,1,1)+timedelta(days=i)) for i in range(8)]
    markets={str(s):{'bars':[dict(date=d,open=100,close=100+s*(i+1),volume=100) for i,d in enumerate(days)]} for s in range(1,11)}
    panel={d:{str(s):s if i%3 else 11-s for s in range(1,11)} for i,d in enumerate(days)}
    ev=evaluate_factor(panel,markets,days,[days[0],days[-1]],1)
    rows=[r for r in ev['daily'] if 'top20_return' in r]
    assert all(r['quintile_count']==2 for r in rows)
    assert rows[1]['top20_return']>rows[1]['bottom20_return']
    import statistics
    vals=[r['rank_ic'] for r in rows]
    assert ev['rank_icir']==pytest.approx(statistics.mean(vals)/statistics.stdev(vals))


def test_ast_examples_and_method_execution_blocked():
    validate('(close-ts_mean(close,20))/ts_mean(close,20)')
    for expr in ('close.shift(-1)/close-1','delay(close,-1)','__import__("os").system("pwd")'):
        with pytest.raises(FormulaError):validate(expr)


def test_hk_yahoo_adapter_keeps_four_digit_symbol(monkeypatch):
    from skills import data_fetcher
    calls=[]
    monkeypatch.setattr(data_fetcher,'_fetch_via_akshare',lambda *_:(None,'unavailable'))
    monkeypatch.setattr(data_fetcher,'_fetch_via_yfinance',lambda code,*args:(calls.append(code) or None,'unavailable'))
    assert ma.fetch_history('00700.HK') is None
    assert calls==['0700.HK']


def test_special_etf_manual_holding_keeps_health_available(client):
    from platform_app.finance import personal
    store=client.app.state.store
    assert client.post('/api/v1/finance/portfolio/positions',json=dict(symbol='518880',name='黄金ETF',shares=100,avg_cost=10)).status_code==200
    with store.db() as db:
        for i in range(65):
            day=str(date(2026,9,1)+timedelta(days=i))
            db.execute('INSERT INTO market_bars_daily VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',('518880',day,11,12,10,11,1000,11000,1,'raw','test',day))
    result=personal.health(store)
    card=next(r for r in result['cards'] if r['symbol']=='518880')
    assert card['latest_price']==11 and card['stop_price'] is None
    assert any('交易规则尚未接入' in r for r in card['evidence'])
    assert result['market_value']==1100


def test_rule_support_and_etf_search_do_not_depend_on_industry(client):
    assert ma.metadata('688001')['execution_supported'] is False
    with client.app.state.store.db() as db:
        db.execute("UPDATE security_master SET industry='金融' WHERE symbol='510300'")
    rows=client.get('/api/v1/finance/securities/search?q=510300&asset_market=CN_ETF').json()
    assert rows[0]['market']=='CN_ETF'
    assert client.get('/api/v1/finance/securities/search?q=510300&asset_market=CN_A').json()==[]
