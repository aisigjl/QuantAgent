"""
金融终端首页 (Terminal Home)
----------------------------
Live News Flash + Event Agent + Skill Manager.
面向演示场景，突出实时事件流、按需挂载技能和可审计分析过程。
"""

import time
from datetime import datetime
from html import escape
from typing import Any

import gradio as gr

from skills.book_knowledge import search_finance_books
from skills.web_sources import search_financial_web


FALLBACK_NEWS = [
    {
        "time": "09:31:08",
        "source": "财联社",
        "title": "半导体板块盘中走强，市场关注国产替代与先进封装方向",
        "summary": "半导体、先进封装、AI 算力链相关标的活跃。",
        "url": "https://www.cls.cn/",
        "impact": "HIGH",
    },
    {
        "time": "09:42:26",
        "source": "新浪财经",
        "title": "人民币汇率震荡，出口链与外资流向受到关注",
        "summary": "汇率波动可能影响外资风险偏好和出口企业估值。",
        "url": "https://finance.sina.com.cn/",
        "impact": "MED",
    },
    {
        "time": "10:05:47",
        "source": "Quantpedia",
        "title": "Momentum and trend-following factors remain sensitive to volatility shifts",
        "summary": "趋势因子在波动率切换阶段可能出现信号滞后。",
        "url": "https://quantpedia.com/QuantPedia",
        "impact": "MED",
    },
    {
        "time": "10:18:33",
        "source": "财联社",
        "title": "消费电子概念异动，资金回流高景气细分赛道",
        "summary": "市场短线风险偏好回升，但持续性仍需成交量确认。",
        "url": "https://www.cls.cn/",
        "impact": "LOW",
    },
]


def build_home_page(session_state: gr.State) -> None:
    """构建金融终端首页。"""

    initial_news = _load_live_news()
    initial_rows = _news_rows(initial_news)

    gr.HTML(_hero_html())

    with gr.Row(equal_height=False):
        with gr.Column(scale=5):
            with gr.Row():
                refresh_btn = gr.Button("刷新快讯", variant="primary", size="sm", scale=1)
                news_status = gr.Markdown(_news_status(initial_news), scale=4)

            news_table = gr.Dataframe(
                headers=["时间", "来源", "影响", "快讯"],
                datatype=["str", "str", "str", "str"],
                value=initial_rows,
                interactive=False,
                wrap=True,
                elem_classes=["news-flash-table"],
            )

            gr.HTML('<div class="terminal-section-title">Skill Manager · 按需挂载工具包</div>')
            with gr.Row():
                rag_enabled = gr.Checkbox(label="RAG 知识库", value=True, elem_classes=["skill-toggle"])
                web_enabled = gr.Checkbox(label="财经网页检索", value=True, elem_classes=["skill-toggle"])
                tech_enabled = gr.Checkbox(label="技术指标工具", value=True, elem_classes=["skill-toggle"])
                risk_enabled = gr.Checkbox(label="风险框架", value=True, elem_classes=["skill-toggle"])

            skill_panel = gr.HTML(
                _skill_panel_html(True, True, True, True),
                elem_classes=["skill-manager-panel"],
            )

        with gr.Column(scale=7):
            event_header = gr.HTML(_event_header_html(None))
            trace_panel = gr.HTML(_empty_trace_html())
            report_panel = gr.Markdown(
                "点击左侧任意快讯，Event Agent 将立即展开事件拆解、技能调用、证据增强和交易影响研判。",
                elem_classes=["event-report"],
            )

    news_state = gr.State(initial_news)

    refresh_btn.click(
        _on_refresh_news,
        outputs=[news_table, news_state, news_status],
    )

    for toggle in [rag_enabled, web_enabled, tech_enabled, risk_enabled]:
        toggle.change(
            _skill_panel_html,
            inputs=[rag_enabled, web_enabled, tech_enabled, risk_enabled],
            outputs=[skill_panel],
        )

    news_table.select(
        _on_select_news,
        inputs=[news_state, rag_enabled, web_enabled, tech_enabled, risk_enabled],
        outputs=[event_header, trace_panel, report_panel],
    )


def _hero_html() -> str:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return f"""
<div class="terminal-hero">
  <div class="terminal-hero-topline">
    <span>QUANTAGENT TERMINAL</span>
    <span>LIVE SESSION · {escape(now)}</span>
  </div>
  <div class="terminal-hero-main">
    <div>
      <div class="terminal-kicker">AI-NATIVE MARKET INTELLIGENCE</div>
      <h2>Live News Flash · Skill-Orchestrated Event Agent</h2>
      <p>实时事件流、按需挂载技能、可审计分析过程，将市场快讯直接转化为交易影响判断。</p>
    </div>
    <div class="terminal-hero-metrics">
      <div><b>7</b><span>Mounted Skills</span></div>
      <div><b>2</b><span>Tool Modes</span></div>
      <div><b>RAG</b><span>On Demand</span></div>
    </div>
  </div>
</div>
"""


def _load_live_news() -> list[dict[str, Any]]:
    """从白名单财经源抓取快讯；失败时使用演示级降级数据。"""
    query = "A股 美股 宏观 半导体 汇率 消费电子 市场 快讯"
    try:
        payload = search_financial_web(query, sources=["cls", "sina", "quantpedia"], top_k=10)
        results = payload.get("results", []) if payload.get("success") else []
    except Exception:
        results = []

    news = []
    now = datetime.now().strftime("%H:%M:%S")
    for item in results:
        title = str(item.get("title") or "").strip()
        if not title or "抓取失败" in title:
            continue
        news.append({
            "time": str(item.get("published_at") or now)[-8:],
            "source": item.get("source") or "财经源",
            "title": title,
            "summary": item.get("summary") or title,
            "url": item.get("url") or "",
            "impact": _estimate_impact(title),
        })

    return news[:10] or FALLBACK_NEWS


def _estimate_impact(text: str) -> str:
    high_terms = ["突发", "大涨", "大跌", "监管", "降息", "加息", "制裁", "财报", "突破"]
    med_terms = ["走强", "回流", "震荡", "关注", "政策", "资金", "汇率"]
    if any(term in text for term in high_terms):
        return "HIGH"
    if any(term in text for term in med_terms):
        return "MED"
    return "LOW"


def _news_rows(news: list[dict[str, Any]]) -> list[list[str]]:
    return [
        [
            item.get("time", ""),
            item.get("source", ""),
            item.get("impact", "LOW"),
            item.get("title", ""),
        ]
        for item in news
    ]


def _news_status(news: list[dict[str, Any]]) -> str:
    return f"`{len(news)}` 条快讯 · 点击任意行触发 Event Agent 秒级研判"


def _on_refresh_news() -> tuple:
    news = _load_live_news()
    return _news_rows(news), news, _news_status(news)


def _on_select_news(
    news: list[dict[str, Any]],
    rag_enabled: bool,
    web_enabled: bool,
    tech_enabled: bool,
    risk_enabled: bool,
    evt: gr.SelectData,
):
    idx = 0
    if evt and evt.index is not None:
        idx = evt.index[0] if isinstance(evt.index, (tuple, list)) else int(evt.index)
    item = (news or FALLBACK_NEWS)[max(0, min(idx, len(news or FALLBACK_NEWS) - 1))]

    header = _event_header_html(item)
    steps = []

    steps.append(_trace_step("EVENT_CAPTURE", "已捕获市场快讯，正在抽取主题、行业、资产类别与潜在冲击。", "thinking"))
    yield header, _trace_html(steps), "### Event Agent 正在启动...\n\n正在读取事件上下文。"
    time.sleep(0.25)

    tags = _extract_tags(item)
    steps.append(_trace_step("ENTITY_ROUTING", f"识别主题: {', '.join(tags) or '市场事件'}。", "tool_call"))
    yield header, _trace_html(steps), _brief_report(item, tags, rag_enabled, [], False)
    time.sleep(0.25)

    web_note = ""
    if web_enabled:
        web_note = f"已接入财经网页检索技能；当前事件源: {item.get('source', 'N/A')}。"
        steps.append(_trace_step("WEB_CONTEXT", web_note, "tool_result success"))
    else:
        web_note = "财经网页检索技能关闭，仅使用快讯标题与摘要。"
        steps.append(_trace_step("WEB_CONTEXT_DISABLED", web_note, "tool_result failure"))
    yield header, _trace_html(steps), _brief_report(item, tags, rag_enabled, [], False)
    time.sleep(0.25)

    rag_results = []
    if rag_enabled:
        query = " ".join(tags + [item.get("title", "")])
        rag_payload = search_finance_books(query, top_k=3)
        rag_results = rag_payload.get("results", []) if rag_payload.get("success") else []
        if rag_results:
            evidence = "；".join(
                f"{r.get('book', '知识库')} p.{r.get('page', '?')}" for r in rag_results[:3]
            )
            steps.append(_trace_step("RAG_RETRIEVAL", f"命中本地金融知识库: {evidence}。", "tool_result success"))
        else:
            steps.append(_trace_step("RAG_RETRIEVAL", "RAG 已开启，但当前事件未命中高相关书籍片段。", "tool_result failure"))
    else:
        steps.append(_trace_step("RAG_DISABLED", "RAG 知识库技能关闭：分析将缺少经典理论、交易心理与技术分析依据。", "tool_result failure"))
    yield header, _trace_html(steps), _brief_report(item, tags, rag_enabled, rag_results, False)
    time.sleep(0.25)

    if tech_enabled:
        steps.append(_trace_step("MARKET_IMPACT_MODEL", "已启用技术指标工具：建议后续联动标的 K 线、成交量、支撑阻力确认持续性。", "thinking"))
    else:
        steps.append(_trace_step("TECH_DISABLED", "技术指标工具关闭：无法确认价格与成交量是否支持该事件。", "tool_result failure"))
    yield header, _trace_html(steps), _brief_report(item, tags, rag_enabled, rag_results, False)
    time.sleep(0.25)

    if risk_enabled:
        steps.append(_trace_step("RISK_FRAME", "已启用风险框架：输出情景、触发条件、失效条件和观察清单。", "thinking"))
    else:
        steps.append(_trace_step("RISK_DISABLED", "风险框架关闭：仅输出方向性判断，不生成风控约束。", "tool_result failure"))

    steps.append(_trace_step("FINAL_SYNTHESIS", "完成事件影响研判，生成可演示分析报告。", "tool_result success"))
    yield header, _trace_html(steps), _final_report(item, tags, rag_enabled, rag_results, web_enabled, tech_enabled, risk_enabled)


def _extract_tags(item: dict[str, Any]) -> list[str]:
    text = f"{item.get('title', '')} {item.get('summary', '')}"
    mapping = {
        "半导体": ["半导体", "芯片", "先进封装", "AI", "算力"],
        "汇率": ["人民币", "汇率", "美元", "外资"],
        "消费电子": ["消费电子", "手机", "电子"],
        "宏观政策": ["政策", "降息", "加息", "监管", "财政"],
        "趋势因子": ["momentum", "trend", "volatility", "趋势", "波动率"],
    }
    tags = [tag for tag, keys in mapping.items() if any(key.lower() in text.lower() for key in keys)]
    return tags or ["市场情绪", "资金流向"]


def _event_header_html(item: dict[str, Any] | None) -> str:
    if not item:
        title = "等待快讯触发"
        meta = "SELECT A LIVE NEWS ITEM"
        impact = "IDLE"
    else:
        title = item.get("title", "")
        meta = f"{item.get('time', '')} · {item.get('source', '')} · {item.get('url', '')}"
        impact = item.get("impact", "LOW")
    return f"""
<div class="event-agent-header">
  <div>
    <div class="terminal-section-title">Event Agent · 秒级分析全过程</div>
    <h3>{escape(title)}</h3>
    <p>{escape(meta)}</p>
  </div>
  <span class="impact-pill impact-{escape(impact.lower())}">{escape(impact)}</span>
</div>
"""


def _empty_trace_html() -> str:
    return """
<div class="event-trace-empty">
  <b>EVENT TRACE</b>
  <span>等待左侧快讯触发...</span>
</div>
"""


def _trace_step(label: str, body: str, css_class: str) -> str:
    return (
        f'<div class="react-step {css_class}">'
        f'<div class="step-header">{escape(label)}</div>'
        f'<div class="step-body">{escape(body)}</div>'
        f'</div>'
    )


def _trace_html(steps: list[str]) -> str:
    return '<div class="steps-container event-trace">' + "\n".join(steps) + "</div>"


def _brief_report(
    item: dict[str, Any],
    tags: list[str],
    rag_enabled: bool,
    rag_results: list[dict[str, Any]],
    complete: bool,
) -> str:
    rag_line = "RAG 已开启，正在检索本地金融书籍知识库。" if rag_enabled else "RAG 已关闭，目前只能给出标题级弱分析。"
    return (
        f"### 正在分析：{item.get('title', '')}\n\n"
        f"- 事件标签：{', '.join(tags)}\n"
        f"- 当前证据状态：{rag_line}\n"
        f"- 说明：这里展示的是可审计分析步骤和工具结果，不展示模型隐藏思维链。\n"
    )


def _final_report(
    item: dict[str, Any],
    tags: list[str],
    rag_enabled: bool,
    rag_results: list[dict[str, Any]],
    web_enabled: bool,
    tech_enabled: bool,
    risk_enabled: bool,
) -> str:
    title = item.get("title", "")
    impact = item.get("impact", "LOW")

    lines = [
        f"## 事件研判报告",
        "",
        f"**快讯**：{title}",
        "",
        f"**来源**：{item.get('source', 'N/A')}  ",
        f"**影响等级**：`{impact}`  ",
        f"**主题标签**：{', '.join(tags)}",
        "",
        "### 1. 秒级判断",
    ]

    if rag_enabled and rag_results:
        lines.append("该事件不应只按标题做情绪解读。结合本地金融知识库，它更适合被拆成“事件催化、趋势确认、风险约束”三个层次观察。")
    elif rag_enabled:
        lines.append("RAG 技能已开启，但本次未命中强相关片段，因此结论仍以事件文本和市场结构为主。")
    else:
        lines.append("RAG 知识库关闭，当前判断缺少理论依据和历史经验校验，结论可信度较低，容易停留在泛泛的市场情绪描述。")

    lines.extend([
        "",
        "### 2. 交易影响",
        f"- 可能影响方向：{_impact_direction(tags)}",
        f"- 关注资产：相关行业 ETF、龙头个股、指数风险偏好",
        f"- 触发条件：后续价格突破关键均线、成交量放大、同主题新闻连续出现",
    ])

    if tech_enabled:
        lines.append("- 技术确认：需要联动 K 线趋势、MACD 动能、RSI 位置和支撑阻力，不建议只凭快讯追单。")
    else:
        lines.append("- 技术确认：技术指标工具关闭，无法判断该事件是否已经被价格提前消化。")

    lines.extend(["", "### 3. RAG 证据"])
    if rag_enabled and rag_results:
        for idx, result in enumerate(rag_results[:3], 1):
            excerpt = str(result.get("excerpt", "")).replace("\n", " ")[:180]
            lines.append(
                f"{idx}. **{result.get('book', '金融知识库')}** p.{result.get('page', '?')}：{excerpt}"
            )
    elif rag_enabled:
        lines.append("- 未检索到足够相关的书籍片段。")
    else:
        lines.append("- RAG 技能当前关闭。演示时可开启该技能，再次点击同一快讯，对比分析质量。")

    lines.extend(["", "### 4. 风险约束"])
    if risk_enabled:
        lines.extend([
            "- 如果事件热度无法转化为成交量和趋势延续，应视为短线噪声。",
            "- 如果相关板块高开低走，说明资金分歧较大，应降低追涨权重。",
            "- 如果指数环境转弱，个股利好也可能被系统性风险抵消。",
        ])
    else:
        lines.append("- 风险框架关闭，当前报告未生成完整风控约束。")

    lines.extend([
        "",
        "### 5. 演示提示",
        "你可以先关闭“RAG 知识库”点击快讯，展示弱分析；再开启 RAG 重新点击同一快讯，展示证据增强后的分析。",
    ])

    if not web_enabled:
        lines.append("\n> 财经网页检索关闭：当前报告未补充外部网页上下文。")

    return "\n".join(lines)


def _impact_direction(tags: list[str]) -> str:
    if "半导体" in tags:
        return "偏利好科技成长与国产替代链，但需警惕高位兑现"
    if "汇率" in tags:
        return "影响外资流向、出口链和风险偏好，方向取决于汇率持续性"
    if "消费电子" in tags:
        return "偏利好消费电子链，重点观察订单与成交量确认"
    if "趋势因子" in tags:
        return "提示趋势策略对波动率变化敏感，需控制追涨和止损"
    return "偏影响市场情绪，需等待价格与成交量确认"


def _skill_panel_html(
    rag_enabled: bool,
    web_enabled: bool,
    tech_enabled: bool,
    risk_enabled: bool,
) -> str:
    skills = [
        ("RAG 知识库", "search_finance_books", rag_enabled, "本地金融书籍片段检索"),
        ("财经网页检索", "search_financial_web", web_enabled, "白名单财经网站检索"),
        ("技术指标工具", "calculate_technical_indicators", tech_enabled, "MA/MACD/RSI/ATR/ADX"),
        ("风险框架", "risk_controls", risk_enabled, "情景、触发、失效条件"),
        ("行情获取", "fetch_historical_data", True, "历史 K 线与元数据"),
        ("价格行为", "analyze_price_action", True, "支撑阻力与趋势结构"),
    ]
    items = []
    for name, tool, enabled, desc in skills:
        status = "ENABLED" if enabled else "DISABLED"
        cls = "on" if enabled else "off"
        items.append(
            f"""
<div class="skill-chip {cls}">
  <div><b>{escape(name)}</b><span>{escape(tool)}</span></div>
  <em>{escape(status)}</em>
  <p>{escape(desc)}</p>
</div>
"""
        )
    return '<div class="skill-grid">' + "\n".join(items) + "</div>"
