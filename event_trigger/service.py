"""Deterministic evidence assembly followed by optional multi-agent synthesis."""

from __future__ import annotations

import json
import re
import threading
from typing import Any

from config.settings import settings
from config.runtime import runtime_config
from event_trigger.models import MarketEvent
from skills.book_knowledge import search_finance_books
from skills.historical_analogs import analyze_historical_analogs, format_historical_analogs_markdown


THEORY_QUERIES = {
    "fed_rate_hike": "美联储加息 利率上升 贴现率 债券收益率 资金成本 对股票市场的理论影响",
    "fed_rate_cut": "美联储降息 利率下降 贴现率 流动性 债券与股票 对股票市场的理论影响",
    "corporate_restructuring": "公司并购重组 事件驱动 趋势确认 成交量 风险控制",
    "regulatory": "监管处罚 市场风险 趋势反转 止损 风险控制",
    "earnings": "业绩超预期 基本面催化 趋势确认 成交量",
    "geopolitical": "突发冲突 市场波动 风险控制 避险资产",
    "other": "突发事件 市场情绪 趋势确认 风险控制",
}

CATEGORY_LABELS = {
    "fed_rate_hike": "美联储加息",
    "fed_rate_cut": "美联储降息",
    "corporate_restructuring": "公司重组",
    "regulatory": "监管事件",
    "earnings": "业绩事件",
    "geopolitical": "地缘政治事件",
    "other": "市场突发事件",
}

USER_REPORT_SECTIONS = (
    "### 1. 核心结论",
    "### 2. 可能影响",
    "### 3. 判断依据",
    "### 4. 接下来关注",
    "### 5. 应对参考",
    "### 6. 风险提醒",
)
FORBIDDEN_USER_TERMS = (
    "Event Trigger",
    "NewsAnalyst",
    "TechAnalyst",
    "RiskManager",
    "ChiefStrategist",
    "最终交易指令",
    "Token",
    "Prompt",
    "Traceback",
)


def build_evidence_bundle(event: MarketEvent, progress=None) -> dict[str, Any]:
    progress = progress or (lambda _phase, _report=None: None)
    query = THEORY_QUERIES.get(event.category, THEORY_QUERIES["other"])
    progress("查找书籍依据", None)
    try:
        rag_payload = search_finance_books(query, top_k=5, mode="hybrid")
    except Exception:
        rag_payload = {"success": False, "results": []}
    theory = rag_payload.get("results") or []
    progress("回看历史表现", None)

    try:
        historical = analyze_historical_analogs(
            event.category, event.published_at,
            benchmark=event.benchmark if event.category in {"fed_rate_hike", "fed_rate_cut"} else event.target,
            limit=3,
        )
    except Exception:
        historical = {"analog_status": "unavailable", "analogs": [], "summary": {},
                      "warnings": ["历史数据暂不可用"]}
    warnings = list(historical.get("warnings") or [])
    if not rag_payload.get("success"):
        warnings.append(f"理论知识检索失败：{rag_payload.get('error')}")
    if historical.get("analog_status") not in {"complete", "unsupported_in_mvp"}:
        warnings.append("历史复盘不完整，最终结论必须降低置信度。")

    return {
        "event": event.to_dict(),
        "theory_query": query,
        "theory_evidence": theory,
        "rag_backend": rag_payload.get("vector_backend"),
        "historical_analogs": historical.get("analogs") or [],
        "historical_summary": historical.get("summary") or {},
        "historical_payload": historical,
        "data_quality": {
            "theory_available": bool(theory),
            "history_status": historical.get("analog_status"),
            "history_source": historical.get("data_source"),
        },
        "warnings": warnings,
    }


def _theory_markdown(results: list[dict[str, Any]]) -> str:
    if not results:
        return "- 未检索到可用书籍证据。"
    lines = []
    for index, item in enumerate(results[:3], 1):
        excerpt = " ".join(str(item.get("excerpt") or "").split())
        if len(excerpt) > 280:
            excerpt = excerpt[:280].rstrip("，。；; ") + "……"
        lines.append(
            f"{index}. **{item.get('book') or '金融知识库'}**，第 {item.get('page', '?')} 页：{excerpt}"
        )
    return "\n".join(lines)


def _event_type_label(event: dict[str, Any]) -> str:
    return CATEGORY_LABELS.get(str(event.get("category")), "市场突发事件")




def format_evidence_context(bundle: dict[str, Any]) -> str:
    event = bundle["event"]
    historical = bundle["historical_payload"]
    return "\n".join([
        "【已收集的事件资料；相关性与可靠性仍需核对】",
        f"事件标题：{event['title']}",
        f"新闻来源：{event['source']} {event.get('url') or ''}",
        f"发布时间：{event['published_at']}",
        f"事件分类：{event['category']}，影响级别：{event['severity']}",
        f"分析目标：{(event.get('tickers') or [event.get('benchmark')])[0]}",
        "",
        "【书籍理论证据】",
        _theory_markdown(bundle.get("theory_evidence") or []),
        "",
        "【过去三次/近期真实行情复盘】",
        format_historical_analogs_markdown(historical),
        "",
        f"【数据质量】{json.dumps(bundle.get('data_quality') or {}, ensure_ascii=False)}",
        f"【警告】{json.dumps(bundle.get('warnings') or [], ensure_ascii=False)}",
        "",
        "输出时必须区分新闻事实、书籍理论、历史统计和推断；不得编造缺失数据。",
        "面向普通投资者使用自然中文，不得展示原始 JSON、内部字段名、检索分数或技术管线术语。",
        "报告以新闻事实和影响机制为主线。只有直接相关的书籍才引用，先解释关联再标注书名页码，最多两处。",
        "检索命中不等于证据有效。不相关或缺失的书籍、历史资料可省略；明确说明实际判断的局限，不要机械补齐。",
    ])


def _core_view(bundle: dict[str, Any]) -> str:
    event = bundle["event"]
    summary = bundle.get("historical_summary") or {}
    category = str(event.get("category") or "")
    average_d5 = float(summary.get("average_d5_return_pct") or 0)
    sample_size = int(summary.get("sample_size") or 0)
    if category == "fed_rate_cut":
        direction = "不能仅凭降息消息判断涨跌"
        reason = "降低资金成本是一条可能的传导路径，但还需要区分政策是否符合预期，以及是否伴随经济走弱"
        if sample_size and average_d5 < 0:
            reason += "；现有历史样本的五日平均回报为负，但样本表现不能替代对本次事件的判断"
    elif category == "fed_rate_hike":
        direction = "不能仅凭加息消息判断涨跌"
        reason = "资金成本变化可能影响估值，但市场预期和政策措辞同样重要"
        if sample_size and average_d5 > 0:
            reason += "；现有历史样本的五日平均回报为正，不能据此确认本次事件的方向"
    elif category in {"corporate_restructuring", "earnings"}:
        direction = "公告细节尚需核对，暂不判断涨跌"
        reason = "公司层面的变化可能影响盈利预期，但最终仍取决于公告细节与价格反应"
    elif category in {"regulatory", "geopolitical"}:
        direction = "影响范围与执行细节尚需核对"
        reason = "应先确认涉及哪些地区、行业或企业，再评估可能的传导路径"
    else:
        direction = "方向待确认"
        reason = "已收集的新闻事实不足以单独确认市场趋势"
    return f"**{direction}。** {reason}。"


def deterministic_evidence_report(bundle: dict[str, Any], analysis_note: str = "") -> str:
    event = bundle["event"]
    historical = bundle["historical_payload"]
    target = (event.get("tickers") or [event.get("benchmark") or "相关市场"])[0]
    source = event.get("source") or "公开财经来源"
    source_url = event.get("url") or "#"
    lines = [
        "## 基础事件摘要",
        "",
        "> 以下为根据新闻与已收集资料整理的基础摘要，未完成模型综合解读，不代表对当前行情的确认。",
        "",
        f"**事件**：{event['title']}",
        f"**来源**：[{source}]({source_url})",
        "",
        "### 1. 核心结论",
        _core_view(bundle),
        "尚未核验当前价格、成交量与市场预期，不对涨跌方向给出置信评级。",
        "",
        "### 2. 可能影响",
        f"- **关注范围**：{target} 及与{_event_type_label(event)}相关的行业、指数和风险偏好。",
        "- **短期**：消息可能先带来情绪和波动放大，开盘反应不等于趋势已经成立。",
        "- **持续性**：取决于利率、成交量、指数方向以及相关板块能否形成联动。",
        "",
        "### 3. 判断依据",
        f"- **新闻事实**：{source}发布“{event['title']}”。",
        "- **历史表现**：",
        format_historical_analogs_markdown(historical),
        "",
        "### 4. 接下来关注",
        "- 相关指数能否放量走出与消息方向一致的行情。",
        "- 债券收益率、汇率及利率敏感板块是否同步变化。",
        "- 消息后的第二个交易日能否延续，而不是高开低走。",
        "- 后续公告或政策表述是否改变市场原先预期。",
        "",
        "### 5. 应对参考",
        "- **已有持仓**：先核对持仓与事件的实际关联；本摘要未结合个人仓位与风险承受能力。",
        "- **尚未持仓**：先查阅原始消息和最新行情，不将基础摘要作为买卖依据。",
        "",
        "### 6. 风险提醒",
        "- 若市场走势与消息的理论方向持续背离，或后续信息推翻当前事实基础，本次判断即可能失效。",
    ]
    warnings = bundle.get("warnings") or []
    if warnings:
        lines.append("- 部分补充资料暂不可用，无法据此确认事件的市场影响。")
    if analysis_note:
        lines.append(f"- {analysis_note}")
    if bundle.get("theory_evidence"):
        lines.extend(["", "<details><summary>补充阅读资料</summary>", "",
                      "以下检索片段仅供查阅，尚未确认与本事件的直接关联，不作为走势判断的证明。",
                      _theory_markdown(bundle["theory_evidence"][:2]), "", "</details>"])
    lines.extend(["", "> 本报告仅供研究参考，不构成投资建议。"])
    return "\n".join(lines)


def ensure_user_report(report: str, fallback: str) -> str:
    """Keep model output only when it follows the public six-section protocol."""
    candidate = str(report or "").strip()
    if not candidate:
        return fallback
    # Heading style alone should not discard a useful report.
    for index, section in enumerate(USER_REPORT_SECTIONS, 1):
        title = section.split(". ", 1)[1]
        candidate = re.sub(rf"(?m)^[ \t]*#{{1,6}}[ \t]*(?:{index}[.、． \t]+)?{title}[ \t]*$", section, candidate)
    if not all(section in candidate for section in USER_REPORT_SECTIONS):
        return fallback
    if any(term.lower() in candidate.lower() for term in FORBIDDEN_USER_TERMS):
        return fallback
    return candidate


class TriggeredEventAnalyzer:
    """One serialized ChiefStrategist instance used only by the monitor worker."""

    def __init__(self):
        self._chief = None
        self._init_lock = threading.Lock()

    def _get_chief(self, config=None):
        config = config or runtime_config.snapshot()
        with self._init_lock:
            if self._chief is None or self._chief.llm_config != config:
                from agent.chief_strategist import ChiefStrategist
                from agent.skill_registry import SkillRegistry

                self._chief = ChiefStrategist(SkillRegistry(), llm_config=config)
        return self._chief

    def __call__(self, event: MarketEvent, progress) -> str:
        config = runtime_config.snapshot()
        progress("读取新闻", None)
        bundle = build_evidence_bundle(event, progress)

        if not config.api_key:
            self._chief = None
            return deterministic_evidence_report(bundle)

        def update_progress(stage: str, message: str = "") -> None:
            progress(stage, None)

        try:
            context = format_evidence_context(bundle)
            chief = self._get_chief(config)
            final = ""
            for chunk in chief.process_event_stream(
                ticker=event.target, event=event.title, evidence_context=context,
                output_mode="report", progress_callback=update_progress,
            ):
                final = chunk
            user_report = ensure_user_report(final, "")
            if user_report:
                return user_report
            note = "综合解读未通过内容检查，暂提供基础摘要。"
        except Exception:
            note = "综合解读服务暂不可用，暂提供基础摘要。"
        return deterministic_evidence_report(bundle, analysis_note=note)


def synthesize_news_brief(item, *, config, books=None, background=None, tech=True, risk=True):
    """Manual news interpretation with bounded output recovery; no hidden tools."""
    import openai
    from agent.context import ContextManager, TokenBudget
    from agent.chief_strategist import NEWS_REPORT_PROMPT
    payload = {"news": item, "optional_book_material": books or [],
               "public_background": background or [], "include_market_observations": tech,
               "include_risk_discussion": risk,
               "limits": "未获取实时行情；不得声称已计算技术指标或已验证趋势。书籍不相关时不引用。"}
    with openai.OpenAI(base_url=config.base_url, api_key=config.api_key,
                       timeout=config.timeout, max_retries=0) as client:
        context = ContextManager(TokenBudget.configured(config.model, config.base_url), label="用户新闻解读")
        response = context.call(client,
            model=config.model, temperature=config.temperature, tools=False,
            messages=[{"role": "system", "content": NEWS_REPORT_PROMPT},
                      {"role": "user", "content": "请根据以下材料写一份简洁的新闻解读：\n" +
                       json.dumps(payload, ensure_ascii=False, default=str)}],
        )
    return ensure_user_report(response.choices[0].message.content, "")
