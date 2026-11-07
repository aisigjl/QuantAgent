"""Application-wide configuration for the local, single-user desktop server.

Web overrides are memory-only. Each analysis takes one immutable snapshot so a
configuration change cannot mix credentials or providers within a running task.
"""
from dataclasses import dataclass, field, replace
from threading import RLock
import os
from urllib.parse import urlsplit

from config.settings import settings


@dataclass(frozen=True)
class LLMConfig:
    base_url: str
    api_key: str = field(repr=False)
    model: str
    max_steps: int = 10
    temperature: float = 0.3
    timeout: float = 120
    source: str = "local"
    version: int = 0


def local_config() -> LLMConfig:
    return LLMConfig(
        base_url=os.getenv("LLM_BASE_URL") or settings.LLM_BASE_URL,
        api_key=(os.getenv("LLM_API_KEY") or settings.LLM_API_KEY).strip(),
        model=os.getenv("LLM_MODEL") or settings.LLM_MODEL,
        max_steps=int(os.getenv("MAX_REACT_STEPS") or settings.MAX_REACT_STEPS),
        temperature=float(os.getenv("LLM_TEMPERATURE", "0.3")),
        timeout=float(os.getenv("LLM_TIMEOUT") or settings.LLM_TIMEOUT),
    )


def web_config(base_url, api_key, model, max_steps=10, temperature=0.3) -> LLMConfig:
    base_url, api_key, model = base_url.strip(), api_key.strip(), model.strip()
    parsed = urlsplit(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("请输入有效的服务地址，例如 https://api.deepseek.com。")
    if not api_key or not model:
        raise ValueError("请填写 API Key 和模型名称。")
    if not 3 <= int(max_steps) <= 20 or not 0 <= float(temperature) <= 1:
        raise ValueError("请检查高级设置的取值。")
    return LLMConfig(base_url, api_key, model, int(max_steps), float(temperature), source="web")


class RuntimeConfigStore:
    def __init__(self, local_loader=local_config):
        self._local_loader = local_loader
        self._override = None
        self._version = 0
        self._lock = RLock()

    def snapshot(self) -> LLMConfig:
        with self._lock:
            return replace(self._override or self._local_loader(), version=self._version)

    def apply(self, config: LLMConfig | None) -> LLMConfig:
        with self._lock:
            self._override = config if config and config.api_key else None
            self._version += 1
            return self.snapshot()


runtime_config = RuntimeConfigStore()
