"""Machine-readable and interview-friendly evaluation reports."""

from __future__ import annotations

import json
from pathlib import Path

from evaluation.models import EvalResult, EvalSummary


def write_json_report(path: str | Path, summary: EvalSummary, results: list[EvalResult]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "summary": summary.model_dump(mode="json"),
        "results": [result.model_dump(mode="json") for result in results],
    }
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def write_markdown_report(path: str | Path, summary: EvalSummary, results: list[EvalResult]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# QuantAgent 离线评测报告", ""]
    if summary.status != "completed":
        lines.extend([
            "> 尚未提供可评分 Trace，因此不生成或猜测指标。",
            "",
            "请先运行 Agent 并导出 Trace，再使用评测命令评分。",
        ])
    else:
        lines.extend([
            "| 指标 | 结果 |",
            "|---|---:|",
            f"| 任务成功率 | {summary.task_success_rate:.2%} |",
            f"| 工具 Precision | {summary.tool_precision:.2%} |",
            f"| 工具 Recall | {summary.tool_recall:.2%} |",
            f"| 参数合法率 | {summary.parameter_valid_rate:.2%} |",
            f"| 引用正确率 | {summary.citation_correctness:.2%} |",
            f"| 失败恢复率 | {summary.recovery_rate:.2%} |",
            f"| 平均步骤 | {summary.average_steps:.2f} |",
            f"| P50 / P95 延迟 | {summary.p50_latency_ms:.1f} / {summary.p95_latency_ms:.1f} ms |",
            f"| 平均 Token | {summary.average_tokens:.1f} |",
            "",
            "## Case 明细",
            "",
            "| Case | 成功 | Tool P/R | 步数 | 延迟 | 错误 |",
            "|---|---|---:|---:|---:|---|",
        ])
        for result in results:
            errors = ", ".join(result.errors) or "-"
            lines.append(
                f"| {result.case_id} | {'是' if result.success else '否'} | "
                f"{result.tool_precision:.2f}/{result.tool_recall:.2f} | {result.steps} | "
                f"{result.latency_ms:.1f} ms | {errors} |"
            )
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target
