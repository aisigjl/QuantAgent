"""Dashboard status is singular, plain text, and recoverable after errors."""
import asyncio

import gradio as gr
import pytest

import web.pages.dashboard as dashboard


@pytest.mark.parametrize("cached", [False, True])
def test_success_hides_redundant_status_and_has_one_plain_timestamp(monkeypatch, cached):
    monkeypatch.setattr(dashboard, "get_cached_market_analysis", lambda **kw: {
        "cached_at": "2026-09-08T19:34:54", "is_cached": cached,
        "market_data": {}, "ai_analysis": {},
    })
    with gr.Blocks():
        load, outputs = dashboard.build_dashboard_page(gr.State())
    assert outputs[0].visible is False
    result = load()
    assert result[0] == gr.update(value="", visible=False)
    assert result[-1] == "更新时间：2026-09-08 19:34:54" + ("（缓存）" if cached else "")
    assert str(result).count("2026-09-08 19:34:54") == 1
    assert "📅" not in str(result) and "✅" not in str(result)


def test_actual_refresh_binding_shows_error_then_clears_it(monkeypatch):
    failed = True
    def fetch(**kwargs):
        assert kwargs["force_refresh"] is True
        if failed:
            raise ConnectionError("offline")
        return {"cached_at": "2026-09-08T19:34:54"}
    monkeypatch.setattr(dashboard, "get_cached_market_analysis", fetch)
    with gr.Blocks() as app:
        dashboard.build_dashboard_page(gr.State())
    dependency = next(dep for dep in app.config["dependencies"] if dep["targets"][0][1] == "click")
    async def scenario():
        nonlocal failed
        error = (await app.process_api(dependency["id"], []))["data"]
        assert error[0]["visible"] is True
        assert "数据暂不可用" in error[0]["value"]
        assert error[-1] == ""
        failed = False
        success = (await app.process_api(dependency["id"], []))["data"]
        assert success[0]["visible"] is False
        assert success[0]["value"] == ""
        assert success[-1].startswith("更新时间：")
    asyncio.run(scenario())
