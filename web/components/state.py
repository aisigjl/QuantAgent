"""
会话状态管理 (Session State)
---------------------------
管理 Gradio 会话中的 Agent 实例、配置、对话历史和分析缓存。
使用 dataclass 实现，通过 gr.State 在 Gradio 组件间传递。
"""

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class AgentSession:
    """
    Agent 会话状态，包含 Web UI 所需的全部运行时数据。

    通过 gr.State 在 Gradio 的各个 Tab 间共享。
    """

    # LLM 配置
    llm_config: dict = field(default_factory=lambda: {
        "base_url": "",
        "api_key": "",
        "model": "",
        "max_steps": 10,
        "temperature": 0.3,
    })

    # 对话历史 (用于 gr.Chatbot: list of {"role": "user"|"assistant", "content": str})
    chat_messages: list = field(default_factory=list)
    current_chat_id: str = ""

    # ReAct 步骤历史 (用于步骤可视化面板)
    step_events: list = field(default_factory=list)

    # 最近分析结果缓存 (用于分析仪表板)
    current_analysis: dict = field(default_factory=lambda: {
        "ticker": "",
        "raw_data": None,
        "indicators": None,
        "price_action": None,
        "trading_signal": None,
    })

    # 最近回测结果缓存
    current_backtest: dict = field(default_factory=lambda: {
        "result": None,
    })

    # 元数据
    session_id: str = field(default_factory=lambda: datetime.now().strftime("%Y%m%d_%H%M%S"))
    created_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    # Agent 实例（延迟初始化）
    _agent: object = field(default=None, repr=False)

    @property
    def agent(self):
        """获取或创建 StreamingTradingAgent 实例"""
        if self._agent is None:
            try:
                from web.utils.persistence import load_settings
                self.llm_config = {**self.llm_config, **load_settings()}
                self.reset_agent()
                return self._agent
            except Exception:
                pass
            from agent.streaming import StreamingTradingAgent
            self._agent = StreamingTradingAgent()
        return self._agent

    def reset_agent(self) -> None:
        """重新初始化 Agent（配置变更时调用）"""
        from agent.streaming import StreamingTradingAgent
        import os

        base_url = self.llm_config.get("llm_base_url") or self.llm_config.get("base_url")
        api_key = self.llm_config.get("llm_api_key") or self.llm_config.get("api_key")
        model = self.llm_config.get("llm_model") or self.llm_config.get("model")
        max_steps = self.llm_config.get("max_react_steps") or self.llm_config.get("max_steps")
        temperature = self.llm_config.get("temperature")

        # 应用配置到环境变量
        if base_url:
            os.environ["LLM_BASE_URL"] = base_url
        if api_key:
            os.environ["LLM_API_KEY"] = api_key
        if model:
            os.environ["LLM_MODEL"] = model
        if max_steps:
            os.environ["MAX_REACT_STEPS"] = str(max_steps)
        if temperature is not None:
            os.environ["LLM_TEMPERATURE"] = str(temperature)

        # 重新创建 Agent
        self._agent = StreamingTradingAgent()
        # 清除历史
        self.chat_messages = []
        self.step_events = []

    def clear_chat(self) -> None:
        """清除对话历史"""
        self.chat_messages = []
        self.step_events = []
        if self._agent is not None:
            self._agent.memory = type(self._agent.memory)()

    def load_chat(self, chat_id: str, messages: list[dict]) -> None:
        """加载指定对话，并同步 Agent 短期记忆"""
        self.current_chat_id = chat_id
        self.chat_messages = list(messages or [])
        self.step_events = []
        if self._agent is not None:
            self._agent.memory = type(self._agent.memory)()
            for msg in self.chat_messages:
                role = msg.get("role")
                content = msg.get("content", "")
                if role in {"user", "assistant"} and content:
                    self._agent.memory.add_message(role, content)

    def add_chat_message(self, role: str, content: str) -> None:
        """添加一条聊天消息"""
        self.chat_messages.append({"role": role, "content": content})

    def get_agent_initialized(self) -> bool:
        """检查 Agent 是否已成功初始化"""
        if self._agent is None:
            try:
                _ = self.agent
                return True
            except Exception:
                return False
        return True
