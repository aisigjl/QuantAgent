from datetime import date,timedelta
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import market


def test_dictionary_and_pools(tmp_path,monkeypatch):
    c=TestClient(create_app(tmp_path/"db"),base_url="http://testserver/api/v1/finance/")
    for q in ("000001","00000","平安","payh"):
        assert c.get("securities/search",params={"q":q}).json()[0]["symbol"]=="000001"
    monkeypatch.setattr(market.provider,"securities",lambda:[])
    r=c.post("market/sync-securities").json()
    assert r["total_count"]>=100 and r["status"]=="fallback"
    assert c.get("securities/count").json() == {"total_count": r["total_count"]}
    monkeypatch.setattr(market.provider,"securities",lambda:[("000001","平安银行",None)])
    synced=c.post("market/sync-securities").json()
    assert synced["synced_count"] == 1
    assert c.get("securities/count").json()["total_count"] == synced["total_count"] == r["total_count"]
    assert len(c.get("pools").json())==4
    groups=c.get("market/overview").json()
    assert [len(g["items"]) for g in groups.values()]==[4,3,2]
    monkeypatch.setattr(market.provider,"overview",lambda:[dict(code="^GSPC",latest_value=300,change_pct=1,as_of_time="2026-10-10",source="fixture")])
    assert c.post("market/refresh-overview").json()["US_INDEX"]["items"][0]["data_freshness"]=="live"
    assert c.get("market/overview").json()["US_INDEX"]["items"][0]["data_freshness"]=="cached"


def test_incremental_bars_and_diagnostics(tmp_path,monkeypatch):
    app=create_app(tmp_path/"db")
    c=TestClient(app,base_url="http://testserver/api/v1/finance/")
    def bars(symbol,start,end,adj):
        days=[date.today()-timedelta(days=i) for i in range(29,-1,-1)]
        return [[str(d),9,12,8,10 if adj=="raw" else 20,100,1000,1,"fixture"] for d in days if str(d)>=start]
    monkeypatch.setattr(market.provider,"bars",bars)
    c.post("portfolio/confirm-import",json=[dict(symbol="000001",name="平安银行",shares=100,avg_cost=8)])
    for _ in range(2):
        assert c.post("market/sync-bars",json=dict(lookback_days=30)).json()["data_freshness"]=="live"
    with app.state.store.db() as db:
        assert db.execute("SELECT count(*) FROM market_bars_daily").fetchone()[0]==60
    assert c.post("portfolio/health-check",json={}).json()["market_value"]==1000
    factor=c.post("factors/checkup",json=dict(dataset_id="my_watchlist_and_positions",factor_id="tech.return_20d"))
    assert factor.status_code==200,factor.text
    def offline(*args): raise OSError("offline")
    monkeypatch.setattr(market.provider,"bars",offline)
    assert c.post("market/sync-bars",json={}).json()["data_freshness"]=="cached"
