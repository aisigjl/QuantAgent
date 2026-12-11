from datetime import date

from fastapi.testclient import TestClient
from platform_app.api import create_app


def test_shared_ledger_and_explicit_universe(tmp_path):
    client = TestClient(create_app(tmp_path / "ledger.db"))
    base = "/api/v1/finance"
    assert client.post(base+"/strategies/beginner",json={"idea":"mom_nd"}).status_code==422
    assert client.post(base+"/paper/portfolios",json={}).status_code==422
    row={"name":"东方证券","symbol":"600958","shares":300,"avg_cost":7.8}
    assert client.post(base+"/portfolio/positions",json=row).status_code==200
    ledger=base+"/paper/portfolios/real_synced"
    assert client.get(ledger).json()["positions"][0]["shares"]==300
    fill={"symbol":"600958","shares":100,"price":8,"fee":5,"side":"BUY","trade_date":str(date.today())}
    view=client.post(ledger+"/trades",json=fill).json()
    state=client.get(base+"/watchlist").json()
    assert state["positions"][0]["shares"]==view["positions"][0]["shares"]==400
    assert state["profile"]["total_cash"]==view["current_cash"]==99195
    assert client.delete(ledger+"/trades/"+view["trades"][-1]["id"]).status_code==200
    assert client.get(base+"/watchlist").json()["positions"][0]["shares"]==300
    ident=state["positions"][0]["id"]
    assert client.delete(base+"/portfolio/positions/"+ident).status_code==200
    assert client.get(ledger).json()["positions"]==[]
