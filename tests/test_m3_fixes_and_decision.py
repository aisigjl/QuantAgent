from datetime import date,timedelta
from fastapi.testclient import TestClient
import pytest

from platform_app.api import create_app
from platform_app.finance import market, live_events
from platform_app.store import now


@pytest.fixture
def workspace(tmp_path,monkeypatch):
    app=create_app(tmp_path/"db")
    client=TestClient(app,base_url="http://testserver/api/v1/finance/")
    def bars(symbol,start,end,adjust):
        return [[str(date.today()-timedelta(days=35-i)),10+i/10,11+i/10,9+i/10,10+i/10,5000,50000,1,"本地测试"]
                for i in range(36) if start<=str(date.today()-timedelta(days=35-i))<=end]
    monkeypatch.setattr(market.provider,"bars",bars)
    return client,app.state.store


def test_dynamic_and_event_identity(workspace):
    c,store=workspace
    pool="dividend_low_vol"
    s=c.get("quant/sample",params={"dataset_id":pool}).json()
    assert len(s["universe"])>=15
    r=c.post("quant/runs",json={"dataset_id":pool,"tickers":s["universe"][:3]}).json()
    assert r["status"]=="succeeded" and r["input"]["report"]["active_research_source"]["pool_id"]==pool
    ids=[]
    for title in ["银行更新甲","银行更新乙"]:
        e=live_events.save_event(store,"news_search",title,[dict(title=title,source="本地",url="https://example.org",snippet="平安银行",published_at=now())],"cached",now())
        body=dict(source_type="news_search",event_ingest_id=e["id"],tickers=["000001"])
        run=c.post("quant/runs",json=body).json()
        assert run["input"]["report"]["active_research_source"]["title"]==title
        assert c.post("quant/runs",json=body).json()["id"]==run["id"]
        ids.append(run["id"])
    assert len(set(ids+[r["id"]]))==3


def test_account_crud_decision_and_trial(workspace):
    c,store=workspace
    assert c.get("accounts").json()[0]["id"]=="real_synced"
    settings=dict(name="研究一",cash=10000,max_single_position_pct=.1,max_single_trade_risk=200)
    account=c.post("accounts",json=settings).json()
    assert c.put("accounts/"+account["id"],json={**settings,"cash":20000}).json()["account"]["cash"]==20000
    assert c.delete("accounts/real_synced").status_code==422
    assert c.delete("accounts/"+account["id"]).status_code==200
    assert account["id"] not in [a["id"] for a in c.get("accounts").json()]
    decision=lambda:c.post("stocks/decision",json={"symbol":"000001","use_model":False}).json()
    r=decision()
    assert r["action"]!="sell" and sum(v["score"] for v in r["confidence_breakdown"])==r["confidence"]
    c.post("portfolio/confirm-import",json=[dict(symbol="000001",name="平安银行",avg_cost=10,shares=100000)])
    assert decision()["action"]=="hold"
    trial=c.post("risk/evaluate",json=dict(account_id="real_synced",proposal=dict(ticker="000001",action="buy",quantity=100,stop_price=9))).json()
    assert trial["date"]==str(date.today()) and trial["source"]=="本地测试"
    with store.db() as db:
        db.execute("DELETE FROM user_positions")
        db.execute("UPDATE market_bars_daily SET close=100-close WHERE adjust_type='hfq'")
    assert decision()["action"]=="wait"


def test_default_model_and_credentials(workspace):
    c,_=workspace
    url="http://testserver/api/v1/connections"
    form=dict(kind="model",name="本地",model="local",base_url="http://127.0.0.1:11434/v1",auth_type="none")
    local=c.post(url,json=form).json()
    assert c.post(url+"/"+local["id"]+"/default").status_code==200
    assert c.get(url+"/default").json()["active_model_connection_id"]==local["id"]
    saved=c.post(url,json={**form,"auth_type":"bearer","credential_ref":"existing"}).json()
    edited=c.post(url,json={**saved,"credential_ref":""}).json()
    assert edited["credential_ref"]=="existing"


def test_semantic_briefing_policy(workspace):
    c,s=workspace
    for title in ["央行发布货币政策报告","央行与比特币八卦传闻"]:
        live_events.cache_news(s,[dict(title=title,url="https://example.org/"+title,source="测试",snippet=title,published_at=now())])
    with s.db() as db:
        db.execute("INSERT INTO macro_market_snapshots VALUES(?,?,?,?,?,?,?,?,?,?)",("000688.SS","CN_INDEX","科创50",100,1,None,now(),"本地","cached",now()))
    brief=c.post("briefings/generate",json=dict(scene="intraday",refresh_market=False)).json()
    assert "相对领先" in brief["macro_pillars"][0]["summary"]
    assert [n["title"] for n in brief["macro_pillars"][2]["news_links"]]==["央行发布货币政策报告"]
