"""
多智能体基类 (Base Agent)
--------------------------
提供 LLM 客户端初始化、工具权限过滤、简化 ReAct 推理循环。
各专家 Agent 继承此类，通过 allowed_skills 控制工具权限边界。

设计原则:
  - 最小权限: 每个 Agent 只拥有完成任务所需的工具
  - 共享注册中心: 所有 Agent 共用一个 SkillRegistry 实例
  - 独立 LLM 客户端: 每个 Agent 独立调用 LLM (共享 endpoint 配置)
"""

import json
import os
from datetime import datetime
from typing import Any

import openai

from agent.skill_registry import SkillRegistry
from agent.core import _compact_result_for_llm
from config.settings import settings


def _safe_json_loads(raw: str, context: str = "") -> dict:
    """安全解析 JSON，兼容国产 LLM 尾部多余字符。"""
    if not raw or not raw.strip():
        return {}

    # Strategy 1: 直接解析
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Strategy 2: 括号计数找第一个完整 JSON 对象
    clean = raw.strip()
    if clean.startswith("{"):
        depth = 0
        end = 0
        for i, ch in enumerate(clean):
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        if end > 0:
            try:
                return json.loads(clean[:end])
            except json.JSONDecodeError:
                pass

    return {}


class BaseAgent:
    """
    多智能体基类。

    用法::

        registry = SkillRegistry()
        agent = BaseAgent(
            name="MyExpert",
            system_prompt="你是一个专家...",
            allowed_skills=["fetch_historical_data", "calculate_technical_indicators"],
            registry=registry,
        )
        result = agent.run("分析 AAPL")

    on_step 回调 (用于 UI 流式展示)::

        def my_ui_update(event: dict):
            print(f"[{event['agent']}] {event['type']}: {event.get('summary', '')}")

        agent = BaseAgent(..., on_step=my_ui_update)
    """

    def __init__(
        self,
        name: str,
        system_prompt: str,
        allowed_skills: list[str],
        registry: SkillRegistry,
        max_steps: int = 5,
        on_step: callable = None,
    ):
        """
        Args:
            name:            Agent 名称（用于日志）
            system_prompt:   系统提示词
            allowed_skills:  该 Agent 被授权使用的工具名列表
            registry:        共享的技能注册中心
            max_steps:       最大推理步数
            on_step:         每步推理的回调, on_step(dict) — dict 含:
                             {agent, type, step, tool_calls, summary, status}
        """
        self.name = name
        self.system_prompt = system_prompt
        self.allowed_skills = allowed_skills
        self.registry = registry
        self.max_steps = max_steps
        self._on_step = on_step

        # ---- LLM 客户端 ----
        from web.utils.persistence import load_settings
        saved = load_settings()
        self.max_steps = saved.get("max_react_steps", max_steps)
        base_url = saved.get("llm_base_url") or os.getenv("LLM_BASE_URL") or settings.LLM_BASE_URL
        api_key = saved.get("llm_api_key") or os.getenv("LLM_API_KEY") or settings.LLM_API_KEY
        self.model = saved.get("llm_model") or os.getenv("LLM_MODEL") or settings.LLM_MODEL
        self.temperature = float(saved.get("temperature", 0.3))
        self.llm_timeout = float(os.getenv("LLM_TIMEOUT") or settings.LLM_TIMEOUT)

        self.client = openai.OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=self.llm_timeout,
            max_retries=1,
        )

        # ---- 权限隔离：只挂载被授权的工具 ----
        self.tools = self.registry.get_tools_by_names(self.allowed_skills)

        # ---- 轻量工作记忆（自动填充 data_json，避免 LLM 漏传） ----
        self._raw_data: list | None = None
        self._raw_ticker: str | None = None
        self.used_demo_data = False

        # ---- 统计 ----
        self.stats: dict[str, int] = {"tool_calls": 0, "total_tokens": 0}

    # ================================================================
    # 内部回调辅助
    # ================================================================

    def _emit(self, event_type: str, **kwargs) -> None:
        """安全调用 on_step 回调。"""
        if self._on_step:
            try:
                self._on_step({"agent": self.name, "type": event_type, **kwargs})
            except Exception:
                pass  # 回调失败不影响 Agent 运行

    # ================================================================
    # 主入口
    # ================================================================

    def run(self, user_message: str) -> str:
        """
        处理用户消息，执行 ReAct 推理循环。

        Args:
            user_message: 用户输入

        Returns:
            Agent 的最终回复文本
        """
        print(f"\n{'='*50}")
        print(f"🤖 [{self.name}] 启动 | 模型: {self.model} | 工具: {self.allowed_skills}")
        print(f"{'='*50}")

        self._raw_data = None
        self._raw_ticker = None
        self.used_demo_data = False
        self.stats = {"tool_calls": 0, "total_tokens": 0}
        step_count = 0
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self._build_runtime_prompt()},
            {"role": "user", "content": user_message},
        ]

        self._emit("start")

        while step_count < self.max_steps:
            step_count += 1
            print(f"\n--- [{self.name}] Step {step_count}/{self.max_steps} ---")
            self._emit("thinking", step=step_count, summary="正在分析...")

            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    tools=self.tools if self.tools else None,
                    tool_choice="auto" if self.tools else "none",
                    temperature=self.temperature,
                    max_tokens=4000,
                )
            except openai.BadRequestError as e:
                error_str = str(e)
                if any(m in error_str.lower() for m in (
                    "tool_call_id", "tool_calls", "tools is not supported",
                    "function calling is not supported",
                )):
                    # 退化为不带 tools 的纯文本调用
                    print(f"  ⚠️ 工具调用不兼容，退化为纯文本模式")
                    response = self.client.chat.completions.create(
                        model=self.model,
                        messages=messages,
                        temperature=self.temperature,
                        max_tokens=2000,
                    )
                else:
                    raise
            except openai.APIError as e:
                return f"[{self.name}] LLM API 调用失败: {e}"

            choice = response.choices[0]
            msg = choice.message
            finish_reason = choice.finish_reason

            if response.usage:
                self.stats["total_tokens"] += response.usage.total_tokens

            # ---- tool_calls → 执行工具，结果反馈给 LLM ----
            if finish_reason == "tool_calls" and msg.tool_calls:
                # 记录 assistant 消息（含 tool_calls）
                messages.append({
                    "role": "assistant",
                    "content": msg.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for tc in msg.tool_calls
                    ],
                })

                for tc in msg.tool_calls:
                    tool_name = tc.function.name
                    tool_args = _safe_json_loads(tc.function.arguments, tool_name)
                    tool_args = self._prepare_tool_args(tool_name, tool_args)

                    self._emit("tool_call", tool_name=tool_name, step=step_count)

                    if tool_name not in self.allowed_skills:
                        result = {"success": False, "error": f"工具 [{tool_name}] 未授权"}
                    else:
                        try:
                            result = self.registry.execute(tool_name, tool_args)
                            self.stats["tool_calls"] += 1
                        except Exception as e:
                            result = {"success": False, "error": str(e)}

                    print(f"  🔧 {tool_name}: {'✅' if result.get('success') else '❌'}")
                    self._emit("tool_result", tool_name=tool_name,
                               success=result.get("success", False),
                               summary=self._summarize_for_ui(tool_name, result),
                               step=step_count)

                    if result.get("_demo") or result.get("metadata", {}).get("is_demo"):
                        self.used_demo_data = True
                        self._raw_data = None
                        self._raw_ticker = None
                        return f"[{self.name}] 真实行情不可用，检测到演示数据，已停止交易研判。"

                    # 自动缓存数据，供后续工具自动填充
                    self._update_working_memory(tool_name, result)

                    # 截断长结果
                    result_str = json.dumps(
                        _compact_result_for_llm(tool_name, result),
                        ensure_ascii=False, default=str,
                    )

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "content": result_str,
                    })

                continue  # 继续循环，让 LLM 处理工具结果

            # ---- stop → 最终回复 ----
            if finish_reason == "stop":
                final_text = msg.content or ""
                print(f"✅ [{self.name}] 完成 ({step_count} 步, {self.stats['total_tokens']} tokens)")
                self._emit("done", step=step_count, tokens=self.stats["total_tokens"])
                return final_text

            # ---- length → 截断 ----
            if finish_reason == "length":
                print(f"⚠️ [{self.name}] 回复超长被截断，压缩历史并提示精简")
                # 保留 system prompt + 最后 3 条
                if len(messages) > 4:
                    messages = messages[:1] + messages[-3:]
                messages.append({
                    "role": "user",
                    "content": "（上一条回复太长被截断了。请精简输出，只保留关键结论。）",
                })
                continue

            # 其他 finish_reason
            return msg.content or ""

        # 达到最大步数
        print(f"⚠️ [{self.name}] 达到最大步数 ({self.max_steps})")
        return self._force_summary(messages)

    # ================================================================
    # 辅助方法
    # ================================================================

    def _prepare_tool_args(self, tool_name: str, tool_args: dict) -> dict:
        """
        自动填充 LLM 可能遗漏的参数。

        当 LLM 调用 calculate_technical_indicators / analyze_price_action 时，
        如果忘记传 data_json，从之前 fetch_historical_data 的结果中自动补上。
        """
        tool_args = dict(tool_args or {})

        needs_data = tool_name in {"calculate_technical_indicators", "analyze_price_action"}
        if needs_data and not tool_args.get("data_json") and self._raw_data:
            if str(tool_args.get("ticker", "")).upper() == self._raw_ticker:
                tool_args["data_json"] = self._raw_data

        return tool_args

    def _update_working_memory(self, tool_name: str, result: dict) -> None:
        """从工具返回结果中自动缓存关键数据。"""
        if tool_name == "fetch_historical_data":
            self._raw_data = None
            self._raw_ticker = None
            if result.get("success") and result.get("data"):
                self._raw_data = result["data"]
                self._raw_ticker = str(result.get("ticker", "")).upper()

    @staticmethod
    def _summarize_for_ui(tool_name: str, result: dict) -> str:
        """为 UI 生成工具执行结果的人类可读摘要。"""
        if not result.get("success"):
            return f"失败: {result.get('error', 'Unknown')[:80]}"

        if tool_name == "fetch_historical_data":
            meta = result.get("metadata", {})
            demo = " (演示数据)" if meta.get("is_demo") else ""
            return f"获取 {meta.get('row_count', 0)} 根K线{demo}, {meta.get('date_start','?')}~{meta.get('date_end','?')}"
        elif tool_name == "calculate_technical_indicators":
            return result.get("summary", "指标计算完成")[:120]
        elif tool_name == "analyze_price_action":
            return result.get("summary", "价格分析完成")[:120]
        elif tool_name == "search_financial_web":
            return f"检索到 {result.get('count', 0)} 条结果"
        elif tool_name == "search_finance_books":
            return f"检索到 {result.get('count', 0)} 条书籍片段"
        elif tool_name == "fetch_financial_source_url":
            return f"抓取 {result.get('source', '页面')} 完成"
        return "执行成功"

    def _build_runtime_prompt(self) -> str:
        """构建带运行时上下文和权限说明的系统提示词。"""
        today = datetime.now().strftime("%Y-%m-%d")
        skill_descriptions = self._build_skill_summary()

        return (
            f"{self.system_prompt}\n\n"
            f"## 运行时上下文\n"
            f"- 当前日期: {today}\n"
            f"- 不要根据模型训练截止日期判断数据是否最新\n"
            f"\n## 可用工具（仅限以下）\n"
            f"{skill_descriptions}\n"
            f"\n## 重要提示\n"
            f"- 请用中文回复用户\n"
            f"- 如果工具返回错误，请如实说明\n"
            f"- 不要在最终回复中展示工具调用原文或 JSON 参数"
        )

    def _build_skill_summary(self) -> str:
        """生成可用工具的简要描述。"""
        if not self.tools:
            return "(无工具 — 仅基于已有信息和推理能力回答)"
        lines = []
        for t in self.tools:
            func = t.get("function", {})
            lines.append(f"- **{func.get('name', '?')}**: {func.get('description', '')[:120]}")
        return "\n".join(lines)

    def _force_summary(self, messages: list[dict]) -> str:
        """达到最大步数时强制生成摘要。"""
        try:
            messages.append({
                "role": "user",
                "content": "你已达到最大推理步数。请基于已收集的信息，给出最终分析。用中文回复。不要再调用工具。",
            })
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=4000,
            )
            text = response.choices[0].message.content or ""
            return text
        except Exception:
            return f"[{self.name}] 达到最大推理步数，且无法生成摘要。"
