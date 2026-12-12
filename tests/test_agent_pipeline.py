"""Parallel evidence proposals cannot bypass deterministic account limits."""
import json
import threading

import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import stock_room as room
from platform_app import workspace


@pytest.fixture
def pack():
    return dict(
        symbol="600519", name="贵州茅台", quote={"price": 10},
        technical={"low_20d": 9, "ma20": 9.5, "ma60": 11, "high_20d": 12},
        anchors=[], news=[dict(id="N1", title="公告发布")],
        facts=[dict(id=f"F{i}", value=i) for i in range(1, 7)],
        confidence=24, formula="20 × 30% + 72 × 25%", breakdown=[],
        analogues={"sample_count": 8},
    )


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


def test_analysts_run_in_parallel_with_actual_citations(pack, monkeypatch):
    together = threading.Barrier(2)
    def model(store, role, facts, question):
        together.wait(timeout=3)
        return dict(role=role, text="据证据观察", refs=[next(iter(facts))])
    monkeypatch.setattr(room, "generate", model)
    rows = list(room.proposal_events(None, pack))
    assert [r["node"]["status"] for r in rows[:2]] == ["running", "running"]
    report = rows[-1]["report"]
    assert report["mode"] == "model"
    assert set(report["pipeline"]["nodes"]) == {"intelligence", "technical"}
    for node in report["pipeline"]["nodes"].values():
        assert node["evidence_count"] == 1
        assert node["elapsed_seconds"] >= 0


def test_partial_and_offline_modes_are_explicit(pack, monkeypatch):
    monkeypatch.setattr(room, "generate", lambda *args: None)
    assert room.report(None, pack)["mode"] == "facts"
    monkeypatch.setattr(room, "generate", lambda store, role, facts, question:
                        dict(role=role, text="引用公告", refs=["N1"]) if role == "情报分析师" else None)
    report = room.report(None, pack)
    assert report["mode"] == "partial"
    assert report["pipeline"]["nodes"]["technical"]["mode"] == "facts"
    assert report["pipeline"]["nodes"]["intelligence"]["mode"] == "model"


def test_model_cannot_override_hard_cash_veto(tmp_path, pack, monkeypatch):
    monkeypatch.setattr(workspace.fact_pack, "get_pack", lambda *_: pack)
    monkeypatch.setattr(room, "generate", lambda store, role, facts, question:
                        dict(role=role, text="倾向买入", refs=[next(iter(facts))]))
    monkeypatch.setattr(workspace.research_accounts, "describe", lambda *_: dict(
        equity=100000, account={"cash": 0}, holdings=[], max_single_position_pct=.25,
        max_total_position_pct=.8, max_single_trade_risk=1000))
    client = TestClient(create_app(tmp_path / "test.db"))
    rows = events(client.post("/api/v1/stock/600519/decision", json={}))
    report = rows[-1]["report"]
    nodes = report["pipeline"]["nodes"]
    assert report["mode"] == "model"
    assert nodes["risk"]["verdict"] == "REJECTED"
    assert nodes["risk"]["sizing"]["shares"] == 0
    assert nodes["strategy"]["confidence"] == 24
    assert nodes["strategy"]["sample_count"] == 8
    completions = [r["node"]["id"] for r in rows if r.get("node", {}).get("status") == "completed"]
    assert set(completions[:2]) == {"intelligence", "technical"}
    assert completions[2:] == ["strategy", "risk"]


def test_missing_quote_produces_rejected_not_success(tmp_path, pack, monkeypatch):
    pack["quote"]["price"] = None
    monkeypatch.setattr(workspace.fact_pack, "get_pack", lambda *_: pack)
    monkeypatch.setattr(room, "generate", lambda *_: None)
    monkeypatch.setattr(workspace.research_accounts, "describe", lambda *_: {})
    rows = events(TestClient(create_app(tmp_path / "test.db")).post("/api/v1/stock/600519/decision", json={}))
    assert rows[-1]["report"]["pipeline"]["nodes"]["risk"]["verdict"] == "REJECTED"
    assert rows[-1]["report"]["mode"] == "facts"


def test_unsupported_market_remains_researchable(tmp_path, pack, monkeypatch):
    monkeypatch.setattr(workspace.fact_pack, "get_pack", lambda *_: pack)
    monkeypatch.setattr(room, "generate", lambda *_: None)
    monkeypatch.setattr(workspace.research_accounts, "describe", lambda *_: {})
    def unsupported(*_):
        raise ValueError("跨币种交易尚未支持，请仅作研究")
    monkeypatch.setattr(room, "size", unsupported)
    rows = events(TestClient(create_app(tmp_path / "test.db")).post("/api/v1/stock/600519/decision", json={}))
    risk = rows[-1]["report"]["pipeline"]["nodes"]["risk"]
    assert risk["verdict"] == "REJECTED"
    assert risk["reasons"] == ["跨币种交易尚未支持，请仅作研究"]
    assert risk["sizing"] is None
