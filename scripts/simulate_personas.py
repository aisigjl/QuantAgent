#!/usr/bin/env python3
"""
TradeAI 3.0 多角色跨多日行为模拟与端到端压测脚本
================================================
模拟 3 位不同画像的个人投资者在非连贯多日节奏下的真实操作（选股、持仓、
AI 因子、未来函数拦截、宏观简报、URL/新闻研究、个股决策分析、风控沙盒、
热力图与 Run Diff、自定义 Skill、纸面交易、收盘日更、复盘日记与工作空间备份）。

特点：
1. 零第三方依赖（仅使用 Python 3 标准库），可直接用 `.venv/bin/python` 或系统 `python3` 运行。
2. 所有接口路径集中在 `ENDPOINTS` 字典中，若本地路由有微调可在一处修改。
3. 支持 `--dry-run` 预览完整时间线，支持按单个角色运行，并自动输出 Markdown + JSON 报告。

使用示例：
    # 预览全部 3 个角色的非连贯时间线（不发请求）
    python3 scripts/simulate_personas.py --dry-run

    # 对本地运行的 TradeAI 独立测试库执行全量模拟
    python3 scripts/simulate_personas.py --base-url http://127.0.0.1:18809

    # 仅模拟单个角色（linxiao | laochen | akai）
    python3 scripts/simulate_personas.py --base-url http://127.0.0.1:8000 --persona akai
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


# =============================================================================
# 1. 集中式接口路径配置（若项目后端路由有轻微差异，只需修改此处）
# =============================================================================
ENDPOINTS: Dict[str, List[str]] = {
    "securities_search": ["/api/v1/finance/securities/search"],
    "sync_bars": ["/api/v1/finance/market/sync-bars"],
    "watchlist": ["/api/v1/finance/watchlist"],
    "positions": ["/api/v1/finance/portfolio/positions"],
    "risk_profile": ["/api/v1/finance/portfolio/risk-profile"],
    "health_check": ["/api/v1/finance/portfolio/health-check"],
    "what_if": ["/api/v1/finance/portfolio/what-if"],
    "factor_draft": ["/api/v1/finance/factors/draft"],
    "factor_checkup": ["/api/v1/finance/factors/checkup"],
    "factor_save": ["/api/v1/finance/factors"],
    "briefings_generate": ["/api/v1/finance/briefings/generate"],
    "stock_decision": ["/api/v1/finance/stocks/decision"],
    "accounts": ["/api/v1/finance/accounts"],
    "risk_evaluate": ["/api/v1/finance/risk/evaluate"],
    "ingest_url": ["/api/v1/finance/events/ingest-url"],
    "search_news": ["/api/v1/finance/events/search-news"],
    "runs_create": ["/api/v1/finance/quant/runs"],
    "runs_compare": ["/api/v1/finance/runs/compare"],
    "paper_portfolios": ["/api/v1/finance/paper/portfolios"],
    "skills": ["/api/v1/finance/skills"],
    "skills_import_md": ["/api/v1/finance/skills/import-md"],
    "scheduler_run_now": ["/api/v1/finance/scheduler/run-now"],
    "journals": ["/api/v1/finance/journals"],
    "journals_stats": ["/api/v1/finance/journals/stats"],
    "workspace_backup": ["/api/v1/finance/workspace/backup"],
    "model_connections": ["/api/v1/connections"],
}


# =============================================================================
# 2. 数据结构与 HTTP 客户端封装
# =============================================================================
@dataclass
class StepRecord:
    persona: str
    day_label: str
    simulated_date: str
    step_name: str
    method: str
    endpoint: str
    status: str  # PASS | WARN | FAIL | DRY_RUN
    http_status: Optional[int] = None
    duration_ms: int = 0
    expectation: str = ""
    actual_summary: str = ""
    raw_snippet: Any = None


@dataclass
class SimContext:
    """跨多日流转的状态上下文（模拟用户隔几天回来继续使用同一账户与产物）"""

    created_run_ids: List[str] = field(default_factory=list)
    created_factor_ids: List[str] = field(default_factory=list)
    created_paper_ids: List[str] = field(default_factory=list)
    created_account_ids: List[str] = field(default_factory=list)
    created_skill_ids: List[str] = field(default_factory=list)
    created_ingest_ids: List[str] = field(default_factory=list)
    extra: Dict[str, Any] = field(default_factory=dict)


class TradeAIClient:
    def __init__(self, base_url: str, timeout: float = 30.0, dry_run: bool = False):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.dry_run = dry_run

    def request(
        self,
        method: str,
        path: str,
        payload: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[Optional[int], Any, Optional[str], int]:
        url = f"{self.base_url}{path}"
        if params:
            query_str = urllib.parse.urlencode(params, doseq=True)
            url = f"{url}?{query_str}"

        if self.dry_run:
            return 200, {"dry_run": True, "url": url, "payload": payload}, None, 0

        req_headers = {"Accept": "application/json"}
        data_bytes = None
        if payload is not None:
            req_headers["Content-Type"] = "application/json; charset=utf-8"
            data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if headers:
            req_headers.update(headers)

        req = urllib.request.Request(url=url, data=data_bytes, headers=req_headers, method=method.upper())
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw_text = resp.read().decode("utf-8", errors="replace")
                elapsed = int((time.perf_counter() - t0) * 1000)
                parsed = self._safe_json(raw_text)
                return resp.status, parsed, None, elapsed
        except urllib.error.HTTPError as e:
            raw_text = e.read().decode("utf-8", errors="replace")
            elapsed = int((time.perf_counter() - t0) * 1000)
            parsed = self._safe_json(raw_text)
            return e.code, parsed, f"HTTP {e.code}", elapsed
        except Exception as e:
            elapsed = int((time.perf_counter() - t0) * 1000)
            return None, None, f"{type(e).__name__}: {e}", elapsed

    def request_candidates(
        self,
        method: str,
        endpoint_key_or_paths: Any,
        payload: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[str, Optional[int], Any, Optional[str], int]:
        paths = (
            ENDPOINTS[endpoint_key_or_paths]
            if isinstance(endpoint_key_or_paths, str) and endpoint_key_or_paths in ENDPOINTS
            else ([endpoint_key_or_paths] if isinstance(endpoint_key_or_paths, str) else list(endpoint_key_or_paths))
        )
        last_result: Tuple[str, Optional[int], Any, Optional[str], int] = (paths[0], None, None, "No paths", 0)
        for p in paths:
            code, data, err, ms = self.request(method, p, payload=payload, params=params, headers=headers)
            last_result = (p, code, data, err, ms)
            # 仅当 404 时继续尝试备选路由
            if code != 404:
                return last_result
        return last_result

    @staticmethod
    def _safe_json(text: str) -> Any:
        try:
            return json.loads(text)
        except Exception:
            return {"raw_text": text[:400]}


class PersonaRunner:
    def __init__(self, client: TradeAIClient, start_date: datetime):
        self.client = client
        self.start_date = start_date
        self.records: List[StepRecord] = []

    def sim_date(self, day_offset: int) -> str:
        return (self.start_date + timedelta(days=day_offset)).strftime("%Y-%m-%d")

    def run_step(
        self,
        persona: str,
        day_offset: int,
        day_label: str,
        step_name: str,
        method: str,
        endpoint_key_or_paths: Any,
        expectation: str,
        payload: Optional[Dict[str, Any]] = None,
        params: Optional[Dict[str, Any]] = None,
        headers: Optional[Dict[str, str]] = None,
        validator: Optional[Callable[[Optional[int], Any], Tuple[str, str]]] = None,
        on_success: Optional[Callable[[Any], None]] = None,
    ) -> Any:
        date_str = self.sim_date(day_offset)
        weekday = "一二三四五六日"[(self.start_date + timedelta(days=day_offset)).weekday()]
        day_label = re.sub(r"周[一二三四五六日]", "周" + weekday, day_label)
        used_path, code, data, err, ms = self.client.request_candidates(
            method, endpoint_key_or_paths, payload=payload, params=params, headers=headers
        )

        if self.client.dry_run:
            rec = StepRecord(
                persona=persona,
                day_label=day_label,
                simulated_date=date_str,
                step_name=step_name,
                method=method,
                endpoint=used_path,
                status="DRY_RUN",
                http_status=200,
                duration_ms=0,
                expectation=expectation,
                actual_summary="[DRY-RUN] 已规划请求，未实际发送",
            )
            if on_success:
                on_success({"id": f"dry-{len(self.records)}"})
            self.records.append(rec)
            print(f"  [{day_label} | {date_str}] [DRY-RUN] {step_name} -> {method} {used_path}")
            return {"id": f"dry-{len(self.records)}"}

        if endpoint_key_or_paths == "runs_create" and code == 200 and data.get("id"):
            deadline = time.monotonic() + self.client.timeout
            run_path = "/api/v1/runs/" + data["id"]
            while data.get("status") in {"queued", "running"} and time.monotonic() < deadline:
                time.sleep(0.5)
                code, data, err, poll_ms = self.client.request("GET", run_path)
                ms += 500 + poll_ms
                if code != 200:
                    break
            if code == 200 and data.get("status") != "succeeded":
                validator = lambda c, d: ("FAIL", "研究未完成：" + str(d.get("status")))
        if validator is not None:
            status, summary = validator(code, data)
        else:
            if code is not None and 200 <= code < 300:
                status = "PASS"
                summary = f"HTTP {code} 成功"
            else:
                status = "FAIL"
                summary = f"{err or f'HTTP {code}'}: {str(data)[:160]}"

        if status == "PASS" and on_success is not None:
            try:
                on_success(data)
            except Exception as cb_err:
                status = "WARN"
                summary = f"{summary} (回调提取字段警告: {cb_err})"

        if endpoint_key_or_paths == "scheduler_run_now" and code == 200:
            summary = f"状态 {data['status']}，在线更新 {data['summary']['synced_count']} 只"
            status = {"succeeded": "PASS", "partial": "WARN"}.get(data["status"], "FAIL")
        if endpoint_key_or_paths == "risk_evaluate" and code == 200 and validator is None:
            allowed = data["decision"]["quantity"]
            requested = payload["proposal"]["quantity"]
            summary = f"申请 {requested} 股，允许 {allowed} 股"
            status = "PASS" if 0 <= allowed < requested else "WARN"
        snippet = {"version": data.get("version"), "checksum": data.get("checksum")} if endpoint_key_or_paths == "workspace_backup" and isinstance(data, dict) else data
        if isinstance(snippet, (dict, list)):
            text = json.dumps(snippet, ensure_ascii=False)
            if len(text) > 500:
                snippet = text[:500] + "...(truncated)"

        rec = StepRecord(
            persona=persona,
            day_label=day_label,
            simulated_date=date_str,
            step_name=step_name,
            method=method,
            endpoint=used_path,
            status=status,
            http_status=code,
            duration_ms=ms,
            expectation=expectation,
            actual_summary=summary,
            raw_snippet=snippet,
        )
        self.records.append(rec)
        icon = {"PASS": "✓", "WARN": "!", "FAIL": "✗"}.get(status, "?")
        print(f"  [{day_label} | {date_str}] [{icon} {status}] {step_name} ({ms}ms) -> {summary}")
        return data


# =============================================================================
# 3. 角色一：林晓（29岁稳健红利派｜跨越 18 天非连贯行为）
# =============================================================================
def simulate_linxiao(runner: PersonaRunner) -> None:
    persona = "林晓（稳健红利派）"
    ctx = SimContext()
    print(f"\n=== 开始模拟角色：{persona}（跨越 Day 1 -> Day 18）===")

    # Day 1（周日）：拼音搜索加自选 + 录入招商银行持仓 + AI 造红利低波基本面因子 + 体检
    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周日 21:00)",
        step_name="拼音直选搜索招商银行 (zsyh)",
        method="GET",
        endpoint_key_or_paths="securities_search",
        params={"q": "zsyh", "limit": 5},
        expectation="返回招商银行 600036 候选项",
        validator=lambda c, d: (
            ("PASS", f"命中 {len(d if isinstance(d, list) else d.get('items', []))} 条候选")
            if c == 200 and "600036" in str(d)
            else ("FAIL", f"HTTP {c}，未找到招商银行")
        ),
    )

    group = runner.run_step(persona, 0, "Day 1", "创建稳健红利池分组", "POST", "watchlist",
                            "返回自选分组 ID", payload={"name": "稳健红利池"}) or {}
    for sym, name in [("600036", "招商银行"), ("600900", "长江电力"), ("601398", "工商银行")]:
        runner.run_step(
            persona=persona,
            day_offset=0,
            day_label="Day 1 (周日 21:05)",
            step_name=f"一键加入自选股：{name} {sym}",
            method="POST",
            endpoint_key_or_paths="watchlist",
            payload={"symbol": sym, "name": name, "group_id": group.get("id"), "note": "红利低波观察"},
            expectation="成功加入自选分组",
        )

    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周日 21:10)",
        step_name="设置个人现金 150,000 与单笔止损预算 1,500",
        method="PUT",
        endpoint_key_or_paths="risk_profile",
        payload={"total_cash": 150000.0, "max_single_trade_risk": 1500.0, "max_single_position_pct": 0.25},
        expectation="风险预算配置保存成功",
    )

    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周日 21:12)",
        step_name="录入已有持仓：招商银行 500 股 @ 34.20",
        method="POST",
        endpoint_key_or_paths="positions",
        payload={"symbol": "600036", "name": "招商银行", "shares": 500, "avg_cost": 34.20},
        expectation="持仓落盘到本地 SQLite",
    )

    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周日 21:20)",
        step_name="AI 草拟基本面复合因子：红利低波",
        method="POST",
        endpoint_key_or_paths="factor_draft",
        payload={"prompt": "找股息率较高、同时过去20天股价波动较小的稳健股票", "use_model": False},
        expectation="生成合法 DSL 且通过无未来函数校验",
        on_success=lambda d: ctx.extra.update({"linxiao_dsl": d.get("dsl_expression", "cs_rank(dividend_yield) - cs_rank(ts_std(close, 20))")}),
    )

    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周日 21:25)",
        step_name="运行红利低波单因子一键体检",
        method="POST",
        endpoint_key_or_paths="factor_checkup",
        payload={
            "dsl_expression": ctx.extra.get("linxiao_dsl", "cs_rank(dividend_yield) - cs_rank(ts_std(close, 20))"),
            "dataset_id": "dividend_low_vol",
            "horizons": [5, 20],
        },
        expectation="返回大白话总结卡、Rank IC 与分层收益",
    )

    # Day 4（隔 3 天，周三午休）：盘中快评 + 长江电力决策分析 + 风控试算限量买入 + 记复盘
    runner.run_step(
        persona=persona,
        day_offset=3,
        day_label="Day 4 (+3天 周三 12:20)",
        step_name="生成盘中宏观与自选快评简报",
        method="POST",
        endpoint_key_or_paths="briefings_generate",
        payload={"scene": "intraday", "refresh_market": False},
        expectation="输出含大盘/外盘/政策语义分析及自选影响",
    )

    runner.run_step(
        persona=persona,
        day_offset=3,
        day_label="Day 4 (+3天 周三 12:25)",
        step_name="长江电力 (600900) 个股综合决策分析",
        method="POST",
        endpoint_key_or_paths="stock_decision",
        payload={"symbol": "600900", "account_id": "real_synced", "use_model": False},
        expectation="返回 Buy/Hold/Wait 裁决、置信度拆解与账户参考止损",
    )

    runner.run_step(
        persona=persona,
        day_offset=3,
        day_label="Day 4 (+3天 周三 12:30)",
        step_name="风控沙盒试算买入长江电力 2,000 股（检查预算限量）",
        method="POST",
        endpoint_key_or_paths="risk_evaluate",
        payload={"account_id": "real_synced", "proposal": {"ticker": "600900", "action": "buy", "quantity": 2000, "stop_price": 26.5}},
        expectation="按最新行情与 1,500 元止损预算输出许可股数",
    )

    runner.run_step(
        persona=persona,
        day_offset=3,
        day_label="Day 4 (+3天 周三 12:35)",
        step_name="记录长江电力买入设想的复盘日记",
        method="POST",
        endpoint_key_or_paths="journals",
        payload={
            "symbol": "600900",
            "name": "长江电力",
            "action": "buy",
            "decision_date": runner.sim_date(3),
            "entry_price": 28.10,
            "reason_tag": "基本面估值",
            "note": "红利防御风格占优，记录拟建仓 1000 股的设想",
        },
        expectation="复盘日记保存成功并纳入胜率归因统计",
    )

    # Day 9（隔 5 天，周一晚间）：新建纸面交易组合跟跑红利低波
    runner.run_step(
        persona=persona,
        day_offset=8,
        day_label="Day 9 (+5天 周一 19:30)",
        step_name="将红利低波策略转为 10 万虚拟资金纸面交易",
        method="POST",
        endpoint_key_or_paths="paper_portfolios",
        payload={
            "name": "林晓-红利低波模拟组合",
            "initial_cash": 100000.0,
            "dataset_id": "dividend_low_vol", "selection": {"factor_id": "fundamental.dividend_low_vol"}, "count": 2, "rebalance": 5,
        },
        expectation="创建虚拟组合成功",
        on_success=lambda d: ctx.created_paper_ids.append(str(d.get("id", ""))) if isinstance(d, dict) and d.get("id") else None,
    )

    # Day 12（隔 3 天，周四收盘后）：一键收盘日更 + 持仓体检
    runner.run_step(
        persona=persona,
        day_offset=11,
        day_label="Day 12 (+3天 周四 16:00)",
        step_name="触发一键收盘日更（同步日线 + 推纸面 + 生成收盘简报）",
        method="POST",
        endpoint_key_or_paths="scheduler_run_now",
        payload={},
        expectation="返回 scheduler_runs 执行摘要",
    )

    runner.run_step(
        persona=persona,
        day_offset=11,
        day_label="Day 12 (+3天 周四 16:05)",
        step_name="一键持仓量化体检",
        method="POST",
        endpoint_key_or_paths="health_check",
        payload={},
        expectation="核对集中度、参考止损价与免责声明",
    )

    # Day 18（隔 6 天，周三晚间）：查看复盘归因 + 试算止盈卖出 500 股
    runner.run_step(
        persona=persona,
        day_offset=17,
        day_label="Day 18 (+6天 周三 20:00)",
        step_name="查看个人复盘日记理由归因胜率",
        method="GET",
        endpoint_key_or_paths="journals_stats",
        expectation="返回按 reason_tag 聚合的胜率与事后涨跌幅",
    )


# =============================================================================
# 4. 角色二：老陈（46岁重仓老股民｜跨越 21 天非连贯行为）
# =============================================================================
def simulate_laochen(runner: PersonaRunner) -> None:
    persona = "老陈（重仓老股民）"
    ctx = SimContext()
    print(f"\n=== 开始模拟角色：{persona}（跨越 Day 1 -> Day 21）===")

    # Day 1（周一）：录入严重重仓 + 体检超限预警 + What-If 历史推演
    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周一 17:00)",
        step_name="设置现金 30,000 与单票上限 25% / 止损预算 3,000",
        method="PUT",
        endpoint_key_or_paths="risk_profile",
        payload={"total_cash": 30000.0, "max_single_trade_risk": 3000.0, "max_single_position_pct": 0.25},
        expectation="风险参数生效",
    )

    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周一 17:05)",
        step_name="录入重仓：平安银行 18,000 股（单票占比 > 60%）",
        method="POST",
        endpoint_key_or_paths="positions",
        payload={"symbol": "000001", "name": "平安银行", "shares": 18000, "avg_cost": 11.50},
        expectation="重仓入库",
    )

    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周一 17:08)",
        step_name="一键持仓体检（验证触发单票集中度超限预警）",
        method="POST",
        endpoint_key_or_paths="health_check",
        payload={},
        expectation="明确标出平安银行仓位超限 (>25%)",
    )

    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周一 17:12)",
        step_name="运行 What-If 历史推演（单笔止损 + 负面公告过滤）",
        method="POST",
        endpoint_key_or_paths="what_if",
        payload={"source": "personal", "apply_stop_loss": True, "apply_news_filter": True, "apply_rebalance": False},
        expectation="返回 baseline 与 disciplined 双曲线及最大回撤改善",
    )

    # Day 2（次日盘中）：冲动补仓 5,000 股，被决策分析修正与风控沙盒拦截
    runner.run_step(
        persona=persona,
        day_offset=1,
        day_label="Day 2 (+1天 周二 10:40)",
        step_name="重仓状态查平安银行个股决策（验证控仓修正，不盲目喊买）",
        method="POST",
        endpoint_key_or_paths="stock_decision",
        payload={"symbol": "000001", "account_id": "real_synced", "use_model": False},
        expectation="因单票仓位严重超限，裁决不得盲目建议加仓",
        validator=lambda c, d: (
            ("PASS", f"裁决={d.get('action')} 置信度={d.get('confidence')}（已受重仓约束）")
            if c == 200 and isinstance(d, dict) and d.get("action") in {"hold", "sell", "wait"}
            else ("WARN" if c == 200 else "FAIL", f"HTTP {c} action={d.get('action') if isinstance(d, dict) else d}")
        ),
    )

    runner.run_step(
        persona=persona,
        day_offset=1,
        day_label="Day 2 (+1天 周二 10:45)",
        step_name="风控沙盒强行试算补仓 5,000 股（验证限量或阻断）",
        method="POST",
        endpoint_key_or_paths="risk_evaluate",
        payload={"account_id": "real_synced", "proposal": {"ticker": "000001", "action": "buy", "quantity": 5000, "stop_price": 9.8}},
        expectation="触发资金/仓位/止损预算硬约束拦截",
    )

    # Day 7（隔 5 天周日）：导入自定义 Markdown 排雷 Skill + 跑两组研究做 Run Diff
    skill_md = (
        "---\n"
        "name: 银行与消费财报排雷清单\n"
        "description: 核对营收同比变化与不良率口径，标注公告原文页码\n"
        "stage: announcement_review\n"
        "---\n"
        "1. 重点比对营业收入前后期可比口径。\n"
        "2. 单事件样本不足时，禁止做出过度外推结论。\n"
    )
    runner.run_step(
        persona=persona,
        day_offset=6,
        day_label="Day 7 (+5天 周日 15:00)",
        step_name="导入老陈自定义 Markdown Skill",
        method="POST",
        endpoint_key_or_paths="skills_import_md",
        payload={"markdown": skill_md},
        expectation="自定义 Skill 导入成功并默认挂载",
        on_success=lambda d: ctx.created_skill_ids.append(str(d.get("id", ""))) if isinstance(d, dict) and d.get("id") else None,
    )

    for win in (10, 20):
        runner.run_step(
            persona=persona,
            day_offset=6,
            day_label=f"Day 7 (+5天 周日 15:1{win // 10})",
            step_name=f"发起 {win} 日动量研究（用于 Run Diff 对比）",
            method="POST",
            endpoint_key_or_paths="runs_create",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            payload={"factor_parameters": {"window": win}, "force_new": True, "top_n": 2, "rebalance": 5, "dataset_id": "builtin_pingan_frozen"},
            expectation=f"返回独立 run_id（window={win}）",
            on_success=lambda d: ctx.created_run_ids.append(str(d.get("run_id") or d.get("id") or "")) if isinstance(d, dict) else None,
        )

    valid_runs = [r for r in ctx.created_run_ids if r]
    if len(valid_runs) >= 2:
        runner.run_step(
            persona=persona,
            day_offset=6,
            day_label="Day 7 (+5天 周日 15:25)",
            step_name="Run Diff 并排对比 10日 vs 20日动量研究",
            method="POST",
            endpoint_key_or_paths="runs_compare",
            payload={"run_ids": valid_runs[:2]},
            expectation="返回参数差异、净值叠加序列与指标矩阵",
        )

    # Day 14（隔 7 天周日）：AI 新闻检索突发消息 + 理性减仓记复盘
    runner.run_step(
        persona=persona,
        day_offset=13,
        day_label="Day 14 (+7天 周日 20:00)",
        step_name="AI 检索新闻事件：银行股 息差",
        method="POST",
        endpoint_key_or_paths="search_news",
        payload={"query": "银行股 息差", "symbols": ["000001"], "limit": 6},
        expectation="返回去重后的带出处/时间证据列表",
    )

    runner.run_step(
        persona=persona,
        day_offset=13,
        day_label="Day 14 (+7天 周日 20:10)",
        step_name="记录纪律减仓复盘日记（标签：止损纪律）",
        method="POST",
        endpoint_key_or_paths="journals",
        payload={
            "symbol": "000001",
            "name": "平安银行",
            "action": "sell",
            "decision_date": runner.sim_date(13),
            "entry_price": 11.20,
            "reason_tag": "止损纪律",
            "note": "单票仓位超限且舆情分歧，按计划减仓 6000 股降集中度",
        },
        expectation="复盘记录成功",
    )

    # Day 21（隔 7 天周日）：补录情绪追高记录 + 导出工作空间备份（验证无明文密钥）
    runner.run_step(
        persona=persona,
        day_offset=20,
        day_label="Day 21 (+7天 周日 16:00)",
        step_name="导出工作空间备份并检查密钥",
        method="GET",
        endpoint_key_or_paths="workspace_backup",
        expectation="导出完整 JSON 备份且不包含明文 api_key",
        validator=lambda c, d: (
            ("PASS", "备份导出成功且未检测到明文密钥字段")
            if c == 200 and isinstance(d, dict) and d.get("checksum") and not re.search(r'"(?:api_key|access_token|secret_key)"\s*:\s*"[^"\s]+|(?<![\w-])sk-[A-Za-z0-9_-]{16,}', json.dumps(d), re.I)
            else ("FAIL", f"HTTP {c} 或疑似包含敏感密钥")
        ),
    )


# =============================================================================
# 5. 角色三：阿凯（24岁极客研究生｜跨越 15 天非连贯行为）
# =============================================================================
def simulate_akai(runner: PersonaRunner) -> None:
    persona = "阿凯（极客短线新手）"
    ctx = SimContext()
    print(f"\n=== 开始模拟角色：{persona}（跨越 Day 1 -> Day 15）===")

    # Day 1（周五晚）：配置无认证本地 Ollama 模型 + 故意提交未来函数验证拦截
    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周五 22:00)",
        step_name="保存本地无认证 Ollama 模型连接（免填 API 凭据）",
        method="POST",
        endpoint_key_or_paths="model_connections",
        payload={
            "kind": "model",
            "name": "阿凯-本地Ollama",
            "base_url": "http://localhost:11434/v1",
            "model": "qwen2.5:7b",
            "auth_type": "none",
            "api_key": "",
        },
        expectation="无需 API 凭据即可保存成功",
    )

    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周五 22:10)",
        step_name="故意提交未来函数 delay(close, -1) 验证安全红线拦截",
        method="POST",
        endpoint_key_or_paths="factor_checkup",
        payload={"dsl_expression": "delay(close, -1) / close - 1", "dataset_id": "builtin_pingan_frozen"},
        expectation="返回 HTTP 400/422 且拦截未来函数陷阱",
        validator=lambda c, d: (
            ("PASS", f"成功拦截未来函数 (HTTP {c})")
            if c in (400, 422) and "未来" in str(d)
            else ("FAIL", f"危险！未按预期拦截，返回 HTTP {c}: {str(d)[:120]}")
        ),
    )

    runner.run_step(
        persona=persona,
        day_offset=0,
        day_label="Day 1 (周五 22:15)",
        step_name="改用合规短线放量动量因子执行体检",
        method="POST",
        endpoint_key_or_paths="factor_checkup",
        payload={
            "dsl_expression": "cs_rank(ts_return(close, 5)) + cs_rank(ts_ratio(volume, ts_mean(volume, 20)))",
            "dataset_id": "builtin_pingan_frozen",
        },
        expectation="通过安全校验并返回逐日 Rank IC 与评级",
    )

    # Day 3（隔 2 天周日）：跑研究并运行参数敏感性热力图检验过拟合
    runner.run_step(
        persona=persona,
        day_offset=2,
        day_label="Day 3 (+2天 周日 14:00)",
        step_name="发起 5 日短线研究用于检验热力图",
        method="POST",
        endpoint_key_or_paths="runs_create",
        headers={"Idempotency-Key": str(uuid.uuid4())},
        payload={"factor_parameters": {"window": 5}, "force_new": True, "top_n": 2, "rebalance": 3, "dataset_id": "builtin_pingan_frozen"},
        expectation="创建 5 日短线研究成功",
        on_success=lambda d: ctx.created_run_ids.append(str(d.get("run_id") or d.get("id") or "")) if isinstance(d, dict) else None,
    )

    if ctx.created_run_ids and ctx.created_run_ids[0]:
        rid = ctx.created_run_ids[0]
        runner.run_step(
            persona=persona,
            day_offset=2,
            day_label="Day 3 (+2天 周日 14:05)",
            step_name="运行 5×4 参数敏感性热力图与样本外验证",
            method="POST",
            endpoint_key_or_paths=f"/api/v1/finance/runs/{rid}/robustness",
            payload={},
            expectation="返回 20 组参数热力图、样本外衰减与过拟合白话评级",
        )

    # Day 6（隔 3 天周三早盘前）：早盘前瞻 + 新建自定义 5 万账户 + 空仓卖出阻断测试
    runner.run_step(
        persona=persona,
        day_offset=5,
        day_label="Day 6 (+3天 周三 08:50)",
        step_name="生成早盘前瞻简报（核对无加密货币等无关杂讯）",
        method="POST",
        endpoint_key_or_paths="briefings_generate",
        payload={"scene": "pre_market", "refresh_market": False},
        expectation="输出隔夜美股与政策前瞻，过滤无关杂讯",
    )

    runner.run_step(
        persona=persona,
        day_offset=5,
        day_label="Day 6 (+3天 周三 08:55)",
        step_name="新建自定义模拟账户：短线实验仓 5万（预算 500 元）",
        method="POST",
        endpoint_key_or_paths="accounts",
        payload={
            "name": "短线实验仓 5万",
            "cash": 50000.0,
            "max_single_trade_risk": 500.0,
            "max_single_position_pct": 0.30,
        },
        expectation="自定义研究账户创建成功",
        on_success=lambda d: ctx.created_account_ids.append(str(d.get("id", ""))) if isinstance(d, dict) and d.get("id") else None,
    )

    acct_id = ctx.created_account_ids[0] if ctx.created_account_ids else "real_synced"
    runner.run_step(
        persona=persona,
        day_offset=5,
        day_label="Day 6 (+3天 周三 09:00)",
        step_name="空仓账户试算卖出 100 股（验证 T+1/空仓硬阻断）",
        method="POST",
        endpoint_key_or_paths="risk_evaluate",
        payload={"account_id": acct_id, "proposal": {"ticker": "000001", "action": "sell", "quantity": 100}},
        expectation="返回阻断且允许股数为 0",
        validator=lambda c, d: (
            ("PASS", f"空仓卖出已阻断 (allowed={d['decision']['quantity']})")
            if c == 200 and isinstance(d, dict) and d.get("decision", {}).get("quantity") == 0
            else ("WARN" if c == 200 else "FAIL", f"HTTP {c} resp={str(d)[:120]}")
        ),
    )

    # Day 10（隔 4 天周日）：纸面交易推进与同日幂等验证
    paper_created = runner.run_step(
        persona=persona,
        day_offset=9,
        day_label="Day 10 (+4天 周日 11:00)",
        step_name="创建 5 万元成长动量纸面交易组合",
        method="POST",
        endpoint_key_or_paths="paper_portfolios",
        payload={
            "name": "阿凯-成长动量5万实测",
            "initial_cash": 50000.0,
            "dataset_id": "dividend_low_vol", "selection": {"factor_id": "fundamental.growth_momentum"}, "count": 2, "rebalance": 5,
        },
        expectation="虚拟组合创建成功",
        on_success=lambda d: ctx.created_paper_ids.append(str(d.get("id", ""))) if isinstance(d, dict) and d.get("id") else None,
    )

    if ctx.created_paper_ids:
        pid = ctx.created_paper_ids[0]
        next_date = paper_created.get("next_date")
        for idx in range(1, 4):
            result = runner.run_step(
                persona=persona,
                day_offset=9 + idx,
                day_label=f"Day {10 + idx} (纸面推进 #{idx})",
                step_name=f"纸面交易模拟推进下一交易日（第 {idx} 次）",
                method="POST",
                endpoint_key_or_paths=f"/api/v1/finance/paper/portfolios/{pid}/step",
                payload={"as_of_date": next_date},
                expectation="按 100 股一手与 T+1 推进结算",
            )
            next_date = (result or {}).get("next_date")


# =============================================================================
# 6. 报告导出与 CLI 入口
# =============================================================================
def write_reports(records: List[StepRecord], output_dir: Path, base_url: str, dry_run: bool) -> Tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "simulation_trace.json"
    md_path = output_dir / "simulation_report.md"

    with json_path.open("w", encoding="utf-8") as f:
        json.dump([asdict(r) for r in records], f, ensure_ascii=False, indent=2)

    total = len(records)
    passed = sum(1 for r in records if r.status == "PASS")
    warned = sum(1 for r in records if r.status == "WARN")
    failed = sum(1 for r in records if r.status == "FAIL")

    lines = [
        "# TradeAI 3.0 三角色跨多日模拟测试报告",
        "",
        f"- **运行时间**：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **目标地址**：`{base_url}`（模式：`{'DRY-RUN 预览' if dry_run else '实测执行'}`）",
        f"- **统计汇总**：总步骤 `{total}` ｜ 通过 `{passed}` ｜ 警告 `{warned}` ｜ 失败 `{failed}`",
        "",
        "模拟日期用于排列操作及填写日记。系统按实际运行时间执行请求，三个角色顺序使用同一验收工作空间。",
        "",
        "普通步骤的 PASS 表示接口返回成功。含业务数值或拦截结论的步骤另按返回内容校验。",
        "",
        *(["阿凯的纸面组合创建失败，依赖该组合的三次交易日推进均跳过。", ""] if any("阿凯" in r.persona and "创建 5 万元成长动量" in r.step_name and r.status == "FAIL" for r in records) else []),
        "## 执行明细",
        "",
        "| 角色 | 模拟日期 | 节点 | 操作步骤 | 状态 | 耗时 | 结果摘要 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for r in records:
        summary_clean = r.actual_summary.replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| {r.persona} | {r.simulated_date} | {r.day_label} | {r.step_name} | **{r.status}** | {r.duration_ms}ms | {summary_clean} |"
        )

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return md_path, json_path


def main() -> int:
    parser = argparse.ArgumentParser(description="TradeAI 3.0 三角色跨多日非连贯行为模拟脚本")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000", help="TradeAI 后端服务地址")
    parser.add_argument(
        "--persona",
        choices=["all", "linxiao", "laochen", "akai"],
        default="all",
        help="选择要模拟的角色（默认 all）",
    )
    parser.add_argument("--start-date", default="2026-11-18", help="模拟起始日期 YYYY-MM-DD")
    parser.add_argument("--output-dir", default="artifacts/persona_simulation", help="报告输出目录")
    parser.add_argument("--timeout", type=float, default=180.0, help="单次 HTTP 请求超时秒数")
    parser.add_argument("--dry-run", action="store_true", help="仅打印模拟时间线与请求计划，不实际发送请求")
    args = parser.parse_args()

    start_dt = datetime.strptime(args.start_date, "%Y-%m-%d")
    client = TradeAIClient(base_url=args.base_url, timeout=args.timeout, dry_run=args.dry_run)
    runner = PersonaRunner(client=client, start_date=start_dt)

    if args.persona in ("all", "linxiao"):
        simulate_linxiao(runner)
    if args.persona in ("all", "laochen"):
        simulate_laochen(runner)
    if args.persona in ("all", "akai"):
        simulate_akai(runner)

    md_path, json_path = write_reports(runner.records, Path(args.output_dir), args.base_url, args.dry_run)
    print(f"\n模拟完成！报告已写入：\n  - Markdown: {md_path}\n  - JSON Trace: {json_path}")

    has_fail = any(r.status == "FAIL" for r in runner.records)
    return 1 if (has_fail and not args.dry_run) else 0


if __name__ == "__main__":
    sys.exit(main())
