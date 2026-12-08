"""
对话页 (Chat Page)
------------------
双栏布局：左侧聊天 / 右侧 ReAct 推理面板。
交易终端风格 — 暗底绿字，克制配色。
"""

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

    # ---- 双栏布局 ----
    with gr.Row(equal_height=True):
        # 左侧：聊天
        with gr.Column(scale=3):
            with gr.Row():
                chat_session_dd = gr.Dropdown(
                    label="历史对话",
                    choices=initial_choices,
                    value=initial_chat.get("id"),
                    scale=4,
                    interactive=True,
                )
                new_chat_btn = gr.Button("新建对话", variant="secondary", scale=1, size="sm")
                delete_chat_btn = gr.Button("删除", variant="secondary", scale=1, size="sm")

            chatbot = gr.Chatbot(
                label=None,
                height=480,
                autoscroll=True,
                show_label=False,
                value=initial_messages,
            )
            with gr.Row():
                msg_input = gr.Textbox(
                    placeholder="分析 000008 股票过去三个月的走势并给出交易建议...",
                    scale=5,
                    show_label=False,
                )
                send_btn = gr.Button("发送", variant="primary", scale=1)

            with gr.Row():
                clear_btn = gr.Button("清除", variant="secondary", size="sm")
                gr.Markdown(
                    "`000008 近3个月` · `000021 近半年` · `对比 000008 和 000021`",
                )

        # 右侧：推理步骤
        with gr.Column(scale=2):
            steps_panel = gr.HTML(
                value='<div style="color:#484F58;text-align:center;padding:60px 20px;'
                'font-family:\'JetBrains Mono\',monospace;font-size:13px;">'
                'REASONING TRACE<br>'
                '<span style="font-size:11px;color:#21262D;">等待输入...</span>'
                '</div>',
            )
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
        outputs=[chatbot, msg_input, steps_panel, stats_bar, chat_session_dd, session_state],
    )
    msg_input.submit(
        on_send,
        inputs=[msg_input, chatbot, session_state],
        outputs=[chatbot, msg_input, steps_panel, stats_bar, chat_session_dd, session_state],
    )
    clear_btn.click(
        on_clear,
        inputs=[session_state],
        outputs=[chatbot, steps_panel, stats_bar, chat_session_dd, session_state],
    )
    new_chat_btn.click(
        on_new_chat,
        inputs=[session_state],
        outputs=[chatbot, steps_panel, stats_bar, chat_session_dd, session_state],
    )
    chat_session_dd.change(
        on_select_chat,
        inputs=[chat_session_dd, session_state],
        outputs=[chatbot, steps_panel, stats_bar, chat_session_dd, session_state],
    )
    delete_chat_btn.click(
        on_delete_chat,
        inputs=[chat_session_dd, session_state],
        outputs=[chatbot, steps_panel, stats_bar, chat_session_dd, session_state],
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
            f'<div style="padding:6px 10px;color:#484F58;font-size:11px;'
            f'font-family:JetBrains Mono,monospace;border-bottom:1px solid #21262D;">'
            f'AGENT &nbsp;{escape(str(model))} &nbsp;·&nbsp; {escape(str(mode))}</div>'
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
            f'<div style="border-top:1px solid #21262D;margin-top:8px;padding:6px 10px;'
            f'text-align:right;color:#39D353;font-family:JetBrains Mono,monospace;font-size:11px;">'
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
    return (
        '<div style="color:#484F58;text-align:center;padding:60px 20px;'
        'font-family:\'JetBrains Mono\',monospace;font-size:13px;">'
        'REASONING TRACE<br>'
        '<span style="font-size:11px;color:#21262D;">等待输入...</span>'
        '</div>'
    )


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
