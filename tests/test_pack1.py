import time,threading,json
from datetime import date
import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import scheduler,market

@pytest.fixture
def env(tmp_path):
    app=create_app(tmp_path/"desk.db")
    return TestClient(app),app.state.store

P="/api/paper-portfolios"
R="/api/rebalance-plans"

def post(c,path,body):
    r=c.post(path,json=body)
    assert r.status_code==200,r.text
    return r.json()

def test_batch(env):
    c,_=env
    row=post(c,P,{"dataset_id":"builtin_pingan_frozen"})
    path=P+"/"+row["id"]+"/step"
    initial=row["next_date"]
    assert post(c,path,{"as_of_date":initial,"steps":1})["advanced_days"]==1
    anchor=c.get(P+"/"+row["id"]).json()["next_date"]
    body={"steps":5,"as_of_date":anchor}
    batch=post(c,path,body)
    assert batch["advanced_days"]==5 and len(batch["settlements"])==5
    assert post(c,path,body)["advanced_days"]==0
    assert post(c,path,{"advance_to_latest":True})["at_latest"]
    for n in [0,21]:assert c.post(path,json={"steps":n}).status_code==422

def test_ledger(env,monkeypatch):
    c,s=env
    paper=post(c,P,{"dataset_id":"builtin_pingan_frozen"})
    l=post(c,P,{"name":"实盘","portfolio_mode":"manual_ledger","benchmark_portfolio_id":paper["id"]})
    path=P+"/"+l["id"]
    fill=dict(symbol="000001",shares=100,price=10,fee=2,trade_date="2026-01-05",side="BUY")
    post(c,path+"/trades",fill)
    bought=post(c,path+"/trades",{**fill,"price":12})
    assert bought["positions"][0]["avg_cost"]==11.02
    sold=post(c,path+"/trades",{**fill,"side":"SELL","price":14})
    assert sold["realized_pnl"]==pytest.approx(296)
    for side in ["BUY","SELL"]:assert c.post(path+"/trades",json={**fill,"side":side,"shares":100000}).status_code==422
    tid=sold["trades"][-1]["id"]
    assert c.delete(path+"/trades/"+tid).json()["current_cash"]==bought["current_cash"]
    monkeypatch.setattr(market,"sync_one",lambda *args:None)
    with s.db() as db:db.execute("INSERT INTO market_bars_daily VALUES('000001','2026-01-06',13,13,13,13,10000,NULL,NULL,'raw','test','')")
    refreshed=post(c,path+"/refresh-valuation",{})
    assert refreshed["positions"][0]["unrealized_pnl"]==pytest.approx(396)
    transferred=post(c,path+"/transfers",{"amount":500,"date":"2026-01-07"})
    assert transferred["total_pnl"]==refreshed["total_pnl"]
    assert c.get(P+"/"+paper["id"]).json()==paper


def test_eod(env,monkeypatch):
    c,s=env
    symbols=["000001","000002","000003","000004","000005","000006"]
    monkeypatch.setattr(scheduler,"personal_symbols",lambda _:symbols)
    lock=threading.Lock()
    active=peak=0
    def sync(store,symbol,days):
        nonlocal active,peak
        with lock:active+=1;peak=max(peak,active)
        time.sleep(.04)
        with store.db() as db:
            for kind in ("raw","hfq"):
                db.execute("INSERT INTO market_bars_daily VALUES(?,?,1,1,1,1,10000,NULL,NULL,?,'test','')",(symbol,str(date.today()),kind))
        with lock:active-=1
        return {"data_freshness":"live","symbol":symbol}
    monkeypatch.setattr(scheduler,"sync_one",sync)
    monkeypatch.setattr(scheduler,"briefing",lambda *args:{"id":"test","headline":"test"})
    assert scheduler.execute(s)["summary"]["synced_count"]==6
    assert 1<peak<=4
    t=time.monotonic()
    assert scheduler.execute(s)["summary"]["skipped_count"]==6
    assert time.monotonic()-t<5

def test_rebalance(env):
    c,s=env
    paper=post(c,P,{"dataset_id":"builtin_pingan_frozen","mode":"rank","count":2})
    ledger=post(c,P,{"portfolio_mode":"manual_ledger","initial_cash":50000})
    plan=post(c,R+"/generate",{"portfolio_id":paper["id"],"target_ledger_id":ledger["id"]})
    assert all(i["approved_shares"]%100==0 for i in plan["items"])
    limited=post(c,R+"/generate",{"portfolio_id":paper["id"]})
    assert limited["summary"]["CLAMPED"]
    # Shared 8% invalidation budget can now resize all buy proposals.
    assert any(i["approved_shares"] > 0 for i in plan["items"])
    assert plan["summary"]["REJECTED"] + plan["summary"]["CLAMPED"]
    assert all(i["approved_shares"] <= abs(i["raw_shares"]) for i in plan["items"])
    for item in plan["items"]:
        if item["risk_status"]=="REJECTED":
            assert c.patch(R+"/"+plan["id"]+"/items/"+item["id"],json={"execution_status":"executed"}).status_code==422
    item=next(i for i in plan["items"] if i["approved_shares"])
    path=R+"/"+plan["id"]+"/items/"+item["id"]
    body={"execution_status":"executed","sync_to_ledger_id":ledger["id"],"sync_to_journal":True}
    assert c.patch(path,json=body).status_code==200
    assert c.patch(path,json=body).status_code==200
    assert len(c.get(P+"/"+ledger["id"]).json()["trades"])==1
    assert len(c.get("/api/v1/finance/journals").json())==1
    assert c.get(R+"/"+plan["id"]+"/export?format=csv").status_code==200
