from __future__ import annotations

import skills.historical_analogs as historical


ROWS = [
    {"date": "2023-03-21", "close": 100},
    {"date": "2023-03-23", "close": 101},
    {"date": "2023-03-24", "close": 102},
    {"date": "2023-03-27", "close": 103},
    {"date": "2023-03-28", "close": 104},
    {"date": "2023-03-29", "close": 105},
    {"date": "2023-05-02", "close": 200},
    {"date": "2023-05-04", "close": 198},
    {"date": "2023-05-05", "close": 202},
    {"date": "2023-05-08", "close": 204},
    {"date": "2023-05-09", "close": 206},
    {"date": "2023-05-10", "close": 210},
    {"date": "2023-07-25", "close": 100},
    {"date": "2023-07-27", "close": 99},
    {"date": "2023-07-28", "close": 98},
    {"date": "2023-07-31", "close": 97},
    {"date": "2023-08-01", "close": 96},
    {"date": "2023-08-02", "close": 95},
]


def _real_payload(*_args, **_kwargs):
    return {
        "success": True,
        "data": ROWS,
        "metadata": {"source": "fixture", "source_name": "Fixture K-line"},
    }


def test_rate_analogs_select_latest_three_and_calculate_returns(monkeypatch):
    monkeypatch.setattr(historical, "fetch_historical_data", _real_payload)
    payload = historical.analyze_historical_analogs(
        "fed_rate_hike", "2024-01-01", "^GSPC", 3
    )

    assert payload["success"] is True
    assert [item["decision_date"] for item in payload["analogs"]] == [
        "2023-07-26", "2023-05-03", "2023-03-22"
    ]
    latest = payload["analogs"][0]
    assert latest["d1_return_pct"] == -1.0
    assert latest["d3_return_pct"] == -3.0
    assert latest["d5_return_pct"] == -5.0
    assert latest["max_rise_pct"] == -1.0
    assert latest["max_drawdown_pct"] == -5.0
    assert payload["summary"]["average_d5_return_pct"] == 1.6667
    assert payload["data_source"] == "Fixture K-line"


def test_demo_market_data_is_never_used_as_historical_evidence(monkeypatch):
    monkeypatch.setattr(historical, "fetch_historical_data", lambda *_args, **_kwargs: {
        "success": True,
        "data": ROWS,
        "_demo": True,
        "metadata": {"is_demo": True, "source": "demo"},
    })
    payload = historical.analyze_historical_analogs(
        "fed_rate_hike", "2024-01-01", "^GSPC", 3
    )
    assert payload["success"] is False
    assert payload["analog_status"] == "real_market_data_unavailable"
    assert payload["analogs"] == []


def test_non_rate_event_is_explicitly_unsupported_but_has_recent_context(monkeypatch):
    monkeypatch.setattr(historical, "fetch_historical_data", _real_payload)
    payload = historical.analyze_historical_analogs(
        "corporate_restructuring", "2026-07-17", "600519", 3
    )
    assert payload["success"] is True
    assert payload["analog_status"] == "unsupported_in_mvp"
    assert payload["analogs"] == []
    assert payload["current_context"]["success"] is True
