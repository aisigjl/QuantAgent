from types import SimpleNamespace

import gradio as gr
import pytest

from config.runtime import LLMConfig, RuntimeConfigStore, web_config
import web.pages.settings as page


@pytest.mark.parametrize("name", list(page.LLM_PRESETS))
def test_selecting_provider_fills_form_but_never_applies_or_transfers_key(monkeypatch, name):
    local = LLMConfig("https://local.test/v1", "local-test", "local-model")
    store = RuntimeConfigStore(lambda: local)
    monkeypatch.setattr(page, "runtime_config", store)
    url, model, key, hint, feedback = page.select_provider(name)
    assert (url, model) == (page.LLM_PRESETS[name]["base_url"], page.LLM_PRESETS[name]["model"])
    assert key == ""
    assert hint == page.PROVIDER_HINTS[name]
    assert "再应用设置" in feedback
    assert store.snapshot() == local
    if name != "自定义":
        assert web_config(url, "synthetic-test", model, 8, .3).base_url == url.rstrip("/")


def test_unknown_provider_does_not_erase_form():
    result = page.select_provider(None)
    assert result[:3] == (gr.skip(), gr.skip(), gr.skip())


def test_restore_updates_provider_without_triggering_switch_callback(monkeypatch):
    local = LLMConfig("https://api.openai.com/v1/", "local-test", "local-model")
    store = RuntimeConfigStore(lambda: local)
    store.apply(web_config("https://web.test/v1", "web-test", "web-model", 8, .3))
    monkeypatch.setattr(page, "runtime_config", store)
    monkeypatch.setattr(page, "local_config", lambda: local)
    restored = page.restore_connection_form()
    assert restored[2] == ""
    assert restored[3:5] == (local.base_url, local.model)
    assert restored[7]["value"] == "OpenAI"
    assert restored[8] == page.PROVIDER_HINTS["OpenAI"]
    current = store.snapshot()
    assert (current.base_url, current.model, current.api_key, current.source) == (
        local.base_url, local.model, local.api_key, "local")
    assert current.version == 2


def test_provider_component_retains_native_keyboard_semantics(monkeypatch):
    monkeypatch.setattr(page, "runtime_config", SimpleNamespace(snapshot=lambda: LLMConfig("https://api.deepseek.com", "", "test")))
    with gr.Blocks() as app:
        page.build_settings_page(gr.State(None))
    dropdown = next(c for c in app.blocks.values() if isinstance(c, gr.Dropdown))
    assert dropdown.filterable is False
    assert dropdown.allow_custom_value is False
    assert dropdown.elem_classes == ["provider-select"]
    assert ("OpenAI（官方）", "OpenAI") in dropdown.choices
    assert ("其他服务（OpenAI 兼容）", "自定义") in dropdown.choices
    deps = app.config["dependencies"]
    events = [event for dep in deps for component, event in dep["targets"] if component == dropdown._id]
    assert "input" in events
    assert "change" not in events
