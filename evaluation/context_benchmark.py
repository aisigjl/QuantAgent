"""Offline input-size audit on cached OHLCV; never calls a model or data API.

This measures tool-result representation and a controlled single-request
envelope, NOT total task token savings or semantic-summary quality.
Run: python -m evaluation.context_benchmark
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import redirect_stdout
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from agent.base_agent import BaseAgent
from agent.context import ARTIFACT_TOOL, ContextManager, TokenBudget, complete_groups, dumps, estimate_tokens
from agent.core import TradingAgent, _build_native_system_prompt
from agent.skill_registry import SkillRegistry
from agent.tech_analyst import TECH_ALLOWED_SKILLS, TECH_PROMPT

ROOT = Path(__file__).resolve().parents[1]


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def reduction(before: int, after: int) -> float:
    return round(100 * (before - after) / before, 4)


def canonical_data_key(payload: dict) -> str:
    # Deduplicate exact OHLCV windows across suffix aliases/cache filenames.
    # This does not merge overlapping but different date windows.
    ticker = str(payload.get("ticker", "")).upper()
    for suffix in (".SS", ".SZ", ".SH", ".HK"):
        ticker = ticker.removesuffix(suffix)
    fields = ("date", "datetime", "open", "high", "low", "close", "volume")
    rows = [{k: row[k] for k in fields if k in row} for row in payload["data"]]
    return sha(dumps([ticker, payload.get("metadata", {}).get("interval"), rows]).encode())


def load_cases(cache: Path):
    unique, excluded, duplicates = {}, [], []
    for path in sorted(cache.glob("*.json")):
        raw = path.read_bytes()
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError):
            excluded.append({"file": path.name, "reason": "invalid_json"})
            continue
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            excluded.append({"file": path.name, "reason": "not_ohlcv"})
            continue
        meta = payload.get("metadata") or {}
        if not payload.get("success") or not payload["data"] or payload.get("_demo") or meta.get("is_demo") or meta.get("is_mock"):
            excluded.append({"file": path.name, "reason": "failed_empty_or_demo"})
            continue
        if not all(isinstance(row, dict) and all(k in row for k in ("open", "high", "low", "close", "volume")) for row in payload["data"]):
            excluded.append({"file": path.name, "reason": "invalid_ohlcv_rows"})
            continue
        key = canonical_data_key(payload)
        info = {"file": path.name, "sha256": sha(raw), "source": meta.get("source"),
                "rows": len(payload["data"]), "date_start": meta.get("date_start"),
                "date_end": meta.get("date_end"), "interval": meta.get("interval")}
        if key in unique:
            duplicates.append({**info, "same_as": unique[key][0]["file"]})
        else:
            unique[key] = (info, payload)
    return list(unique.values()), excluded, duplicates


def profiles():
    # Explicit reproducible profiles; do not silently use local .env overrides.
    for window in (128000, 32000):
        for route in ("single", "expert"):
            yield f"{window // 1000}k_{route}", route, TokenBudget(
                window=window, output=min(16000 if route == "expert" else 8000, window // 8),
                recovery=min(32000, window // 4), safety=min(8000, window // 16),
                tool_batch=min(16000, window // 8), tool_result=min(4000, window // 32),
                summary=min(4000, window // 16))


def messages(system: str, payload: dict, body: str):
    meta = payload["metadata"]
    arguments = {"ticker": payload["ticker"], "start_date": meta["date_start"],
                 "end_date": meta["date_end"], "interval": meta.get("interval", "1d")}
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": f"请分析 {payload['ticker']} 在 {meta['date_start']} 至 {meta['date_end']} 的技术走势与风险。"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "audit_call_1", "type": "function",
            "function": {"name": "fetch_historical_data", "arguments": dumps(arguments)}}]},
        {"role": "tool", "tool_call_id": "audit_call_1", "content": body},
    ]


def aggregate(rows):
    result = {"cases": len(rows)}
    for metric in ("body_estimate", "request_estimate", "body_utf8_bytes"):
        before = sum(row[metric + "_before"] for row in rows)
        after = sum(row[metric + "_after"] for row in rows)
        ratios = [reduction(row[metric + "_before"], row[metric + "_after"]) for row in rows]
        result[metric] = {"before_sum": before, "after_sum": after,
            "weighted_reduction_pct": reduction(before, after), "median_reduction_pct": median(ratios),
            "min_reduction_pct": min(ratios), "max_reduction_pct": max(ratios),
            "increased_cases": sum(r < 0 for r in ratios)}
    return result


def run(cache: Path, output: Path):
    cases, excluded, duplicates = load_cases(cache)
    if not cases:
        raise ValueError("No eligible cached OHLCV data; no metric can be reported.")
    with redirect_stdout(io.StringIO()):
        registry = SkillRegistry()
    # Use the production prompts/schema and serialization paths, but create no client.
    expert = object.__new__(BaseAgent)
    expert.tools = registry.get_tools_by_names(TECH_ALLOWED_SKILLS)
    expert.system_prompt = TECH_PROMPT
    systems = {"single": TradingAgent._runtime_system_prompt(_build_native_system_prompt(registry)),
               "expert": expert._build_runtime_prompt()}
    schemas = {"single": registry.get_openai_tools() + [ARTIFACT_TOOL], "expert": expert.tools + [ARTIFACT_TOOL]}
    all_results, summary = [], {}
    with TemporaryDirectory(prefix="quantagent-context-audit-") as temp:
        for name, route, budget in profiles():
            ctx = ContextManager(budget, root=Path(temp), label="offline-audit")
            single = object.__new__(TradingAgent)
            single.context = ctx
            rows = []
            for info, payload in cases:
                original = deepcopy(payload)
                before = dumps(payload)
                after = single._tool_content("fetch_historical_data", payload) if route == "single" else ctx.tool_content(payload)
                parsed = json.loads(after)
                assert payload == original, "Production compaction mutated source data"
                if "artifact_id" in parsed:
                    # A compact K-line representation can itself exceed a small
                    # budget and be externalized. Follow its nested reference.
                    stored, visited = parsed, set()
                    while stored != payload:
                        assert isinstance(stored, dict) and "artifact_id" in stored, "Original data reference lost"
                        artifact_id = stored["artifact_id"]
                        assert artifact_id not in visited, "Artifact reference cycle"
                        visited.add(artifact_id)
                        stored = json.loads(ctx.artifacts[artifact_id].read_text(encoding="utf-8"))
                before_messages = messages(systems[route], payload, before)
                after_messages = messages(systems[route], payload, after)
                assert before_messages[:-1] == after_messages[:-1]
                complete_groups(after_messages)
                row = {**info, "profile": name,
                       "body_estimate_before": estimate_tokens(before), "body_estimate_after": estimate_tokens(after),
                       "body_utf8_bytes_before": len(before.encode("utf-8")), "body_utf8_bytes_after": len(after.encode("utf-8")),
                       "request_estimate_before": estimate_tokens({"messages": before_messages, "tools": schemas[route]}),
                       "request_estimate_after": estimate_tokens({"messages": after_messages, "tools": schemas[route]}),
                       "artifact_created": "artifact_id" in parsed}
                rows.append(row)
            all_results.extend(rows)
            summary[name] = {"budget": asdict(budget), "aggregate": aggregate(rows),
                             "prompt_sha256": sha(systems[route].encode()),
                             "schemas_sha256": sha(dumps(schemas[route]).encode())}
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(), "metric_status": "offline_estimate_only",
        "scope": "First-layer tool representation only; fixed one-tool-result request envelope; no LLM requests.",
        "baseline": "Full raw OHLCV result in the same request scaffold, NOT the previous git version.",
        "estimator": "agent.context.estimate_tokens; UTF-8-based conservative estimate, calibration ratio=1.0; not provider tokenizer",
        "population": {"cache_dir": str(cache.resolve()), "eligible_files_before_dedup": len(cases) + len(duplicates),
                       "unique_windows": len(cases), "exact_ohlcv_duplicates": duplicates, "excluded": excluded,
                       "sources": dict(Counter(info["source"] for info, _ in cases)),
                       "row_count_range": [min(info["rows"] for info, _ in cases), max(info["rows"] for info, _ in cases)]},
        "validations": {"source_unchanged": True, "output_json_valid": True, "tool_protocol_intact": True,
                        "full_artifacts_preserved": True, "answer_quality_tested": False},
        "not_measured": ["second-layer history reduction", "LLM semantic summary", "actual API tokens/cost",
                         "whole-task savings", "answer accuracy", "artifact reread overhead"],
        "source_sha256": {str(p): sha((ROOT / p).read_bytes()) for p in
                          ["agent/context.py", "agent/core.py", "agent/base_agent.py", "agent/tech_analyst.py", "evaluation/context_benchmark.py"]},
        "profiles": summary, "cases": all_results,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "context-audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 上下文输入体积离线测量", "", "仅测量行情工具结果外置/精简；不是三层机制整体 Token 节省率。",
             "", f"样本：{len(cases) + len(duplicates)} 份成功且未标为模拟的行情缓存，按标的、周期和 OHLCV 完全一致去重后 {len(cases)} 份。",
             "完整数据及重叠时间窗口不额外裁剪，短结果与负收益样本均保留；样本代表本机缓存，不代表全部市场/任务。",
             "", "分母为同一样本未经外置/精简的完整工具返回；估算器为项目 UTF-8 估算函数，不是模型 tokenizer。",
             "整体缩减率 = 1 - 所有压缩后输入量之和 / 所有压缩前输入量之和。固定请求使用实际系统提示词和工具定义，但消息是受控构造，不是历史会话回放。",
             "", "| 预算/路径 | 样本 | 工具正文估算缩减 | 固定请求估算缩减 | 正文缩减中位数 | 正文体积增加样本 |",
             "|---|---:|---:|---:|---:|---:|"]
    for name, detail in summary.items():
        a = detail["aggregate"]
        lines.append(f"| {name} | {a['cases']} | {a['body_estimate']['weighted_reduction_pct']:.2f}% | {a['request_estimate']['weighted_reduction_pct']:.2f}% | {a['body_estimate']['median_reduction_pct']:.2f}% | {a['body_estimate']['increased_cases']} |")
    lines += ["", "校验：源数据未变、返回 JSON 有效、工具调用配对完整、完整原文可从临时 Artifact 恢复。未验证模型答案质量。",
              "未调用 LLM；未修改简历、应用配置、生产代码或用户缓存。临时 Artifact 随测量结束清理。",
              "", "## 如何测三层整体收益", "",
              "1. 预先固定任务集、模型版本、数据快照、输入输出预算与评分准则；包含短任务、长工具结果、多轮历史、长报告和失败场景。",
              "2. 同一批任务分别运行无压缩基线、大结果外置、增加旧结果精简、完整三层机制四组；每组记录每次请求的 usage。",
              "3. 分开记录主请求、摘要请求、重试、原文回读造成的后续请求，以及普通输入/缓存命中输入；使用供应商真实 usage。",
              "4. 总 Token 净节省率 = 1 - (实验组全部请求输入+输出 Token) / (基线组全部请求输入+输出 Token)。摘要开销不得扣除。",
              "5. 单次上下文缩减率另行报告，用同一请求前后输入量比较；禁止把它写成全任务费用节省。",
              "6. 同时比较任务完成率、关键数值/来源保持情况、工具协议错误和延迟；失败任务计入质量分母。基线输入超限应报告为容量失败，不虚构基线用量。",
              "7. 真实执行的四组可能走不同工具轨迹；另做固定消息/结果轨迹对照来隔离压缩机制影响，并明确区别。",
              "", "代码中的摘要接受条件要求估算输入至少缩减约 15%，这是校验阈值，不是已观测的平均节省率。",
              "逐样本数值、去重记录、缓存文件指纹和源码指纹见 context-audit.json。"]
    (output / "context-audit.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output.resolve()), "population": report["population"],
                      "profiles": {k: v["aggregate"] for k, v in summary.items()}}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=ROOT / "data/cache")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "evaluation/reports/context-offline")
    args = parser.parse_args()
    run(args.cache_dir, args.output_dir)
