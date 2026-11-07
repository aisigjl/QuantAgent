import pytest
from web.utils import persistence as p


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(p, "DATA_DIR", tmp_path)
    monkeypatch.setattr(p, "CHAT_SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(p, "CHAT_HISTORY_FILE", tmp_path / "legacy.json")


def test_custom_title_survives_future_replies_and_reload(isolated):
    chat = p.create_chat_session()
    p.rename_chat_session(chat["id"], "新对话")
    p.save_chat_session(chat["id"], [{"role": "user", "content": "不要覆盖我起的名字"}])
    assert p.load_chat_session(chat["id"])["title"] == "新对话"
    p.rename_chat_session(chat["id"], "  我的研究笔记  ")
    assert p.load_chat_session(chat["id"])["title"] == "我的研究笔记"


def test_rename_preserves_other_fields_and_rejects_invalid_targets(isolated):
    a = p.create_chat_session(messages=[{"role": "user", "content": "内容"}])
    b = p.create_chat_session()
    before = p.load_chat_session(a["id"])
    p.rename_chat_session(a["id"], "<script>仅作为文本</script>")
    after = p.load_chat_session(a["id"])
    assert before["messages"] == after["messages"]
    assert before["updated_at"] == after["updated_at"]
    assert p.load_chat_session()["id"] == b["id"]
    for title in [" ", "a" * 81, "两\n行"]:
        with pytest.raises(ValueError):
            p.rename_chat_session(a["id"], title)
    with pytest.raises(ValueError):
        p.rename_chat_session("missing", "标题")


def test_delete_other_chat_keeps_selection_and_last_does_not_restore_legacy(isolated):
    a = p.create_chat_session()
    b = p.create_chat_session()
    p.save_chat_history([{"role": "user", "content": "旧版本消息"}])
    assert p.delete_chat_session(a["id"])["id"] == b["id"]
    new = p.delete_chat_session(b["id"])
    assert new["messages"] == [] and new["id"] != b["id"]
    assert len(p.list_chat_sessions()) == 1


def test_failed_writes_leave_saved_conversation_intact(isolated, monkeypatch):
    chat = p.create_chat_session()
    monkeypatch.setattr(p, "_save_chat_sessions_payload", lambda payload: False)
    with pytest.raises(OSError):
        p.rename_chat_session(chat["id"], "失败的名称")
    with pytest.raises(OSError):
        p.delete_chat_session(chat["id"])
    assert p.load_chat_session(chat["id"])["title"] == chat["title"]
