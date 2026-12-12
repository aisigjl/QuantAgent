from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from platform_app.api import create_app


@pytest.fixture
def env(tmp_path):
    app=create_app(tmp_path/"review-trades.sqlite")
    return TestClient(app),app.state.store


root="/api/v1/review/trades"
def post(c,path,payload):
    response=c.post(path,json=payload)
    assert response.is_success,response.text
    return response.json()


def test_trade_replay_and_index(env):
    c,store=env
    day=str(date.today()-timedelta(days=1))
    fill=dict(symbol="000001",side="BUY",price=100,shares=100,trade_time=day+" 10:00",client_request_id="first")
    buy=post(c,root,fill)
    assert buy["avg_cost"]==100.05 and buy["total_fee"]==5 and buy["cash_delta"]==-10005
    assert post(c,root,fill)["ref"]==buy["ref"]
    assert c.post(root,json={**fill,"price":101}).status_code==409
    sell=post(c,root,{**fill,"client_request_id":"sell","side":"SELL","price":101,"shares":50,"trade_time":day+" 13:00"})
    assert sell["realized_pnl"]==42.45 and sell["avg_cost"]==100.05
    with store.db() as db:
        assert db.execute("SELECT total_cash FROM user_risk_profile").fetchone()[0]==95039.95
        assert db.execute("SELECT shares FROM user_positions").fetchone()[0]==50
    post(c,root,{**fill,"client_request_id":"prior","price":90,"trade_time":day+" 09:31"})
    adjusted=next(r for r in c.get(root).json() if r["id"]==sell["id"])
    assert adjusted["realized_pnl"]==292.58
    assert c.patch(root+"/"+str(sell["id"]),json={"discipline_tag":"止盈兑现"}).is_success
    with store.db() as db:
        assert "止盈兑现" in db.execute("SELECT excerpt FROM review_search WHERE ref=?",(sell["ref"],)).fetchone()[0]
    assert c.post(root,json={**fill,"client_request_id":"fail","side":"SELL","shares":500}).status_code==422
    assert len(c.get(root).json())==3


def test_opening_and_csv_are_idempotent(env):
    c,store=env
    post(c,"/api/v1/finance/portfolio/positions",dict(symbol="000001",name="平安银行",shares=100,avg_cost=10))
    for _ in range(2):post(c,root+"/import-account",{})
    assert len(c.get(root).json())==1
    with store.db() as db:assert db.execute("SELECT total_cash FROM user_risk_profile").fetchone()[0]==100000
    when=date.today()-timedelta(days=3)
    csv=f"symbol,side,shares,price,trade_time\n510300,BUY,100,4,{when} 09:30\n510300,SELL,100,5,{when} 14:00"
    def upload(text):
        return c.post(root+"/import-csv",files={"file":("trades.csv",text.encode(),"text/csv")},data={"sync_ledger":"false"})
    assert upload(csv).json()=={"imported":2,"skipped":0}
    assert upload(csv).json()=={"imported":0,"skipped":2}
    rows=c.get(root).json()
    sold=next(r for r in rows if r["symbol"]=="510300" and r["side"]=="SELL")
    assert sold["stamp_duty_rate"]==0 and sold["realized_pnl"]==99.55
    assert upload(csv+"\n000999,BUY,zero,9,2026-01-05 10:00").status_code==422
    assert len(c.get(root).json())==3
    with store.db() as db:assert db.execute("SELECT total_cash FROM user_risk_profile").fetchone()[0]==100000


def test_broker_cost_basis_and_explicit_selection(env):
    c,store=env
    for name,price in (("账户甲",10),("账户乙",20)):
        post(c,"/api/v1/finance/portfolio/positions",dict(account_name=name,symbol="000001",name="平安银行",shares=100,avg_cost=price))
    sell=dict(symbol="000001",side="SELL",shares=50,price=25)
    assert c.post(root,json=sell).status_code==422
    result=post(c,root,{**sell,"account_name":"账户乙"})
    assert result["realized_pnl"]==248.75 and result["avg_cost"]==20
    with store.db() as db:
        assert [tuple(r) for r in db.execute("SELECT account_name,shares,avg_cost FROM user_positions ORDER BY avg_cost")]==[("账户甲",100,10),("账户乙",50,20)]
    assert c.post(root,json={**sell,"account_name":"账户乙","shares":60}).status_code==422
