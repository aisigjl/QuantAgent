from datetime import date

import pytest

from platform_app.finance import deep_market


@pytest.mark.parametrize(
    "adjustment, flag, close",
    [("raw", "", "11"), ("hfq", "hfq", "22"), ("qfq", "qfq", "9")],
)
def test_tencent_uses_matching_price_series(monkeypatch, adjustment, flag, close):
    day = date(2026, 1, 5)
    data = {
        key: [[str(day), "10", price, "23", "8", "100"]]
        for key, price in [("day", "11"), ("hfqday", "22"), ("qfqday", "9")]
    }

    def get(url, params, timeout):
        assert params["param"] == f"sz000001,day,{day},{day},640,{flag}"
        return FakeResponse(data)

    monkeypatch.setattr(deep_market.requests, "get", get)
    assert deep_market.tencent("000001", day, day, adjustment) == [
        [str(day), "10", "23", "8", close, "100", None, None, "腾讯财经"]
    ]


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def json(self):
        return {"data": {"sz000001": self.data}}


def test_missing_adjusted_bars_do_not_use_raw_prices(monkeypatch):
    day = date(2026, 1, 5)
    raw = {"day": [[str(day), "10", "11", "12", "9", "100"]]}
    monkeypatch.setattr(deep_market.requests, "get", lambda *a, **kw: FakeResponse(raw))
    assert deep_market.tencent("000001", day, day, "hfq") == []
