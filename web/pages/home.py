"""
金融终端首页 (Terminal Home)
----------------------------
Live News Flash + Event Agent + Skill Manager.
面向演示场景，突出实时事件流、按需挂载技能和可审计分析过程。
"""

from datetime import datetime, timedelta
from html import escape
from typing import Any

import gradio as gr

from config.settings import settings
from config.runtime import runtime_config
from event_trigger.service import synthesize_news_brief
from event_trigger.models import MarketEvent, build_market_event, classify_event
from event_trigger.monitor import EventMonitor
from event_trigger.news import display_publication, news_keys, news_sort_key, is_feed_article
from skills.book_knowledge import search_finance_books
from skills.web_sources import search_financial_web


def build_home_page(session_state: gr.State, event_monitor: EventMonitor | None = None):
    """构建金融终端首页。"""

    # Static Gradio config is reused on every browser reload. Never embed a
    # startup news snapshot here; the load callback reads the current monitor.
    initial_news = []
    initial_rows = _news_rows(initial_news)

    gr.HTML(_hero_html(), elem_classes=["home-banner"])

    with gr.Row(equal_height=False):
        with gr.Column(scale=5):
            auto_snapshot = {}
            with gr.Row(elem_classes=["news-toolbar"]):
                refresh_btn = gr.Button("一键检查新快讯", variant="primary", size="sm", scale=1)
                auto_update = gr.Checkbox(
                    label="自动刷新新闻",
                    value=_auto_refresh_enabled(auto_snapshot),
                    interactive=False,
                    elem_classes=["skill-toggle", "news-auto-toggle"],
                )
            auto_feedback = gr.Markdown(
                "正在读取新闻状态…",
                elem_classes=["news-action-help"],
            )
            with gr.Row(elem_classes=["news-option-row"]):
                auto_analysis = gr.Checkbox(
                    label="自动解读重要新闻", value=False, interactive=bool(event_monitor),
                    elem_classes=["skill-toggle", "news-auto-toggle", "news-analysis-toggle"],
                )
                gr.Markdown(
                    "开启后自动调用模型解读新出现的重要新闻，可能会消耗 token。",
                    elem_classes=["news-option-note"],
                )
            debug_btn = gr.Button(
                "注入测试事件", size="sm",
                visible=bool(event_monitor and settings.EVENT_TRIGGER_DEBUG),
            )
            news_status = gr.Markdown("正在获取最新快讯…")
            monitor_status = gr.HTML(
                _monitor_status_html({})
            )

            news_table = gr.Dataframe(
                headers=["时间", "来源", "影响", "快讯"],
                datatype=["str", "str", "str", "str"],
                value=initial_rows,
                interactive=False,
                wrap=True,
                column_widths=["112px", "88px", "66px", "auto"],
                elem_classes=["news-flash-table"],
            )

            gr.HTML('<div class="terminal-section-title">SKILL 模块 · 分析工具</div>'
                    '<p class="news-action-help">点击卡片切换开关，用于随后点击新闻时的即时解读；已生成的报告不受影响。</p>')
            with gr.Row(elem_classes=["skill-controls"]):
                rag_enabled = gr.Checkbox(label="RAG 知识库\n查找金融书籍观点，补充判断依据", value=True, elem_classes=["skill-toggle"])
                web_enabled = gr.Checkbox(label="财经网页检索\n补充市场与行业背景，辅助理解新闻", value=True, elem_classes=["skill-toggle"])
                tech_enabled = gr.Checkbox(label="技术指标工具\n关注趋势与成交量，提示行情确认条件", value=True, elem_classes=["skill-toggle"])
                risk_enabled = gr.Checkbox(label="风险框架\n梳理风险与失效条件，避免片面判断", value=True, elem_classes=["skill-toggle"])

            skill_panel = gr.HTML(
                _skill_panel_html(True, True, True, True),
                elem_classes=["skill-manager-panel"],
            )

        with gr.Column(scale=7):
            event_header = gr.HTML(_event_header_html(None), padding=False)
            trace_panel = gr.HTML(_empty_trace_html(), padding=False)
            report_panel = gr.Markdown(
                "完成分析后，完整解读将在这里显示。",
                elem_classes=["event-report"],
            )

    news_state = gr.State(initial_news)
    analysis_view_state = gr.State({"mode": "idle"})

    refresh_btn.click(
        fn=lambda news: _on_refresh_news(event_monitor, news),
        inputs=[news_state],
        outputs=[news_table, news_state, news_status],
    )

    for toggle in [rag_enabled, web_enabled, tech_enabled, risk_enabled]:
        toggle.change(
            _skill_panel_html,
            inputs=[rag_enabled, web_enabled, tech_enabled, risk_enabled],
            outputs=[skill_panel],
        )

    def select_news(
        news,
        rag,
        web,
        tech,
        risk,
        evt: gr.SelectData,
    ):
        yield from _on_select_news(news, rag, web, tech, risk, evt, monitor=event_monitor)

    news_table.select(
        select_news,
        inputs=[news_state, rag_enabled, web_enabled, tech_enabled, risk_enabled],
        outputs=[event_header, trace_panel, report_panel, analysis_view_state],
    )

    if event_monitor is not None:
        auto_analysis.input(
            fn=lambda enabled: _set_auto_analysis(event_monitor, enabled),
            inputs=auto_analysis, outputs=auto_feedback, show_progress="hidden",
        )
        auto_update.input(
            fn=lambda enabled: _set_auto_update(event_monitor, enabled),
            inputs=auto_update, outputs=[monitor_status, auto_feedback],
            show_progress="hidden",
        )
        debug_btn.click(
            fn=lambda: _inject_monitor_test_event(event_monitor),
            outputs=[monitor_status],
        )
        monitor_timer = gr.Timer(value=10.0, active=False)
        monitor_timer.tick(
            fn=lambda *values: _monitor_ui_delta(
                event_monitor, *values
            ),
            inputs=[news_state, analysis_view_state, news_status, monitor_status,
                    event_header, trace_panel, report_panel, monitor_timer, auto_update, auto_feedback, auto_analysis],
            outputs=[
                news_table,
                news_state,
                news_status,
                monitor_status,
                event_header,
                trace_panel,
                report_panel,
                monitor_timer,
                auto_update,
                auto_feedback,
                auto_analysis,
            ],
            show_progress="hidden",
            trigger_mode="once",
        )

    def load_home():
        snapshot = event_monitor.snapshot() if event_monitor is not None else {}
        result = _home_load_outputs(event_monitor, snapshot=snapshot)
        return (*result, bool(snapshot.get("auto_analyze")), gr.update(active=True)) if event_monitor is not None else result

    outputs = [news_table, news_state, news_status, monitor_status, auto_update, auto_feedback]
    if event_monitor is not None:
        outputs.append(auto_analysis)
        outputs.append(monitor_timer)
    return load_home, outputs


def _home_load_outputs(monitor, *, snapshot=None):
    """One snapshot supplies the rows, count and status on every browser load."""
    if snapshot is None:
        snapshot = monitor.snapshot() if monitor else {}
    news = (_merge_news([_event_to_news(item) for item in snapshot.get("recent_events") or []], [])
            if monitor else _load_live_news())
    return (_news_rows(news), news, _news_status(news, snapshot), _monitor_status_html(snapshot),
            gr.update(value=_auto_refresh_enabled(snapshot), interactive=bool(monitor)),
            _auto_refresh_help(snapshot))


def _event_to_news(event: dict[str, Any]) -> dict[str, Any]:
    published_at = str(event.get("published_at") or "")
    display_time = display_publication(published_at)
    return {
        "event_id": event.get("event_id"),
        "time": display_time,
        "source": event.get("source") or "财经源",
        "title": event.get("title") or "",
        "summary": event.get("summary") or event.get("title") or "",
        "url": event.get("url") or "",
        "impact": event.get("severity") or "LOW",
        "category": event.get("category") or "other",
        "published_at": published_at,
        "fetched_at": event.get("fetched_at") or "",
        "tickers": event.get("tickers") or [],
        "benchmark": event.get("benchmark") or "^SSEC",
        "matched_terms": event.get("matched_terms") or [],
    }


def _relative_update_text(value: str | None, now: datetime | None = None) -> str:
    if not value:
        return "尚未更新"
    try:
        normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
        updated = datetime.fromisoformat(normalized)
        current = now or datetime.now().astimezone()
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=current.tzinfo)
        updated = updated.astimezone(current.tzinfo)
        elapsed = max(0, int((current - updated).total_seconds()))
    except Exception:
        return "尚未更新"
    if elapsed < 60:
        return f"{elapsed} 秒前更新"
    if elapsed < 3600:
        return f"{max(1, elapsed // 60)} 分钟前更新"
    if updated.date() == current.date():
        return f"今天 {updated:%H:%M} 更新"
    if updated.date() == (current - timedelta(days=1)).date():
        return f"昨天 {updated:%H:%M} 更新"
    return f"{updated:%m月%d日 %H:%M} 更新"


def _monitor_status_html(snapshot: dict[str, Any], now: datetime | None = None) -> str:
    health = snapshot.get("source_health") or {}
    checked_sources = [info for info in health.values() if isinstance(info, dict)]
    all_unavailable = bool(checked_sources) and not any(info.get("ok") for info in checked_sources)
    badges = []
    # This is status feedback, not another action: hide it when auto refresh is off.
    if _auto_refresh_enabled(snapshot):
        if not checked_sources:
            overall_text, overall_class = "正在连接新闻源", "waiting"
        elif all_unavailable:
            overall_text, overall_class = "刷新暂不可用", "error"
        elif not all(info.get("ok") for info in checked_sources):
            overall_text, overall_class = "部分新闻源暂不可用", "warning"
        else:
            overall_text, overall_class = "自动刷新正常", "good"
        badges.append(f'<span class="monitor-badge {overall_class}">{overall_text}</span>')
    for source in ("财联社", "新浪财经"):
        info = health.get(source)
        if info is None:
            text, css_class = f"{source}等待连接", "waiting"
        elif info.get("ok"):
            text, css_class = f"{source}已连接", "good"
        else:
            text, css_class = f"{source}暂不可用", "error"
        badges.append(f'<span class="monitor-badge {css_class}">{text}</span>')

    updated_text = _relative_update_text(snapshot.get("last_poll_at") if snapshot else None, now)
    badges.append(f'<span class="monitor-badge time">{escape(updated_text)}</span>')
    return '<div class="monitor-status-badges">' + "".join(badges) + "</div>"


PROCESS_STAGES = [
    ("读取新闻", "核对事件内容、发布时间与来源。"),
    ("查找书籍依据", "查找与事件相关的金融理论。"),
    ("回看历史表现", "对照过去类似事件后的市场表现。"),
    ("补充背景", "核对相关政策、行业和市场背景。"),
    ("评估市场影响", "结合当前走势评估影响方向与持续性。"),
    ("检查风险", "检查波动、趋势失效和持仓风险。"),
    ("形成结论", "汇总判断依据与条件式应对参考。"),
]

_PHASE_TO_STAGE = {
    "建立新闻基线": "读取新闻",
    "建立基线": "读取新闻",
    "已捕获": "读取新闻",
    "知识检索": "查找书籍依据",
    "历史复盘": "回看历史表现",
    "智能研判": "评估市场影响",
    "报告完成": "形成结论",
    "分析失败": "形成结论",
    "暂未完成": "形成结论",
}


def _monitor_trace_html(
    snapshot: dict[str, Any],
    report_status: str = "analyzing",
    event_id: str | None = None,
    phases: list[str] | None = None,
) -> str:
    if phases is not None:
        # These are start notifications, not claims that a tool found evidence.
        labels = list(dict.fromkeys(phases))
        if report_status in {"complete", "failed"}:
            labels = [label for label in labels if label != "形成结论"]
            labels.append("形成结论")
        if not labels:
            return _trace_html([_trace_step("准备解读", "正在准备这条新闻的解读。", "thinking")])
        descriptions = dict(PROCESS_STAGES)
        steps = []
        for i, label in enumerate(labels):
            is_last = i == len(labels) - 1
            css = "tool_result success"
            if is_last and report_status == "analyzing":
                css = "thinking"
            elif is_last and report_status == "failed":
                css = "tool_result failure"
            body = descriptions.get(label, "正在整理相关资料。")
            if is_last and report_status == "complete":
                body = "本次整理已结束，请查看下方内容及其说明。"
            elif is_last and report_status == "failed":
                body = "本次未能完成解读，请稍后再试。"
            display_label = "查找参考资料" if label == "查找书籍依据" else label
            steps.append(_trace_step(display_label, body, css))
        return _trace_html(steps)
    current = _PHASE_TO_STAGE.get(str(snapshot.get("phase") or ""), str(snapshot.get("phase") or "读取新闻"))
    if event_id and snapshot.get("analyzing_event_id") != event_id and report_status == "analyzing":
        current = "读取新闻"
    current_index = next((i for i, (label, _) in enumerate(PROCESS_STAGES) if label == current), 0)
    steps = []
    for index, (label, body) in enumerate(PROCESS_STAGES):
        if report_status == "complete" or index < current_index:
            css_class = "tool_result success"
        elif report_status == "failed" and index == current_index:
            css_class = "tool_result failure"
        elif index == current_index:
            css_class = "thinking"
        else:
            css_class = "pending"
        steps.append(_trace_step(label, body, css_class))
    return _trace_html(steps)


def _set_auto_update(monitor, enabled):
    monitor.set_auto_update(bool(enabled))
    snapshot = monitor.snapshot()
    return _monitor_status_html(snapshot), _auto_refresh_help(snapshot)


def _auto_refresh_enabled(snapshot):
    return bool(snapshot.get("running") and snapshot.get("auto_update", True))


def _auto_refresh_help(snapshot):
    if _auto_refresh_enabled(snapshot):
        return ("每 30 秒刷新新闻；新出现的重要新闻将自动解读。" if snapshot.get("auto_analyze")
                else "每 30 秒刷新新闻，点击新闻可按需生成解读。")
    return "自动刷新已暂停，点击「一键检查新快讯」获取最新内容。"


def _set_auto_analysis(monitor, enabled):
    monitor.set_auto_analyze(bool(enabled))
    return _auto_refresh_help(monitor.snapshot())


def _monitor_ui_delta(monitor, current_news, view_state, news_status,
                      monitor_status, header, trace, report, interval, auto_value=None, feedback_value=None, analysis_value=None):
    """Compare against this browser's displayed values, never a shared cache.

    Passing current outputs as inputs also handles manual refresh/selection:
    a previous timer result cannot suppress a newly selected report's updates.
    """
    snapshot = monitor.snapshot()
    proposed = _monitor_ui_tick(monitor, current_news, view_state, snapshot=snapshot)
    current = (_news_rows(current_news or []), current_news, news_status,
               monitor_status, header, trace, report)
    updates = tuple(gr.skip() if value == old else value
                    for value, old in zip(proposed, current))
    busy = bool(snapshot.get("analyzing") or
                (snapshot.get("queue_size") and snapshot.get("auto_analyze", False)))
    next_interval = 2.0 if busy else 10.0
    result = (*updates, gr.skip() if interval == next_interval else next_interval)
    if auto_value is not None:
        enabled = _auto_refresh_enabled(snapshot)
        result += (gr.skip() if enabled == auto_value else enabled,)
    if feedback_value is not None:
        feedback = _auto_refresh_help(snapshot)
        result += (gr.skip() if feedback == feedback_value else feedback,)
    if analysis_value is not None:
        enabled = bool(snapshot.get("auto_analyze"))
        result += (gr.skip() if enabled == analysis_value else enabled,)
    return result


def _monitor_ui_tick(
    monitor: EventMonitor,
    current_news: list[dict[str, Any]] | None,
    view_state: dict[str, Any] | str | None = None,
    *,
    view_mode: str | None = None,
    snapshot: dict | None = None,
) -> tuple:
    if view_state is None and view_mode is not None:
        view_state = view_mode
    snapshot = monitor.snapshot() if snapshot is None else snapshot
    monitored_news = [_event_to_news(item) for item in snapshot.get("recent_events") or []]
    # The monitor is authoritative; never reinsert browser startup/search data.
    news = _merge_news(monitored_news, [])
    mode = view_state.get("mode") if isinstance(view_state, dict) else view_state
    event_id = view_state.get("event_id") if isinstance(view_state, dict) else None
    if mode == "auto" and event_id:
        header_output, trace_output, report_output = _monitor_report_outputs(
            monitor, snapshot, str(event_id)
        )
    else:
        # 自动检查只刷新新闻和状态，不打断用户当前阅读内容。
        header_output = trace_output = report_output = gr.skip()
    return (
        _news_rows(news),
        news,
        _news_status(news, snapshot),
        _monitor_status_html(snapshot),
        header_output,
        trace_output,
        report_output,
    )


def _monitor_report_outputs(
    monitor: EventMonitor,
    snapshot: dict[str, Any],
    event_id: str,
) -> tuple[str | dict, str | dict, str | dict]:
    cached = monitor.get_event_report(event_id)
    if not cached:
        return gr.skip(), gr.skip(), gr.skip()
    raw_event = next(
        (item for item in snapshot.get("recent_events") or [] if item.get("event_id") == event_id),
        None,
    )
    event = _event_to_news(raw_event) if raw_event else None
    status = str(cached.get("status") or "analyzing")
    return (
        _event_header_html(event),
        _monitor_trace_html(snapshot, status, event_id, cached.get("phases")),
        _visible_report(cached),
    )


def _visible_report(cached):
    """Only terminal records may supply report content to the reader."""
    if cached.get("status") in {"complete", "failed"}:
        return cached.get("report") or "本次解读暂未完成，请稍后再试。"
    return "解读生成中，完成后将在这里显示。"


def _merge_news(
    monitored_news: list[dict[str, Any]],
    current_news: list[dict[str, Any]],
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Prefer current records, match all stable keys, then sort by publication."""
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in [*monitored_news, *current_news]:
        keys = news_keys(item)
        if not keys or keys.intersection(seen):
            seen.update(keys)
            continue
        seen.update(keys)
        merged.append(item)
    return sorted(merged, key=news_sort_key, reverse=True)[:limit]


def _inject_monitor_test_event(monitor: EventMonitor) -> str:
    monitor.inject_test_event()
    return _monitor_status_html(monitor.snapshot())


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
      <div class="terminal-kicker">REAL-TIME MARKET INTELLIGENCE</div>
      <h2>实时财经快讯 · 重要事件深度解读</h2>
      <p>持续关注市场动态，结合书籍观点、历史表现与当前行情，帮助你更快看懂新闻影响。</p>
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
    """Standalone-page fallback; never invent publication times or demo news."""
    query = "A股 美股 宏观 半导体 汇率 消费电子 市场 快讯"
    try:
        payload = search_financial_web(query, sources=["cls", "sina", "quantpedia"], top_k=10)
        results = payload.get("results", []) if payload.get("success") else []
    except Exception:
        results = []

    news = []
    for item in results:
        title = str(item.get("title") or "").strip()
        if not is_feed_article(title, str(item.get("url") or "")):
            continue
        news.append(_normalize_news_item({
            "source": item.get("source") or "财经源",
            "title": title,
            "summary": item.get("summary") or title,
            "url": item.get("url") or "",
            "published_at": item.get("published_at") or "",
        }))

    return _merge_news(news, [], limit=10)


def _news_item_to_market_event(item: dict[str, Any]) -> MarketEvent:
    published_at = str(item.get("published_at") or "").strip()
    source = str(item.get("source") or "财经源")
    url = str(item.get("url") or "")
    source_id = str(item.get("source_id") or url)
    if source == "财联社" and "/detail/" in url:
        cls_id = url.rsplit("/detail/", 1)[-1].split("?", 1)[0].strip("/")
        if cls_id.isdigit():
            source_id = cls_id
    event = build_market_event(
        source=source,
        source_id=source_id,
        title=str(item.get("title") or ""),
        summary=str(item.get("summary") or item.get("title") or ""),
        url=url,
        published_at=published_at,
        fetched_at=str(item.get("fetched_at") or datetime.now().astimezone().isoformat(timespec="seconds")),
    )
    if item.get("event_id"):
        event.event_id = str(item["event_id"])
    return event


def _normalize_news_item(item: dict[str, Any]) -> dict[str, Any]:
    event = _news_item_to_market_event(item)
    normalized = _event_to_news(event.to_dict())
    return normalized


def _estimate_impact(text: str) -> str:
    """Backward-compatible wrapper backed by the shared event classifier."""
    return str(classify_event(text).get("severity") or "LOW")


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


def _news_status(news: list[dict[str, Any]], snapshot=None) -> str:
    if not news:
        snapshot = snapshot or {}
        if snapshot.get("running") and snapshot.get("auto_update", True) and not snapshot.get("source_health"):
            return "正在获取最新快讯…"
        return "暂无可显示的快讯，可点击「一键检查新快讯」重试。"
    return f"共 {len(news)} 条新闻 · 点击新闻查看解读"


def _on_refresh_news(monitor=None, current_news=None) -> tuple:
    if monitor is None:
        news = _load_live_news()
    else:
        # Manual refresh uses the same source/deduplication/analysis path as auto refresh.
        # Start the worker if launch configuration disabled automatic monitoring,
        # but do not silently enable periodic requests.
        if not monitor.snapshot().get("running"):
            monitor.set_auto_update(False)
            monitor.start()
        monitor.poll_once()
        fresh = [_event_to_news(item) for item in monitor.snapshot().get("recent_events") or []]
        news = _merge_news(fresh, [])
    return _news_rows(news), news, _news_status(news)


def _on_select_news(
    news: list[dict[str, Any]],
    rag_enabled: bool,
    web_enabled: bool,
    tech_enabled: bool,
    risk_enabled: bool,
    evt: gr.SelectData,
    monitor: EventMonitor | None = None,
):
    idx = 0
    if evt and evt.index is not None:
        idx = evt.index[0] if isinstance(evt.index, (tuple, list)) else int(evt.index)
    if not news:
        yield (_event_header_html(None), _empty_trace_html(),
               "暂无可解读的快讯，请先获取新闻。", {"mode": "idle"})
        return
    raw_item = news[max(0, min(idx, len(news) - 1))]
    market_event = _news_item_to_market_event(raw_item)
    item = {
        **raw_item,
        "event_id": market_event.event_id,
        "impact": market_event.severity,
        "category": market_event.category,
        "published_at": market_event.published_at,
        "benchmark": market_event.benchmark,
        "tickers": market_event.tickers,
    }

    header = _event_header_html(item)
    event_id = market_event.event_id
    cached = monitor.get_event_report(event_id) if monitor and event_id else None
    if monitor and not cached and market_event.severity == "HIGH":
        cached = monitor.submit_for_analysis(market_event)
    if cached:
        snapshot = monitor.snapshot()
        status = str(cached.get("status") or "analyzing")
        yield (
            header,
            _monitor_trace_html(snapshot, status, event_id, cached.get("phases")),
            _visible_report(cached),
            {"mode": "auto", "event_id": event_id},
        )
        return

    config = runtime_config.snapshot()
    view_state = {"mode": "manual"}
    steps = [_trace_step("读取新闻", "已读取新闻原文与来源。", "tool_result success")]
    yield header, _trace_html(steps), "解读生成中，完成后将在这里显示。", view_state
    tags = _extract_tags(item)
    rag_results = []
    if rag_enabled:
        steps.append(_trace_step("查找参考资料", "正在查找可能相关的书籍资料。", "thinking"))
        yield header, _trace_html(steps), gr.skip(), view_state
        try:
            rag_payload = search_finance_books(item.get("title", ""), top_k=3)
            rag_results = rag_payload.get("results", []) if rag_payload.get("success") else []
        except Exception:
            rag_results = []
        steps[-1] = _trace_step("查找参考资料", "资料检索已结束，仅在直接相关时引用。" if rag_results else
                                "未找到可用的书籍资料，将以新闻事实为主。", "tool_result success")

    background = []
    if web_enabled and config.api_key:
        steps.append(_trace_step("核对新闻背景", "正在查找相关公开信息。", "thinking"))
        yield header, _trace_html(steps), gr.skip(), view_state
        try:
            payload = search_financial_web(item.get("title", ""), sources=["cls", "sina"], top_k=3)
            background = payload.get("results", []) if payload.get("success") else []
        except Exception:
            background = []
        steps[-1] = _trace_step("核对新闻背景", "已收集公开资料，仍需核对其关联。" if background else
                                "暂无可用的补充背景。", "tool_result success")

    result = ""
    note = "未连接 AI 服务，以下为基础新闻摘要，尚未核验当前行情。"
    if config.api_key:
        steps.append(_trace_step("生成完整解读", "正在整理事件影响、依据和不确定性。", "thinking"))
        yield header, _trace_html(steps), gr.skip(), view_state
        try:
            result = synthesize_news_brief(item, config=config, books=rag_results,
                                           background=background, tech=tech_enabled, risk=risk_enabled)
            note = "综合解读未通过内容检查，以下为基础新闻摘要。"
        except Exception:
            note = "综合解读服务暂不可用，以下为基础新闻摘要。"
        steps[-1] = _trace_step("生成完整解读", "解读已完成。" if result else
                                "本次未能完成综合解读，改为提供基础摘要。",
                                "tool_result success" if result else "tool_result failure")
    else:
        steps.append(_trace_step("整理基础摘要", "未连接 AI 服务，已完成基础整理。", "tool_result success"))
    if not result:
        result = _final_report(item, tags, rag_enabled, rag_results, web_enabled, tech_enabled, risk_enabled)
        result = f"> {note}\n\n{result}"
    yield header, _trace_html(steps), result, view_state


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
        title = "请选择一条新闻"
        meta = "点击左侧新闻即可查看解读"
        impact = "IDLE"
    else:
        title = item.get("title", "")
        meta = f"{item.get('time', '')} · {item.get('source', '')}"
        impact = item.get("impact", "LOW")
    impact_labels = {"HIGH": "高", "MED": "中", "LOW": "低", "IDLE": "待选择"}
    impact_label = impact_labels.get(str(impact), "待评估")
    return f"""
<div class="event-agent-header">
  <div>
    <div class="terminal-section-title">重要事件研判 · 分析进展</div>
    <h3>{escape(title)}</h3>
    <p>{escape(meta)}</p>
  </div>
  <span class="impact-pill impact-{escape(str(impact).lower())}">新闻重要性：{escape(impact_label)}
    <span class="importance-help"><button type="button" class="importance-help-trigger" aria-label="新闻重要性说明" aria-describedby="news-importance-tooltip">?</button><span id="news-importance-tooltip" role="tooltip">系统根据新闻内容评估的重要程度，不代表涨跌方向或投资建议。</span></span>
  </span>
</div>
"""


def _empty_trace_html() -> str:
    return """
<div class="event-trace-empty">
  <b>分析进度</b>
  <span>选择新闻后，这里会显示分析步骤。</span>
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

    lines = [
        "## 基础新闻摘要",
        "",
        f"**快讯**：{title}",
        f"**来源**：{item.get('source', '公开财经来源')}",
        "",
        "### 1. 核心结论",
        "这条快讯提供了一条观察线索，但仅凭新闻标题和主题标签，无法确认市场涨跌方向。",
        "",
        "### 2. 可能影响",
        f"- **关注范围**：{', '.join(tags)}相关行业、指数与市场风险偏好。",
        "- 尚未核对新闻是否已被市场提前反映，也未获取当前价格与成交量。",
        "",
        "### 3. 判断依据",
        f"- **新闻事实**：{item.get('source', '公开财经来源')}发布“{title}”。",
    ]

    lines.append("- 本摘要只整理现有快讯，不将检索命中或行业标签当作市场判断的证据。")

    lines.extend([
        "",
        "### 4. 接下来关注",
        "- 相关指数与板块能否同向运行，并出现成交量配合。",
        "- 龙头个股是否强于板块，而不是只有少数标的短暂冲高。",
        "- 后续公告或同主题新闻能否进一步确认事件影响。",
        "",
        "### 5. 应对参考",
        "- **已有持仓**：先核对持仓与事件的实际关联；本摘要未结合个人仓位与风险承受能力。",
        "- **尚未持仓**：先查阅原始消息和最新行情，不将基础摘要作为买卖依据。",
        "",
        "### 6. 风险提醒",
        "- 快讯可能缺少背景或后续修正信息；尚未验证的影响不能当作已经发生的事实。",
        "",
        "> 本报告仅供研究参考，不构成投资建议。",
    ])

    return "\n".join(lines)


def _skill_panel_html(
    rag_enabled: bool,
    web_enabled: bool,
    tech_enabled: bool,
    risk_enabled: bool,
) -> str:
    count = sum(bool(value) for value in [rag_enabled, web_enabled, tech_enabled, risk_enabled])
    return (f'<p class="news-action-help" role="status" aria-live="polite">'
            f'已开启 {count} / 4 项 · 基础新闻解读始终可用。'
            '重要事件的自动报告使用独立的分析设置。</p>')
