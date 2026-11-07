"""Public progress derived from actual stream events, never model private thoughts."""
from html import escape


TOOL_LABELS = {
    "fetch_historical_data": "获取行情数据",
    "calculate_technical_indicators": "计算技术指标",
    "analyze_price_action": "分析价格行为",
    "generate_trading_signal": "整理交易信号",
    "search_finance_books": "查找参考资料",
    "search_financial_web": "查询公开资料",
    "fetch_financial_source_url": "核对来源网页",
}


def render_trace(events: list[dict]) -> str:
    rows = []
    status, headline, detail = "idle", "等待提问", "发送问题后，资料查询与处理进度将在这里实时显示。"
    queries = finished = 0
    phase = None

    def finish_phase():
        nonlocal phase
        if phase is not None:
            rows[phase]["state"] = "done"
            phase = None

    for event in events:
        kind = event.get("type")
        if kind == "session_start":
            status, headline, detail = "active", "正在准备", "正在建立本次对话的分析上下文。"
        elif kind in {"step_summary", "mode_switch"}:
            finish_phase()
            title = "整理最终回复" if event.get("mode") == "force_summary" else "分析问题"
            if kind == "mode_switch":
                title = "调整连接方式"
            rows.append(dict(title=title, state="active", step=event.get("step"), tool=None))
            phase = len(rows) - 1
            status, headline, detail = "active", title, "根据已有信息，确定下一步需要核对的内容。"
        elif kind == "thinking":
            finish_phase()
            status, headline, detail = "active", "整理分析结果", "正在衔接资料查询与回复生成。"
        elif kind == "context":
            finish_phase()
            status, headline, detail = "active", "整理上下文", "保留关键信息，整理完成后将继续分析。"
        elif kind == "tool_call":
            finish_phase()
            tool = event.get("tool_name", "")
            title = TOOL_LABELS.get(tool, "查询相关资料")
            rows.append(dict(title=title, state="active", step=event.get("step"), tool=tool))
            queries += 1
            status, headline, detail = "active", title, "查询进行中，收到结果后会更新此步骤。"
        elif kind == "tool_result":
            tool = event.get("tool_name", "")
            match = next((r for r in reversed(rows) if r["tool"] == tool and r["state"] == "active"
                          and r["step"] == event.get("step")), None)
            if match is None:
                match = dict(title=TOOL_LABELS.get(tool, "查询相关资料"), step=event.get("step"), tool=tool)
                rows.append(match)
                queries += 1
            match["state"] = "done" if event.get("success") else "warning"
            if event.get("success"):
                finished += 1
            status, headline, detail = "active", "继续分析", "查询结果已返回，正在整理可用信息。"
        elif kind == "error":
            if phase is not None:
                rows[phase]["state"] = "warning"
                phase = None
            rows.append(dict(title="本次处理遇到问题", state="warning", step=event.get("step"), tool=None))
            status, headline, detail = "active", "正在处理异常", "最终结果以对话区显示的回复为准。"
        elif kind in {"final", "interrupted"}:
            complete = kind == "final" and bool(str(event.get("content", "")).strip())
            if complete:
                finish_phase()
            elif phase is not None:
                rows[phase]["state"] = "warning"
                phase = None
            for row in rows:
                if row["state"] == "active":
                    row["state"] = "unknown"  # A final reply is not proof that a tool succeeded.
            status = "complete" if complete else "warning"
            headline = "回复已生成" if complete else "回复未完成"
            detail = "完整内容请在对话区阅读。" if complete else "请检查连接设置后重试，你的问题仍保留在对话中。"
    if status == "complete" and any(r["state"] in {"warning", "unknown"} for r in rows):
        detail = "部分查询或处理未完成，请留意回复中的限制说明。"
    counts = f"资料查询 {finished} / {queries}" if queries else "本次对话的执行记录"
    labels = {"done": "已完成", "active": "进行中", "warning": "未完成", "unknown": "未收到结果"}
    rendered = []
    for index, row in enumerate(rows, 1):
        step = row.get("step")
        step_label = f"第 {step} 轮 · " if isinstance(step, int) and step > 0 else ""
        rendered.append(
            f'<li class="trace-item {row["state"]}"><span class="trace-marker">{index:02}</span>'
            f'<div><div class="trace-item-title">{escape(row["title"])}</div>'
            f'<div class="trace-item-meta">{step_label}{labels[row["state"]]}</div></div></li>'
        )
    return (
        f'<section class="chat-trace-view {status}">'
        f'<div class="trace-summary" role="status" aria-live="polite">'
        f'<div class="trace-eyebrow"><span class="trace-status-dot"></span>执行状态</div>'
        f'<h4>{headline}</h4><p>{detail}</p></div>'
        f'<div class="trace-counter">{counts}</div>'
        f'<ol class="trace-timeline">{"".join(rendered)}</ol>'
        '<div class="trace-footnote">展示实际执行进度，不代表结论已经核实。</div></section>'
    )
