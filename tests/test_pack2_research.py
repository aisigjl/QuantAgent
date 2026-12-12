import pytest
import numpy as np
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import execution as ex, factor_lab as lab
from platform_app.finance.confidence import confidence


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    return TestClient(create_app(tmp_path_factory.mktemp("pack2") / "db"))


@pytest.mark.parametrize(
    "symbol,name,high",
    [
        ("000001", "平安银行", 11),
        ("300750", "宁德时代", 12),
        ("301001", "创业板", 12),
        ("688981", "中芯国际", 12),
        ("600001", "*ST样本", 10.5),
    ],
)
def test_bands_friction(symbol, name, high):
    cfg = ex.Constraints()

    def match(n, price, v=999, missing=False):
        return ex.match(
            symbol,
            name,
            n,
            dict(open=price, volume=v, missing=missing),
            10,
            100000,
            cfg,
            False,
        )

    assert match(100, high)[2]["blocked_reason"] == "blocked_limit_up"
    assert match(-100, 20 - high)[2]["blocked_reason"] == "blocked_limit_down"
    assert match(100, 10, 0)[2]["blocked_reason"] == "blocked_suspended"
    assert match(-100, 10, 0, True)[2]["blocked_reason"] == "blocked_suspended"
    assert match(100, 10)[2] == dict(
        commission=5.0, stamp_duty=0, transfer_fee=0.01, slippage_cost=1.0, blocked_reason=None
    )
    assert match(-100, 10)[2]["stamp_duty"] == 0.5


def test_library_and_strategy(client):
    for key in lab.LIBRARY:
        r = client.post("/api/factors/checkup", json={"factor_id": key})
        assert r.status_code == 200, (key, r.text[:200])
    for template in ex.TEMPLATES:
        r = client.post(
            "/api/strategies/evaluate",
            json={"pool_id":"builtin_pingan_frozen","strategy_template": template, "execution_constraints": {}},
        ).json()["backtest"]
        n = len(r["equity"]) / 252
        assert (1 + r["gross_annual_return"]) ** n - (
            1 + r["net_annual_return"]
        ) ** n == pytest.approx(r["cost_ratio"])
    assert (
        client.post(
            "/api/factors/checkup", json={"dsl_expression": "delay(close,-1)"}
        ).status_code
        == 422
    )


def test_matrix_and_residual(client):
    body = {
        "factors": ["mom_nd", {"factor_id": "mom_long_nd", "params": {"window": 20}}]
    }
    r = client.post("/api/factors/correlation-matrix", json=body).json()
    assert np.allclose(r["matrix"], 1) and r["redundant_pairs"]
    r = client.post(
        "/api/factors/composite-evaluate", json={**body, "method": "ic_ir_weight"}
    ).json()
    assert (
        r["lag_sessions"] > r["metrics"]["horizon"] and r["metrics"]["valid_dates"] > 0
    )
    tickers = list("abcdef")
    markets = {
        s: dict(
            sector=i // 3, bars=[dict(date="d", amount=i + 1, close=1, volume=i + 1)]
        )
        for i, s in enumerate(tickers)
    }
    panel = {"d": dict(zip(tickers, [8, 1, 4, 2, 3, 6]))}
    out = np.array(
        list(
            lab.preprocess(panel, {"markets": markets}, True, True, True)["d"].values()
        )
    )
    assert np.allclose(
        [out[:3].mean(), out[3:].mean(), out @ np.log(np.arange(1, 7))], 0, atol=1e-10
    )


def test_confidence_math():
    r = confidence(
        [0.1, 0.2] * 20, 0.8, [1, None, -1], ["2024-04-30", None, None], "2024-04-30"
    )
    assert r["confidence_score"] == sum(x["score"] for x in r["confidence_breakdown"])
    assert [x["max"] for x in r["confidence_breakdown"]] == [30, 25, 25, 20]
    assert r["uncertainty"] and "缺失" in r["confidence_breakdown"][-1]["reason"]
