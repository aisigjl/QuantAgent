import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.runtime import process
from platform_app.finance.replay import verify_report

URL = "/api/v1/finance/skills"
BODY = dict(
    name="证据交叉核对",
    description="比较两个来源",
    stage="pre_research",
    instructions_md="记录来源和采集日期。",
)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "db")) as c:
        yield c


def test_locked_and_custom(client):
    c = client
    data = c.get(URL).json()
    assert data["enabled_count"] == 4
    for s in data["items"]:
        addr = URL + "/" + s["id"]
        assert c.delete(addr).status_code == 400
        assert c.put(addr, json={"enabled": False}).status_code == (
            400 if s["locked"] else 200
        )
    addr = URL + "/" + c.post(URL, json=BODY).json()["id"]
    assert c.post(URL, json=BODY).status_code == 422
    assert c.put(addr, json={"enabled": False, "name": "复核来源"}).is_success
    s = next(s for s in c.get(URL).json()["items"] if addr.endswith(s["id"]))
    assert s["name"] == "复核来源" and not s["enabled"]
    assert c.delete(addr).is_success


def test_markdown(client):
    c = client
    md = "---\nname: 原文核对\ndescription: 核对原文\nstage: announcement_review\n---\n逐条标记页码。"
    addr = (
        URL
        + "/"
        + c.post(
            URL + "/import-md", files={"file": ("demo.md", md, "text/markdown")}
        ).json()["id"]
    )
    exported = c.get(addr + "/export-md").text
    c.delete(addr)
    assert c.post(URL + "/import-md", json={"markdown": exported}).is_success
    for invalid in [
        "缺少文件头",
        md.replace("stage:", "other:"),
        md.replace("announcement_review", "bad"),
    ]:
        res = c.post(URL + "/import-md", json={"markdown": invalid})
        assert res.status_code == 422 and res.json()["field_errors"]


def test_snapshot_is_frozen_and_replay_compatible(client):
    c = client
    store = c.app.state.store
    ident = c.post(URL, json=BODY).json()["id"]
    reports = []
    for body in [{}, {"mounted_skill_ids": []}]:
        run = c.post("/api/v1/finance/quant/runs", json=body).json()
        process(store, store.claim())
        report = c.get("/api/v1/finance/quant/runs/" + run["id"] + "/export").json()
        reports.append(report)
        assert verify_report(report)["stages"] == report["summary"]["stages"]
    assert any(s["id"] == ident for s in reports[0]["mounted_skills_snapshot"])
    assert len(reports[1]["mounted_skills_snapshot"]) == 2
    assert reports[0]["summary"]["fingerprint"] == reports[1]["summary"]["fingerprint"]
    c.delete(URL + "/" + ident)
    old = c.get(
        "/api/v1/finance/quant/runs/" + reports[0]["study"]["execution_id"]
    ).json()
    assert old["mounted_skills_snapshot"] == reports[0]["mounted_skills_snapshot"]
