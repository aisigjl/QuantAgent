"""CLI for validating datasets and scoring previously recorded traces."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from agent.observability import load_trace_events
from evaluation.models import EvalCase
from evaluation.reporting import write_json_report, write_markdown_report
from evaluation.scoring import aggregate_results, score_trace_case


def load_cases(path: str | Path) -> list[EvalCase]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("评测集根节点必须是 JSON 数组")
    cases = [EvalCase.model_validate(item) for item in payload]
    identifiers = [case.id for case in cases]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("评测集 case id 必须唯一")
    return cases


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="QuantAgent offline trace evaluator")
    parser.add_argument("--dataset", default="evaluation/cases/agent_cases.json")
    parser.add_argument("--trace-dir", help="目录内使用 <case-id>.jsonl 或 <case-id>.json")
    parser.add_argument("--output-dir", default="evaluation/reports/latest")
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="只校验评测集，不生成任何实验指标",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    cases = load_cases(args.dataset)
    categories = sorted({case.category for case in cases})
    print(f"Validated {len(cases)} cases across {len(categories)} categories: {', '.join(categories)}")
    if args.validate_only:
        return 0
    if not args.trace_dir:
        print("No --trace-dir supplied; refusing to fabricate evaluation metrics.")
        return 2

    trace_dir = Path(args.trace_dir)
    results = []
    for case in cases:
        candidates = [trace_dir / f"{case.id}.jsonl", trace_dir / f"{case.id}.json"]
        trace_path = next((path for path in candidates if path.exists()), None)
        if trace_path is None:
            continue
        results.append(score_trace_case(case, load_trace_events(trace_path)))

    summary = aggregate_results(results)
    output_dir = Path(args.output_dir)
    json_path = write_json_report(output_dir / "report.json", summary, results)
    markdown_path = write_markdown_report(output_dir / "report.md", summary, results)
    print(f"Scored {len(results)}/{len(cases)} cases")
    print(f"JSON: {json_path}")
    print(f"Markdown: {markdown_path}")
    return 0 if results else 3


if __name__ == "__main__":
    raise SystemExit(main())
