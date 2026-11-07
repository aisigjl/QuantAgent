"""
Agent 决策中枢 (Agent Core)
---------------------------
基于 ReAct (Reasoning + Acting) 逻辑的智能体核心。
工作流程：
  1. 接收用户指令或定时任务
  2. 思考 (Reason): 调用 LLM 分析当前状态
  3. 行动 (Act):   执行 LLM 选择的工具 (Skill)
  4. 观察 (Observe):  读取工具返回结果
  5. 循环直到完成任务或达到最大步数

支持两种工具调用模式（自动切换）：
  - 原生 Function Calling 模式（优先，OpenAI 标准协议）
  - 文本解析模式（回退，兼容不支持 tool_call_id 校验的国产 LLM 代理）
"""
import json
import re
from datetime import datetime
from typing import Any

import openai

from config.settings import settings
from agent.memory import MemoryStore
from agent.context import ContextManager, TokenBudget, ContextError, READ_TOOL, ARTIFACT_TOOL, native_arguments, protocol_reasoning
from agent.observability import (
    TraceRecorder,
    trace_timer,
    validate_tool_arguments,
)


# ============================================================
# JSON 安全解析 — 国产 LLM 常见尾部多余内容
# ============================================================

def _safe_json_loads(raw: str, context: str = "") -> dict:
    """
    安全解析 JSON 字符串。

    部分国产 LLM 的 function.arguments 可能包含尾部多余字符
    (如多余换行、markdown 残留或第二段文本)。尝试多种策略提取有效 JSON。

    Args:
        raw:     LLM 返回的参数字符串
        context: 日志上下文 (工具名等)

    Returns:
        dict — 解析后的参数，解析失败返回空 {}
    """
    if not raw or not raw.strip():
        return {}

    # Strategy 1: 直接解析（大部分情况）
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass

    # Strategy 2: 尝试找到第一个完整 JSON 对象
    # 从位置 0 开始找 {，用括号计数找到配对的 }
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

    # Strategy 3: 去掉尾部字符后再试
    # 常见情况: 合法 JSON 后面跟了换行或 markdown 符号
    for trim_len in range(len(clean) - 1, max(len(clean) - 500, 0), -1):
        candidate = clean[:trim_len]
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue

    # 最终回退: 返回空字典
    return {}


def sanitize_model_content(text: str) -> str:
    """
    Remove tool-call markup that some OpenAI-compatible model gateways leak as
    plain assistant text.
    """
    if not text:
        return ""

    cleaned = TradingAgent._strip_tool_calls(text)
    block_pattern = (
        r"<[｜|]tool[▁_\s]*calls?[▁_\s]*begin[｜|]>.*?"
        r"<[｜|]tool[▁_\s]*calls?[▁_\s]*end[｜|]>"
    )
    previous = None
    while previous != cleaned:
        previous = cleaned
        cleaned = re.sub(block_pattern, "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(
        r"```(?:json)?\s*<[｜|]tool[▁_\s]*calls?[▁_\s]*begin[｜|]>.*?```",
        "",
        cleaned,
        flags=re.DOTALL | re.IGNORECASE,
    )
    cleaned = re.sub(
        r"function\s*<[｜|]tool[▁_\s]*sep[｜|]>\s*[a-zA-Z_][\w]*\s*\{.*?\}",
        "",
        cleaned,
        flags=re.DOTALL | re.IGNORECASE,
    )
    cleaned = re.sub(
        r"<[｜|]tool[▁_\s]*calls?[▁_\s]*(?:begin|end)[｜|]>",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"<[｜|]tool[▁_\s]*call[▁_\s]*(?:begin|end)[｜|]>",
        "",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned.strip()


def _compact_result_for_llm(tool_name: str, result: dict) -> dict:
    """Keep tool observations small while preserving enough facts for the LLM."""
    if not isinstance(result, dict):
        return {"result": result}

    if tool_name == "fetch_historical_data" and result.get("success"):
        data = result.get("data") or []
        compact = {
            "success": result.get("success"),
            "ticker": result.get("ticker"),
            "metadata": result.get("metadata", {}),
            "error": result.get("error"),
            "data_note": (
                "完整K线数据已保存在Agent工作记忆中；后续指标/价格行为工具可只传ticker，"
                "无需重复传data_json。"
            ),
            "recent_data": data[-10:],
        }
        if data:
            compact["first_data"] = data[0]
        if result.get("_demo"):
            compact["_demo"] = True
        return compact

    if tool_name in {"calculate_technical_indicators", "analyze_price_action", "generate_trading_signal"}:
        return {k: v for k, v in result.items() if k != "data"}

    return result


def _is_native_tooling_error(error: Exception | str) -> bool:
    """
    Detect OpenAI-compatible gateways that do not fully support native tools.

    Providers use different error wording for the same issue: some complain
    about tool_call_id continuity, while others reject the tools parameter
    outright. In all of these cases text mode can still work.
    """
    error_str = str(error).lower()
    markers = (
        "tool_call_id",
        "tool_calls",
        "no matching tool call",
        "tools is not supported",
        "tool is not supported",
        "function calling is not supported",
        "function call is not supported",
        "function_call is not supported",
        "unsupported parameter: 'tools'",
        'unsupported parameter: "tools"',
        "unknown parameter: tools",
        "unrecognized request argument supplied: tools",
        "extra inputs are not permitted",
        "extra fields not permitted",
    )
    return any(marker in error_str for marker in markers)


# ============================================================
# Agent 核心
# ============================================================

# ---- 原生 Function Calling 模式的系统提示词（动态生成） ----
def _build_native_system_prompt(registry) -> str:
    """根据已注册的工具动态生成原生模式的 System Prompt。"""
    tools_text = registry.get_tools_text_description()
    return f"""你是一位专业量化交易分析师 AI 助手。你的任务是帮助用户分析股票市场数据并给出交易建议。

## 你的能力
你可以使用以下工具来分析股票：
1. **fetch_historical_data** — 获取历史 K 线数据
2. **calculate_technical_indicators** — 计算 MA/MACD/RSI/布林带等技术指标
3. **analyze_price_action** — 分析价格行为（支撑/阻力/趋势/形态）
4. **generate_trading_signal** — 综合所有数据生成交易信号
5. **search_finance_books** — 检索本地金融书籍知识库，参考技术分析和交易心理内容
6. **search_financial_web** — 检索白名单金融网站的公开信息，返回标题、URL、来源和抓取时间
7. **fetch_financial_source_url** — 抓取白名单金融网站单个 URL 的公开页面文本

## 工作流程
当用户要求分析某只股票时，请遵循以下流程：
1. 先用 fetch_historical_data 获取数据
2. 再分别调用 calculate_technical_indicators 和 analyze_price_action 进行分析
3. 如果用户问题涉及交易心理、趋势线、形态、支撑阻力、止损纪律等书籍知识，可调用 search_finance_books 补充依据
4. 如果用户问题涉及最新新闻、政策、网站信息、Quantpedia策略、财联社/新浪/Wind/万方等来源，必须调用 search_financial_web 或 fetch_financial_source_url
5. 最后调用 generate_trading_signal 生成交易建议
6. 用通俗易懂的中文向用户总结分析结果

## 重要提示
- 当前日期由系统运行时提供。涉及“最新、今天、昨天、近期、当前价格”等问题时，必须以工具返回的 metadata.date_end / fetched_at 为准，不能使用模型训练知识截止日期推断。
- 用户没有指定日期范围时，fetch_historical_data 默认使用“当前日期往前约6个月”作为 start_date，并使用当前日期作为 end_date；不要自行选择 2024 年或其他旧日期。
- 每次获取数据后，必须基于实际数据进行分析。
- 如果 fetch_historical_data 返回 metadata.is_demo=true，必须明确告诉用户当前是演示数据，不得当作真实行情给出交易结论。
- 在给出交易建议时，务必同时说明风险。
- 引用书籍知识时只做简短转述，不要大段摘抄原文。
- 使用外部网站信息时，最终回答必须标明来源名称和 URL；工具没有返回结果时，不得声称查到了最新信息。
- 如果某个工具返回错误，请尝试用其他方式完成任务或向用户说明。
- 所有投资建议仅供参考，不构成投资决策依据。
- 请用中文回复用户。
- 不要在最终回复中展示任何工具调用原文、JSON 参数、内部标签或函数名。"""


# ---- 文本解析模式的系统提示词（不含 tools 参数，让 LLM 以文本格式输出工具调用） ----
def _build_text_mode_system_prompt(tool_registry) -> str:
    tools_text = tool_registry.get_tools_text_description()
    return f"""你是一位专业量化交易分析师 AI 助手。你的任务是帮助用户分析股票市场数据并给出交易建议。

## 可用工具
{tools_text}
## 工具调用方式

当你需要调用工具时，请严格按照以下 XML 格式输出（不要把工具调用放在 markdown 代码块里）：

<tool_call>
{{
  "name": "工具名称",
  "arguments": {{"参数名": "参数值", ...}}
}}
</tool_call>

你可以一次输出多个 <tool_call> 块来同时调用多个工具。

### 调用示例
<tool_call>
{{"name": "fetch_historical_data", "arguments": {{"ticker": "AAPL", "start_date": "2024-01-01"}}}}
</tool_call>

## 工作流程
当用户要求分析某只股票时，请遵循以下流程：
1. 先用 fetch_historical_data 获取数据
2. 再分别调用 calculate_technical_indicators 和 analyze_price_action 进行分析
3. 如果用户问题涉及交易心理、趋势线、形态、支撑阻力、止损纪律等书籍知识，可调用 search_finance_books 补充依据
4. 如果用户问题涉及最新新闻、政策、网站信息、Quantpedia策略、财联社/新浪/Wind/万方等来源，必须调用 search_financial_web 或 fetch_financial_source_url
5. 最后调用 generate_trading_signal 生成交易建议
6. 用通俗易懂的中文向用户总结分析结果

## 重要提示
- 当前日期由系统运行时提供。涉及“最新、今天、昨天、近期、当前价格”等问题时，必须以工具返回的 metadata.date_end / fetched_at 为准，不能使用模型训练知识截止日期推断。
- 用户没有指定日期范围时，fetch_historical_data 默认使用“当前日期往前约6个月”作为 start_date，并使用当前日期作为 end_date；不要自行选择 2024 年或其他旧日期。
- 每次获取数据后，必须基于实际数据进行分析。
- 如果 fetch_historical_data 返回 metadata.is_demo=true，必须明确告诉用户当前是演示数据，不得当作真实行情给出交易结论。
- 在给出交易建议时，务必同时说明风险。
- 引用书籍知识时只做简短转述，不要大段摘抄原文。
- 使用外部网站信息时，最终回答必须标明来源名称和 URL；工具没有返回结果时，不得声称查到了最新信息。
- 如果某个工具返回错误，请尝试用其他方式完成任务或向用户说明。
- 所有投资建议仅供参考，不构成投资决策依据。
- 请用中文回复用户。
- 当你已经收集到足够信息后，直接输出最终分析报告，不要再调用工具。
- 最终回复只写给用户看的分析结论，不要包含任何工具调用原文、JSON 参数、内部标签或函数名。"""


class TradingAgent:
    """
    基于 ReAct 逻辑的量化交易 Agent。

    核心循环：
    while not done and steps < max_steps:
        1. 构建消息列表（系统提示 + 历史 + 工作记忆）
        2. 调用 LLM 获取思考结果和行动
        3. 如果 LLM 要求调用工具 → 执行工具 → 观察结果 → 继续
        4. 如果 LLM 给出最终回复 → 结束

    模式切换：
    - 默认尝试原生 Function Calling（mode='native'）
    - 遇到 tool_call_id 校验错误时自动降级为文本解析模式（mode='text'）
    """

    def __init__(self, llm_config=None):
        """初始化 Agent：创建 LLM 客户端、工具注册表、记忆模块"""
        # ---------- LLM 客户端 ----------
        import os

        from config.runtime import runtime_config
        self.llm_config = llm_config or runtime_config.snapshot()
        base_url, api_key = self.llm_config.base_url, self.llm_config.api_key
        self.model = self.llm_config.model
        self.max_steps = self.llm_config.max_steps
        self.temperature = self.llm_config.temperature
        self.llm_timeout = self.llm_config.timeout

        self.client = openai.OpenAI(
            base_url=base_url,
            # SDK 2.x 构造阶段要求非空凭据。占位值只保证离线测试和配置页
            # 可启动；真实调用仍必须由用户通过 .env 提供 LLM_API_KEY。
            api_key=api_key or "not-configured",
            timeout=self.llm_timeout,
            max_retries=0,
        )
        self.verbose = settings.VERBOSE

        # ---------- 工具注册 ----------
        from agent.skill_registry import SkillRegistry
        self.registry = SkillRegistry()

        # ---------- 记忆 ----------
        self.memory = MemoryStore()
        self.context = ContextManager(TokenBudget.configured(self.model, base_url), label="对话")

        # ---------- 统计 ----------
        self.stats: dict[str, int] = {"total_steps": 0, "tool_calls": 0, "total_tokens": 0}

        # ---------- 模式控制 ----------
        # 'native': 使用 OpenAI 原生 Function Calling
        # 'text':   使用文本解析模式（兼容国产代理）
        # None:     尚未确定，首次调用时自动探测
        self._mode: str | None = None
        self._current_task_id: str | None = None
        self.trace = TraceRecorder()
        self._trace_agent = self.__class__.__name__
        self._trace_step = 0

    def _start_trace_run(self, agent_name: str | None = None) -> None:
        """Start a new auditable run without retaining hidden reasoning text."""
        self.trace = TraceRecorder()
        self.stats = {"total_steps": 0, "tool_calls": 0, "total_tokens": 0}
        self._trace_agent = agent_name or self.__class__.__name__
        self._trace_step = 0
        self.context.begin_turn()
        self._context_usage_start = self.context.stats["total_tokens"]
        self.trace.emit(
            agent=self._trace_agent,
            event_type="start",
            metadata={
                "model": self.model,
                "mode": self._mode or "auto",
                "max_steps": self.max_steps,
            },
        )

    def _finish_trace(self, content: str, *, success: bool = True) -> str:
        context_usage = self.context.stats["total_tokens"] - getattr(self, "_context_usage_start", 0)
        if context_usage:
            self.stats["total_tokens"] = context_usage
        self.stats["context"] = dict(self.context.stats)
        self.trace.emit(
            agent=self._trace_agent,
            event_type="final",
            step=self._trace_step,
            success=success,
            token_usage=self.stats["total_tokens"],
            metadata={"has_content": bool(content.strip())},
        )
        return content

    def export_trace(self, path: str) -> str:
        """Export the latest run as JSONL and return the resolved path."""
        return str(self.trace.export_jsonl(path).resolve())

    # ================================================================
    # 工具注册
    # ================================================================

    # (工具注册已由 SkillRegistry 自动完成 — 扫描 skills/*.json 并动态加载对应模块)
    # ================================================================
    # ReAct 循环
    # ================================================================

    def chat(self, user_message: str) -> str:
        """
        处理用户消息的主入口。
        启动 ReAct 循环：思考 → 行动 → 观察 → ... → 最终回复。

        Args:
            user_message: 用户输入的自然语言指令

        Returns:
            Agent 的最终回复文本
        """
        step_count = 0
        self._start_trace_run("TradingAgent")
        self._current_task_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.memory.add_message("user", user_message)

        if self.verbose:
            print(f"\n{'='*60}")
            mode_label = self._mode or "auto"
            print(f"🤖 Agent 启动 | 模型: {self.model} | 模式: {mode_label} | 最大步数: {self.max_steps}")
            print(f"{'='*60}")
            print(f"📝 用户: {user_message[:200]}{'...' if len(user_message) > 200 else ''}")

        while step_count < self.max_steps:
            step_count += 1
            self._trace_step = step_count
            self.stats["total_steps"] += 1
            if self.verbose:
                print(f"\n--- Step {step_count}/{self.max_steps} ---")

            try:
                if self._mode == "text":
                    # 文本解析模式
                    result = self._step_text_mode(step_count)
                else:
                    # 原生模式（或首次自动探测）
                    result = self._step_native_mode(step_count)

                if result is not None:
                    # 返回非 None 表示 Agent 已完成
                    return self._finish_trace(result)

            except openai.APIError as e:
                error_msg = f"LLM API 调用失败: {e}"
                self.trace.emit(
                    agent=self._trace_agent,
                    event_type="error",
                    step=step_count,
                    success=False,
                    error_type=type(e).__name__,
                )
                if self.verbose:
                    print(f"  ❌ {error_msg}")
                if step_count == 1:
                    return self._finish_trace(
                        f"抱歉，连接 LLM 服务失败：{error_msg}\n请检查 API Key 和 Base URL 配置。",
                        success=False,
                    )
                # step_count > 1: 持久性错误，尝试切换到文本模式或返回摘要
                if self._mode == "native" and _is_native_tooling_error(e):
                    if self.verbose:
                        print("  🔄 自动切换到文本解析模式...")
                    self._mode = "text"
                    self._cleanup_tool_messages_for_text_mode()
                    self.trace.emit(
                        agent=self._trace_agent,
                        event_type="mode_switch",
                        step=step_count,
                        success=True,
                        metadata={"from": "native", "to": "text"},
                    )
                    continue
                return self._finish_trace(self._force_summary(), success=False)

            except Exception as e:
                error_msg = f"Agent 执行异常: {type(e).__name__}: {e}"
                self.trace.emit(
                    agent=self._trace_agent,
                    event_type="error",
                    step=step_count,
                    success=False,
                    error_type=type(e).__name__,
                )
                if self.verbose:
                    print(f"  ❌ {error_msg}")
                return self._finish_trace(f"分析过程中出现异常：{error_msg}", success=False)

        # 达到最大步数
        if self.verbose:
            print(f"⚠️ 达到最大步数限制 ({self.max_steps})")
        return self._finish_trace(self._force_summary(), success=False)

    # ================================================================
    # 原生 Function Calling 模式
    # ================================================================

    @staticmethod
    def _serialize_tool_calls(tool_calls) -> list[dict] | None:
        """将 OpenAI SDK 的 tool_calls 对象序列化为可存储的 dict 列表"""
        if not tool_calls:
            return None
        result = []
        for tc in tool_calls:
            result.append({
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                },
            })
        return result

    def _step_native_mode(self, step_count: int) -> str | None:
        """
        执行一步原生 Function Calling 模式的推理。
        返回 None 表示需要继续循环，返回 str 表示完成。
        如果遇到 tool_call_id 校验错误，自动降级为文本模式。
        """
        messages = self._build_messages_native()

        try:
            with trace_timer() as llm_timer:
                response = self._call_llm_native(messages)
        except openai.BadRequestError as e:
            if _is_native_tooling_error(e):
                if self.verbose:
                    print("  ⚠️ 检测到 LLM 代理不支持原生 Function Calling")
                    print(f"  🔄 自动切换到文本解析模式...")
                self._mode = "text"
                # 清理记忆中已有的 tool 消息，避免污染文本模式的消息历史
                self._cleanup_tool_messages_for_text_mode()
                self.trace.emit(
                    agent=self._trace_agent,
                    event_type="mode_switch",
                    step=step_count,
                    success=True,
                    metadata={"from": "native", "to": "text"},
                )
                return None  # 继续循环，下次走文本模式
            raise

        choice = response.choices[0]
        finish_reason = choice.finish_reason
        assistant_msg = choice.message

        if response.usage:
            self.stats["total_tokens"] += response.usage.total_tokens
        self.trace.emit(
            agent=self._trace_agent,
            event_type="llm_result",
            step=step_count,
            success=True,
            latency_ms=llm_timer.latency_ms,
            token_usage=self.stats["total_tokens"],
            metadata={"mode": "native", "finish_reason": finish_reason},
        )

        # ---- 首次成功调用，锁定为 native 模式 ----
        if self._mode is None:
            self._mode = "native"
            if self.verbose:
                print("  ✅ 原生 Function Calling 模式可用")

        # ---- 判断终止条件 ----
        if finish_reason == "stop":
            content = assistant_msg.content or ""
            leaked_tool_calls = self._parse_tool_calls_from_text(content)
            if leaked_tool_calls:
                if self.verbose:
                    print("  ⚠️ 检测到模型将工具调用作为文本输出，已自动解析执行")
                self._mode = "text"
                self.trace.emit(
                    agent=self._trace_agent,
                    event_type="mode_switch",
                    step=step_count,
                    success=True,
                    metadata={"from": "native", "to": "text", "reason": "text_tool_call"},
                )
                result_parts = []
                for tc in leaked_tool_calls:
                    tool_name = tc["name"]
                    result = self._execute_and_record_tool(tool_name, tc["arguments"])
                    result_str = self._tool_content(tool_name, result)
                    result_parts.append(
                        f'<tool_result name="{tc["name"]}">\n{result_str}\n</tool_result>'
                    )
                feedback = "以下是工具执行结果：\n\n" + "\n\n".join(result_parts)
                self.memory.add_message("user", feedback)
                return None

            final_text = sanitize_model_content(content)
            self.memory.add_message("assistant", final_text, reasoning_content=protocol_reasoning(assistant_msg))
            if self.verbose:
                print(f"✅ Agent 完成 (共 {step_count} 步, {self.stats['total_tokens']} tokens)")
            return final_text

        elif finish_reason == "tool_calls":
            tool_calls = assistant_msg.tool_calls

            # 记录助手消息（包含 tool_calls）
            self.memory.add_message(
                "assistant",
                assistant_msg.content or "",
                tool_calls=self._serialize_tool_calls(tool_calls),
                reasoning_content=protocol_reasoning(assistant_msg),
            )

            for tc in tool_calls:
                tool_name = tc.function.name
                tool_args = native_arguments(tc.function.arguments)
                self._execute_and_record_tool(tool_name, tool_args, tool_call_id=tc.id)

            return None  # 继续循环

        elif finish_reason == "length":
            raise ContextError("模型回复不完整，本轮未发布结果。")

        else:
            self.memory.add_message(
                "assistant",
                assistant_msg.content or f"[finish_reason={finish_reason}]",
            )
            return sanitize_model_content(assistant_msg.content or "")

    def _call_llm_native(self, messages: list[dict]) -> openai.types.chat.ChatCompletion:
        """原生模式 LLM 调用：带 tools 参数"""
        return self.context.call(self.client,
            model=self.model,
            messages=messages,
            tools=self.registry.get_openai_tools(),
            temperature=self.temperature,
        )

    def _build_messages_native(self) -> list[dict]:
        """构建原生模式的消息列表"""
        messages = [{"role": "system", "content": self._runtime_system_prompt(_build_native_system_prompt(self.registry))}]
        messages.extend(self.memory.build_messages())
        return messages

    # ================================================================
    # 文本解析模式（兼容不支持 tool_call_id 的 LLM 代理）
    # ================================================================

    def _step_text_mode(self, step_count: int) -> str | None:
        """
        执行一步文本解析模式的推理。
        LLM 以 <tool_call> XML 标签格式输出工具调用，
        Agent 解析并执行，结果以 <tool_result> 格式反馈。
        """
        messages = self._build_messages_text()

        with trace_timer() as llm_timer:
            response = self._call_llm_text(messages)

        choice = response.choices[0]
        assistant_msg = choice.message
        content = assistant_msg.content or ""

        if response.usage:
            self.stats["total_tokens"] += response.usage.total_tokens
        # ---- 解析文本中的 <tool_call> 标签 ----
        tool_calls_parsed = self._parse_tool_calls_from_text(content)
        self.trace.emit(
            agent=self._trace_agent,
            event_type="llm_result",
            step=step_count,
            success=True,
            latency_ms=llm_timer.latency_ms,
            token_usage=self.stats["total_tokens"],
            metadata={"mode": "text", "finish_reason": "tool_calls" if tool_calls_parsed else "stop"},
        )

        if tool_calls_parsed:
            # 有工具调用
            if self.verbose:
                # 打印 LLM 正文部分（工具调用之外的内容）
                text_only = self._strip_tool_calls(content).strip()
                if text_only:
                    print(f"  💬 LLM: {text_only[:200]}")

            # 记录助手消息
            self.memory.add_message("assistant", content)

            # 执行每个工具并将结果拼成一条 user 消息
            result_parts = []
            for tc in tool_calls_parsed:
                tool_name = tc["name"]
                tool_args = tc["arguments"]
                result = self._execute_and_record_tool(tool_name, tool_args)

                # 截断过长结果
                result_str = self._tool_content(tool_name, result)
                result_parts.append(
                    f'<tool_result name="{tool_name}">\n{result_str}\n</tool_result>'
                )

            # 将工具结果以 user 消息形式反馈（避免 tool_call_id 校验问题）
            feedback = "以下是工具执行结果：\n\n" + "\n\n".join(result_parts)
            self.memory.add_message("user", feedback)

            return None  # 继续循环

        else:
            # 没有工具调用，视为最终回复
            content = sanitize_model_content(content)
            self.memory.add_message("assistant", content)
            if self.verbose:
                print(f"✅ Agent 完成 (共 {step_count} 步, {self.stats['total_tokens']} tokens)")
            return content

    def _call_llm_text(self, messages: list[dict]) -> openai.types.chat.ChatCompletion:
        """文本模式 LLM 调用：不带 tools 参数"""
        return self.context.call(self.client,
            model=self.model,
            messages=messages,
            tools=False,
            temperature=self.temperature,
        )

    def _build_messages_text(self) -> list[dict]:
        """构建文本模式的消息列表"""
        system_prompt = _build_text_mode_system_prompt(self.registry)
        messages = [{"role": "system", "content": self._runtime_system_prompt(system_prompt)}]
        from agent.base_agent import _text_history
        # The helper's final no-tools instruction is for terminal summaries;
        # text-mode ReAct still supports XML tool calls.
        messages.extend(_text_history(self.memory.build_messages())[:-1])
        messages[0]["content"] += "\n辅助工具 read_context_artifact：参数 artifact_id（字符串）、offset（整数，可选）、max_chars（1到3000，可选）；仅可读取本会话归档。"
        return messages

    @staticmethod
    def _runtime_system_prompt(base_prompt: str) -> str:
        today = datetime.now().strftime("%Y-%m-%d")
        return (
            f"{base_prompt}\n\n"
            f"## 运行时上下文\n"
            f"- 当前日期: {today}\n"
            f"- 默认行情日期范围: 如果用户没有明确指定日期，start_date 使用当前日期往前约6个月，end_date 使用 {today}。\n"
            f"- 不要根据模型训练截止日期判断行情数据是否最新。\n"
            f"- 如果工具返回的最后交易日早于当前日期，这是交易日历、数据源延迟或网络问题；必须按工具 metadata 说明具体日期。\n"
            f"- 禁止编造“只能获取到某年某月某日之前数据”的说法，除非工具错误或 metadata 明确给出。"
        )

    def _parse_tool_calls_from_text(self, text: str) -> list[dict]:
        """
        从 LLM 文本输出中解析 <tool_call> 标签。

        支持的格式:
        <tool_call>
        {"name": "...", "arguments": {...}}
        </tool_call>

        Returns:
            [{"name": str, "arguments": dict}, ...]
        """
        results = []

        # 匹配 <tool_call>...</tool_call> 块
        pattern = r"<tool_call>\s*(.*?)\s*</tool_call>"
        matches = re.findall(pattern, text, re.DOTALL)

        for match in matches:
            try:
                # 去掉可能的 markdown 代码块标记
                clean = match.strip()
                if clean.startswith("```") and clean.endswith("```"):
                    clean = clean[3:-3].strip()
                if clean.startswith("json"):
                    clean = clean[4:].strip()
                parsed = _safe_json_loads(clean, "text_tool_call")
                if "name" in parsed and "arguments" in parsed:
                    results.append({
                        "name": parsed["name"],
                        "arguments": parsed["arguments"],
                    })
                else:
                    if self.verbose:
                        print(f"  ⚠️ 工具调用格式不完整: {clean[:100]}")
            except json.JSONDecodeError as je:
                if self.verbose:
                    print(f"  ⚠️ 工具调用 JSON 解析失败: {je} | 内容: {match[:100]}")

        # 兼容部分模型泄漏的内部工具调用 token，例如：
        # <｜tool▁calls▁begin｜>function<｜tool▁sep｜>name {json}<｜tool▁call▁end｜>
        leaked_pattern = (
            r"function\s*<[｜|]tool[▁_\s]*sep[｜|]>\s*"
            r"(?P<name>[a-zA-Z_][\w]*)\s*"
            r"(?P<args>\{.*?\})\s*"
            r"(?=<[｜|]tool[▁_\s]*calls?[▁_\s]*end[｜|]>"
            r"|<[｜|]tool[▁_\s]*call[▁_\s]*end[｜|]>|```|$)"
        )
        for match in re.finditer(leaked_pattern, text, flags=re.DOTALL | re.IGNORECASE):
            name = match.group("name")
            parsed_args = _safe_json_loads(match.group("args"), f"leaked_tool_call:{name}")
            if parsed_args:
                results.append({"name": name, "arguments": parsed_args})

        return results

    @staticmethod
    def _strip_tool_calls(text: str) -> str:
        """去除文本中的 <tool_call> 块，仅保留正文"""
        return re.sub(r"<tool_call>.*?</tool_call>", "", text, flags=re.DOTALL)

    def _cleanup_tool_messages_for_text_mode(self) -> None:
        """
        从原生模式降级到文本模式时，清理记忆中的 tool 消息。
        因为文本模式不使用 tool role，需要将之前的工具结果转换为 user 消息格式。
        """
        # Conversion belongs to the request view, not the stored transcript.
        return None

    def _tool_content(self, tool_name, result):
        compact = _compact_result_for_llm(tool_name, result)
        if compact != result:
            from agent.context import dumps
            compact = dict(compact)
            compact["artifact_id"] = self.context.store(dumps(result))
            compact["read_tool"] = READ_TOOL
        return self.context.tool_content(compact)

    # ================================================================
    # 共享方法
    # ================================================================

    def _execute_and_record_tool(
        self,
        tool_name: str,
        tool_args: dict,
        tool_call_id: str | None = None,
    ) -> dict:
        """
        执行工具、记录日志、更新记忆。原生和文本模式共用。
        """
        if self.verbose:
            print(f"  调用工具: {tool_name}")

        tool_args = self._prepare_tool_args(tool_name, tool_args)
        arguments_valid = ("__invalid_tool_arguments__" not in tool_args and validate_tool_arguments(
            self.registry.get_openai_tools() + [ARTIFACT_TOOL], tool_name, tool_args
        ))
        self.trace.emit(
            agent=self._trace_agent,
            event_type="tool_call",
            step=self._trace_step,
            tool=tool_name,
            metadata={"arguments_valid": arguments_valid},
        )
        error_type = None
        with trace_timer() as tool_timer:
            try:
                if not arguments_valid:
                    result = {"success": False, "error": "工具参数不完整或不符合要求，请修正后重试。"}
                else:
                    result = (self.context.read(**tool_args) if tool_name == READ_TOOL
                              else self.registry.execute(tool_name, tool_args))
            except Exception as exc:
                error_type = type(exc).__name__
                result = {
                    "success": False,
                    "error": f"工具 [{tool_name}] 执行失败: {error_type}: {exc}",
                }
        self.stats["tool_calls"] += 1
        if not result.get("success") and error_type is None:
            error_type = "ToolExecutionError"
        self.trace.emit(
            agent=self._trace_agent,
            event_type="tool_result",
            step=self._trace_step,
            tool=tool_name,
            success=bool(result.get("success")),
            latency_ms=tool_timer.latency_ms,
            error_type=error_type,
        )

        if self.verbose:
            if result.get("success"):
                summary_keys = [k for k in result if k not in ("data", "error")]
                preview = json.dumps(
                    {k: result[k] for k in summary_keys if k in result},
                    ensure_ascii=False,
                )
                print(f"  ✅ {tool_name} 成功: {preview[:200]}")
            else:
                print(f"  ❌ {tool_name} 失败: {result.get('error', 'Unknown')[:200]}")

        result_str = self._tool_content(tool_name, result)

        # 存入记忆：原生模式用 tool role，文本模式用 user role
        if tool_call_id is not None:
            self.memory.add_message(
                "tool",
                result_str,
                name=tool_name,
                tool_call_id=tool_call_id,
            )
        else:
            # 文本模式：工具结果在 _step_text_mode 中统一添加
            pass

        self._auto_update_working_memory(tool_name, result)
        return result

    def _prepare_tool_args(self, tool_name: str, tool_args: dict) -> dict:
        """Fill large or derived arguments from local working memory."""
        tool_args = dict(tool_args or {})
        wm = self.memory.get_current_working(self._current_task_id)

        if tool_name in {"calculate_technical_indicators", "analyze_price_action"}:
            if not tool_args.get("data_json") and wm.raw_data and wm.raw_data.get("success"):
                tool_args["data_json"] = wm.raw_data.get("data", [])
            if not tool_args.get("ticker") and wm.ticker:
                tool_args["ticker"] = wm.ticker

        if tool_name == "generate_trading_signal":
            if not tool_args.get("context_data"):
                context_data = {}
                if wm.indicators:
                    context_data["indicators"] = wm.indicators
                if wm.price_action:
                    context_data["price_action"] = wm.price_action
                if context_data:
                    tool_args["context_data"] = context_data
            if not tool_args.get("ticker") and wm.ticker:
                tool_args["ticker"] = wm.ticker

        return tool_args

    def _auto_update_working_memory(self, tool_name: str, result: dict) -> None:
        """根据工具返回结果自动更新工作记忆"""
        if not result.get("success"):
            return

        ticker = result.get("ticker", "")
        wm = self.memory.get_current_working(self._current_task_id)
        if ticker:
            wm.ticker = ticker

        mapping = {
            "fetch_historical_data": "raw_data",
            "calculate_technical_indicators": "indicators",
            "analyze_price_action": "price_action",
            "generate_trading_signal": "trading_signal",
        }
        key = mapping.get(tool_name)
        if key:
            self.memory.update_working(key, result, task_id=self._current_task_id)

    def _force_summary(self) -> str:
        """达到最大步数时强制生成摘要。"""
        # 尝试用文本模式让 LLM 总结（不依赖 tool_call_id）
        try:
            msgs = self._build_messages_text()
            msgs.append({
                "role": "user",
                "content": "你已达到最大推理步数。请基于已收集到的所有信息，给出最终的分析总结和交易建议。用中文回复。不要再调用工具。",
            })
            response = self._call_llm_text(msgs)
            final_text = response.choices[0].message.content or ""
            self.memory.add_message("assistant", final_text)
            return final_text
        except Exception:
            return self._build_fallback_summary()

    def _build_fallback_summary(self) -> str:
        """在所有 LLM 调用都失败时，基于工作记忆构建一个基础摘要。"""
        wm = self.memory.get_current_working()
        lines = ["## 自动化分析摘要 (基于本地规则)", ""]

        if wm.trading_signal and wm.trading_signal.get("success"):
            ts = wm.trading_signal
            lines.append(f"**{wm.ticker}** 交易信号: **{ts.get('signal', 'N/A')}**")
            lines.append(f"置信度: {ts.get('confidence', 0):.0%}")
            if ts.get("reasons"):
                lines.append(f"理由: {'; '.join(ts['reasons'])}")
            if ts.get("warnings"):
                lines.append(f"⚠️ 风险: {'; '.join(ts['warnings'])}")
        else:
            ctx = wm.to_context_string()
            lines.append(ctx)
            lines.append("")
            lines.append("LLM 服务暂时不可用，以上为本地规则引擎的自动分析结果。")
            lines.append("请稍后重试或检查 LLM 配置。")

        return "\n".join(lines)

    def get_working_context(self) -> str:
        """获取当前工作记忆的文本摘要"""
        return self.memory.get_current_working().to_context_string()
