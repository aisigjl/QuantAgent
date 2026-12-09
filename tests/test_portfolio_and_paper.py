import io
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from platform_app.api import create_app


@pytest.fixture
def c(tmp_path):
    with TestClient(
        create_app(tmp_path / "db"), base_url="http://testserver/api/v1/finance/"
    ) as client:
        yield client


def test_local_portfolio(c):
    state = c.get("watchlist").json()
    g = c.post("watchlist", json={"name": "关注组"}).json()["id"]
    item = c.post(
        "watchlist", json={"group_id": g, "symbol": "000001", "name": "测试"}
    ).json()["id"]
    assert (
        c.delete("watchlist/" + item).is_success
        and c.delete("watchlist/" + g).is_success
    )
    raw = "symbol,name,shares,avg_cost\n000001,平安银行,20000,15"
    rows = c.post("portfolio/import-csv", json={"content": raw}).json()["rows"]
    assert c.get("portfolio/positions").json() == []
    assert c.post("portfolio/confirm-import", json=rows).is_success
    bad = c.post(
        "portfolio/import-csv", json={"content": raw.replace("20000,15", "-100,no")}
    )
    assert bad.status_code == 422 and len(bad.json()["field_errors"]) == 2
    r = c.post("portfolio/health-check", json={}).json()
    assert (
        r["concentrated"]
        and r["cards"][0]["excess_risk"] > 0
        and r["cards"][0]["stop_price"] > 0
    )
    assert all(x["evidence"] and x["disclaimer"] for x in r["cards"])
    pos = c.get("portfolio/positions").json()[0]
    pos.pop("updated_at")
    assert c.put("portfolio/positions", json={**pos, "shares": 100}).is_success
    assert c.delete("portfolio/positions/" + pos["id"]).is_success


def test_local_screenshot(c):
    buf = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buf, "PNG")
    r = c.post(
        "portfolio/parse-screenshot",
        files={"file": ("pic.png", buf.getvalue(), "image/png")},
    )
    assert (
        r.json()["status"] == "vision_model_unavailable"
        and c.get("portfolio/positions").json() == []
    )


def test_what_if(c):
    r = c.post("portfolio/what-if", json={}).json()
    assert (
        len(r["baseline"]) == len(r["disciplined"]) > 1
        and "drawdown_improvement_pp" in r["metrics"]
    )
    off = c.post(
        "portfolio/what-if", json={"apply_stop_loss": False, "apply_news_filter": False}
    ).json()
    assert off["baseline"] == off["disciplined"] and not off["key_interventions"]


def test_paper_settlement(c):
    p = c.post("paper/portfolios", json={}).json()
    url = "paper/portfolios/" + p["id"] + "/step"
    day = p["next_date"]
    r = c.post(url, json={"as_of_date": day}).json()
    assert r["orders"] and all(
        x["shares"] % 100 == 0 and x["signal_date"] < day for x in r["orders"]
    )
    assert r["positions"] and all(
        x["available_to_sell_shares"] == 0 for x in r["positions"]
    )
    assert c.post(url, json={"as_of_date": day}).json() == r
    nxt = c.post(url, json={"as_of_date": r["next_date"]}).json()
    assert all(x["shares"] == x["available_to_sell_shares"] for x in nxt["positions"])


def test_vision_returns_only_a_draft(c, monkeypatch):
    from platform_app.finance import personal

    c.app.state.store.save(
        "connections",
        {
            "kind": "model",
            "model": "test",
            "base_url": "http://localhost:10000",
            "vision": True,
        },
    )
    monkeypatch.setattr(
        personal,
        "complete",
        lambda *_: (
            {
                "content": '[{"symbol":"000001","name":"平安银行","shares":100,"avg_cost":10,"confidence":0.8}]'
            },
            {},
        ),
    )
    buf = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buf, "PNG")
    r = c.post(
        "portfolio/parse-screenshot",
        files={"file": ("pic.png", buf.getvalue(), "image/png")},
    ).json()
    assert r["status"] == "preview" and r["rows"][0]["confidence"] == 0.8
    assert c.get("portfolio/positions").json() == []
