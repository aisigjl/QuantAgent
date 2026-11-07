"""
对话页 (Chat Page)
------------------
历史侧栏 + 居中阅读区 + 底部输入区 + 右侧动态分析进度。
交易终端风格 — 暗底绿字，克制配色。
"""

import time
import json
from pathlib import Path

import gradio as gr

from agent.core import sanitize_model_content
from web.components.chat_trace import render_trace as _trace_html
from web.utils.persistence import (
    create_chat_session,
    delete_chat_session,
    list_chat_sessions,
    load_chat_session,
    save_chat_session,
    rename_chat_session,
)

def build_chat_page(session_state: gr.State) -> None:
    """构建对话页面"""
    initial_chat = load_chat_session()
    initial_messages = initial_chat.get("messages", [])
    initial_choices = _chat_session_choices()

    with gr.Row(equal_height=False, elem_classes=["chat-workspace"]):
        with gr.Column(scale=1, min_width=210, elem_classes=["chat-sidebar"]):
            gr.Markdown("### 对话记录", elem_classes=["chat-sidebar-title"])
            new_chat_btn = gr.Button("新建对话", variant="secondary", size="sm")
            chat_session_dd = gr.Radio(
                label="历史对话", show_label=False, choices=initial_choices,
                value=initial_chat.get("id"), interactive=True,
                elem_classes=["chat-history-list"],
            )
            # Mounted but CSS-hidden: the row menu uses Gradio's normal event API.
            history_action = gr.Textbox(label="对话操作", elem_id="chat-history-action",
                                        elem_classes=["chat-action-bridge"], container=False)
            action_result = gr.Textbox(label="操作结果", elem_classes=["chat-action-bridge"], container=False)

        with gr.Column(scale=4, min_width=0, elem_classes=["chat-main"]):
            gr.HTML('<div class="chat-heading"><h3>对话</h3>'
                    '<p>从一个问题开始，逐步了解新闻、行情与策略。</p></div>')
            chatbot = gr.Chatbot(
                label="对话内容",
                type="messages",
                height="clamp(320px, calc(100dvh - 460px), 660px)",
                autoscroll=True,
                show_label=False,
                value=initial_messages,
                show_copy_button=True,
                show_share_button=False,
                feedback_options=[],
                layout="bubble",
                placeholder='<div class="chat-welcome"><h3>今天想了解什么？</h3>'
                            '<p>可以询问一条新闻、研究一只股票，或讨论策略思路。</p></div>',
                elem_classes=["chat-transcript"],
            )
            with gr.Column(elem_classes=["chat-composer"]):
                msg_input = gr.Textbox(
                    label="输入消息",
                    placeholder="输入问题，例如：分析 000008 近三个月的走势…",
                    # One logical initial line keeps Enter-to-submit in Gradio;
                    # CSS supplies the roomy composer, Shift+Enter adds lines.
                    lines=1, max_lines=8,
                    show_label=False,
                    container=False,
                    elem_classes=["chat-message-input"],
                )
                with gr.Row(elem_classes=["chat-composer-footer"]):
                    stats_bar = gr.Markdown("Enter 发送 · Shift + Enter 换行", elem_classes=["chat-caption"])
                    send_btn = gr.Button("发送", variant="primary", scale=0, min_width=76, size="sm")
            with gr.Row(elem_classes=["chat-suggestions"]):
                example_buttons = [gr.Button(label, size="sm", variant="secondary", min_width=90)
                                   for label in ["分析一只股票", "对比两只股票", "理解一条新闻"]]

        with gr.Column(scale=1, min_width=0, elem_classes=["chat-trace-rail"]):
            with gr.Accordion("ReAct 分析进度", open=True, elem_classes=["chat-progress"]):
                steps_panel = gr.HTML(value=_trace_empty(), padding=False)

    # ================================================================
    # 事件处理
    # ================================================================

    def on_send(message: str, history: list, session):
        """流式处理用户消息"""
        history = list(history or [])
        session = _ensure_session_loaded(session, history)
        if not message or not message.strip():
            yield history, "", _trace_empty(), "", gr.update(choices=_chat_session_choices(), value=session.current_chat_id), session
            return

        message = message.strip()
        history.append({"role": "user", "content": message})
        session.chat_messages = list(history)
        yield history, "", _trace_html([{"type": "session_start"}]), "正在准备回复…", gr.skip(), session

        try:
            agent = session.agent
        except Exception:
            history.append({"role": "assistant", "content": "暂时无法开始对话，请检查配置页的连接设置后重试。"})
            _persist_current_chat(session, history)
            yield history, "", _trace_error("连接初始化失败，请检查配置。"), "回复未完成", gr.update(choices=_chat_session_choices(), value=session.current_chat_id), session
            return

        trace_lines = []
        final_content = ""
        stats_text = ""
        started_at = time.monotonic()
        last_ui_update = 0.0

        try:
            for event in agent.chat_stream(message):
                trace_lines.append(event)

                # 每收到一个事件，更新界面
                history_copy = list(history)

                # Progress stays out of the conversation body.
                if event.get("type") == "tool_call":
                    stats_text = f"正在{_tool_label(event.get('tool_name', ''))}…"
                elif event.get("type") == "context":
                    stats_text = "正在整理上下文，随后继续…"
                elif event.get("type") == "final":
                    final_content = sanitize_model_content(event.get("content", ""))
                    stats_text = f"已完成 · 用时 {max(1, round(time.monotonic() - started_at))} 秒"
                    history_copy.append({"role": "assistant", "content": final_content})
                elif event.get("type") == "error":
                    stats_text = "分析遇到问题，正在处理…"
                elif not stats_text:
                    stats_text = "正在分析…"

                now = time.monotonic()
                should_update = event.get("type") in {"final", "error", "tool_call", "tool_result", "mode_switch", "context"}
                if should_update or now - last_ui_update >= 0.25:
                    last_ui_update = now
                    yield history_copy, "", _trace_html(trace_lines), stats_text, gr.skip(), session

        except Exception:
            history.append({"role": "assistant", "content": "本次回复未完成，请检查连接后重试。你的问题已保留。"})
            trace_lines.append({"type": "interrupted"})
            _persist_current_chat(session, history)
            yield history, "", _trace_html(trace_lines), "回复未完成", gr.update(choices=_chat_session_choices(), value=session.current_chat_id), session
            return

        if final_content:
            history.append({"role": "assistant", "content": final_content})
        else:
            history.append({"role": "assistant", "content": "本次未获得完整回复，请稍后重试。"})
            stats_text = "回复未完成"
            trace_lines.append({"type": "interrupted"})
        session.chat_messages = list(history)
        saved = _persist_current_chat(session, history)
        yield history, "", _trace_html(trace_lines), stats_text, gr.update(choices=_chat_session_choices(), value=saved.get("id")), session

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

    # Controls cannot switch the conversation while its reply is being written.
    controls = [send_btn, new_chat_btn, *example_buttons]
    send_outputs = [chatbot, msg_input, steps_panel, stats_bar, chat_session_dd, session_state, *controls]

    def send_ui(message, history, session):
        try:
            for values in on_send(message, history, session):
                values = list(values)
                values[1] = gr.update(value=values[1], interactive=False)
                values[4] = {**values[4], "interactive": False}
                yield (*values, gr.update(value="发送中…", interactive=False),
                       *[gr.update(interactive=False) for _ in controls[1:]])
        except Exception:
            yield (gr.skip(), gr.skip(), _trace_error("保存或读取对话失败，请稍后重试。"),
                   "对话未能保存", gr.skip(), session,
                   *[gr.skip() for _ in controls])
        # Do not yield in finally: closing a disconnected stream must remain safe.
        yield (gr.skip(), gr.update(interactive=True), gr.skip(), gr.skip(),
               gr.update(interactive=True), gr.skip(), gr.update(value="发送", interactive=True),
               *[gr.update(interactive=True) for _ in controls[1:]])

    event_options = dict(show_progress="hidden", concurrency_id="chat-actions", concurrency_limit=1)
    send_btn.click(send_ui, inputs=[msg_input, chatbot, session_state], outputs=send_outputs, **event_options)
    msg_input.submit(send_ui, inputs=[msg_input, chatbot, session_state], outputs=send_outputs, **event_options)

    action_outputs = [chatbot, steps_panel, stats_bar, chat_session_dd, session_state, msg_input]
    def finish_action(values):
        values = list(values)
        values[2] = "Enter 发送 · Shift + Enter 换行"
        return (*values, "")
    new_chat_btn.click(lambda session: finish_action(on_new_chat(session)), inputs=session_state,
                       outputs=action_outputs, **event_options)
    # Programmatic choice updates must not reset the agent's conversation memory.
    chat_session_dd.input(lambda chat_id, session: finish_action(on_select_chat(chat_id, session)),
                          inputs=[chat_session_dd, session_state], outputs=action_outputs, **event_options)

    def apply_history_action(raw, selected_id, session):
        unchanged = [gr.skip() for _ in action_outputs]
        try:
            request = json.loads(raw)
            if not isinstance(request, dict) or request.get("action") not in {"rename", "delete"}:
                raise ValueError("无法识别这项操作，请重试。")
            target_id = request.get("chat_id")
            if not any(s.get("id") == target_id for s in list_chat_sessions()):
                raise ValueError("这条对话已不存在，请刷新列表后重试。")
            if request["action"] == "rename":
                title = request.get("title")
                if not isinstance(title, str):
                    raise ValueError("请输入对话名称。")
                rename_chat_session(target_id, title)
                unchanged[3] = gr.update(choices=_chat_session_choices(), value=selected_id)
                message = "对话已重命名"
            else:
                next_chat = delete_chat_session(target_id)
                if target_id == selected_id:
                    unchanged = list(finish_action(on_select_chat(next_chat["id"], session)))
                else:
                    # Operating on another row must not discard the current draft or memory.
                    unchanged[3] = gr.update(choices=_chat_session_choices(), value=selected_id)
                message = "对话已删除"
            return (*unchanged, json.dumps({"ok": True, "message": message}, ensure_ascii=False))
        except (ValueError, TypeError) as exc:
            message = str(exc) if not isinstance(exc, json.JSONDecodeError) else "无法识别这项操作，请重试。"
        except Exception:
            message = "暂时无法保存更改，请稍后重试。"
        return (*unchanged, json.dumps({"ok": False, "message": message}, ensure_ascii=False))

    history_action.input(apply_history_action, inputs=[history_action, chat_session_dd, session_state],
                         outputs=[*action_outputs, action_result], **event_options).then(
        fn=None, inputs=action_result, js="(value) => window.dispatchEvent(new CustomEvent('quant-chat-result', {detail: JSON.parse(value)}))",
        queue=False,
    )
    gr.on(fn=None, js=Path(__file__).with_name("chat_history.js").read_text(encoding="utf-8"), queue=False)
    for button, prompt in zip(example_buttons, [
        "请分析 000008 近三个月的走势，并说明数据来源与主要风险。",
        "请对比 000008 和 000021 近三个月的表现与风险。",
        "请帮我解读这条新闻，区分已知事实和推测：\n",
    ]):
        button.click(lambda value=prompt: value, outputs=msg_input, **event_options)


# ================================================================
# 事件渲染
# ================================================================



def _trace_empty() -> str:
    return _trace_html([])


def _trace_error(error: str) -> str:
    return _trace_html([{"type": "interrupted"}])


def _tool_label(name: str) -> str:
    return {
        "fetch_historical_data": "获取行情数据",
        "calculate_technical_indicators": "计算技术指标",
        "analyze_price_action": "价格行为分析",
        "generate_trading_signal": "生成交易信号",
        "search_finance_books": "检索书籍知识库",
        "search_financial_web": "检索金融网站",
        "fetch_financial_source_url": "读取来源网页",
    }.get(name, "查询相关资料")


def _chat_session_choices() -> list[tuple[str, str]]:
    choices = []
    for item in list_chat_sessions():
        title = item.get("title") or "新对话"
        updated = item.get("updated_at", "")[5:16].replace("T", " ")
        choices.append((f"{title}\n{updated}", item.get("id", "")))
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
