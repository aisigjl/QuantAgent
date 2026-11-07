"""Synthetic UI and stream checks; no live provider or portfolio data."""
from types import SimpleNamespace
import time

import gradio as gr
import pytest

import web.pages.multi_agent as page
from agent.chief_strategist import ChiefStrategist


class DemoChief:
    llm_config = SimpleNamespace(api_key="test-only")
    delay = 0

    def process_event_stream(self, **kwargs):
        assert kwargs["output_mode"] == "workspace"
        callback = kwargs["ui_callback"]
        for role, title, _ in page.ROLES:
            callback({"type": "phase", "agent": role})
            yield ""
            time.sleep(self.delay)
            callback({"type": "tool_call", "agent": role, "tool_name": "fetch_historical_data"})
            yield ""
            time.sleep(self.delay)
            callback({"type": "tool_result", "agent": role, "success": True})
            if role != "ChiefStrategist":
                callback({"type": "report", "agent": role, "report": f"## {title}\n\n示例资料已返回。📊"})
            yield ""
        yield "## 观察结论\n\n这是一份隔离预览报告，不包含真实行情或交易建议。\n\n### 下一步关注\n\n核对数据来源与信息时效。\n\n### 数据限制\n\n仅用于界面测试。✅"


def materialize(chunks):
    state = [None] * 7
    snapshots = []
    for chunk in chunks:
        assert len(chunk) == 7
        state = [old if new == gr.skip() else new for old, new in zip(state, chunk)]
        snapshots.append(list(state))
    return snapshots


def test_workspace_progress_final_only_and_reset(monkeypatch):
    monkeypatch.setattr(page, "_get_chief", DemoChief)
    snapshots = materialize(page.run_multi_agent_analysis("aapl", "", "", "", "", ""))
    assert all("观察结论" not in s[1] for s in snapshots[:-1])
    assert "观察结论" in snapshots[-1][1]
    assert 'team-stage done' in snapshots[-1][0]
    assert snapshots[0][-1]["interactive"] is False
    assert snapshots[-1][-1]["interactive"] is True
    assert "📊" not in str(snapshots) and "✅" not in str(snapshots)
    assert any("获取行情数据" in s[0] for s in snapshots)
    again = materialize(page.run_multi_agent_analysis("00700", "", "", "", "", ""))
    assert again[0][2] == "尚无分项报告。"


@pytest.mark.parametrize("args", [("", "", "", "", "", ""),
    ("AAPL", "", "", "-1", "", ""), ("AAPL", "", "", "", "100", "")])
def test_validation_never_creates_team(monkeypatch, args):
    monkeypatch.setattr(page, "_get_chief", lambda: pytest.fail("should not create team"))
    result = list(page.run_multi_agent_analysis(*args))
    assert result[0][5] and result[0][1] == gr.skip()


def test_failure_retains_returned_reports_and_restores_button(monkeypatch):
    class Failed(DemoChief):
        def process_event_stream(self, **kwargs):
            kwargs["ui_callback"]({"type": "report", "agent": "NewsAnalyst", "report": "已返回的情报"})
            kwargs["ui_callback"]({"type": "phase", "agent": "TechAnalyst"})
            yield ""
            raise RuntimeError("PRIVATE_STACK_OR_KEY")
    monkeypatch.setattr(page, "_get_chief", Failed)
    last = materialize(page.run_multi_agent_analysis("AAPL", "", "", "", "", ""))[-1]
    assert last[2] == "已返回的情报" and last[-1]["interactive"] is True
    assert "PRIVATE_STACK_OR_KEY" not in str(last)
    assert 'team-stage error' in last[0] and "未能生成" in last[1]


def test_missing_key_and_creation_failure_are_recoverable(monkeypatch):
    monkeypatch.setattr(page, "_get_chief", lambda: SimpleNamespace(llm_config=SimpleNamespace(api_key="")))
    last = materialize(page.run_multi_agent_analysis("AAPL", "", "", "", "", ""))[-1]
    assert "配置" in last[1] and last[-1]["interactive"]
    def fail():
        raise RuntimeError("secret")
    monkeypatch.setattr(page, "_get_chief", fail)
    last = materialize(page.run_multi_agent_analysis("AAPL", "", "", "", "", ""))[-1]
    assert "secret" not in str(last) and last[-1]["interactive"]


def test_backend_workspace_callback_preserves_full_synthesis():
    chief = object.__new__(ChiefStrategist)
    class Worker:
        _on_step = None
        def run(self, query):
            self._on_step({"type": "tool_call", "agent": "NewsAnalyst", "tool_name": "search_financial_web", "private": "HIDDEN"})
            return "完整分项报告" * 400
    chief.news_analyst, chief.tech_analyst, chief.risk_manager = Worker(), Worker(), Worker()
    chief.run = lambda query: "最终综合报告"  # No NEWS_REPORT_PROMPT override in workspace mode.
    events = []
    result = list(chief.process_event_stream("AAPL", output_mode="workspace", ui_callback=events.append))
    assert result[-1] == "最终综合报告"
    assert all(not chunk or chunk == "最终综合报告" for chunk in result)
    assert len([e for e in events if e["type"] == "phase"]) == 4
    assert len([e for e in events if e["type"] == "report"]) == 3
    assert len(next(e["report"] for e in events if e["type"] == "report")) > 2000
    assert "HIDDEN" not in str(events)


def build_preview():
    from web.components.styles import CUSTOM_CSS, QuantTerminalTheme
    DemoChief.delay = .6
    page._get_chief = DemoChief
    with gr.Blocks(css=CUSTOM_CSS, theme=QuantTerminalTheme(), js="() => document.body.classList.add('dark')") as app:
        page.build_multi_agent_page()
    return app


def test_layout_has_independent_collapsible_reports_and_one_submit():
    with gr.Blocks() as app:
        page.build_multi_agent_page()
    accordions = [b for b in app.blocks.values() if isinstance(b, gr.Accordion)]
    assert len(accordions) == 4 and all(not b.open for b in accordions)
    buttons = [b for b in app.blocks.values() if isinstance(b, gr.Button)]
    assert [b.value for b in buttons] == ["开始研判"]
    binding = next(iter(app.fns.values()))
    assert len(binding.inputs) == 6 and len(binding.outputs) == 7
    assert all(page._plain_report(b.label) == b.label for b in accordions)
