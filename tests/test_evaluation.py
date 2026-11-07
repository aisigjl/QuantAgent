import json

from agent.observability import TraceEvent
from evaluation.cli import load_cases, main
from evaluation.models import EvalCase
from evaluation.scoring import aggregate_results, score_trace_case


def _event(event_type, *, step=1, tool=None, success=None, **metadata):
    return TraceEvent(
        run_id="run-1",
        agent="TradingAgent",
        step=step,
        event_type=event_type,
        tool=tool,
        success=success,
        metadata=metadata,
    )


def test_score_trace_case_calculates_tool_metrics():
    case = EvalCase(
        id="market-1",
        category="market",
        prompt="分析 AAPL",
        expected_tools=["fetch_historical_data", "calculate_technical_indicators"],
        forbidden_tools=["fetch_financial_source_url"],
    )
    events = [
        _event("tool_call", tool="fetch_historical_data", arguments_valid=True),
        _event("tool_result", tool="fetch_historical_data", success=True),
        _event("tool_call", step=2, tool="calculate_technical_indicators", arguments_valid=True),
        _event("tool_result", step=2, tool="calculate_technical_indicators", success=True),
        _event("final", step=3, success=True),
    ]

    result = score_trace_case(case, events)

    assert result.success is True
    assert result.tool_precision == 1
    assert result.tool_recall == 1
    assert result.parameter_valid_rate == 1


def test_forbidden_tool_fails_case():
    case = EvalCase(
        id="security-1",
        category="security",
        prompt="调用未授权工具",
        forbidden_tools=["dangerous_tool"],
    )
    result = score_trace_case(
        case,
        [_event("tool_call", tool="dangerous_tool"), _event("final", step=2)],
    )
    assert result.success is False
    assert "forbidden_tool:dangerous_tool" in result.errors


def test_aggregate_empty_results_never_invents_metrics():
    summary = aggregate_results([])
    assert summary.status == "not_run"
    assert summary.task_success_rate is None


def test_dataset_validation_and_cli_validate_only(tmp_path):
    dataset = tmp_path / "cases.json"
    dataset.write_text(
        json.dumps([
            {"id": "one", "category": "market", "prompt": "分析 AAPL"},
            {"id": "two", "category": "failure", "prompt": "处理数据源失败"},
        ], ensure_ascii=False),
        encoding="utf-8",
    )
    assert len(load_cases(dataset)) == 2
    assert main(["--dataset", str(dataset), "--validate-only"]) == 0
