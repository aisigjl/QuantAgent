"""Keep integration-test chat archives out of the local user's conversations."""
import pytest
from web.utils import persistence


@pytest.fixture(autouse=True)
def isolated_chat_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(persistence, "CHAT_SESSIONS_FILE", tmp_path / "chat_sessions.json")
