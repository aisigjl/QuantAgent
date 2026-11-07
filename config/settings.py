"""
全局配置模块
负责管理 LLM 连接参数、API Key 等全局设置。
支持通过环境变量或 .env 文件加载配置。
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# 加载项目根目录下的 .env 文件
PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class Settings:
    """
    全局配置单例
    所有配置项优先从环境变量读取，其次使用默认值。
    """

    # ---------- LLM 连接配置 ----------
    # OpenAI 兼容的 API Base URL（可替换为任何兼容服务，如 vLLM, Ollama, DeepSeek 等）
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.modelarts-maas.com/openai/v1")
    # API Key
    # Never ship a credential fallback.  A local .env or process environment
    # must provide the key for real model calls.
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "").strip()
    # 模型名称
    LLM_MODEL: str = os.getenv("LLM_MODEL", "deepseek-v3")
    # LLM 请求超时时间（秒）
    LLM_TIMEOUT: float = float(os.getenv("LLM_TIMEOUT", "120"))

    # ---------- Agent 配置 ----------
    # 最大推理步数（防止无限循环）
    MAX_REACT_STEPS: int = int(os.getenv("MAX_REACT_STEPS", "10"))
    CONTEXT_WINDOW_TOKENS: int = int(os.getenv("CONTEXT_WINDOW_TOKENS", "0"))
    LLM_OUTPUT_TOKENS: int = int(os.getenv("LLM_OUTPUT_TOKENS", "8000"))
    LLM_EXPERT_OUTPUT_TOKENS: int = int(os.getenv("LLM_EXPERT_OUTPUT_TOKENS", "16000"))
    LLM_RECOVERY_OUTPUT_TOKENS: int = int(os.getenv("LLM_RECOVERY_OUTPUT_TOKENS", "32000"))
    # 是否开启详细日志
    VERBOSE: bool = os.getenv("VERBOSE", "true").lower() == "true"

    # ---------- 可选 Embedding 配置 ----------
    # 不自动复用聊天模型配置：只有三项齐全时才调用远程 embedding。
    EMBEDDING_BASE_URL: str = os.getenv("EMBEDDING_BASE_URL", "").strip()
    EMBEDDING_API_KEY: str = os.getenv("EMBEDDING_API_KEY", "").strip()
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "").strip()

    # ---------- Event Trigger 配置 ----------
    EVENT_MONITOR_ENABLED: bool = os.getenv("EVENT_MONITOR_ENABLED", "true").lower() == "true"
    EVENT_AUTO_ANALYZE_ENABLED: bool = os.getenv("EVENT_AUTO_ANALYZE_ENABLED", "false").lower() == "true"
    EVENT_POLL_INTERVAL_SECONDS: float = float(os.getenv("EVENT_POLL_INTERVAL_SECONDS", "30"))
    EVENT_MAX_AGE_SECONDS: int = int(os.getenv("EVENT_MAX_AGE_SECONDS", "600"))
    EVENT_COOLDOWN_SECONDS: int = int(os.getenv("EVENT_COOLDOWN_SECONDS", "600"))
    EVENT_TRIGGER_DEBUG: bool = os.getenv("EVENT_TRIGGER_DEBUG", "false").lower() == "true"

    # ---------- 数据配置 ----------
    # 默认数据存储目录
    DATA_DIR: Path = PROJECT_ROOT / "data"
    # 回测初始资金
    BACKTEST_INITIAL_CAPITAL: float = float(
        os.getenv("BACKTEST_INITIAL_CAPITAL", "100000.0")
    )

    @classmethod
    def display(cls) -> None:
        """打印当前配置摘要（隐藏敏感信息）"""
        print("=" * 60)
        print("⚙️  全局配置")
        print("=" * 60)
        print(f"  LLM Base URL:  {cls.LLM_BASE_URL}")
        print(f"  LLM Model:     {cls.LLM_MODEL}")
        print(f"  LLM Timeout:   {cls.LLM_TIMEOUT}s")
        print(f"  LLM API Key:   {'***' + cls.LLM_API_KEY[-6:] if len(cls.LLM_API_KEY) > 6 else 'N/A'}")
        print(f"  Max Steps:     {cls.MAX_REACT_STEPS}")
        print(f"  Verbose:       {cls.VERBOSE}")
        print(f"  Initial Cap:   ${cls.BACKTEST_INITIAL_CAPITAL:,.2f}")
        print("=" * 60)


# 导出单例
settings = Settings()
