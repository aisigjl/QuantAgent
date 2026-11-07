"""Small, reproducible retrieval sanity benchmark for the local book corpus."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean
from typing import Any, Callable

from skills.book_knowledge import search_finance_books


MODES = ("bm25", "vector", "hybrid")


def load_rag_cases(path: str | Path) -> list[dict[str, Any]]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    required = {"id", "query", "book_contains", "relevant_pages"}
    for item in payload:
        missing = required.difference(item)
        if missing:
            raise ValueError(f"RAG case {item.get('id', '?')} missing {sorted(missing)}")
    return payload


def evaluate_mode(
    cases: list[dict[str, Any]],
    mode: str,
    top_k: int = 5,
    search_fn: Callable[..., dict] = search_finance_books,
) -> dict[str, Any]:
    details = []
    reciprocal_ranks = []
    backends = set()
    for case in cases:
        payload = search_fn(case["query"], top_k=top_k, mode=mode)
        if payload.get("vector_backend"):
            backends.add(payload["vector_backend"])
        rank = 0
        matched = None
        for index, result in enumerate(payload.get("results") or [], 1):
            if (
                case["book_contains"] in str(result.get("book") or "")
                and int(result.get("page") or -1) in set(case["relevant_pages"])
            ):
                rank = index
                matched = {"book": result.get("book"), "page": result.get("page")}
                break
        reciprocal_ranks.append(1 / rank if rank else 0)
        details.append({
            "id": case["id"],
            "hit": bool(rank),
            "rank": rank or None,
            "matched": matched,
            "success": bool(payload.get("success")),
        })
    return {
        "mode": mode,
        "cases": len(cases),
        "hit_at_k": round(mean(item["hit"] for item in details), 4) if details else None,
        "mrr": round(mean(reciprocal_ranks), 4) if details else None,
        "vector_backends": sorted(backends),
        "details": details,
    }


def write_reports(output_dir: str | Path, results: list[dict[str, Any]], top_k: int) -> None:
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "top_k": top_k,
        "definition": "A hit requires a retrieved chunk from the manually labelled book and page set.",
        "limitations": [
            "This five-query sanity set is too small for production quality claims.",
            "Labels cover known relevant pages, not every possibly relevant passage.",
        ],
        "results": results,
    }
    (target / "rag-report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    lines = [
        "# RAG 检索模式对比",
        "",
        "> 这是 5 条人工页码标签的 sanity benchmark，只用于验证检索链路和比较模式，",
        "> 不能据此宣称完整金融 RAG 准确率。",
        "",
        f"Hit@{top_k}：Top-{top_k} 中出现标注书籍及页码即命中。",
        "",
        "| Mode | Cases | Hit@K | MRR | Vector backend |",
        "|---|---:|---:|---:|---|",
    ]
    for result in results:
        backends = ", ".join(result["vector_backends"]) or "-"
        lines.append(
            f"| {result['mode']} | {result['cases']} | {result['hit_at_k']:.2%} | "
            f"{result['mrr']:.4f} | {backends} |"
        )
    lines.extend(["", "## Case 明细", ""])
    for result in results:
        failures = [item["id"] for item in result["details"] if not item["hit"]]
        lines.append(f"- **{result['mode']}**：未命中 {', '.join(failures) if failures else '无'}")
    (target / "rag-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate QuantAgent book retrieval modes")
    parser.add_argument("--dataset", default="evaluation/cases/rag_cases.json")
    parser.add_argument("--output-dir", default="evaluation/reports/rag")
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args(argv)
    cases = load_rag_cases(args.dataset)
    results = [evaluate_mode(cases, mode, args.top_k) for mode in MODES]
    write_reports(args.output_dir, results, args.top_k)
    print(f"Evaluated {len(cases)} RAG cases in {len(MODES)} modes")
    for result in results:
        print(f"{result['mode']}: Hit@{args.top_k}={result['hit_at_k']:.2%}, MRR={result['mrr']:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
