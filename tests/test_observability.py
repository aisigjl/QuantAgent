from agent.observability import (
    TraceRecorder,
    load_trace_events,
    trace_timer,
    validate_tool_arguments,
)


def test_trace_recorder_round_trip_jsonl(tmp_path):
    recorder = TraceRecorder(run_id="run-1")
    recorder.emit(agent="TradingAgent", event_type="start")
    recorder.emit(
        agent="TradingAgent",
        event_type="tool_result",
        step=1,
        tool="fetch_historical_data",
        success=True,
        latency_ms=12.5,
        token_usage=42,
        metadata={"arguments_valid": True},
    )

    path = recorder.export_jsonl(tmp_path / "trace.jsonl")
    loaded = load_trace_events(path)

    assert [event.event_type for event in loaded] == ["start", "tool_result"]
    assert loaded[1].tool == "fetch_historical_data"
    assert loaded[1].latency_ms == 12.5


def test_trace_timer_measures_non_negative_latency():
    with trace_timer() as timer:
        sum(range(100))
    assert timer.latency_ms >= 0


def test_validate_tool_arguments_checks_required_and_types():
    tools = [{
        "type": "function",
        "function": {
            "name": "fetch",
            "parameters": {
                "type": "object",
                "properties": {"ticker": {"type": "string"}},
                "required": ["ticker"],
            },
        },
    }]
    assert validate_tool_arguments(tools, "fetch", {"ticker": "AAPL"}) is True
    assert validate_tool_arguments(tools, "fetch", {}) is False
    assert validate_tool_arguments(tools, "fetch", {"ticker": 123}) is False
    assert validate_tool_arguments(tools, "unknown", {}) is False
