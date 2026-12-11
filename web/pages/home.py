"""
金融终端首页 (Terminal Home)
----------------------------
Live News Flash + Event Agent + Skill Manager.
面向演示场景，突出实时事件流、按需挂载技能和可审计分析过程。
"""

import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from itertools import zip_longest
from urllib.parse import urlsplit, urlunsplit
import time
from hashlib import sha256
from html import escape
from pathlib import Path
from typing import Any

import gradio as gr

from skills.book_knowledge import search_finance_books
from skills.web_sources import _search_public_source


PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
from web.utils.persistence import get_data_dir
UPLOADED_SKILLS_DIR = get_data_dir() / "uploaded_skills"

HEADLINES_PER_SOURCE = 12
NEWS_PATHS = {
    "cls": re.compile(r"/detail/\d+/?"),
    "sina": re.compile(r"/(?:[^/]+/)*\d{4}-\d{2}-\d{2}/doc-[\w-]+\.shtml"),
    "quantpedia": re.compile(r"/(?:blog/)?[a-z0-9]+(?:-[a-z0-9]+)+/?"),
}

BASE_SKILLS = [
    {"name": "RAG 知识库", "tool": "search_finance_books", "desc": "本地金融书籍片段检索"},
    {"name": "财经网页检索", "tool": "search_financial_web", "desc": "白名单财经网站检索"},
    {"name": "技术指标工具", "tool": "calculate_technical_indicators", "desc": "MA/MACD/RSI/ATR/ADX"},
    {"name": "风险框架", "tool": "risk_controls", "desc": "情景、触发、失效条件"},
    {"name": "行情获取", "tool": "fetch_historical_data", "desc": "历史 K 线与元数据"},
    {"name": "价格行为", "tool": "analyze_price_action", "desc": "支撑阻力与趋势结构"},
]


IMPACT_LABELS = {"HIGH": "高关注", "MED": "中关注", "LOW": "低关注"}
THEMES = {
    "macro": ("宏观与利率", "对照利率、汇率和股指的变动幅度与时序。"),
    "industry": ("行业与公司", "对照行业指数、代表标的与相对成交量。"),
    "flow": ("市场与资金", "核对资金流、市场宽度与成交量变化。"),
    "strategy": ("量化策略", "按市场状态检验因子表现、回撤和交易成本。"),
}
THEME_TERMS = {
    "strategy": ("量化", "因子", "回测", "动量策略", "momentum", "trend-following", "backtest", "factor"),
    "macro": ("利率", "央行", "美联储", "汇率", "降息", "加息", "通胀", "cpi", "财政", "国债", "非农", "关税", "federal reserve"),
    "industry": ("板块", "行业", "个股", "半导体", "消费电子", "财报", "业绩", "营收", "芯片", "公司", "earnings", "semiconductor"),
}

NEWS_FEED_JS = """
function filterNews(theme) {
    element.querySelectorAll("[data-theme-filter]").forEach((button) => {
        button.setAttribute("aria-pressed", String(button.dataset.themeFilter === theme));
    });
    element.querySelectorAll(".news-list [data-theme]").forEach((row) => {
        row.hidden = theme !== "all" && row.dataset.theme !== theme;
    });
    element.querySelectorAll(".market-map-zone").forEach((zone) => {
        zone.classList.toggle("is-muted", theme !== "all" && zone.dataset.theme !== theme);
    });
}

element.addEventListener("click", (event) => {
    const filter = event.target.closest("button[data-theme-filter]");
    if (filter) {
        filterNews(filter.dataset.themeFilter);
        return;
    }

    const button = event.target.closest("button[data-news-key]");
    if (!button) return;
    const key = button.dataset.newsKey;
    const selectedEntry = Array.from(element.querySelectorAll(".news-entry")).find(
        (entry) => entry.dataset.newsKey === key
    );
    const selectedRow = selectedEntry?.closest("li");
    if (selectedRow?.hidden) {
        filterNews(selectedRow.dataset.theme);
    }
    element.querySelectorAll("button[data-news-key]").forEach((entry) => {
        entry.setAttribute("aria-pressed", String(entry.dataset.newsKey === key));
    });
    trigger("select", {index: key, value: key});
    if (matchMedia("(max-width: 940px)").matches) {
        document.getElementById("event-panel")?.scrollIntoView({block: "start"});
    }
});
"""


def build_home_page(session_state: gr.State, app: gr.Blocks, skill_switchboard, refresh_btn) -> None:
    """构建市场快讯与事件研判工作台。"""
    initial_news = []
    custom_skills: list[dict[str, Any]] = []
    enabled_skills = _skill_choices(custom_skills)

    gr.HTML("""
        <header class="qa-page-heading">
          <h1>市场脉搏</h1>
          <p>浏览财经快讯，研判事件对行业与资产的潜在影响。</p>
        </header>
        """, elem_id="home-heading")

    with gr.Row(elem_id="news-toolbar"):
        news_status = gr.Markdown(_news_status(initial_news), scale=3, min_width=150)


    with gr.Row(equal_height=False, elem_id="home-workspace"):
        news_feed = gr.HTML(
            _news_feed_html(initial_news), js_on_load=NEWS_FEED_JS, elem_id="news-feed"
        )

        with gr.Column(elem_id="event-panel", elem_classes=["qa-panel"]):
            gr.HTML("<h2>事件研判</h2>", elem_classes=["qa-panel-heading"])
            event_header = gr.HTML(_event_header_html(None), elem_id="event-header")
            analyze_btn = gr.Button("分析所选快讯", interactive=False, size="sm")
            trace_panel = gr.HTML(_empty_trace_html(), elem_id="event-trace")

    report_panel = gr.Markdown("", elem_id="market-event-report", elem_classes=["event-report"])

    news_state = gr.State([])
    selected_news = gr.State(None)
    custom_skills_state = gr.State(custom_skills)

    refresh_outputs = [news_feed, news_state, news_status, selected_news,
                       analyze_btn, event_header, trace_panel, report_panel]
    app.load(_on_refresh_news, outputs=refresh_outputs)
    refresh_btn.click(_on_refresh_news, outputs=refresh_outputs)

    news_feed.select(
        _preview_news,
        inputs=[news_state],
        outputs=[selected_news, event_header, trace_panel, report_panel, analyze_btn],
    )
    analyze_btn.click(
        _analyze_news,
        inputs=[selected_news, skill_switchboard],
        outputs=[event_header, trace_panel, report_panel],
        trigger_mode="always_last",
        concurrency_id="home-news",
        show_progress="hidden",
    )


def build_skill_controls(skill_switchboard):
    custom_skills = [{"name": path.parent.name} for path in UPLOADED_SKILLS_DIR.glob("*/SKILL.md")]
    enabled_skills = _skill_choices(custom_skills)
    with gr.Accordion("技能管理", open=False, elem_id="skill-manager"):
        skill_switchboard.render()
        skill_panel = gr.HTML(_skill_panel_html(enabled_skills, custom_skills))
        gr.HTML(_skill_upload_rules_html())
        skill_md_file = gr.File(
            label="上传 SKILL.md",
            file_count="single",
            type="filepath",
        )
        with gr.Row():
            mount_skill_btn = gr.Button("挂载技能", variant="primary", size="sm")
            skill_upload_status = gr.Markdown("", scale=3)

    custom_skills_state = gr.State(custom_skills)
    skill_switchboard.change(
        _skill_panel_html,
        inputs=[skill_switchboard, custom_skills_state],
        outputs=[skill_panel],
    )
    mount_skill_btn.click(
        _on_mount_custom_skill,
        inputs=[skill_md_file, custom_skills_state, skill_switchboard],
        outputs=[custom_skills_state, skill_panel, skill_upload_status, skill_md_file, skill_switchboard],
    )

    return skill_switchboard


def _source_headlines(source: str) -> list[dict[str, Any]]:
    """Keep article links and cap each publisher independently."""
    news = {}
    for item in _search_public_source(source, ""):
        title = str(item.get("title") or "").strip()
        link = urlsplit(item["url"])
        if not title or not NEWS_PATHS[source].fullmatch(link.path):
            continue
        url = urlunsplit(("https", link.netloc, link.path.rstrip("/"), "", ""))
        if url in news:
            continue
        source_date = re.search(r"/(\d{4}-\d{2}-\d{2})/", link.path)
        news[url] = {
            "time": item.get("published_at") or (source_date[1] if source_date else "时间未知"),
            "source": item["source"],
            "title": title,
            "summary": item.get("summary") or title,
            "url": url,
            "impact": _estimate_impact(title),
        }
    # 财联社文章编号按发布顺序递增，新浪用文章链接中的日期。
    if source == "cls":
        return sorted(news.values(), key=lambda item: int(item["url"].rsplit("/", 1)[1]), reverse=True)[:HEADLINES_PER_SOURCE]
    if source == "sina":
        return sorted(news.values(), key=lambda item: item["time"], reverse=True)[:HEADLINES_PER_SOURCE]
    return list(news.values())[:HEADLINES_PER_SOURCE]


def _load_live_news() -> list[dict[str, Any]]:
    with ThreadPoolExecutor(max_workers=len(NEWS_PATHS)) as pool:
        batches = list(pool.map(_source_headlines, NEWS_PATHS))
    return [item for group in zip_longest(*batches) for item in group if item is not None]


def _estimate_impact(text: str) -> str:
    high_terms = ["突发", "大涨", "大跌", "监管", "降息", "加息", "制裁", "财报", "突破"]
    med_terms = ["走强", "回流", "震荡", "关注", "政策", "资金", "汇率"]
    if any(term in text for term in high_terms):
        return "HIGH"
    if any(term in text for term in med_terms):
        return "MED"
    return "LOW"


def _news_key(index: int, item: dict[str, Any]) -> str:
    identity = "\n".join(str(item.get(field, "")) for field in ("source", "title", "url"))
    return f"{index}-{sha256(identity.encode()).hexdigest()[:16]}"


def _event_theme(item: dict[str, Any]) -> str:
    text = f"{item.get('title', '')} {item.get('summary', '')}".lower()
    return next(
        (theme for theme, terms in THEME_TERMS.items() if any(term in text for term in terms)),
        "flow",
    )


def _impact_level(item: dict[str, Any]) -> str:
    level = str(item.get("impact", "LOW"))
    return level if level in IMPACT_LABELS else "LOW"


def _news_feed_html(news: list[dict[str, Any]]) -> str:
    entries = []
    nodes: dict[str, list[str]] = {theme: [] for theme in THEMES}
    for index, item in enumerate(news):
        key = _news_key(index, item)
        title = escape(item["title"])
        theme = _event_theme(item)
        impact = _impact_level(item)
        level = impact.lower()
        priority = IMPACT_LABELS[impact]
        published = f'<time>{escape(item["time"])}</time>' if item.get("time") else ""
        controls = f'data-news-key="{key}" aria-pressed="false" aria-controls="event-panel"'

        entries.append(f"""
        <li data-theme="{theme}">
          <button type="button" class="news-entry" {controls}>
            <span class="news-entry-number">{index + 1:02}</span>
            <span class="news-entry-text">
              <span class="news-entry-title">{title}</span>
              <span class="news-entry-meta">
                <span>{escape(item["source"])}</span>{published}
              </span>
            </span>
            <span class="impact-pill impact-{level}">{priority}</span>
          </button>
        </li>
        """)
        node_label = f'{index + 1:02} · {THEMES[theme][0]} · {priority} · {title}'
        nodes[theme].append(f"""
          <button type="button" class="market-map-node priority-{level}" {controls}
                  aria-label="{node_label}" title="{title}">{index + 1:02}</button>
        """)

    zones = []
    filters = ['<button type="button" data-theme-filter="all" aria-pressed="true">全部</button>']
    for theme, (name, _) in THEMES.items():
        count = len(nodes[theme])
        zones.append(f"""
          <section class="market-map-zone" data-theme="{theme}">
            <h3>{name}<span>{count}</span></h3>
            <div class="market-map-nodes">{"".join(nodes[theme])}</div>
          </section>
        """)
        disabled = "" if count else " disabled"
        filters.append(f"""
          <button type="button" data-theme-filter="{theme}" data-theme="{theme}"
                  aria-pressed="false"{disabled}>{name}</button>
        """)

    return f"""
    <div class="market-news-grid">
      <section class="market-news-panel" aria-labelledby="market-feed-heading">
        <h2 id="market-feed-heading">市场快讯</h2>
        <ul class="news-list">{"".join(entries)}</ul>
      </section>
      <section class="market-map" aria-labelledby="market-map-heading">
        <div class="market-map-heading">
          <h2 id="market-map-heading">事件地图</h2>
          <p>点选事件查看研判 · 点越大，关键词关注优先级越高</p>
        </div>
        <div class="market-map-plot">{"".join(zones)}</div>
        <div class="market-map-filters" role="group" aria-label="按主题筛选快讯">
          {"".join(filters)}
        </div>
      </section>
    </div>
    """


def _news_status(news: list[dict[str, Any]]) -> str:
    counts = {item["source"]: 0 for item in news}
    for item in news:
        counts[item["source"]] += 1
    sources = " · ".join(f"{name} {count} 条" for name, count in counts.items())
    missing = " · ".join(name for name in ("财联社", "新浪财经") if name not in counts)
    message = f"{len(news)} 条快讯 · {sources}" if news else "暂未取得公开快讯，可点击刷新重试"
    return f"{message} · 暂未取得 {missing}" if missing and news else message


def _on_refresh_news() -> tuple:
    news = _load_live_news()
    return (_news_feed_html(news), news, _news_status(news), None, gr.update(interactive=False),
            _event_header_html(None), _empty_trace_html(), "选择一条快讯预览，再按需开始分析。")


def _preview_news(news: list[dict[str, Any]], evt: gr.SelectData):
    item = next((entry for i, entry in enumerate(news) if _news_key(i, entry) == evt.index), None)
    if item is None:
        return None, _event_header_html(None), _empty_trace_html(), "", gr.update(interactive=False)
    return (item, _event_header_html(item), _empty_trace_html(),
            "", gr.update(interactive=True))


def _analyze_news(item: dict[str, Any] | None, enabled_skills: list[str]):
    if item is None:
        return
    enabled = set(enabled_skills or [])
    rag_enabled = "RAG 知识库" in enabled
    web_enabled = "财经网页检索" in enabled
    tech_enabled = "技术指标工具" in enabled
    risk_enabled = "风险框架" in enabled
    market_enabled = "行情获取" in enabled
    price_action_enabled = "价格行为" in enabled

    header = _event_header_html(item)
    steps = []

    steps.append(_trace_step("EVENT_CAPTURE", "已捕获市场快讯，正在抽取主题、行业、资产类别与潜在冲击。", "thinking"))
    yield header, _trace_html(steps), "### Event Agent 正在启动...\n\n正在读取事件上下文。"
    time.sleep(0.25)

    tags = _extract_tags(item)
    steps.append(_trace_step("ENTITY_ROUTING", f"识别主题: {', '.join(tags) or '市场事件'}。", "tool_call"))
    yield header, _trace_html(steps), _brief_report(item, tags, rag_enabled, [], False)
    time.sleep(0.25)

    if market_enabled:
        steps.append(_trace_step("MARKET_DATA_NOT_RUN", "已开启行情获取，本次未读取历史 K 线。", "thinking"))
    else:
        steps.append(_trace_step("MARKET_DATA_DISABLED", "行情获取技能关闭：本次事件研判不会拉取历史 K 线。", "tool_result failure"))
    yield header, _trace_html(steps), _brief_report(item, tags, rag_enabled, [], False)
    time.sleep(0.25)

    web_note = ""
    if web_enabled:
        web_note = f"本次使用快讯摘要，未额外检索正文。当前来源： {item.get('source', 'N/A')}。"
        steps.append(_trace_step("WEB_CONTEXT", web_note, "thinking"))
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

    if price_action_enabled:
        steps.append(_trace_step("PRICE_ACTION", "价格行为技能开启：报告会提示支撑阻力、趋势结构和成交确认。", "thinking"))
    else:
        steps.append(_trace_step("PRICE_ACTION_DISABLED", "价格行为技能关闭：不会生成支撑阻力和趋势结构约束。", "tool_result failure"))
    yield header, _trace_html(steps), _brief_report(item, tags, rag_enabled, rag_results, False)
    time.sleep(0.25)

    if risk_enabled:
        steps.append(_trace_step("RISK_FRAME", "已启用风险框架：输出情景、触发条件、失效条件和观察清单。", "thinking"))
    else:
        steps.append(_trace_step("RISK_DISABLED", "风险框架关闭：仅输出方向性判断，不生成风控约束。", "tool_result failure"))

    steps.append(_trace_step("FINAL_SYNTHESIS", "完成事件影响研判，生成可演示分析报告。", "tool_result success"))
    report = _final_report(
        item,
        tags,
        rag_enabled,
        rag_results,
        web_enabled,
        tech_enabled,
        risk_enabled,
        market_enabled,
        price_action_enabled,
    )

    from platform_app.store import Store
    from platform_app.finance import company_graph, stock_room
    store = Store()
    facts = {"N1": {"title":item["title"], "source":item["source"], "url":item["url"]}}
    try:
        with store.db() as db:
            result = company_graph.propagate(db, company_graph.Event(text=item["title"]+" "+item.get("summary","")), persist=False)
        paths = [path["nodes"] for path in result["paths"] if 2 <= len(path["nodes"]) <= 3]
        facts["F1"] = paths
        lines = []
        for path in paths:
            code = path[-1]
            if code.isdigit():
                label = result["names"].get(code,code)
                lines.append(" → ".join(path[:-1])+f" → [{label} {code}](/?stock={code})")
        report += "\n\n**产业链传导**\n\n" + ("\n\n".join(dict.fromkeys(lines)) or "暂无匹配标的")
    except ValueError:
        report += "\n\n当前快讯未匹配到本地产业链关系。"
    answer = stock_room.generate(store,"事件研究员",facts,"分析该快讯和可核验的产业链关联")
    if answer:
        report += "\n\n"+answer["text"]+" "+" ".join("["+ref+"]" for ref in answer["refs"])
    else:
        report += "\n\n模型研判暂不可用。以上为来源快讯及本地规则分析。"
    yield header, _trace_html(steps), report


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
        return ""
    impact = _impact_level(item)
    metadata = " · ".join(part for part in (item.get("source"), item.get("time")) if part)
    theme_name, verification = THEMES[_event_theme(item)]
    summary = item.get("summary", "")
    summary_html = (
        f'<p class="event-summary">{escape(summary)}</p>'
        if summary and summary != item.get("title")
        else ""
    )
    url = item.get("url", "")
    source_link = (
        f' · <a href="{escape(url)}" target="_blank" rel="noopener noreferrer">查看来源</a>'
        if url.startswith(("https://", "http://"))
        else ""
    )
    return f"""
<div class="event-agent-header">
  <h3>{escape(item.get("title", ""))}</h3>
  <span class="impact-pill impact-{escape(impact.lower())}">{escape(IMPACT_LABELS[impact])}</span>
  <p>{escape(metadata)}{source_link}</p>
  {summary_html}
  <div class="event-verification"><strong>{theme_name} · 验证口径</strong><p>{verification}</p></div>
  <a class="event-report-link" href="#market-event-report">查看研判报告 ↓</a>
</div>
"""


def _empty_trace_html() -> str:
    return '<div class="event-trace-empty">从快讯列表或地图点选事件。</div>'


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
    market_enabled: bool = True,
    price_action_enabled: bool = True,
) -> str:
    title = item.get("title", "")
    impact = _impact_level(item)

    lines = [
        f"## 事件研判报告",
        "",
        f"**快讯**：{title}",
        "",
        f"**来源**：{item.get('source', 'N/A')}  ",
        f"**关键词关注度**：{IMPACT_LABELS[impact]}  ",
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

    if market_enabled:
        lines.append("- 行情数据：行情获取技能开启，可进一步联动历史 K 线验证事件是否已经被价格反映。")
    else:
        lines.append("- 行情数据：行情获取技能关闭，当前报告仅基于事件文本和已启用技能。")

    if tech_enabled:
        lines.append("- 技术确认：需要联动 K 线趋势、MACD 动能、RSI 位置和支撑阻力，不建议只凭快讯追单。")
    else:
        lines.append("- 技术确认：技术指标工具关闭，无法判断该事件是否已经被价格提前消化。")

    if price_action_enabled:
        lines.append("- 价格行为：价格行为技能开启，后续应重点观察支撑阻力、突破有效性和回踩确认。")
    else:
        lines.append("- 价格行为：价格行为技能关闭，当前报告不生成支撑阻力约束。")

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
    enabled_skills: list[str] | None,
    custom_skills: list[dict[str, Any]] | None = None,
) -> str:
    enabled_set = set(enabled_skills or [])
    skills = [(item["name"], item["tool"], item["name"] in enabled_set, item["desc"]) for item in BASE_SKILLS]
    for item in custom_skills or []:
        skills.append((
            item.get("name", "custom_skill"),
            item.get("tool", "uploaded_skill"),
            item.get("name", "custom_skill") in enabled_set,
            item.get("desc", "用户上传的自定义 Skill"),
        ))
    items = []
    for name, tool, enabled, desc in skills:
        status = "已启用" if enabled else "已停用"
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
    count = len(skills)
    return (
        f'<div class="skill-count-bar">共 <b>{count}</b> 项技能</div>'
        '<div class="skill-grid">' + "\n".join(items) + "</div>"
    )


def _skill_choices(custom_skills: list[dict[str, Any]] | None = None) -> list[str]:
    choices = [item["name"] for item in BASE_SKILLS]
    for item in custom_skills or []:
        name = item.get("name")
        if name and name not in choices:
            choices.append(name)
    return choices


def _skill_upload_rules_html() -> str:
    return """
<div class="skill-upload-rules">
  <b>上传规则</b>
  <span>请上传单个 <code>SKILL.md</code> 文件。建议包含：技能名称、适用场景、输入要求、输出格式、限制条件。上传后会保存到 <code>data/uploaded_skills/</code> 并立即显示在 Mounted Skills 中；如需让 Agent 后端真实执行该技能，可后续再把说明转成 Python 工具实现。</span>
</div>
"""


def _on_mount_custom_skill(
    skill_md_file: str | None,
    custom_skills: list[dict[str, Any]] | None,
    enabled_skills: list[str] | None,
) -> tuple:
    custom_skills = list(custom_skills or [])
    enabled_skills = list(enabled_skills or [])
    if not skill_md_file:
        return (
            custom_skills,
            _skill_panel_html(enabled_skills, custom_skills),
            "❌ 请上传一个 SKILL.md 文件",
            None,
            gr.update(choices=_skill_choices(custom_skills), value=enabled_skills),
        )

    ok, message, record = _validate_and_install_skill_md(skill_md_file)
    if not ok:
        return (
            custom_skills,
            _skill_panel_html(enabled_skills, custom_skills),
            f"❌ {message}",
            None,
            gr.update(choices=_skill_choices(custom_skills), value=enabled_skills),
        )

    existing_tools = {item.get("tool") for item in custom_skills}
    if record["tool"] in existing_tools:
        status = f"ℹ️ `{record['name']}` 已挂载，已刷新当前显示"
        custom_skills = [item for item in custom_skills if item.get("tool") != record["tool"]]
    else:
        status = f"✅ 已挂载 SKILL.md：`{record['name']}`"
    custom_skills.append(record)
    choices = _skill_choices(custom_skills)
    if record["name"] not in enabled_skills:
        enabled_skills.append(record["name"])

    return (
        custom_skills,
        _skill_panel_html(enabled_skills, custom_skills),
        status,
        None,
        gr.update(choices=choices, value=enabled_skills),
    )


def _validate_and_install_skill_md(skill_md_file: str) -> tuple[bool, str, dict[str, Any]]:
    src = Path(str(skill_md_file))
    if src.name.lower() != "skill.md":
        return False, "文件名必须是 SKILL.md", {}

    try:
        content = src.read_text(encoding="utf-8")
    except Exception as exc:
        return False, f"读取 SKILL.md 失败: {type(exc).__name__}: {exc}", {}

    if len(content.strip()) < 20:
        return False, "SKILL.md 内容过短，请至少写明技能名称、适用场景和输出格式", {}

    skill_name = _extract_skill_md_name(content)
    slug = _slugify(skill_name)
    target_dir = UPLOADED_SKILLS_DIR / slug
    target_dir.mkdir(parents=True, exist_ok=True)
    dest = target_dir / "SKILL.md"
    try:
        shutil.copyfile(src, dest)
    except Exception as exc:
        return False, f"保存 SKILL.md 失败: {type(exc).__name__}: {exc}", {}

    size = dest.stat().st_size
    record = {
        "name": skill_name,
        "tool": f"skill_md::{slug}",
        "desc": f"SKILL.md · {size / 1024:.1f} KB · 当前首页演示会话",
    }
    return True, "ok", record


def _extract_skill_md_name(content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            name = stripped[2:].strip()
            if name:
                return name[:40]
    for line in content.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped.lstrip("#").strip()[:40] or "Uploaded Skill"
    return "Uploaded Skill"


def _slugify(text: str) -> str:
    raw = text.lower()
    slug = "".join(ch if ch.isalnum() else "_" for ch in raw)
    slug = "_".join(part for part in slug.split("_") if part)
    return slug[:48] or "uploaded_skill"
