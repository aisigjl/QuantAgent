import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "db")) as c:
        yield c


@pytest.mark.parametrize(
    "expr", ["delay(close,-1)", "__import__('os')", "future_price", "close.shift(-1)"]
)
def test_formula_guard(client, expr):
    r = client.post("/api/v1/finance/factors/checkup", json={"dsl_expression": expr})
    assert r.status_code == 422 and r.json()["code"] == "LOOKAHEAD_BIAS_BLOCKED"


def test_offline_workshop(client):
    url = "/api/v1/finance/factors"
    r = client.post(
        url + "/draft",
        json={"prompt": "10日涨幅靠前且20日波动率较低", "use_model": False},
    ).json()
    assert "10" in r["dsl_expression"] and r["validation_status"] == "passed"
    for sel in [
        {"dsl_expression": "cs_rank(ts_return(close,10))-cs_rank(ts_std(close,20))"},
        {"factor_id": "tech.return_20d"},
    ]:
        h = client.post(url + "/checkup", json=sel).json()
        assert (
            h["rating"] == "weak_or_insufficient" and h["metrics"]["valid_dates"] > 30
        )
        assert (
            len(h["periods"]) == 2
            and h["daily_ic_series"]
            and len(h["quantile_returns"]) == 2
        )


def test_saved_factor_lifecycle(client):
    url = "/api/v1/finance/factors"
    body = {"name": "短线测试", "dsl_expression": "ts_return(close,5)"}
    ident = client.post(url, json=body).json()["factor_id"]
    assert (
        client.post(url, json={**body, "id": ident, "name": "更名"}).json()["factor_id"]
        == ident
    )
    basket = {
        "name": "组合",
        "composite_factors": {ident: 1, "tech.volatility_20d": -1},
    }
    combo = client.post(url, json=basket).json()["factor_id"]
    assert (
        client.post(
            url + "/checkup", json={"composite_factors": basket["composite_factors"]}
        ).json()["metrics"]["valid_dates"]
        > 0
    )
    assert client.delete(url + "/" + ident).status_code == 422
    assert (
        client.delete(url + "/" + combo).is_success
        and client.delete(url + "/" + ident).is_success
    )


def test_model_generated_formula_is_validated(client, monkeypatch):
    from platform_app.finance import workshop

    client.app.state.store.save(
        "connections",
        {"kind": "model", "model": "test", "base_url": "http://localhost:10000"},
    )
    monkeypatch.setattr(
        workshop,
        "complete",
        lambda *_: (
            {
                "content": '{"name":"测试","plain_explanation":"规则","logic_steps":["检查"],"dsl_expression":"delay(close,-1)"}'
            },
            {},
        ),
    )
    response = client.post(
        "/api/v1/finance/factors/draft", json={"prompt": "动量", "use_model": True}
    )
    assert (
        response.status_code == 422
        and response.json()["code"] == "LOOKAHEAD_BIAS_BLOCKED"
    )
