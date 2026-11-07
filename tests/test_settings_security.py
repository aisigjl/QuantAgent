import json

from web.utils import persistence


def test_default_settings_never_ship_api_key():
    assert persistence.DEFAULT_SETTINGS["llm_api_key"] == ""


def test_save_settings_strips_credentials(monkeypatch):
    captured = {}

    def fake_atomic_write(_path, payload):
        captured.update(payload)

    monkeypatch.setattr(persistence, "_atomic_write", fake_atomic_write)
    assert persistence.save_settings({
        "llm_base_url": "https://example.test/v1",
        "llm_api_key": "should-not-be-written",  # nosec-secret: synthetic test value
        "api_key": "also-sensitive",  # nosec-secret: synthetic test value
        "llm_model": "test-model",
    }) is True

    assert "llm_api_key" not in captured
    assert "api_key" not in captured
    assert captured["llm_model"] == "test-model"


def test_load_settings_ignores_legacy_persisted_key(tmp_path, monkeypatch):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(
        json.dumps({"llm_api_key": "legacy-secret", "llm_model": "safe-model"}),  # nosec-secret
        encoding="utf-8",
    )
    monkeypatch.setattr(persistence, "SETTINGS_FILE", settings_file)

    loaded = persistence.load_settings()

    assert loaded["llm_api_key"] == ""
    assert loaded["llm_model"] == "safe-model"
