import web.pages.home as home


def test_live_news_uses_the_same_classifier_as_event_monitor(monkeypatch):
    monkeypatch.setattr(
        home,
        "search_financial_web",
        lambda *_args, **_kwargs: {
            "success": True,
            "results": [
                {
                    "source": "新浪财经",
                    "title": "美股齐跌，霍尔木兹海峡再度完全关闭，油价大涨",
                    "summary": "霍尔木兹海峡航运中断。",
                    "url": "https://finance.sina.com.cn/example-important",
                    "published_at": "2026-07-18T12:38:39+00:00",
                }
            ],
        },
    )

    news = home._load_live_news()

    assert len(news) == 1
    assert news[0]["impact"] == "HIGH"
    assert news[0]["category"] == "geopolitical"
    assert news[0]["event_id"]
