from dataclasses import replace
from types import SimpleNamespace

from config.runtime import LLMConfig, RuntimeConfigStore, web_config


def test_web_override_clear_and_snapshots_do_not_change_environment(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "local-test")
    local = LLMConfig("https://local.test", "local-test", "local-model")
    store = RuntimeConfigStore(lambda: local)
    before = store.snapshot()
    web = web_config("https://web.test", "web-test", "web-model", 8, .2)
    applied = store.apply(web)
    assert (applied.api_key, applied.base_url, applied.model) == ("web-test", "https://web.test", "web-model")
    assert before.api_key == "local-test"
    assert "web-test" not in repr(applied)
    import os
    assert os.environ["LLM_API_KEY"] == "local-test"
    restored = store.apply(None)
    assert restored.api_key == "local-test"
    assert restored.version > applied.version
    local = replace(local, api_key="")
    assert not store.snapshot().api_key


def test_event_analyzer_switches_cached_team_and_clears_without_key(monkeypatch):
    import event_trigger.service as service
    import agent.chief_strategist as chief_module
    local = LLMConfig("https://local.test", "", "local")
    store = RuntimeConfigStore(lambda: local)
    monkeypatch.setattr(service, "runtime_config", store)
    monkeypatch.setattr(service, "build_evidence_bundle", lambda *a: {})
    monkeypatch.setattr(service, "deterministic_evidence_report", lambda *a: "basic")
    monkeypatch.setattr(service, "format_evidence_context", lambda *a: "evidence")
    monkeypatch.setattr(service, "ensure_user_report", lambda text, fallback: text or fallback)
    teams = []
    class Team:
        def __init__(self, registry, llm_config):
            self.llm_config = llm_config
            teams.append(self)
        def process_event_stream(self, **kwargs):
            yield self.llm_config.model
    monkeypatch.setattr(chief_module, "ChiefStrategist", Team)
    analyzer = service.TriggeredEventAnalyzer()
    event = SimpleNamespace(target="AAPL", title="test")
    progress = lambda *a: None
    assert analyzer(event, progress) == "basic"
    store.apply(web_config("https://web.test", "first-test", "first"))
    assert analyzer(event, progress) == "first"
    first = teams[-1]
    store.apply(web_config("https://web.test", "second-test", "second"))
    assert analyzer(event, progress) == "second"
    assert teams[-1] is not first
    assert first.llm_config.model == "first"
    store.apply(None)
    assert analyzer(event, progress) == "basic"
    assert analyzer._chief is None


def test_settings_invalid_form_is_atomic_and_errors_are_private(monkeypatch):
    import web.pages.settings as page
    store = RuntimeConfigStore(lambda: LLMConfig("https://local.test", "local-test", "local"))
    monkeypatch.setattr(page, "runtime_config", store)
    page.apply_connection("https://web.test", "test-secret", "web", 8, .2)
    config = store.snapshot()
    page.apply_connection("bad-url", "another-secret", "web", 8, .2)
    assert store.snapshot() == config
    class BrokenClient:
        def __init__(self, **kwargs):
            raise RuntimeError("test-secret private backend details")
    monkeypatch.setattr(page.openai, "OpenAI", BrokenClient)
    result = page.test_connection("https://web.test", "test-secret", "web", 8, .2)
    assert "test-secret" not in result
    assert "private" not in result
    page.apply_connection("", "", "", 8, .2)
    assert store.snapshot().api_key == "local-test"


def test_chat_refresh_preserves_memory_and_team_uses_one_snapshot(monkeypatch):
    from web.components.state import AgentSession
    import config.runtime as runtime
    from agent.chief_strategist import ChiefStrategist
    local = LLMConfig("https://local.test", "local-test", "local")
    store = RuntimeConfigStore(lambda: local)
    monkeypatch.setattr(runtime, "runtime_config", store)
    session = AgentSession()
    first = session.agent
    first.memory.add_message("user", "Remember AAPL")
    store.apply(web_config("https://web.test", "web-test", "web"))
    second = session.agent
    assert second is not first
    assert second.memory is first.memory
    assert second.llm_config.model == "web"
    registry = SimpleNamespace(get_tools_by_names=lambda names: [])
    chief = ChiefStrategist(registry, llm_config=store.snapshot())
    for expert in [chief.news_analyst, chief.tech_analyst, chief.risk_manager]:
        assert expert.llm_config is chief.llm_config
