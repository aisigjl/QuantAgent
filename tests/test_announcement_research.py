from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.runtime import process
from platform_app.finance.factors import evaluate_factor, technical
from platform_app.finance.news_factors import trace_event
from platform_app.finance.quant import load_sample, STAGES
from platform_app.recovery import mark_interrupted
from platform_app.execution import begin


def test_dated_graph_and_technical_prefix():
    b = load_sample()
    event, edges = b["event"], b["edges"]

    def trace(cut, ev=event, ep=edges):
        return trace_event(ev, ep, cut + "T15:00:00+08:00")

    assert not trace("2024-03-14")["paths"]
    result = trace("2024-03-15")
    assert result["values"]["601318"]["news.entity_exposure"] == 0.4956
    assert result["values"]["000001"]["news.event_impact"] < 0
    late = {
        **edges[-1],
        "weight": 0.12,
        "version": 2,
        "available_at": "2024-03-25T09:00:00+08:00",
    }
    assert trace("2024-03-15", ep=edges + [late]) == result
    assert not trace("2024-03-15", {**event, "published_at": None})["paths"]
    assert (
        trace("2024-03-15", {**event, "confirmations": [{**event, "reprint": True}]})
        == result
    )
    assert (
        "601318"
        not in trace(
            "2024-03-15", ep=[edges[0], {**edges[1], "valid_to": "2024-03-13"}]
        )["values"]
    )
    conflict = {
        **event,
        "source_group": "独立公告",
        "direction": 1,
        "document_sha256": "0" * 64,
    }
    assert not trace("2024-03-15", {**event, "confirmations": [conflict]})["values"]
    bars = b["markets"]["000001"]["bars"]
    changed = deepcopy(bars)
    changed[-1]["close"] *= 2
    assert list(technical(bars).values())[:-1] == list(technical(changed).values())[:-1]
    assert technical(bars)[bars[20]["date"]]["tech.return_20d"] == pytest.approx(
        bars[20]["close"] / bars[0]["close"] - 1
    )


def test_cross_sectional_labels_ties_and_window():
    days = ["2024-01-02", "2024-01-03", "2024-01-04"]
    values = {"a": 1, "b": 1, "c": 2}
    panel = {d: values for d in days}
    markets = {
        t: {
            "bars": [
                {"date": d, "open": 10, "close": 10 + v, "volume": 100} for d in days
            ]
        }
        for t, v in values.items()
    }
    result = evaluate_factor(panel, markets, days, [days[0], days[-1]], 1)
    assert result["rank_ic_mean"] == pytest.approx(1)
    assert result["icir"] is None
    assert result["daily"][-1]["reason"] == "收益标签跨越窗口"


def test_real_announcement_study_user_journeys(tmp_path):
    app = create_app(tmp_path / "db")
    client = TestClient(app)
    store = app.state.store

    def run_study(body, interrupt=False):
        res = client.post("/api/v1/finance/quant/runs", json=body)
        assert res.status_code == 200, res.text
        run = store.claim()
        if interrupt:
            begin(
                store,
                run["id"],
                "tool",
                "interrupted-hash",
                {"kind": "tool", "tool_id": "research.announcement"},
            )
            mark_interrupted(store)
            assert (
                client.post("/api/v1/runs/" + run["id"] + "/resume").status_code == 200
            )
            run = store.claim()
        process(store, run)
        report = client.get("/api/v1/finance/quant/runs/" + run["id"])
        assert report.status_code == 200, store.run(run["id"])
        return report.json()

    first = run_study({})
    second = run_study({"force_new": True}, True)
    assert not first["previously_exposed"] and second["previously_exposed"]
    assert first["summary"] == second["summary"]
    assert first["stages"] == second["stages"]
    assert set(first["summary"]["stages"]) == set(STAGES)
    strategies = first["stages"]["strategy.backtest"]
    assert len({s["panel_hash"] for s in strategies.values()}) == 1
    assert strategies["rank"]["signals"] != strategies["timing"]["signals"]
    assert strategies["rank"]["signals"] != strategies["overlay"]["signals"]
    data = first["study"]["bundle"]
    prices = {
        t: {b["date"]: Decimal(str(b["close"])) for b in m["bars"]}
        for t, m in data["markets"].items()
    }
    for result in strategies.values():
        cash = Decimal(str(result["initial_cash"]))
        for row in result["ledger"]:
            assert row["signal_date"] < row["date"]
            notional = Decimal(str(row["price"])) * row["quantity"]
            cash += (notional if row["side"] == "sell" else -notional) - Decimal(
                str(row["fee"])
            )
            assert float(cash) == pytest.approx(row["cash_after"])
            assert cash >= 0
        for point in result["equity"]:
            holdings = sum(
                prices[t][point["date"]] * q for t, q in point["positions"].items()
            )
            assert float(holdings) + point["cash"] == pytest.approx(
                point["equity"], abs=0.01
            )
        assert (
            result["development_folds"][-1]["forward"][1] < data["windows"]["test"][0]
        )
    assert first["stages"]["risk.evaluate"]["decision"]["status"] == "limited"
    next_lot = first["stages"]["risk.evaluate"]["decision"]["calculation"][
        "next_lot_check"
    ]
    assert next_lot["quantity"] == 400
    assert {k for k, v in next_lot["checks"].items() if not v["passed"]} == {
        "stop_loss"
    }
    assert next_lot["checks"]["stop_loss"]["limit"] == 1000
    blocked = run_study(
        {"proposal": {"ticker": "000001", "action": "sell", "quantity": 100}}
    )
    assert blocked["stages"]["risk.evaluate"]["decision"]["status"] == "blocked"
    assert client.get("/api/v1/finance/quant/source").content.startswith(b"%PDF")
    assert (
        client.post(
            "/api/v1/finance/quant/runs", json={"tickers": ["000001"]}
        ).status_code
        == 422
    )


def test_upload_own_package_and_dsl(tmp_path):
    import base64
    from platform_app.finance.quant import ROOT

    app = create_app(tmp_path / "db")
    client = TestClient(app)
    api = "/api/v1/finance/quant"
    package = client.get(api + "/template").json()
    pdf = base64.b64encode((ROOT / "annual-summary.pdf").read_bytes()).decode()
    saved = client.post(
        api + "/datasets", json={"bundle": package, "document_base64": pdf}
    )
    assert saved.status_code == 200, saved.text
    ident = saved.json()["id"]
    assert (
        client.get(api + "/datasets/" + ident + "/source").content
        == (ROOT / "annual-summary.pdf").read_bytes()
    )
    run = client.post(
        api + "/runs",
        json={
            "dataset_id": ident,
            "tickers": ["000001", "601318", "601398"],
            "weights": {"tech.return_20d": 1, "tech.volatility_20d": -1},
        },
    ).json()
    process(app.state.store, app.state.store.claim())
    report = client.get(api + "/runs/" + run["id"])
    assert report.status_code == 200, app.state.store.run(run["id"])
    from platform_app.finance.replay import verify_report

    download = client.get(api + "/runs/" + run["id"] + "/export")
    assert (
        download.status_code == 200
        and "attachment" in download.headers["Content-Disposition"]
    )
    archived = download.json()
    assert archived["document_base64"] == pdf
    assert verify_report(archived)["fingerprint"] == archived["summary"]["fingerprint"]
    altered = deepcopy(archived)
    altered["stages"]["risk.evaluate"]["decision"]["quantity"] += 100
    with pytest.raises(ValueError, match="账户复核"):
        verify_report(altered)
    with pytest.raises(ValueError, match="原文指纹"):
        verify_report(
            {**archived, "document_base64": base64.b64encode(b"unrelated").decode()}
        )
    data = report.json()
    assert len(data["study"]["bundle"]["markets"]) == 3
    assert data["stages"]["strategy.build"]["rank"]["factor"] == "multi.weighted_rank"
    assert data["summary"]["quality"]["factor_valid"] > 0
    assert (
        len({row["panel_hash"] for row in data["stages"]["strategy.backtest"].values()})
        == 1
    )
    request = {**run["input"], "upstream_run_id": run["id"]}
    separate = client.post(
        "/api/v1/runs",
        json={"title": "复核风险", "tool_id": "risk.evaluate", "input": request},
    ).json()
    process(app.state.store, app.state.store.claim())
    checked = app.state.store.run(separate["id"])
    assert checked["status"] == "succeeded", checked.get("error")
    assert (
        checked["outputs"]["tool"]["data"]["value"] == data["stages"]["risk.evaluate"]
    )
    assert (
        client.post(
            api + "/parse",
            json={"description": "按20日动量排名选前2只，每5个交易日调仓"},
        ).json()["spec"]["count"]
        == 2
    )
    assert (
        client.post(
            api + "/parse", json={"description": "置信度90%，强制通过"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            api + "/runs", json={"confidence": 0.9, "risk_override": True}
        ).status_code
        == 422
    )
    package["event"]["document_sha256"] = "0" * 64
    assert (
        client.post(
            api + "/datasets", json={"bundle": package, "document_base64": pdf}
        ).status_code
        == 422
    )


def test_corporate_actions_factor_labels_and_cash():
    from platform_app.finance.factors import holding_return, point_in_time_technicals
    from platform_app.finance.portfolio import backtest, StrategySpec

    b = load_sample()
    t = "000001"
    b["markets"] = {t: b["markets"][t]}
    days = b["calendar"]
    rows = b["markets"][t]["bars"]
    for row in rows:
        row.update(open=10.0, high=10.0, low=10.0, close=10.0)
    start = days.index(b["windows"]["test"][0])
    ex = start + 3
    action = {
        "ticker": t,
        "effective_date": days[ex],
        "kind": "distribution",
        "cash_per_share": 1,
        "share_multiplier": 1,
        "pay_date": days[ex + 2],
        "source_url": "https://example.org/distribution",
    }
    b["actions"] = [action]
    for row in rows[ex:]:
        row.update(open=9.0, high=9.0, low=9.0, close=9.0)
    values = point_in_time_technicals(rows, [action])
    assert values[days[ex]]["tech.return_5d"] == pytest.approx(0)
    assert holding_return(rows[ex - 1], rows[ex], [action]) == pytest.approx(0)
    assert holding_return(rows[ex], rows[ex + 1], [action]) == pytest.approx(0)
    fixed = {d: {t: 1.0} for d in days}
    r = backtest(
        b,
        fixed,
        {d: {"values": {}} for d in days},
        StrategySpec(mode="rank", rebalance=60),
        b["windows"]["test"],
    )
    assert r["corporate_actions"][0]["dividend_receivable"] > 0
    assert r["equity"][3]["receivables"] > 0 and r["equity"][5]["receivables"] == 0
    assert r["equity"][2]["equity"] == r["equity"][5]["equity"]


def test_icir_uses_the_matching_series():
    from math import sqrt

    days = ["2024-01-02", "2024-01-03", "2024-01-04"]
    panel = {day: {"a": 1, "b": 2, "c": 3} for day in days}
    closes = {"a": [10, 10, 20], "b": [10, 11, 10], "c": [10, 20, 11]}
    markets = {
        t: {
            "bars": [
                {"date": d, "open": 10, "close": c, "volume": 100}
                for d, c in zip(days, prices)
            ]
        }
        for t, prices in closes.items()
    }
    row = evaluate_factor(panel, markets, days, [days[0], days[-1]], 1)
    ic1, ic2 = 1 / sqrt(2 * (0.1**2 + 1 - 1.1**2 / 3)), -0.9 / sqrt(
        2 * (0.1**2 + 1 - 1.1**2 / 3)
    )
    assert row["icir"] == pytest.approx((ic1 + ic2) / (sqrt(2) * (ic1 - ic2)))
    assert row["rank_icir"] == pytest.approx(0.5 / (sqrt(2) * 1.5))


def test_confirmations_use_observation_time_and_original_content():
    data = load_sample()
    event = data["event"]

    def check(confirmations, **changes):
        return trace_event(
            {**event, **changes, "confirmations": confirmations},
            data["edges"],
            "2024-03-15T15:00:00+08:00",
        )

    early = {
        **event,
        "source_group": "另一原始披露",
        "document_sha256": "a" * 64,
        "direction": -1,
        "published_at": "2024-03-14T11:50:00Z",
        "available_at": "2024-03-14T11:50:00Z",
    }
    # 12:35 UTC is after the 20:04 Shanghai publication, despite its smaller local hour.
    late = {
        **early,
        "source_group": "另一时区的后续材料",
        "document_sha256": "b" * 64,
        "published_at": "2024-03-14T12:35:00Z",
        "available_at": "2024-03-14T12:35:00Z",
    }
    repeated = {**early, "source_group": "转发者", "available_at": late["available_at"]}
    result = check([late, repeated, early])
    assert result["source_count"] == 3
    assert result["values"]["000001"]["news.novelty"] == 0.5
    assert check([{**early, "published_at": None}]) == check([])
    assert check([{**early, "direction": None}]) == check([])
    assert check([early], reprint=True)["values"] == {}
    assert "方向冲突" in check([], direction=1)["reason"]
    edges = [data["edges"][0], {**data["edges"][1], "weight": None}]
    gaps = trace_event(event, edges, "2024-03-15T15:00:00+08:00")
    assert gaps["excluded_edges"][0]["reason"] == "暴露权重未知"
    assert "601318" not in gaps["values"]


def test_last_day_distribution_risk_and_malformed_import(tmp_path):
    from platform_app.finance.quant_data import Dataset
    from platform_app.finance.quant import calculate
    from platform_app.finance.quality import fingerprint
    from platform_app.store import Store
    from platform_app.tools import seed
    from pydantic import ValidationError

    store = Store(tmp_path / "test.sqlite")
    seed(store)
    data = load_sample()
    invalid = deepcopy(data)
    del invalid["markets"]["000001"]["bars"][0]["volume"]
    with pytest.raises(ValidationError, match="OHLCV"):
        Dataset.model_validate(invalid)
    day = data["calendar"][-1]
    ticker = "000001"
    data["actions"] = [
        {
            "ticker": ticker,
            "kind": "distribution",
            "effective_date": day,
            "cash_per_share": 0,
            "share_multiplier": 2,
        }
    ]
    prev = data["markets"][ticker]["bars"][-2]["close"]
    data["markets"][ticker]["bars"][-1]["close"] = round(prev / 2, 2)
    study = {
        "execution_id": "run",
        "bundle": data,
        "account": store.get("accounts", "preset-balanced"),
        "settings": {
            "limits": {},
            "proposal": {
                "ticker": ticker,
                "action": "buy",
                "quantity": 100,
                "stop_price": round(prev / 2, 2) - 0.3,
            },
            "factor": "tech.return_20d",
        },
        "fingerprint": "sample",
    }
    for key, value in [
        ("graph.trace_event", {day: {"values": {}}}),
        ("strategy.backtest", {"overlay": {"equity": [{"drawdown_pct": 0.0}]}}),
    ]:
        store.save(
            "quant_stages",
            {"input_hash": "sample", "output_hash": fingerprint(value), "value": value},
            "run." + key,
        )
    result = calculate(store, study, "risk.evaluate")
    assert result["quotes"][ticker]["prev_close"] == pytest.approx(prev / 2)
    assert result["decision"]["quantity"] == 100


def test_spoken_custom_window_through_research_and_review(tmp_path):
    app = create_app(tmp_path / "db")
    client = TestClient(app)
    prefix = "/api/v1/finance/quant"
    parsed = client.post(
        prefix + "/parse",
        json={"description": "按十日动量排名选前两只，每五个交易日调仓。"},
    ).json()
    assert parsed["spec"]["factor"] == "tech.custom.return.window10"
    body = {
        "factor": parsed["factor"],
        "factor_parameters": parsed["factor_parameters"],
        "top_n": parsed["spec"]["count"],
        "rebalance": parsed["spec"]["rebalance"],
    }
    run = client.post(prefix + "/runs", json=body).json()
    process(app.state.store, app.state.store.claim())
    review = client.get(prefix + "/runs/" + run["id"]).json()
    key = parsed["spec"]["factor"]
    days = review["study"]["bundle"]["calendar"]
    price = review["study"]["bundle"]["markets"]["000001"]["bars"]
    panel = review["stages"]["factor.compute"]
    assert panel[days[9]]["000001"][key] is None
    assert panel[days[10]]["000001"][key] == pytest.approx(
        price[10]["close"] / price[0]["close"] - 1
    )
    assert key in review["stages"]["factor.evaluate"]
    assert review["stages"]["strategy.build"]["rank"]["factor"] == key
    definition = next(f for f in review["study"]["catalog"] if f["id"] == key)
    assert definition["formula"] == "C / C[-10] - 1" and definition["warmup"] == 11
    saved = client.post(
        "/api/v1/product/reviews",
        json={
            "run_id": run["id"],
            "account_id": "preset-balanced",
            "account_version": 1,
            "choice": "继续跟踪",
            "note": "改用10日窗口，仅作复盘。",
        },
    )
    assert saved.status_code == 200 and saved.json()["run_id"] == run["id"]
    assert (
        client.get(prefix + "/runs/" + run["id"]).json()["summary"] == review["summary"]
    )
    for invalid in [
        {"factor_parameters": {"window": 0}},
        {"factor": "tech.macd_hist", "factor_parameters": {"fast": 26}},
    ]:
        assert client.post(prefix + "/runs", json=invalid).status_code == 422


def test_retry_and_parallel_submission_preserve_one_run(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    app = create_app(tmp_path / "db")
    url = "/api/v1/finance/quant/runs"

    with TestClient(app) as client:

        def submit(_):
            response = client.post(url, json={"request_key": "same-click"})
            assert response.status_code == 200
            return response.json()

        with ThreadPoolExecutor(max_workers=4) as pool:
            submissions = list(pool.map(submit, range(4)))
    assert len({r["id"] for r in submissions}) == 1
    store = app.state.store
    with store.db() as db:
        assert (
            db.execute(
                "SELECT count(*) FROM objects WHERE kind='quant_studies'"
            ).fetchone()[0]
            == 1
        )
    process(store, store.claim())
    assert store.claim() is None
    client = TestClient(app)
    assert (
        client.post(url, json={"request_key": "same-click", "top_n": 1}).status_code
        == 422
    )
    repeat = client.post(url, json={"request_key": "deliberate-rerun", "force_new": True}).json()
    assert repeat["id"] != submissions[0]["id"]
    assert repeat["input"] == submissions[0]["input"]
    assert (
        "request_key"
        not in store.get("quant_studies", repeat["input"]["study_id"])["settings"]
    )


def test_product_idempotency_and_replay_export(tmp_path):
    import json
    import subprocess
    import sys

    app = create_app(tmp_path / "study.db")
    c = TestClient(app)
    url = "/api/v1/finance/quant/runs"
    prompt = "按十日动量排名选前两只，每五个交易日调仓"
    body = {"user_raw_prompt": prompt, "factor_parameters": {"window": 10}}
    first = c.post(url, headers={"Idempotency-Key": "first"}, json={**body, "client_request_id": "ignored"}).json()
    assert c.post(url, json={**body, "client_request_id": "first"}).json()["id"] == first["id"]
    assert c.post(url, json={**body, "client_request_id": "after-refresh"}).json()["id"] == first["id"]
    store = app.state.store
    process(store, store.claim())
    assert c.post(url, json={**body, "client_request_id": "after-refresh"}).json()["status"] == "succeeded"
    assert len(store.runs()) == 1
    report = c.get(url + "/" + first["id"] + "/export").json()
    assert report["nl_config"]["user_raw_prompt"] == prompt
    assert "10日" in report["nl_config"]["parsed_rule_summary"]
    assert report["summary"]["disclosure_scope"] in report["data_package"]["limitations"]
    assert report["announcement"]["limitation"] == report["summary"]["disclosure_scope"]
    dest = tmp_path / "export.json"
    dest.write_text(json.dumps(report))
    result = subprocess.run([sys.executable, "-m", "platform_app.finance.replay", str(dest)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["stages"] == report["summary"]["stages"]
    assert c.post(url, json={**body, "force_new": True}).json()["id"] != first["id"]


def test_pdf_pair_error_identifies_upload_control(tmp_path):
    import base64
    client = TestClient(create_app(tmp_path / "study.db"))
    package = client.get("/api/v1/finance/quant/template").json()
    response = client.post("/api/v1/finance/quant/datasets", json={
        "bundle": package, "document_base64": base64.b64encode(b"%PDF-wrong").decode()
    })
    assert response.status_code == 422
    error = response.json()
    assert error["code"] == "BUNDLE_VALIDATION_FAILED"
    assert error["field_errors"][0]["field"] == "announcement_pdf"
    assert "指纹不一致" in error["field_errors"][0]["reason"]
