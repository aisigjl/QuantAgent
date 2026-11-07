from datetime import datetime, timezone

import skills.data_fetcher as data_fetcher


def test_yahoo_chart_keeps_us_trading_date_in_asia_timezone(monkeypatch):
    timestamp = int(datetime(2025, 9, 17, 20, 0, tzinfo=timezone.utc).timestamp())

    class FakeResponse:
        url = "https://query1.finance.yahoo.com/fake"

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "chart": {
                    "error": None,
                    "result": [{
                        "timestamp": [timestamp],
                        "indicators": {"quote": [{
                            "open": [100.0], "high": [102.0], "low": [99.0],
                            "close": [101.0], "volume": [1000],
                        }]},
                    }],
                }
            }

    monkeypatch.setattr(data_fetcher, "_requests_get", lambda *_args, **_kwargs: FakeResponse())
    payload, error = data_fetcher._fetch_via_yahoo_chart(
        "^GSPC", "2025-09-16", "2025-09-18", "1d"
    )

    assert error is None
    assert payload["success"] is True
    assert payload["data"][0]["date"] == "2025-09-17"
    assert payload["metadata"]["source"] == "yahoo_chart"
