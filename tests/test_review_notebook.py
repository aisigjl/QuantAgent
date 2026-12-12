from fastapi.testclient import TestClient

from platform_app.api import create_app
from platform_app.agent.context_bus import AgentContextAssembler
from platform_app.finance import review_rag


def test_note_source_is_stable_and_edit_replaces_terms(tmp_path):
    app = create_app(tmp_path / "review.db")
    client = TestClient(app)
    payload = dict(
        title="纪律记录",
        symbols=["002472"],
        tags=["机器人"],
        content="双环传动：连续上涨时忌追高。",
    )
    note = client.post("/api/v1/review/notebook", json=payload).json()
    assert note["ref"] == "M1"
    context = AgentContextAssembler(app.state.store).assemble("机器人", books=False)
    hit = next(s for s in context["sources"] if s["ref"] == "M1")
    assert "忌追高" in client.get(hit["url"]).text
    assert "[M1]" in review_rag.with_reminder("观察成交量", context["sources"])
    response = client.put(
        "/api/v1/review/notebook/" + note["id"],
        json=dict(payload, content="出现蓝桥信号才重新评估。"),
    )
    assert response.json()["ref"] == "M1"
    assert "忌追高" not in client.get(hit["url"]).text
    assert "蓝桥" in review_rag.recall(app.state.store, "", ["002472"])[0]["excerpt"]
    assert (
        client.get("/api/v1/review/notebook?tag=机器人").json()[0]["id"] == note["id"]
    )
    assert client.get("/api/v1/review/notebook?symbol=000001").json() == []


def test_invalid_note_links_do_not_create_orphans(tmp_path):
    client = TestClient(create_app(tmp_path / "journal.db"))
    root = "/api/v1/review/notebook"
    assert (
        client.post(
            root, json={"title": "交易反思", "content": "复核一下", "trade_ids": [999]}
        ).status_code
        == 422
    )
    assert client.get(root).json() == []
