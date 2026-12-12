import pytest
from platform_app.finance import event_article, ai_factor_gen, factor_dsl
from platform_app.store import Store


def test_article_charset_tables_and_attribution(tmp_path,monkeypatch):
    html='<div class="article-content">侧栏<div id="artibody"><p>上市公司机构调研榜。</p><table><tr><th>公司</th><th>机构数量</th></tr><tr><td>双环传动</td><td>163</td></tr></table></div></div>'
    article=event_article.parse_article(html.encode("gb18030"))
    assert "侧栏" not in article["text"] and article["table_rows_count"]==2
    assert "163" in article["tables"][0]["markdown"]
    store=Store(tmp_path/"test.db")
    with store.db() as db:
        db.execute("CREATE TABLE security_master(symbol,name,latest_price,change_pct,price_updated_at)")
        db.execute("INSERT INTO security_master VALUES('002472','双环传动',NULL,NULL,NULL)")
    monkeypatch.setattr(event_article.fact_pack,"quotes",lambda _: {})
    monkeypatch.setattr(event_article.fact_pack,"history",lambda *_: [])
    entity,=event_article.entities(store,article)
    assert entity["institutions"]==163 and entity["change_5d_pct"] is None


def test_model_repairs_unsafe_draft(monkeypatch):
    calls=[]
    def model(system,request):
        calls.append(dict(request))
        return {"dsl_expression":"close.shift(-1)" if len(calls)==1 else "delta(close,5)"}
    monkeypatch.setattr(ai_factor_gen.frameworks,"structured",model)
    result=ai_factor_gen.generate({"prompt":"动量"})
    assert result["repairs"]==1 and "shift" in calls[1]["error"]
    with pytest.raises(factor_dsl.FormulaError):
        factor_dsl.validate("ts_corr(close, volume, -1)")


def test_event_is_only_known_after_observation(tmp_path):
    store=Store(tmp_path/"test.db")
    event_article.init(store)
    event_article.sentiment.init(store)
    with store.db() as db:
        db.execute("INSERT INTO event_factor_observations VALUES('e','000001','2026-12-04T08:00:00+00:00',1,.6,50)")
    days=["2026-12-04","2026-12-07","2026-12-08"]
    bars=[dict(date=d) for d in days]
    event_article.align_observations(store,{"000001":{"bars":bars}},days,half_life=1)
    assert [r["event_sentiment_decay"] for r in bars]==[None,1,.5]
