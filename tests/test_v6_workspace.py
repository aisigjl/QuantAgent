from io import BytesIO
from docx import Document
from fastapi.testclient import TestClient
import pytest
from platform_app.api import create_app
from platform_app.finance import frameworks, user_rag
from platform_app.finance.holding_health import diagnose


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path/"workspace.db"))


def test_document_index_lifecycle_and_overlap(client):
    path="/api/v1/knowledge"
    content="蓝桥风险阈值。"*190
    record=client.post(path+"/upload",files={"file":("观察.md",content.encode())}).json()
    assert record["chunks"]>1
    chunks=list(user_rag.chunks(content))
    assert all(a[-80:]==b[:80] for a,b in zip(chunks,chunks[1:]))
    store=client.app.state.store
    def search():return user_rag.retrieve_knowledge(store,"蓝桥",books=False)
    first=search()[0]
    assert first["ref"]=="K1" and "蓝桥" in client.get(first["url"]).text
    doc=path+"/docs/"+record["id"]
    assert client.patch(doc,json={"enabled":False}).is_success and not search()
    assert client.patch(doc,json={"enabled":True}).is_success and search()
    assert client.delete(doc).is_success and not search()
    assert client.get(first["url"]).status_code==404


def test_docx_chapter_and_bad_files(client):
    d=Document();d.add_heading("估值方法",level=1);d.add_paragraph("折现现金流与风险溢价")
    data=BytesIO();d.save(data)
    assert client.post("/api/v1/knowledge/upload",files={"file":("估值.docx",data.getvalue())}).is_success
    hit=user_rag.retrieve_knowledge(client.app.state.store,"折现现金流",books=False)[0]
    assert "估值方法" in hit["source"]
    assert client.post("/api/v1/knowledge/upload",files={"file":("空.pdf",b"invalid")}).status_code>=400


def test_framework_contract_and_invalid_evidence(monkeypatch):
    frames=frameworks.selected(["巴菲特价值投资视角"])
    def model(system,data):
        assert "禁止仅因短期涨价追高" in system and len(data["rules"])==4
        return {"checks":[dict(status="通过",text="有依据",refs=["F1"]),dict(status="通过",text="无依据",refs=["F999"])]}
    monkeypatch.setattr(frameworks,"structured",model)
    rows=frameworks.checks(frames,{"F1":"证据"})
    assert [r["status"] for r in rows]==["通过","待核实","待核实","待核实"]
    assert frameworks.selected(["约翰·墨菲技术分析视角"])[0]["rules"]!=frames[0]["rules"]


def test_scoped_memory(client):
    url="/api/v1/review/memories"
    row=client.post(url,json=dict(text="等待缩量回踩",symbol="000001",industry="银行",tag="回踩")).json()
    for query in ("symbol=000001","q=回踩"):
        assert client.get(url+"?"+query).json()[0]["ref"]=="M1"
    assert not client.get(url+"?q=其他场景").json()
    assert client.delete(url+"/"+row["id"]).is_success


@pytest.mark.parametrize("move,vol,stop,weight,level",[
    (-.01,.015,9.2,.17,"healthy"),(-.10,.025,9.2,.17,"watch"),
    (0,.026,9.2,.17,"watch"),(0,0,9.8,.17,"alert"),(0,0,9.2,.26,"alert")])
def test_explained_diagnosis(move,vol,stop,weight,level):
    card=dict(position_pct=weight,stop_price=stop,latest_price=10,factors={"tech.return_20d":move,"tech.volatility_20d":vol})
    result=diagnose(card,.25)
    assert result["risk_level"]==level
    assert bool(result["trigger_reasons"])==(level!="healthy")
    assert result["stop_loss_cushion_pct"]==pytest.approx(100*(10-stop)/10)


def test_preview_commit_and_conflict(client,monkeypatch):
    from platform_app.finance import fact_pack
    monkeypatch.setattr(fact_pack,"quotes",lambda symbols:{})
    root="/api/v1/assets"
    change=dict(symbol="000001",name="平安银行",shares=100,avg_cost=10)
    assert client.post(root+"/adjust/preview",json=change).json()["cards"][0]["shares"]==100
    assert client.get(root+"/snapshot").json()["holdings"]==[]
    assert client.post(root+"/adjust/confirm",json=change).is_success
    row=client.get(root+"/snapshot").json()["holdings"][0]
    payload={**row,"shares":50}
    assert client.post(root+"/adjust/confirm",json=payload).is_success
    assert client.post(root+"/adjust/confirm",json=payload).status_code==409
    assert client.post(root+"/adjust/preview",json={**row,"shares":-1}).status_code==422
    assert len(client.get("/api/v1/review/notes").json())==2


def test_saved_stop_and_cached_health_timestamp(client, monkeypatch):
    from platform_app.finance import fact_pack

    monkeypatch.setattr(fact_pack, "quotes", lambda symbols: {})
    root = "/api/v1/assets"
    change = dict(symbol="000001", name="平安银行", shares=100, avg_cost=10)
    assert client.post(root + "/adjust/confirm", json=change).is_success
    with client.app.state.store.db() as db:
        db.execute("INSERT OR REPLACE INTO position_protection VALUES('real_synced','000001',20,20)")
    def read(mode):
        return client.get(root + "/snapshot", params={"health_mode": mode}).json()["health_check"]
    first = read("latest")
    assert read("latest")["checked_at"] == first["checked_at"]
    assert read("refresh")["checked_at"] > first["checked_at"]
    card = first["cards"][0]
    assert card["stop_price"] == 20 and card["stop_loss_cushion_pct"] < 0
    assert card["risk_level"] == "alert"


def test_news_detail_restores_short_title(monkeypatch):
    from web.services import news
    from skills import web_sources

    monkeypatch.setattr(web_sources, "_fetch_text", lambda url,timeout: "<title>半导体产业链需求回升</title><article>公司发布季度业绩。</article>")
    item = news.article_detail({"url":"https://www.cls.cn/detail/123456", "title":"机构热议"})
    assert item["title"] == "半导体产业链需求回升"
    assert "季度业绩" in item["summary"]
