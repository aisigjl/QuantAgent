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
    "llm_api_key": "9T5HD-j9VK1Yyv030km0xQy23EB7O4BjkAsfzI0QHKzU0UWb_k37pUP0EOm-6ypkI4jNrNWj1Tx6znbmT0Y_AQ",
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
        payload = {
            **settings_dict,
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
