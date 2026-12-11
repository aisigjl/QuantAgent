from fastapi.testclient import TestClient
from platform_app.api import create_app
from web.utils import persistence as files


def test_native_workspace_contract(tmp_path,monkeypatch):
    monkeypatch.setattr(files,"SETTINGS_FILE",tmp_path/"settings.json")
    monkeypatch.setattr(files,"CHAT_SESSIONS_FILE",tmp_path/"chats.json")
    client=TestClient(create_app(tmp_path/"db"))
    assert client.get("/api/v1/market/overview").json()["brief"]
    path="/api/v1/settings/llm"
    config=dict(llm_base_url="http://localhost:1234/v1",llm_model="research",llm_api_key="example-key")
    assert client.put(path,json=config).json()["configured"]
    assert "example-key" not in client.get(path).text
    chat=client.post("/api/v1/chat/sessions").json()
    assert client.get("/api/v1/chat/sessions").json()[0]["id"]==chat["id"]
    assert client.delete("/api/v1/chat/sessions/"+chat["id"]).is_success
    data=client.get("/api/v1/assets/snapshot").json()
    assert data["summary"]["market_value"]==sum(row["market_value"] for row in data["holdings"])
