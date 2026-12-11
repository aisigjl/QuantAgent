"""研究对话工作台，包含会话列表、聊天区和分析过程。"""

import time
from html import escape

import gradio as gr

from agent.core import sanitize_model_content
from web.utils.persistence import (
    create_chat_session,
    delete_chat_session,
    list_chat_sessions,
    load_chat_session,
    save_chat_session,
)

_step_start_times: dict = {}


def build_chat_page(session_state: gr.State) -> None:
    """构建对话页面"""
    initial_chat = load_chat_session()
    initial_messages = initial_chat.get("messages", [])
    initial_choices = _chat_session_choices()

    with gr.Row(equal_height=False, elem_id="chat-workspace"):
        with gr.Column(min_width=0, elem_id="chat-sidebar"):
            new_chat_btn = gr.Button(
                "新建对话", variant="secondary", size="sm", elem_id="chat-new-session"
            )
            chat_sessions = gr.Radio(
                label="历史会话",
                choices=initial_choices,
                value=initial_chat["id"],
                interactive=True,
                min_width=0,
                elem_id="chat-history",
            )
            delete_chat_btn = gr.Button(
                "删除当前会话", variant="secondary", size="sm", elem_id="chat-delete-session"
            )

        with gr.Column(min_width=0, elem_id="chat-main"):
            chatbot = gr.Chatbot(
                label="研究对话",
                height="var(--qa-chat-height)",
                autoscroll=True,
                show_label=False,
                placeholder="输入股票代码或研究问题，开始对话。",
                value=initial_messages,
                elem_id="chat-transcript",
            )
            with gr.Row(elem_id="chat-composer"):
                msg_input = gr.Textbox(
                    label="研究问题",
                    placeholder="例如：分析 000008 近三个月的走势",
                    min_width=0,
                    show_label=False,
                )
                send_btn = gr.Button("发送", variant="primary", scale=0, min_width=0)

            with gr.Row(elem_id="chat-utilities"):
                clear_btn = gr.Button("清空消息", variant="secondary", size="sm", scale=0, min_width=0)
                gr.Markdown(
                    "`000008 近3个月` · `000021 近半年` · `对比 000008 和 000021`",
                )

        with gr.Column(min_width=0, elem_id="chat-trace", elem_classes=["qa-panel"]):
            gr.HTML("<h2>分析过程</h2>", elem_classes=["qa-panel-heading"])
            steps_panel = gr.HTML(_trace_empty(), elem_id="chat-trace-content")
            stats_bar = gr.Markdown("")

    # ================================================================
    # 事件处理
    # ================================================================

    def on_send(message: str, history: list, session):
        """流式处理用户消息"""
        session = _ensure_session_loaded(session, history)
        if not message or not message.strip():
            yield history, "", _trace_empty(), "", gr.update(choices=_chat_session_choices(), value=session.current_chat_id), session
            return

        history.append({"role": "user", "content": message})
        session.chat_messages = list(history)
        _step_start_times.clear()

        try:
            from platform_app.classic_bridge import chat_adapter
            agent = chat_adapter(history[:-1]) or session.agent
        except Exception as e:
            history.append({"role": "assistant", "content": f"Agent 初始化失败: {e}\n请先在配置页设置 LLM。"})
            _persist_current_chat(session, history)
            yield history, "", _trace_error(str(e)), "", gr.update(choices=_chat_session_choices(), value=session.current_chat_id), session
            return

        trace_lines = []
        final_content = ""
        stats_text = ""
        current_ticker = ""
        last_ui_update = 0.0

        try:
            for event in agent.chat_stream(message):
                trace_lines.append(_render_event(event))

                # 每收到一个事件，更新界面
                history_copy = list(history)

                # 工具调用时在聊天中给进度提示
                if event.get("type") == "tool_call":
                    history_copy.append({"role": "assistant", "content": f"`{_tool_label(event.get('tool_name', ''))}...`"})
                elif event.get("type") == "final":
                    final_content = sanitize_model_content(event.get("content", ""))
                    stats = event.get("stats", {})
                    stats_text = (
                        f"`{stats.get('total_steps', '?')}` 步 · "
                        f"`{stats.get('tool_calls', '?')}` 调用 · "
                        f"`{stats.get('total_tokens', '?')}` tokens"
                    )
                    # 移除进度提示，写入最终回复
                    history_copy = [m for m in history_copy if m.get("role") != "assistant" or not str(m.get("content", "")).startswith("`")]
                    history_copy.append({"role": "assistant", "content": final_content})

                now = time.monotonic()
                should_update = event.get("type") in {"final", "error", "tool_call", "tool_result", "mode_switch"}
                if should_update or now - last_ui_update >= 0.25:
                    last_ui_update = now
                    yield history_copy, "", _trace_html(trace_lines), stats_text, gr.update(choices=_chat_session_choices(), value=session.current_chat_id), session

        except Exception as e:
            history.append({"role": "assistant", "content": f"异常: {e}"})
            trace_lines.append(
                f'<div class="react-step error">'
                f'<div class="step-header">ERROR</div>'
                f'<div class="step-body">{escape(str(e))}</div></div>'
            )
            _persist_current_chat(session, history)
            yield history, "", _trace_html(trace_lines), stats_text, gr.update(choices=_chat_session_choices(), value=session.current_chat_id), session
            return

        if final_content:
            history.append({"role": "assistant", "content": final_content})
        session.chat_messages = list(history)
        saved = _persist_current_chat(session, history)
        yield history, "", _trace_html(trace_lines), stats_text, gr.update(choices=_chat_session_choices(), value=saved.get("id")), session

    def on_clear(session) -> tuple:
        session = _ensure_session_loaded(session, [])
        if session is not None:
            session.clear_chat()
            saved = _persist_current_chat(session, [])
            return [], _trace_empty(), "", gr.update(choices=_chat_session_choices(), value=saved.get("id")), session
        return [], _trace_empty(), "", gr.update(choices=_chat_session_choices()), session

    def on_new_chat(session) -> tuple:
        new_chat = create_chat_session()
        if session is not None:
            session.load_chat(new_chat["id"], [])
        return [], _trace_empty(), "", gr.update(choices=_chat_session_choices(), value=new_chat["id"]), session

    def on_select_chat(chat_id: str, session) -> tuple:
        selected = load_chat_session(chat_id)
        messages = selected.get("messages", [])
        if session is not None:
            session.load_chat(selected["id"], messages)
        return messages, _trace_empty(), "", gr.update(choices=_chat_session_choices(), value=selected["id"]), session

    def on_delete_chat(chat_id: str, session) -> tuple:
        selected = delete_chat_session(chat_id) if chat_id else load_chat_session()
        messages = selected.get("messages", [])
        if session is not None:
            session.load_chat(selected["id"], messages)
        return messages, _trace_empty(), "", gr.update(choices=_chat_session_choices(), value=selected["id"]), session

    # ---- 事件绑定 ----
    send_btn.click(
        on_send,
        inputs=[msg_input, chatbot, session_state],
        outputs=[chatbot, msg_input, steps_panel, stats_bar, chat_sessions, session_state],
    )
    msg_input.submit(
        on_send,
        inputs=[msg_input, chatbot, session_state],
        outputs=[chatbot, msg_input, steps_panel, stats_bar, chat_sessions, session_state],
    )
    clear_btn.click(
        on_clear,
        inputs=[session_state],
        outputs=[chatbot, steps_panel, stats_bar, chat_sessions, session_state],
    )
    new_chat_btn.click(
        on_new_chat,
        inputs=[session_state],
        outputs=[chatbot, steps_panel, stats_bar, chat_sessions, session_state],
    )
    chat_sessions.input(
        on_select_chat,
        inputs=[chat_sessions, session_state],
        outputs=[chatbot, steps_panel, stats_bar, chat_sessions, session_state],
    )
    delete_chat_btn.click(
        on_delete_chat,
        inputs=[chat_sessions, session_state],
        outputs=[chatbot, steps_panel, stats_bar, chat_sessions, session_state],
    )


# ================================================================
# 事件渲染
# ================================================================

def _render_event(event: dict) -> str:
    """将单个 ReAct 事件渲染为 HTML 行"""
    etype = event.get("type", "")
    step = event.get("step", "·")

    if etype == "session_start":
        mode = event.get("mode", "auto")
        model = event.get("model", "")
        return (
            f'<div class="chat-trace-meta">{escape(str(model))} · {escape(str(mode))}</div>'
        )

    elif etype == "thinking":
        finish = event.get("finish_reason", "")
        label = "DECIDE" if finish == "stop" else "REASON"
        return (
            f'<div class="react-step thinking">'
            f'<div class="step-header">{label}</div>'
            f'</div>'
        )

    elif etype == "tool_call":
        tool = escape(str(event.get("tool_name", "?")))
        return (
            f'<div class="react-step tool_call">'
            f'<div class="step-header">CALL &nbsp; {tool}</div>'
            f'</div>'
        )

    elif etype == "tool_result":
        success = event.get("success", False)
        summary = escape(str(event.get("summary", ""))[:250])
        css = "success" if success else "failure"
        label = "OK" if success else "FAIL"
        return (
            f'<div class="react-step tool_result {css}">'
            f'<div class="step-header">{label} &nbsp; {summary[:100]}</div>'
            f'</div>'
        )

    elif etype == "mode_switch":
        fr = event.get("from", "?")
        to = event.get("to", "?")
        return (
            f'<div class="react-step tool_call">'
            f'<div class="step-header">SWITCH &nbsp; {escape(str(fr))} → {escape(str(to))}</div>'
            f'</div>'
        )

    elif etype == "error":
        msg = escape(str(event.get("message", ""))[:200])
        return (
            f'<div class="react-step error">'
            f'<div class="step-header">ERROR</div>'
            f'<div class="step-body">{msg}</div></div>'
        )

    elif etype == "final":
        stats = event.get("stats", {})
        return (
            '<div class="chat-trace-meta chat-trace-total">'
            f'{stats.get("total_steps","?")} STEPS &nbsp;·&nbsp; '
            f'{stats.get("tool_calls","?")} CALLS &nbsp;·&nbsp; '
            f'{stats.get("total_tokens","?")} TOKENS</div>'
        )

    return ""


def _trace_html(lines: list[str]) -> str:
    if not lines:
        return _trace_empty()
    return '<div class="steps-container">' + "\n".join(lines) + "</div>"


def _trace_empty() -> str:
    return '<div class="chat-trace-empty">发送消息后，工具调用和结果会显示在这里。</div>'


def _trace_error(error: str) -> str:
    return (
        f'<div class="react-step error">'
        f'<div class="step-header">ERROR</div>'
        f'<div class="step-body">{escape(str(error)[:200])}</div></div>'
    )


def _tool_label(name: str) -> str:
    return {
        "fetch_historical_data": "获取行情数据",
        "calculate_technical_indicators": "计算技术指标",
        "analyze_price_action": "价格行为分析",
        "generate_trading_signal": "生成交易信号",
        "search_finance_books": "检索书籍知识库",
        "search_financial_web": "检索金融网站",
        "fetch_financial_source_url": "读取来源网页",
    }.get(name, name)


def _chat_session_choices() -> list[tuple[str, str]]:
    choices = []
    for item in list_chat_sessions():
        title = item.get("title") or "新对话"
        updated = item.get("updated_at", "")[5:16].replace("T", " ")
        choices.append((f"{title} · {updated}", item.get("id", "")))
    return choices


def _ensure_session_loaded(session, history: list | None):
    selected_id = getattr(session, "current_chat_id", "") if session is not None else ""
    if session is None:
        return session
    if selected_id:
        if history is not None:
            session.chat_messages = list(history)
        return session
    selected = load_chat_session()
    messages = list(history) if history else selected.get("messages", [])
    session.load_chat(selected["id"], messages)
    return session


def _persist_current_chat(session, history: list[dict]) -> dict:
    if session is None:
        return {}
    if not getattr(session, "current_chat_id", ""):
        created = create_chat_session(messages=history)
        session.current_chat_id = created["id"]
    saved = save_chat_session(session.current_chat_id, history)
    session.current_chat_id = saved.get("id", session.current_chat_id)
    session.chat_messages = list(history)
    return saved
