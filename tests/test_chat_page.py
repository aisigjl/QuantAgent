"""Offline chat UI regression tests; never read/write the user's conversations."""
import asyncio
import json
from copy import deepcopy

import gradio as gr
import pytest

from web.pages import chat as page


class MemoryChats:
    def __init__(self):
        self.items = {
            "first": dict(id="first", title="如何理解行情与风险", updated_at="2026-09-08T19:30:00", messages=[
                {"role": "user", "content": "如何理解行情与风险？"},
                {"role": "assistant", "content": "## 先区分事实和判断\n\n可以从价格、成交量和信息来源三个方面观察。\n\n- 核对数据的时间与来源。\n- 对比不同时间尺度的走势。\n- 说明判断的不确定性，避免把推测当作事实。\n\n### 下一步\n\n你可以提供具体股票或新闻，我们再逐步分析。"},
            ]),
            "second": dict(id="second", title="策略学习笔记", updated_at="2026-09-08T18:30:00", messages=[]),
        }

    def load(self, chat_id=None):
        return deepcopy(self.items.get(chat_id) or next(iter(self.items.values())))

    def list(self):
        return deepcopy(list(self.items.values()))

    def create(self, messages=None):
        chat_id = f"chat-{len(self.items) + 1}"
        self.items[chat_id] = dict(id=chat_id, title="新对话", updated_at="2026-09-08T19:40:00", messages=messages or [])
        return self.load(chat_id)

    def save(self, chat_id, messages):
        self.items[chat_id]["messages"] = deepcopy(messages)
        if messages:
            self.items[chat_id]["title"] = messages[0]["content"][:24]
        return self.load(chat_id)

    def delete(self, chat_id):
        self.items.pop(chat_id, None)
        return self.load() if self.items else self.create()

    def rename(self, chat_id, title):
        if not title.strip() or len(title.strip()) > 80:
            raise ValueError("名称需为 1–80 个字符。")
        self.items[chat_id]["title"] = title.strip()
        return self.load(chat_id)

    def install(self, setter):
        for name, fn in [("load_chat_session", self.load), ("list_chat_sessions", self.list),
                         ("create_chat_session", self.create), ("save_chat_session", self.save),
                         ("delete_chat_session", self.delete), ("rename_chat_session", self.rename)]:
            setter(page, name, fn)


class FakeSession:
    def __init__(self, events=None):
        self.current_chat_id = "first"
        self.chat_messages = []
        self.events = events if events is not None else [
            {"type": "tool_call", "tool_name": "fetch_historical_data"},
            {"type": "final", "content": "这是隔离测试回复，不包含真实行情。"},
        ]

    @property
    def agent(self):
        return self

    def chat_stream(self, message):
        for event in self.events:
            if isinstance(event, Exception):
                raise event
            yield event

    def load_chat(self, chat_id, messages):
        self.current_chat_id = chat_id
        self.chat_messages = list(messages)

    def clear_chat(self):
        self.chat_messages = []


def build_preview():
    """Synthetic browser fixture, with no real API or persistence access."""
    from web.components.styles import CUSTOM_CSS, QuantTerminalTheme
    store = MemoryChats()
    store.install(setattr)
    with gr.Blocks(css=CUSTOM_CSS, theme=QuantTerminalTheme(), js="() => document.body.classList.add('dark')") as app:
        gr.HTML('<div class="app-title"><h1>QuantAgent</h1><p>LLM 驱动 · 多因子分析 · 策略回测</p></div>')
        with gr.Tabs():
            with gr.Tab("对话"):
                page.build_chat_page(gr.State(FakeSession()))
    return app


@pytest.fixture
def chat_ui(monkeypatch):
    store = MemoryChats()
    store.install(monkeypatch.setattr)
    with gr.Blocks() as app:
        page.build_chat_page(gr.State(FakeSession()))
    return app, store


def binding(app, label, event="click"):
    component = next(b for b in app.blocks.values()
                     if (getattr(b, "value", None) == label and isinstance(b, gr.Button))
                     or (getattr(b, "label", None) == label and not isinstance(b, gr.Button)))
    dep = next(d for d in app.config["dependencies"] if [component._id, event] in [list(t) for t in d["targets"]])
    return app.fns[dep["id"]].fn, dep


def test_layout_and_example_protocol(chat_ui):
    app, _ = chat_ui
    radio = next(b for b in app.blocks.values() if isinstance(b, gr.Radio))
    assert radio.show_label is False
    assert not any([radio._id, "change"] in [list(t) for t in d["targets"]] for d in app.config["dependencies"])
    assert next(b for b in app.blocks.values() if isinstance(b, gr.Accordion) and b.label == "ReAct 分析进度").open is True
    assert any("chat-trace-rail" in (getattr(b, "elem_classes", None) or []) for b in app.blocks.values())
    textbox = next(b for b in app.blocks.values() if isinstance(b, gr.Textbox) and b.label == "输入消息")
    assert textbox.lines == 1 and textbox.max_lines == 8
    for label in ["分析一只股票", "对比两只股票", "理解一条新闻"]:
        fn, dep = binding(app, label)
        result = asyncio.run(app.process_api(dep["id"], []))
        assert result["data"] == [fn()]


def test_stream_preserves_code_reply_and_unlocks_controls(chat_ui):
    app, store = chat_ui
    fn, dep = binding(app, "发送")
    old = [{"role": "assistant", "content": "```python\nprint(1)\n```"}]
    session = FakeSession()
    stream = fn("  新问题  ", old, session)
    first = next(stream)
    assert first[0][-1] == {"role": "user", "content": "新问题"}
    assert first[1]["interactive"] is False
    results = [first, *list(stream)]
    assert all(len(r) == len(dep["outputs"]) for r in results)
    assert store.load("first")["messages"][0] == old[0]
    assert len(store.load("first")["messages"]) == 3
    assert results[-1][1]["interactive"] is True
    assert results[-1][6]["value"] == "发送"
    assert len(old) == 1
    assert "正在获取行情数据" in str(results)


@pytest.mark.parametrize("events", [[], [RuntimeError("private-token")], [{"type": "final", "content": ""}]])
def test_failure_keeps_question_and_unlocks(chat_ui, events):
    app, store = chat_ui
    fn, _ = binding(app, "发送")
    results = list(fn("保留问题", [], FakeSession(events)))
    saved = store.load("first")["messages"]
    assert saved[0]["content"] == "保留问题"
    assert "未" in saved[-1]["content"]
    assert "private-token" not in str(results)
    assert results[-1][6]["interactive"] is True


def test_stream_can_be_closed_and_storage_error_unlocks(chat_ui, monkeypatch):
    app, _ = chat_ui
    fn, _ = binding(app, "发送")
    stream = fn("问题", [], FakeSession())
    next(stream)
    stream.close()  # No yield-in-finally GeneratorExit failure.
    def fail(*args):
        raise OSError("private-path")
    monkeypatch.setattr(page, "save_chat_session", fail)
    results = list(fn("问题", [], FakeSession()))
    assert "private-path" not in str(results)
    assert "对话未能保存" in str(results)
    assert results[-1][6]["interactive"] is True


def test_row_actions_preserve_active_conversation_and_draft(chat_ui):
    app, store = chat_ui
    session = FakeSession()
    action, _ = binding(app, "对话操作", "input")
    result = action(json.dumps(dict(action="rename", chat_id="second", title="我的笔记")), "first", session)
    assert store.load("second")["title"] == "我的笔记"
    assert result[0] == gr.skip() and result[5] == gr.skip()
    assert session.current_chat_id == "first"
    result = action(json.dumps(dict(action="delete", chat_id="second")), "first", session)
    assert "second" not in store.items
    assert result[0] == gr.skip() and result[5] == gr.skip()
    assert session.current_chat_id == "first"
    assert json.loads(result[-1])["ok"]
    result = action(json.dumps(dict(action="delete", chat_id="first")), "first", session)
    assert "first" not in store.items and len(store.items) == 1
    assert result[0] == [] and result[5] == ""
    assert session.current_chat_id in store.items


def test_history_switch_and_no_bulk_management(chat_ui):
    app, store = chat_ui
    session = FakeSession()
    assert not any(getattr(b, "value", None) == "清空消息" for b in app.blocks.values())
    assert not any(getattr(b, "label", None) == "管理当前对话" for b in app.blocks.values())
    select, _ = binding(app, "历史对话", "input")
    select("second", session)
    assert session.current_chat_id == "second"
    new, _ = binding(app, "新建对话")
    new(session)
    assert len(store.items) == 3


@pytest.mark.parametrize("payload", ["not json", "[]", '{"action":"clear","chat_id":"first"}',
    '{"action":"delete","chat_id":"missing"}', '{"action":"rename","chat_id":"first","title":" "}'])
def test_invalid_row_actions_do_not_mutate(chat_ui, payload):
    app, store = chat_ui
    before = store.list()
    action, _ = binding(app, "对话操作", "input")
    result = action(payload, "first", FakeSession())
    assert json.loads(result[-1])["ok"] is False
    assert before == store.list()


def test_row_action_write_failure_does_not_claim_success(chat_ui, monkeypatch):
    app, _ = chat_ui
    def fail(*args):
        raise OSError("private-path")
    monkeypatch.setattr(page, "rename_chat_session", fail)
    action, _ = binding(app, "对话操作", "input")
    result = action('{"action":"rename","chat_id":"first","title":"标题"}', "first", FakeSession())
    assert json.loads(result[-1])["ok"] is False
    assert "private-path" not in str(result)


def test_empty_send_does_not_add_message(chat_ui):
    app, store = chat_ui
    before = store.list()
    fn, _ = binding(app, "发送")
    list(fn("  ", [], FakeSession()))
    assert store.list() == before
