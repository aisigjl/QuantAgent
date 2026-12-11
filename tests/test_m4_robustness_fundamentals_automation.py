import json
from datetime import date,timedelta
import pytest
from fastapi.testclient import TestClient
from platform_app.api import create_app
from platform_app.finance import fundamentals, scheduler, factor_dsl
from platform_app.finance.quant import load_sample
from platform_app.finance.workshop import scores
from platform_app.store import now


@pytest.fixture
def env(tmp_path):
    app=create_app(tmp_path/"state.db")
    return TestClient(app,base_url="http://testserver/api/v1/finance/"),app.state.store


def test_robustness_and_compare(env):
    c,s=env
    sample=load_sample()
    dates=sample["calendar"]
    graph={d:{"values":{}} for d in dates}
    ids=[]
    for window in (10,20):
        run=s.new_run(dict(title=f"{window}日",tool_id="research.live",input={}),status="succeeded")
        cfg=dict(factor="tech.return_20d",factor_parameters={"window":window},top_n=2,rebalance=5)
        panel=scores(sample,[dict(id="draft",weight=1,expression=f"ts_return(close,{window})")])
        s.save("live_experiments",dict(data=sample,panel=panel,graph=graph,settings=cfg,mode="rank",title=run["title"]),run["id"])
        ids.append(run["id"])
    r=c.post("runs/"+ids[0]+"/robustness").json()
    assert len(r["grid"])==20 and sum(x["is_current"] for x in r["grid"])==1
    assert r["in_sample"]["period"][1]<r["out_sample"]["period"][0]
    d=c.post("runs/compare",json=dict(run_ids=ids)).json()
    assert d["differences"]==["window"] and all("alpha" in i["metrics"] for i in d["items"])


def test_pit_before_disclosure(env):
    c,s=env
    vals={k:2+i for i,k in enumerate(fundamentals.FIELDS)}
    with s.db() as db:
        fundamentals.write(db,[dict(symbol="999999",report_date="2025-12-31",available_date="2026-04-15",source="fixture",**vals)])
    bars=[dict(date=d,close=1,volume=1) for d in ("2026-04-14","2026-04-15")]
    data=dict(calendar=[b["date"] for b in bars],markets={"999999":{"bars":bars}},event=None,actions=[])
    fundamentals.align(s,data)
    for k,v in vals.items():
        series=scores(data,[dict(id="draft",expression=k,weight=1)])
        assert series["2026-04-14"]["999999"] is None
        assert series["2026-04-15"]["999999"]==v
    assert set(fundamentals.PRESETS)<={r["factor_id"] for r in c.get("factors/catalog").json()}


def test_scheduler(env,monkeypatch):
    c,s=env
    c.post("paper/portfolios",json={"name":"离线组合","dataset_id":"builtin_pingan_frozen"})
    monkeypatch.setattr(scheduler,"personal_symbols",lambda _:["000001"])
    monkeypatch.setattr(scheduler,"sync_one",lambda *a:dict(symbol="000001",data_freshness="live"))
    monkeypatch.setattr(scheduler,"briefing",lambda *_:dict(id="post",headline="离线收盘"))
    out=c.post("scheduler/run-now").json()
    assert out["summary"]["synced_count"]==1 and out["summary"]["briefing_id"]=="post"
    assert len(out["summary"]["portfolios"])==1 and out["status"]=="succeeded"
    assert c.get("scheduler/runs").json()[0]["id"]==out["id"]
    once=scheduler.execute(s,"scheduled","2026-01-01")
    assert once and scheduler.execute(s,"scheduled","2026-01-01") is None


def test_journal_and_backup(env,tmp_path):
    c,s=env
    s.save("connections",dict(name="test-only",api_key="do-not-export-this"))
    with s.db() as db:db.execute("INSERT INTO market_bars_daily VALUES('000001','2025-02-05',9,12,8,11,10,NULL,NULL,'raw','test',?)",(now(),))
    ident=c.post("journals",json=dict(symbol="000001",name="平安银行",decision_date="2025-02-04",action="buy",entry_price=10,reason_tag="因子信号")).json()["id"]
    stats=c.get("journals/stats").json()[0]
    assert stats["win_rate"]==1 and stats["avg_post_return_pct"]==pytest.approx(10)
    backup=c.get("workspace/backup").json()
    # Browsers serialize integral JSON numbers such as 100000.0 as 100000.
    backup=json.loads(json.dumps(backup),parse_float=lambda text: int(float(text)) if float(text).is_integer() else float(text))
    assert "do-not-export-this" not in json.dumps(backup)
    assert c.delete("journals/"+ident).status_code==200
    assert c.post("workspace/restore",json=dict(backup=backup,preview=True)).json()["total"]==1
    assert c.get("journals").json()==[]
    assert c.post("workspace/restore",json={"backup":backup}).json()["total"]==1
    assert c.post("workspace/restore",json={"backup":backup}).json()["total"]==0
    assert c.post("workspace/restore",json={"backup":{**backup,"checksum":"bad"}}).status_code==422
