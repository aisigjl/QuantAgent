import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from platform_app.finance import industry_universe, market
from platform_app.store import Store


def test_full_industry_dictionary_screening_and_fallback(tmp_path, monkeypatch):
    store = Store(tmp_path / "test.db")
    market.init(store)
    app = FastAPI()
    app.include_router(industry_universe.router(store))
    monkeypatch.setattr(industry_universe.Universe, "background", lambda *_: None)
    client = TestClient(app)
    listing = client.get("/industries").json()
    transport = next(r for r in listing["industries"] if r["name"] == "交通运输")
    assert transport["total_count"] > 100
    assert listing["total_count"] >= 30
    url = "/industry/交通运输"
    result = client.get(url).json()
    rows = result["rows"]
    assert len(rows) == result["filtered_count"] <= result["total_count"]
    assert len({r["symbol"] for r in rows[:20]}) == 20
    assert all(r["mcap"] >= s["mcap"] for r, s in zip(rows, rows[1:]) if s["mcap"] is not None)
    assert all(not r["suspended"] and "ST" not in r["name"] for r in rows)
    assert client.get(url,params={"q":"  HK  "}).json()["rows"]
    assert all("601" in r["symbol"] for r in client.get(url,params={"q":"601"}).json()["rows"])
    assert any("航空" in r["name"] for r in client.get(url,params={"q":"航空"}).json()["rows"])
    fallback = client.get(url,params={"q":" 茅台 "}).json()
    assert fallback["rows"] == [] and fallback["fallback"][0]["symbol"] == "600519"
    screened = client.get(url,params={"min_amount":1e8,"max_pe":30,"min_roe":10,"sort_by":"pe_asc"}).json()
    assert 0 < screened["filtered_count"] < result["filtered_count"]
    assert all(0 < r["pe"] <= 30 and r["roe"] >= 10 and r["avg_amount"] >= 1e8 for r in screened["rows"])
    assert [r["pe"] for r in screened["rows"]] == sorted(r["pe"] for r in screened["rows"])


def test_snapshot_excludes_future_disclosures_and_suspensions():
    day = "2026-12-11"
    org = [{"SECURITY_CODE":"600000","BOARD_NAME_LEVEL":"银行-银行Ⅱ","STR_NAMEA":"浦发银行"}]
    spot = [{"SECURITY_CODE":"600000","CLOSE_PRICE":10,"PE_TTM":7,"TOTAL_MARKET_CAP":100000000000}]
    old = [{"SECURITY_CODE":"600000","CLOSE_PRICE":8}]
    reports = [{"SECURITY_CODE":"600000","REPORTDATE":"2026-09-30","NOTICE_DATE":"2026-10-30","UPDATE_DATE":"2026-10-30","WEIGHTAVG_ROE":9},
               {"SECURITY_CODE":"600000","REPORTDATE":"2026-09-30","NOTICE_DATE":"2026-10-30","UPDATE_DATE":"2026-12-12","WEIGHTAVG_ROE":999}]
    halts = [{"SECURITY_CODE":"600000","SUSPEND_START_TIME":"2026-12-14","SUSPEND_END_TIME":None}]
    row, = industry_universe.compile_snapshot(day, org, spot, old, reports, [], halts)["rows"]
    assert row[5] == 9 and row[7] == 25 and row[8] == 0
