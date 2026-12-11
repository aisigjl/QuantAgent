import pytest
from threading import Barrier
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import contracts


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path / "db"))


def test_damped_paths_and_time(client):
    db = client.app.state.store
    with db.db() as c:
        assert (
            40
            <= c.execute("select count(*) from company_graph_edges").fetchone()[0]
            <= 60
        )
    for a, b, sign in [("概念甲", "概念乙", -1), ("概念乙", "600001", 1)]:
        assert (
            client.post(
                "/api/knowledge-graph/edges",
                json=dict(
                    source_entity=a,
                    target_entity=b,
                    relation_type="upstream",
                    weight=0.5,
                    transmission_sign=sign,
                    evidence_note="单元测试",
                ),
            ).status_code
            == 200
        )
    body = dict(
        text="测试",
        primary_entities=["概念甲"],
        publish_date="2024-03-15",
        event_polarity=1,
        event_magnitude=1,
        half_life_days=1,
    )

    def get(day):
        return client.post(
            "/api/knowledge-graph/propagate", json={**body, "as_of_date": day}
        ).json()

    assert get("2024-03-14")["paths"] == []
    assert [p["score"] for p in get("2024-03-15")["paths"]] == [1, -0.5, -0.125]
    assert get("2024-03-18")["scores"]["600001"] == -0.0625


def test_workflow_and_plan(client, monkeypatch):
    barrier = Barrier(2)
    for k, (name, fn, schema) in list(contracts.SKILLS.items()):

        def wrapped(*a, _fn=fn):
            barrier.wait(timeout=4)
            return _fn(*a)

        monkeypatch.setitem(contracts.SKILLS, k, (name, wrapped, schema))
    skills = client.get("/api/multi-agent/skills").json()
    assert len(skills) == 2 and all(
        s["readonly"] and s["output_schema"] for s in skills
    )
    b = dict(
        pool_id="builtin_pingan_frozen",top_k=1,
        max_weight=1,
        strategy_template="top_k_equal_weight",
        execution_constraints={},
    )
    r = client.post("/api/multi-agent/analyze", json=b).json()
    assert r["intelligence_analyst"]["paths"] and len(r["tool_trace"]) == 2
    assert len(r["strategy_engine"]["confidence_breakdown"]) == 4
    assert any(
        i["risk_status"] in ("CLAMPED", "REJECTED")
        and i["approved_shares"] < i["raw_shares"]
        for i in r["risk_director"]["items"]
    )
    uri = "/api/multi-agent/runs/" + r["run_id"] + "/plan"
    p = client.post(uri).json()
    assert p == client.post(uri).json() and all(
        i["approved_shares"] % 100 == 0 for i in p["items"]
    )
