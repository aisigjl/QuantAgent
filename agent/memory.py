"""
记忆模块 (Memory/Context)
------------------------
负责管理 Agent 的对话历史、市场分析结果和工作记忆。
支持三个层次的记忆：
1. 短期记忆 (Short-term): 当前会话的对话历史
2. 工作记忆 (Working): 当前任务的分析中间结果
3. 摘要记忆 (Summary): 历史对话过长时自动压缩

使用 pydantic 进行消息结构校验，兼容 OpenAI Chat Completion 的消息格式。
"""
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


# ============================================================
# 消息模型
# ============================================================

class Message(BaseModel):
    """单条对话消息"""
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    name: str | None = None          # 工具名称（role=tool 时使用）
    tool_call_id: str | None = None  # 工具调用 ID（role=tool 时使用）
    tool_calls: list[dict] | None = None  # 工具调用列表（role=assistant 时使用）
    timestamp: str = Field(
        default_factory=lambda: datetime.now().isoformat(timespec="seconds")
    )

    def to_openai_format(self) -> dict:
        """转为 OpenAI API 兼容的消息格式"""
        msg: dict[str, Any] = {"role": self.role, "content": self.content}
        if self.name:
            msg["name"] = self.name
        if self.tool_call_id:
            msg["tool_call_id"] = self.tool_call_id
        if self.tool_calls:
            msg["tool_calls"] = self.tool_calls
        return msg


class WorkingMemory(BaseModel):
    """
    工作记忆：存储当前任务期间收集的所有分析数据。
    Agent 可以随时读取这些数据来辅助决策。
    """
    task_id: str = Field(default_factory=lambda: datetime.now().strftime("%Y%m%d_%H%M%S"))
    ticker: str = ""
    # 各阶段分析结果
    raw_data: dict | None = None           # fetch_historical_data 返回结果
    indicators: dict | None = None         # calculate_technical_indicators 返回结果
    price_action: dict | None = None       # analyze_price_action 返回结果
    trading_signal: dict | None = None     # generate_trading_signal 返回结果
    # 元数据
    created_at: str = Field(
        default_factory=lambda: datetime.now().isoformat(timespec="seconds")
    )

    def to_context_string(self) -> str:
        """
        将工作记忆转为一段纯文本，方便注入到 LLM 上下文中。
        """
        parts = [f"## 工作记忆 (Task: {self.task_id}, Ticker: {self.ticker})"]

        if self.trading_signal and self.trading_signal.get("success"):
            parts.append(f"### 交易信号: {self.trading_signal.get('signal', 'N/A')}")
            if self.trading_signal.get("reasons"):
                parts.append("理由: " + "; ".join(self.trading_signal["reasons"]))
            if self.trading_signal.get("warnings"):
                parts.append("风险: " + "; ".join(self.trading_signal["warnings"]))

        if self.indicators and self.indicators.get("success"):
            parts.append(f"### 技术指标摘要: {self.indicators.get('summary', 'N/A')}")

        if self.price_action and self.price_action.get("success"):
            parts.append(f"### 价格分析: {self.price_action.get('summary', 'N/A')}")

        if self.raw_data and self.raw_data.get("success"):
            meta = self.raw_data.get("metadata", {})
            parts.append(
                f"### 数据: {meta.get('row_count', 0)} 根K线, "
                f"{meta.get('date_start', '?')} ~ {meta.get('date_end', '?')}, "
                f"涨跌幅 {meta.get('change_pct', 'N/A')}%"
            )

        return "\n".join(parts)


class MemoryStore:
    """
    记忆存储管理器。
    维护对话历史和多个工作记忆槽位。
    """

    def __init__(self, max_history_tokens: int = 4000):
        self.history: list[Message] = []
        self.working: dict[str, WorkingMemory] = {}  # task_id -> WorkingMemory
        self._by_ticker: dict[str, dict[str, WorkingMemory]] = {}
        self.max_history_tokens = max_history_tokens
        # 全局摘要
        self.summary: str = ""

    def add_message(self, role: str, content: str, **kwargs) -> Message:
        """添加一条消息到对话历史"""
        msg = Message(role=role, content=content, **kwargs)
        self.history.append(msg)
        return msg

    def get_current_working(self, task_id: str = None) -> WorkingMemory:
        """获取当前工作记忆（若不存在则创建）"""
        if task_id is None:
            task_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        if task_id not in self.working:
            self.working[task_id] = WorkingMemory(task_id=task_id)
        return self.working[task_id]

    def ticker_memory(self, task_id: str, ticker: str, *, activate: bool = False) -> WorkingMemory:
        """同一任务可交错分析多只股票，保留完整交易所后缀。"""
        current = self.get_current_working(task_id)
        ticker = ticker.strip().upper()
        if not ticker:
            return current
        slots = self._by_ticker.setdefault(current.task_id, {})
        if ticker not in slots:
            slots[ticker] = WorkingMemory(task_id=current.task_id, ticker=ticker)
        if activate:
            self.working[current.task_id] = slots[ticker]
        return slots[ticker]

    def sole_ticker(self, task_id: str) -> str:
        slots = self._by_ticker.get(task_id, {})
        return next(iter(slots)) if len(slots) == 1 else ""

    def update_working(self, key: str, value: dict, task_id: str = None) -> None:
        """更新工作记忆中的指定字段"""
        wm = self.get_current_working(task_id)
        valid_keys = {"raw_data", "indicators", "price_action", "trading_signal", "ticker"}
        if key in valid_keys:
            setattr(wm, key, value)
        else:
            raise KeyError(f"工作记忆不支持字段: {key}，可选: {valid_keys}")

    def build_messages(self) -> list[dict]:
        """
        构建发送给 LLM 的完整消息列表。
        包含：
        - System Prompt
        - 摘要（如果存在）
        - 对话历史
        当历史过长时自动截断并生成摘要。
        """
        messages: list[dict] = []

        # 如果存在摘要，将其放在 system prompt 之后
        if self.summary:
            messages.append({
                "role": "system",
                "content": f"[历史对话摘要]\n{self.summary}",
            })

        for msg in self.history:
            messages.append(msg.to_openai_format())

        return messages

    def compact(self) -> None:
        """
        压缩历史：当对话历史过长时，将早期消息替换为一句话摘要，
        仅保留最近的 N 条消息。
        """
        if len(self.history) <= 20:
            return

        # 保留最近 15 条
        keep = 15
        early = self.history[:-keep]
        recent = self.history[-keep:]

        # 从早期消息中提取关键信息生成摘要
        summary_items = []
        for msg in early:
            if msg.role == "tool" and len(msg.content) > 100:
                continue
            if msg.role == "assistant" and len(msg.content) > 200:
                # 截取助手回复的前几句
                truncated = msg.content[:200].rsplit("。", 1)[0] + "。"
                summary_items.append(truncated)
                if len(summary_items) >= 5:
                    break

        self.summary = "前序对话摘要：\n" + "\n".join(summary_items) if summary_items else ""
        self.history = recent

    def get_raw_data_as_json(self) -> list[dict] | None:
        """从工作记忆中提取原始行情数据，方便传给 skills"""
        for wm in self.working.values():
            if wm.raw_data and wm.raw_data.get("success"):
                return wm.raw_data.get("data", [])
        return None
