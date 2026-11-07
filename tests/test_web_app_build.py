import importlib
import asyncio
from types import SimpleNamespace


def test_web_app_builds_with_event_monitor_disabled(monkeypatch):
    monkeypatch.setenv("EVENT_MONITOR_ENABLED", "false")
    settings_module = importlib.import_module("config.settings")
    app_module = importlib.import_module("web.app")
    home_module = importlib.import_module("web.pages.home")
    monkeypatch.setattr(home_module, "_load_live_news", lambda: [])

    # Settings uses class-level environment reads, so reload it before the app.
    importlib.reload(settings_module)
    importlib.reload(app_module)
    app = app_module.create_app()

    assert app.__class__.__name__ == "Blocks"
    tab_labels = {
        getattr(block, "label", None)
        for block in app.blocks.values()
        if block.__class__.__name__ in {"Tab", "TabItem"}
    }
    assert "今日盘面" in tab_labels
    assert "仪表盘" not in tab_labels
    from web.components.styles import CUSTOM_CSS
    from web.pages.home import _skill_panel_html
    assert '.tabs button {' not in CUSTOM_CSS
    assert '.tabs [role="tablist"] > button {' in CUSTOM_CSS
    assert '.skill-controls > .form { display: contents' in CUSTOM_CSS
    toggles = [block for block in app.blocks.values()
               if "skill-toggle" in (getattr(block, "elem_classes", None) or [])
               and "news-auto-toggle" not in block.elem_classes]
    assert len(toggles) == 4
    assert "0 / 4" in _skill_panel_html(False, False, False, False)
    assert "2 / 4" in _skill_panel_html(True, False, True, False)


def test_full_app_connection_buttons_and_output_protocol(monkeypatch):
    """Exercise actual Gradio bindings/serialization, not just page callbacks."""
    from config.runtime import LLMConfig, RuntimeConfigStore
    import web.app as app_module
    import web.pages.settings as page
    import web.pages.home as home

    local = LLMConfig("https://local.test", "local-test", "local-model")
    store = RuntimeConfigStore(lambda: local)
    monkeypatch.setattr(page, "runtime_config", store)
    monkeypatch.setattr(page, "local_config", lambda: local)
    monkeypatch.setattr(app_module.settings, "EVENT_MONITOR_ENABLED", False)
    monkeypatch.setattr(home, "_load_live_news", lambda: [])
    calls = []

    class Client:
        def __init__(self, **kwargs):
            self.config = kwargs
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def create(self, **kwargs):
            calls.append((self.config, kwargs))

    monkeypatch.setattr(page.openai, "OpenAI", Client)
    app = app_module.create_app()

    async def click(label, values):
        button = next(block for block in app.blocks.values()
                      if block.__class__.__name__ == "Button" and block.value == label)
        dependency = next(dep for dep in app.config["dependencies"]
                          if [button._id, "click"] in [list(t) for t in dep["targets"]])
        result = await app.process_api(dependency["id"], values)
        assert len(result["data"]) == len(dependency["outputs"])
        return result["data"]

    async def scenario():
        form = ["https://web.test", "web-test", "web-model", 8, .2]
        tested = await click("测试连接", form)
        assert "连接成功" in tested[0]
        assert calls[-1][0]["api_key"] == "web-test"
        assert calls[-1][1]["model"] == "web-model"
        assert store.snapshot().source == "local"  # Testing must not apply.

        applied = await click("应用设置", form)
        assert "已应用" in applied[0]
        assert "网页设置" in applied[1]
        assert store.snapshot().api_key == "web-test"
        assert "web-test" not in str(applied)  # Never return a key to the browser.

        rejected = await click("应用设置", ["bad-url", "new-test", "web-model", 8, .2])
        assert "已应用" not in rejected[0]
        assert store.snapshot().api_key == "web-test"

        restored = await click("恢复本机设置", [])
        assert "本机设置" in restored[1]
        assert restored[2] == ""
        assert restored[3:5] == [local.base_url, local.model]
        assert store.snapshot().api_key == "local-test"

        await click("测试连接", ["", "", "", 8, .2])
        assert calls[-1][0]["api_key"] == "local-test"
        await click("应用设置", form)
        await click("应用设置", ["", "", "", 8, .2])
        assert store.snapshot().source == "local"

    asyncio.run(scenario())
