"""
持久化模块 (Persistence)
------------------------
基于 JSON 文件的设置和对话历史持久化。
所有数据存储在项目的 data/ 目录下。

文件:
  - data/settings.json       LLM 配置
  - data/chat_history.json   对话历史（滚动保留最近 50 条）
"""

import json
import os
import tempfile
import uuid
from pathlib import Path
from datetime import datetime
from typing import Any


# 数据目录
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"


def _ensure_data_dir() -> None:
    """确保数据目录存在"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)


def _atomic_write(filepath: Path, data: Any) -> None:
    """
    原子写入：先写临时文件，再 rename。
    防止写入中断导致文件损坏。
    """
    _ensure_data_dir()
    fd, tmp_path = tempfile.mkstemp(dir=str(DATA_DIR), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, str(filepath))
    except Exception:
        # 清理临时文件
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise


# ============================================================
# 设置持久化
# ============================================================

SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULT_SETTINGS: dict[str, Any] = {
    "llm_base_url": "https://api.modelarts-maas.com/openai/v1",
    # API keys are session/environment-only and are never written to JSON.
    "llm_api_key": "",
    "llm_model": "deepseek-v3",
    "max_react_steps": 10,
    "temperature": 0.3,
}


def save_settings(settings_dict: dict) -> bool:
    """
    保存 LLM 设置到 data/settings.json。

    Args:
        settings_dict: 设置字典

    Returns:
        bool: 是否保存成功
    """
    try:
        safe_settings = {
            key: value
            for key, value in settings_dict.items()
            if key not in {"llm_api_key", "api_key", "embedding_api_key"}
        }
        payload = {
            **safe_settings,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        _atomic_write(SETTINGS_FILE, payload)
        return True
    except Exception as e:
        print(f"[Persistence] 保存设置失败: {e}")
        return False


def load_settings() -> dict:
    """
    从 data/settings.json 加载设置。
    文件不存在时返回默认值。

    Returns:
        dict: 设置字典
    """
    try:
        if SETTINGS_FILE.exists():
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            # 合并默认值（确保新字段有默认值）
            # Ignore legacy keys that may still exist on disk.  Model clients
            # obtain credentials from the current session or environment.
            data = {
                key: value
                for key, value in data.items()
                if key not in {"llm_api_key", "api_key", "embedding_api_key"}
            }
            merged = {**DEFAULT_SETTINGS, **data}
            return merged
    except Exception as e:
        print(f"[Persistence] 加载设置失败: {e}")

    return dict(DEFAULT_SETTINGS)


# ============================================================
# 对话历史持久化
# ============================================================

CHAT_HISTORY_FILE = DATA_DIR / "chat_history.json"
MAX_CHAT_MESSAGES = 50  # 最多保留 50 条消息


def save_chat_history(messages: list[dict]) -> bool:
    """
    保存对话历史（滚动保留最近 MAX_CHAT_MESSAGES 条）。

    Args:
        messages: [{"role": "user"|"assistant", "content": str}, ...]

    Returns:
        bool: 是否保存成功
    """
    try:
        # 只保留最近的 N 条
        trimmed = messages[-MAX_CHAT_MESSAGES:] if len(messages) > MAX_CHAT_MESSAGES else messages
        payload = {
            "messages": trimmed,
            "count": len(trimmed),
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        _atomic_write(CHAT_HISTORY_FILE, payload)
        return True
    except Exception as e:
        print(f"[Persistence] 保存对话历史失败: {e}")
        return False


def load_chat_history() -> list[dict]:
    """
    加载保存的对话历史。

    Returns:
        list[dict]: 消息列表
    """
    try:
        if CHAT_HISTORY_FILE.exists():
            with open(CHAT_HISTORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data.get("messages", [])
    except Exception as e:
        print(f"[Persistence] 加载对话历史失败: {e}")

    return []


# ============================================================
# 多轮对话会话管理
# ============================================================

CHAT_SESSIONS_FILE = DATA_DIR / "chat_sessions.json"
MAX_CHAT_SESSIONS = 100


def _normalize_chat_messages(messages: list[dict]) -> list[dict]:
    """Keep only chatbot-compatible user/assistant messages."""
    clean = []
    for msg in messages or []:
        role = msg.get("role")
        content = str(msg.get("content", ""))
        if role in {"user", "assistant"} and content:
            clean.append({"role": role, "content": content})
    return clean[-MAX_CHAT_MESSAGES:]


def _chat_title(messages: list[dict], fallback: str = "新对话") -> str:
    for msg in messages:
        if msg.get("role") == "user" and msg.get("content"):
            title = str(msg["content"]).strip().replace("\n", " ")
            return title[:28] + ("..." if len(title) > 28 else "")
    return fallback


def _load_chat_sessions_payload() -> dict:
    try:
        if CHAT_SESSIONS_FILE.exists():
            with open(CHAT_SESSIONS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                data.setdefault("sessions", [])
                return data
    except Exception as e:
        print(f"[Persistence] 加载多对话历史失败: {e}")
    return {"sessions": [], "current_id": ""}


def _save_chat_sessions_payload(payload: dict) -> bool:
    try:
        sessions = payload.get("sessions", [])
        sessions = sorted(sessions, key=lambda s: s.get("updated_at", ""), reverse=True)
        payload["sessions"] = sessions[:MAX_CHAT_SESSIONS]
        payload["updated_at"] = datetime.now().isoformat(timespec="seconds")
        _atomic_write(CHAT_SESSIONS_FILE, payload)
        return True
    except Exception as e:
        print(f"[Persistence] 保存多对话历史失败: {e}")
        return False


def create_chat_session(title: str = "新对话", messages: list[dict] | None = None) -> dict:
    """Create a new persisted chat session and mark it current."""
    now = datetime.now().isoformat(timespec="seconds")
    session = {
        "id": uuid.uuid4().hex[:12],
        "title": title or "新对话",
        "messages": _normalize_chat_messages(messages or []),
        "created_at": now,
        "updated_at": now,
    }
    payload = _load_chat_sessions_payload()
    payload["sessions"].insert(0, session)
    payload["current_id"] = session["id"]
    _save_chat_sessions_payload(payload)
    return session


def save_chat_session(session_id: str, messages: list[dict], title: str | None = None) -> dict:
    """Upsert a chat session."""
    payload = _load_chat_sessions_payload()
    now = datetime.now().isoformat(timespec="seconds")
    clean = _normalize_chat_messages(messages)
    target = None
    for item in payload["sessions"]:
        if item.get("id") == session_id:
            target = item
            break

    if target is None:
        target = {
            "id": session_id or uuid.uuid4().hex[:12],
            "created_at": now,
        }
        payload["sessions"].insert(0, target)

    target["messages"] = clean
    target["title"] = title or target.get("title") or _chat_title(clean)
    if target["title"] == "新对话" and clean and not target.get("title_custom"):
        target["title"] = _chat_title(clean)
    target["updated_at"] = now
    payload["current_id"] = target["id"]
    _save_chat_sessions_payload(payload)
    return target


def list_chat_sessions() -> list[dict]:
    payload = _load_chat_sessions_payload()
    return sorted(payload.get("sessions", []), key=lambda s: s.get("updated_at", ""), reverse=True)


def load_chat_session(session_id: str | None = None) -> dict:
    """Load a session by id. If id is omitted, load current/latest."""
    payload = _load_chat_sessions_payload()
    sessions = list_chat_sessions()
    if not sessions:
        legacy = load_chat_history()
        if legacy:
            return create_chat_session(_chat_title(legacy), legacy)
        return create_chat_session()

    wanted = session_id or payload.get("current_id")
    for item in sessions:
        if item.get("id") == wanted:
            return item
    return sessions[0]


def rename_chat_session(session_id: str, title: str) -> dict:
    """Rename an existing conversation without changing messages or selection."""
    title = title.strip()
    if not title or len(title) > 80 or "\n" in title or "\r" in title:
        raise ValueError("名称需为 1–80 个字符，且不能换行。")
    payload = _load_chat_sessions_payload()
    target = next((s for s in payload["sessions"] if s.get("id") == session_id), None)
    if target is None:
        raise ValueError("这条对话已不存在，请刷新列表后重试。")
    target["title"] = title
    target["title_custom"] = True
    if not _save_chat_sessions_payload(payload):
        raise OSError("Conversation rename could not be saved")
    return target


def delete_chat_session(session_id: str) -> dict:
    """Delete a chat session and return the next current session."""
    payload = _load_chat_sessions_payload()
    if not any(s.get("id") == session_id for s in payload.get("sessions", [])):
        raise ValueError("这条对话已不存在，请刷新列表后重试。")
    payload["sessions"] = [s for s in payload.get("sessions", []) if s.get("id") != session_id]
    if payload["sessions"]:
        payload["sessions"] = sorted(payload["sessions"], key=lambda s: s.get("updated_at", ""), reverse=True)
        if payload.get("current_id") == session_id:
            payload["current_id"] = payload["sessions"][0]["id"]
    else:
        payload["current_id"] = ""
    if not _save_chat_sessions_payload(payload):
        raise OSError("Conversation deletion could not be saved")
    # Do not re-import legacy messages after explicitly deleting the last chat.
    return load_chat_session(payload.get("current_id") or None) if payload["sessions"] else create_chat_session()


# ============================================================
# 决策信号持久化
# ============================================================

SIGNALS_FILE = DATA_DIR / "decision_signals.json"
MAX_SIGNALS = 100


def save_decision_signal(signal_dict: dict) -> bool:
    """
    保存一条决策信号，追加到 data/decision_signals.json。
    最多保留 MAX_SIGNALS 条。

    Args:
        signal_dict: 包含 id, ticker, signal, confidence, reasons,
                     warnings, current_price, created_at, source 等字段

    Returns:
        bool: 是否保存成功
    """
    try:
        signals = load_decision_signals()
        signals.append(signal_dict)
        # 只保留最近的 N 条
        if len(signals) > MAX_SIGNALS:
            signals = signals[-MAX_SIGNALS:]
        _atomic_write(SIGNALS_FILE, signals)
        return True
    except Exception as e:
        print(f"[Persistence] 保存决策信号失败: {e}")
        return False


def load_decision_signals() -> list[dict]:
    """
    加载所有决策信号。

    Returns:
        list[dict]: 信号列表，文件不存在时返回空列表
    """
    try:
        if SIGNALS_FILE.exists():
            with open(SIGNALS_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        print(f"[Persistence] 加载决策信号失败: {e}")
    return []


def delete_all_signals() -> bool:
    """
    清空所有决策信号。

    Returns:
        bool: 是否成功
    """
    try:
        _atomic_write(SIGNALS_FILE, [])
        return True
    except Exception as e:
        print(f"[Persistence] 清空决策信号失败: {e}")
        return False


def update_signal_outcome(signal_id: str, outcome: str, note: str = "") -> bool:
    """
    更新某条信号的事后评估结果。

    Args:
        signal_id: 信号 ID
        outcome:   结果 ("correct" / "incorrect" / "partial")
        note:      备注

    Returns:
        bool: 是否成功
    """
    try:
        signals = load_decision_signals()
        for s in signals:
            if s.get("id") == signal_id:
                s["outcome"] = outcome
                s["outcome_note"] = note
                break
        _atomic_write(SIGNALS_FILE, signals)
        return True
    except Exception as e:
        print(f"[Persistence] 更新信号结果失败: {e}")
        return False


# ============================================================
# 工具函数
# ============================================================

def get_data_dir() -> Path:
    """获取数据目录路径"""
    _ensure_data_dir()
    return DATA_DIR
