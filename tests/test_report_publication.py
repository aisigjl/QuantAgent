"""Reports become visible only after synthesis/validation, never as preview drafts."""
from types import SimpleNamespace

import gradio as gr
import pytest

import event_trigger.service as service
import web.pages.home as home
from config.runtime import LLMConfig
from event_trigger.models import build_market_event


REPORT = "\n\n".join(section + "\n仅依据新闻，方向尚待确认。" for section in service.USER_REPORT_SECTIONS)


@pytest.mark.parametrize("outcome", ["success", "invalid", "error", "no_key"])
def test_important_report_fallback_is_lazy_and_progress_has_no_body(monkeypatch, outcome):
    config = SimpleNamespace(api_key="" if outcome == "no_key" else "test-only")
    monkeypatch.setattr(service.runtime_config, "snapshot", lambda: config)
    monkeypatch.setattr(service, "build_evidence_bundle", lambda event, progress: {})
    monkeypatch.setattr(service, "format_evidence_context", lambda bundle: "相关材料")
    fallbacks = []
    def fallback(bundle, analysis_note=""):
        fallbacks.append(analysis_note)
        return "基础摘要"
    monkeypatch.setattr(service, "deterministic_evidence_report", fallback)
    def stream(**kwargs):
        kwargs["progress_callback"]("形成结论", "未完成的草稿")
        if outcome == "error":
            raise RuntimeError("private error")
        yield REPORT if outcome == "success" else "缺少正文"
    analyzer = service.TriggeredEventAnalyzer()
    monkeypatch.setattr(analyzer, "_get_chief", lambda cfg: SimpleNamespace(process_event_stream=stream))
    event = build_market_event(title="美联储宣布降息25个基点", source="测试")
    phases = []
    result = analyzer(event, lambda phase, body: phases.append((phase, body)))
    assert all(body is None for _, body in phases)
    if outcome == "success":
        assert result == REPORT
        assert not fallbacks
    else:
        assert result == "基础摘要"
        assert len(fallbacks) == 1
        assert "private error" not in fallbacks[0]


@pytest.mark.parametrize("outcome", ["success", "invalid", "error", "no_key"])
def test_manual_news_publishes_one_final_body(monkeypatch, outcome):
    config = SimpleNamespace(api_key="" if outcome == "no_key" else "test-only")
    monkeypatch.setattr(home.runtime_config, "snapshot", lambda: config)
    def forbidden(*args, **kwargs):
        pytest.fail("Disabled skill must not run")
    monkeypatch.setattr(home, "search_finance_books", forbidden)
    monkeypatch.setattr(home, "search_financial_web", forbidden)
    calls = []
    def synthesize(item, **kwargs):
        calls.append(kwargs)
        if outcome == "error":
            raise RuntimeError("private key detail")
        return REPORT if outcome == "success" else ""
    monkeypatch.setattr(home, "synthesize_news_brief", synthesize)
    item = {"title": "主要指数窄幅波动", "source": "测试", "impact": "LOW"}
    outputs = list(home._on_select_news([item], False, False, False, False,
                                       SimpleNamespace(index=(0, 0)), monitor=None))
    for output in outputs[:-1]:
        assert output[2] == gr.skip() or "解读生成中" in output[2]
        assert "### 1." not in str(output[2])
    final = outputs[-1][2]
    assert "private key detail" not in final
    assert len(calls) == (0 if outcome == "no_key" else 1)
    if calls:
        assert calls[0]["config"] is config
        assert calls[0]["tech"] is False
    if outcome == "success":
        assert final == REPORT
        assert "基础新闻摘要" not in final
    else:
        assert "基础新闻摘要" in final
        assert "偏利好" not in final


def test_cached_report_is_hidden_until_complete_on_click_and_timer():
    class Monitor:
        status = "analyzing"
        def snapshot(self):
            return {"running": True, "analyzing": True, "phase": "形成结论",
                    "analyzing_event_id": "e1", "recent_events": []}
        def get_event_report(self, event_id):
            return {"status": self.status, "report": REPORT}
    monitor = Monitor()
    item = {"event_id": "e1", "title": "美联储降息25个基点", "source": "测试", "impact": "HIGH"}
    for status in ("analyzing", "complete"):
        monitor.status = status
        clicked = list(home._on_select_news([item], True, True, True, True,
                       SimpleNamespace(index=(0, 0)), monitor=monitor))[-1]
        ticked = home._monitor_ui_tick(monitor, [item], clicked[3])
        expected = REPORT if status == "complete" else "解读生成中，完成后将在这里显示。"
        assert clicked[2] == ticked[-1] == expected


def test_equivalent_markdown_headings_are_accepted():
    alternate = REPORT.replace("### ", "## ").replace(". ", "、")
    assert service.ensure_user_report(alternate, "fallback") == REPORT


def test_completed_trace_does_not_claim_skipped_model_steps():
    trace = home._monitor_trace_html({}, "complete", "e1", ["读取新闻", "查找书籍依据", "回看历史表现"])
    assert "查找参考资料" in trace
    assert "形成结论" in trace
    assert "评估市场影响" not in trace
    assert "检查风险" not in trace


def test_optional_evidence_failures_do_not_block_synthesis(monkeypatch):
    def unavailable(*args, **kwargs):
        raise ConnectionError("offline")
    monkeypatch.setattr(service, "search_finance_books", unavailable)
    monkeypatch.setattr(service, "analyze_historical_analogs", unavailable)
    event = build_market_event(title="美联储宣布降息25个基点", source="测试")
    bundle = service.build_evidence_bundle(event)
    assert bundle["theory_evidence"] == []
    assert bundle["historical_payload"]["analog_status"] == "unavailable"


def test_brief_model_request_uses_editor_prompt_and_captured_configuration(monkeypatch):
    import openai
    from agent.chief_strategist import NEWS_REPORT_PROMPT
    request = {}
    class Client:
        def __init__(self, **kwargs):
            request["client"] = kwargs
            self.chat = SimpleNamespace(completions=self)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def create(self, **kwargs):
            request["completion"] = kwargs
            return SimpleNamespace(usage=None, choices=[SimpleNamespace(
                finish_reason="stop", message=SimpleNamespace(content=REPORT))])
    monkeypatch.setattr(openai, "OpenAI", Client)
    config = LLMConfig(base_url="http://localhost:1", api_key="fake", model="test")
    assert service.synthesize_news_brief({"title": "测试"}, config=config) == REPORT
    assert request["client"]["api_key"] == "fake"
    assert request["completion"]["model"] == "test"
    assert request["completion"]["messages"][0]["content"] == NEWS_REPORT_PROMPT
