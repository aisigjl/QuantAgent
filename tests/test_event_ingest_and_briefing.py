import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import event_sources,live_events

@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(tmp_path/"db"),base_url="http://testserver/api/v1/finance/")


@pytest.mark.parametrize("url",["http://127.0.0.1","file:///example","http://169.254.169.254","https://[::1]"])
def test_public_urls_only(client,url):
    assert client.post("events/ingest-url",json={"url":url}).status_code==400


@pytest.mark.parametrize("stamp,verified",[("2026-10-09T10:30:00+08:00",True),("",False),("2026-10-09",False)])
def test_article_metadata(client,monkeypatch,stamp,verified):
    class Response:
        status=200
        def read(self,*a,**kw):
            return f'<meta charset="utf-8"><meta property="article:published_time" content="{stamp}"><title>银行公告</title><article><p>平安银行公布季度业绩，收入回升。</p></article>'.encode()
        def close(self): pass
    class Pool:
        def __init__(self,*a,**kw):pass
        def urlopen(self,*a,**kw):return Response()
        def close(self):pass
    monkeypatch.setattr(event_sources.urllib3,"HTTPSConnectionPool",Pool)
    r=client.post("events/ingest-url",json={"url":"https://1.1.1.1/article"}).json()
    assert r["title"]=="银行公告" and r["related_symbols"]==["000001"]
    assert r["published_at_verified"] is verified
    assert bool(r["published_at"]) is verified


def test_selected_evidence_and_brief(client,monkeypatch):
    item=dict(title="平安银行业绩增长",url="https://example.com/a",source="财经",snippet="平安银行业绩增长",published_at="2026-01-01T10:00:00+08:00")
    from platform_app.store import now
    item2={**item,"published_at":now(),"title":"央行发布货币政策报告","snippet":"央行发布货币政策报告","url":"https://example.com/b"}
    monkeypatch.setattr(event_sources,"search_public",lambda q:[item,item,item2])
    r=client.post("events/search-news",json={"query":"银行"}).json()
    assert len(r["evidence_items"])==2
    draft=client.post("events/"+r["id"]+"/to-research-draft",json={"urls":[item["url"]]}).json()
    assert draft["symbols"]==["000001"] and len(draft["evidence_items"])==1
    group=client.get("watchlist").json()["groups"][0]["id"]
    client.post("watchlist",json=dict(group_id=group,symbol="000001",name="平安银行"))
    brief=client.post("briefings/generate",json=dict(scene="pre_market",refresh_market=False)).json()
    assert len(brief["macro_pillars"])==3 and brief["macro_pillars"][2]["news_links"]
    assert brief["watchlist_impacts"][0]["symbol"]=="000001"
    assert brief["disclaimer"]==live_events.NOTICE
    assert client.get("briefings/latest").json()==brief
