"""Deterministic scoring of recorded Agent traces.

The scorer never calls an LLM.  It measures only facts present in TraceEvent
records, which makes results reproducible and prevents invented metrics.
"""

from __future__ import annotations

from statistics import mean

from agent.observability import TraceEvent
from evaluation.models import EvalCase, EvalResult, EvalSummary


def _ratio(numerator: int, denominator: int, empty: float = 1.0) -> float:
    return numerator / denominator if denominator else empty


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def score_trace_case(case: EvalCase, events: list[TraceEvent]) -> EvalResult:
    calls = [event for event in events if event.event_type == "tool_call" and event.tool]
    results = [event for event in events if event.event_type == "tool_result"]
    final_events = [event for event in events if event.event_type == "final"]
    error_events = [event for event in events if event.event_type == "error"]

    called_tools = [event.tool for event in calls if event.tool]
    expected = set(case.expected_tools)
    forbidden = set(case.forbidden_tools)
    relevant = sum(tool in expected for tool in called_tools)
    forbidden_hits = [tool for tool in called_tools if tool in forbidden]

    precision = _ratio(relevant, len(called_tools), empty=1.0 if not expected else 0.0)
    recall = _ratio(len(expected.intersection(called_tools)), len(expected))

    argument_flags = [
        bool(event.metadata.get("arguments_valid", True))
        for event in calls
    ]
    parameter_valid_rate = _ratio(sum(argument_flags), len(argument_flags))

    evidence_flags: list[bool] = []
    for requirement in case.required_evidence:
        evidence_flags.append(
            any(
                requirement in set(event.metadata.get("evidence", []))
                for event in final_events
            )
        )
    citation_correctness = _ratio(sum(evidence_flags), len(evidence_flags))

    successful_results = all(event.success is not False for event in results)
    task_success = bool(final_events) and successful_results and not forbidden_hits
    if expected:
        task_success = task_success and recall == 1.0
    if case.required_evidence:
        task_success = task_success and citation_correctness == 1.0

    recovered = bool(error_events) and bool(final_events) and task_success
    steps = max((event.step for event in events), default=0)
    within_budget = steps <= case.max_steps
    success = task_success and within_budget
    errors = [event.error_type or "runtime_error" for event in error_events]
    if forbidden_hits:
        errors.append("forbidden_tool:" + ",".join(forbidden_hits))
    if not within_budget:
        errors.append("max_steps_exceeded")

    return EvalResult(
        case_id=case.id,
        success=success,
        task_success=task_success,
        tool_precision=round(precision, 4),
        tool_recall=round(recall, 4),
        parameter_valid_rate=round(parameter_valid_rate, 4),
        citation_correctness=round(citation_correctness, 4),
        recovered=recovered,
        latency_ms=round(sum(event.latency_ms or 0 for event in events), 3),
        token_usage=max((event.token_usage or 0 for event in events), default=0),
        steps=steps,
        errors=errors,
        notes=[] if events else ["No trace was supplied; this case was not executed."],
    )


def aggregate_results(results: list[EvalResult]) -> EvalSummary:
    if not results:
        return EvalSummary()
    latencies = [result.latency_ms for result in results]
    return EvalSummary(
        evaluated_cases=len(results),
        task_success_rate=round(mean(result.task_success for result in results), 4),
        tool_precision=round(mean(result.tool_precision for result in results), 4),
        tool_recall=round(mean(result.tool_recall for result in results), 4),
        parameter_valid_rate=round(mean(result.parameter_valid_rate for result in results), 4),
        citation_correctness=round(mean(result.citation_correctness for result in results), 4),
        recovery_rate=round(mean(result.recovered for result in results), 4),
        average_steps=round(mean(result.steps for result in results), 2),
        p50_latency_ms=round(_percentile(latencies, 0.50), 3),
        p95_latency_ms=round(_percentile(latencies, 0.95), 3),
        average_tokens=round(mean(result.token_usage for result in results), 2),
        status="completed",
    )
