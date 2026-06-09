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

支持 OpenAI 兼容的 Function Calling，同时也实现了手动 ReAct 回退模式。
"""
import json
from datetime import datetime
from typing import Any, Callable

import openai
from pydantic import BaseModel, Field

from config.settings import settings
from agent.memory import MemoryStore

# ============================================================
# 工具注册表
# ============================================================

class ToolDefinition(BaseModel):
    """
    单个工具的定义，包含 LLM Function Calling 所需的元数据。
    """
    name: str
    description: str
    parameters: dict  # JSON Schema 格式的参数定义
    func: Callable    # 实际执行的 Python 函数

    class Config:
        arbitrary_types_allowed = True


class ToolRegistry:
    """
    工具注册表：管理所有 Agent 可调用的 Skills。
    提供 OpenAI Function Calling 格式的工具列表和实际执行能力。
    """

    def __init__(self):
        self._tools: dict[str, ToolDefinition] = {}

    def register(self, tool_def: ToolDefinition) -> None:
        """注册一个工具"""
        self._tools[tool_def.name] = tool_def

    def get_openai_tools(self) -> list[dict]:
        """
        返回 OpenAI Function Calling 格式的工具列表。
        每个工具包含 type, function.name, function.description, function.parameters。
        """
        result = []
        for td in self._tools.values():
            result.append({
                "type": "function",
                "function": {
                    "name": td.name,
                    "description": td.description,
                    "parameters": td.parameters,
                },
            })
        return result

    def execute(self, name: str, arguments: dict) -> dict:
        """
        执行指定的工具。

        Args:
            name: 工具名称
            arguments: 参数字典

        Returns:
            工具函数的返回值（dict）

        Raises:
            ValueError: 工具不存在
        """
        if name not in self._tools:
            raise ValueError(f"未知工具: {name}。可用工具: {list(self._tools.keys())}")
        tool = self._tools[name]
        try:
            return tool.func(**arguments)
        except Exception as e:
            return {
                "success": False,
                "error": f"工具 [{name}] 执行失败: {type(e).__name__}: {e}",
            }


# ============================================================
# Agent 核心
# ============================================================

# 系统提示词
SYSTEM_PROMPT = """你是一位专业量化交易分析师 AI 助手。你的任务是帮助用户分析股票市场数据并给出交易建议。

## 你的能力
你可以使用以下工具来分析股票：
1. **fetch_historical_data** — 获取历史 K 线数据
2. **calculate_technical_indicators** — 计算 MA/MACD/RSI/布林带等技术指标
3. **analyze_price_action** — 分析价格行为（支撑/阻力/趋势/形态）
4. **generate_trading_signal** — 综合所有数据生成交易信号

## 工作流程
当用户要求分析某只股票时，请遵循以下流程：
1. 先用 fetch_historical_data 获取数据
2. 再分别调用 calculate_technical_indicators 和 analyze_price_action 进行分析
3. 最后调用 generate_trading_signal 生成交易建议
4. 用通俗易懂的中文向用户总结分析结果

## 重要提示
- 每次获取数据后，必须基于实际数据进行分析。
- 在给出交易建议时，务必同时说明风险。
- 如果某个工具返回错误，请尝试用其他方式完成任务或向用户说明。
- 所有投资建议仅供参考，不构成投资决策依据。
- 请用中文回复用户。"""


class TradingAgent:
    """
    基于 ReAct 逻辑的量化交易 Agent。

    核心循环：
    while not done and steps < max_steps:
        1. 构建消息列表（系统提示 + 历史 + 工作记忆）
        2. 调用 LLM 获取思考结果和行动
        3. 如果 LLM 要求调用工具 → 执行工具 → 观察结果 → 继续
        4. 如果 LLM 给出最终回复 → 结束
    """

    def __init__(self):
        """初始化 Agent：创建 LLM 客户端、工具注册表、记忆模块"""
        # ---------- LLM 客户端 ----------
        self.client = openai.OpenAI(
            base_url=settings.LLM_BASE_URL,
            api_key=settings.LLM_API_KEY,
        )
        self.model = settings.LLM_MODEL
        self.max_steps = settings.MAX_REACT_STEPS
        self.verbose = settings.VERBOSE

        # ---------- 工具注册 ----------
        self.registry = ToolRegistry()
        self._register_all_tools()

        # ---------- 记忆 ----------
        self.memory = MemoryStore()

        # ---------- 统计 ----------
        self.stats: dict[str, int] = {"total_steps": 0, "tool_calls": 0, "total_tokens": 0}

    # ================================================================
    # 工具注册
    # ================================================================

    def _register_all_tools(self) -> None:
        """
        将所有 Skills 注册为 Agent 可调用的工具。
        每个工具需要提供 name, description, JSON Schema 参数, 实际函数。
        """
        from skills.data_fetcher import fetch_historical_data
        from skills.indicators import calculate_technical_indicators
        from skills.analyzer import analyze_price_action, generate_trading_signal

        # ---- Tool 1: 获取历史数据 ----
        self.registry.register(ToolDefinition(
            name="fetch_historical_data",
            description=(
                "获取指定股票的历史K线数据。"
                "返回开高低收、成交量等字段的时间序列。"
                "支持美股(如AAPL)、A股(如600519.SS)、港股(如00700.HK)。"
                "这是分析流程的第一步，必须先获取数据才能进行后续分析。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "ticker": {
                        "type": "string",
                        "description": "股票代码，如 'AAPL', 'TSLA', '600519.SS'",
                    },
                    "start_date": {
                        "type": "string",
                        "description": "起始日期，格式 YYYY-MM-DD，如 '2024-01-01'",
                    },
                    "end_date": {
                        "type": "string",
                        "description": "结束日期 YYYY-MM-DD，默认今天",
                    },
                    "interval": {
                        "type": "string",
                        "enum": ["1m", "2m", "5m", "15m", "30m", "60m", "1h", "1d", "5d", "1wk", "1mo", "3mo"],
                        "description": "K线周期，日线用'1d'",
                    },
                },
                "required": ["ticker", "start_date"],
            },
            func=fetch_historical_data,
        ))

        # ---- Tool 2: 技术指标计算 ----
        self.registry.register(ToolDefinition(
            name="calculate_technical_indicators",
            description=(
                "计算股票的技术分析指标，包括 MA(移动平均线), MACD(异同移动平均线), "
                "RSI(相对强弱指标), 布林带(Bollinger Bands), 成交量均线等。"
                "需要先通过 fetch_historical_data 获取数据。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "ticker": {"type": "string", "description": "股票代码"},
                    "data_json": {
                        "type": "array",
                        "description": "由 fetch_historical_data 返回的 data 列表",
                        "items": {"type": "object"},
                    },
                    "indicators": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["ma", "ema", "macd", "rsi", "bollinger", "volume_ma", "all"]},
                        "description": "需要计算的指标列表，传 ['all'] 表示全部计算",
                    },
                },
                "required": ["ticker", "data_json"],
            },
            func=calculate_technical_indicators,
        ))

        # ---- Tool 3: 价格行为分析 ----
        self.registry.register(ToolDefinition(
            name="analyze_price_action",
            description=(
                "分析股票的价格行为，包括支撑位/阻力位识别、趋势方向判断、"
                "近期K线形态识别（十字星、大阳线、连阳等）。"
                "需要先通过 fetch_historical_data 获取数据。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "ticker": {"type": "string", "description": "股票代码"},
                    "data_json": {
                        "type": "array",
                        "description": "由 fetch_historical_data 返回的 data 列表",
                        "items": {"type": "object"},
                    },
                    "lookback_bars": {
                        "type": "integer",
                        "description": "回溯K线根数，默认20，范围5~200",
                    },
                },
                "required": ["ticker", "data_json"],
            },
            func=analyze_price_action,
        ))

        # ---- Tool 4: 生成交易信号 ----
        self.registry.register(ToolDefinition(
            name="generate_trading_signal",
            description=(
                "综合技术指标和价格行为分析结果，生成最终交易信号。"
                "输出包含: 操作方向(BUY/SELL/HOLD)、置信度(0~1)、决策理由和风险提示。"
                "需要先完成 calculate_technical_indicators 和 analyze_price_action。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "ticker": {"type": "string", "description": "股票代码"},
                    "context_data": {
                        "type": "object",
                        "description": (
                            "综合数据字典，需包含以下字段: "
                            "indicators(来自calculate_technical_indicators的结果), "
                            "price_action(来自analyze_price_action的结果)"
                        ),
                        "properties": {
                            "indicators": {
                                "type": "object",
                                "description": "calculate_technical_indicators 的返回结果",
                            },
                            "price_action": {
                                "type": "object",
                                "description": "analyze_price_action 的返回结果",
                            },
                        },
                    },
                },
                "required": ["ticker", "context_data"],
            },
            func=generate_trading_signal,
        ))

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
        # 重置步数统计
        step_count = 0

        # 记录用户消息到记忆
        self.memory.add_message("user", user_message)

        # 构建初始消息列表
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        messages.extend(self.memory.build_messages())

        if self.verbose:
            print(f"\n{'='*60}")
            print(f"🤖 Agent 启动 | 模型: {self.model} | 最大步数: {self.max_steps}")
            print(f"{'='*60}")
            print(f"📝 用户: {user_message[:200]}{'...' if len(user_message) > 200 else ''}")

        while step_count < self.max_steps:
            step_count += 1
            if self.verbose:
                print(f"\n--- Step {step_count}/{self.max_steps} ---")

            try:
                # ---- Step 1: 调用 LLM ----
                response = self._call_llm(messages)

                choice = response.choices[0]
                finish_reason = choice.finish_reason
                assistant_msg = choice.message

                # 记录 token 消耗
                if response.usage:
                    self.stats["total_tokens"] += response.usage.total_tokens

                # ---- Step 2: 判断终止条件 ----
                if finish_reason == "stop":
                    # LLM 给出了最终回复
                    final_text = assistant_msg.content or ""
                    self.memory.add_message("assistant", final_text)
                    if self.verbose:
                        print(f"✅ Agent 完成 (共 {step_count} 步, {self.stats['total_tokens']} tokens)")
                    return final_text

                elif finish_reason == "tool_calls":
                    # LLM 要求调用工具
                    tool_calls = assistant_msg.tool_calls

                    # 将助手消息记录到记忆（包含 tool_calls）
                    self.memory.add_message(
                        "assistant",
                        assistant_msg.content or "",
                    )

                    for tc in tool_calls:
                        tool_name = tc.function.name
                        tool_args = json.loads(tc.function.arguments)

                        if self.verbose:
                            args_preview = json.dumps(tool_args, ensure_ascii=False)
                            # 截断过长的参数显示
                            if len(args_preview) > 200:
                                args_preview = args_preview[:200] + "..."
                            print(f"  🔧 调用工具: {tool_name}({args_preview})")

                        # ---- Step 3: 执行工具 ----
                        result = self.registry.execute(tool_name, tool_args)
                        self.stats["tool_calls"] += 1

                        # ---- Step 4: 观察结果并存入工作记忆 ----
                        result_str = json.dumps(result, ensure_ascii=False, default=str)
                        if self.verbose:
                            # 打印结果摘要
                            if result.get("success"):
                                summary_keys = [k for k in result if k not in ("data", "error")]
                                preview = json.dumps(
                                    {k: result[k] for k in summary_keys if k in result},
                                    ensure_ascii=False,
                                )
                                print(f"  ✅ {tool_name} 成功: {preview[:200]}")
                            else:
                                print(f"  ❌ {tool_name} 失败: {result.get('error', 'Unknown')[:200]}")

                        # 将工具返回存入记忆
                        self.memory.add_message(
                            "tool",
                            result_str[:4000],  # 截断过长结果
                            name=tool_name,
                            tool_call_id=tc.id,
                        )

                        # 自动更新工作记忆
                        self._auto_update_working_memory(tool_name, result)

                    # 更新消息列表
                    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
                    messages.extend(self.memory.build_messages())

                elif finish_reason == "length":
                    if self.verbose:
                        print("⚠️ LLM 回复超长被截断，尝试压缩历史...")
                    self.memory.compact()
                    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
                    messages.extend(self.memory.build_messages())

                else:
                    # 其他情况
                    self.memory.add_message(
                        "assistant",
                        assistant_msg.content or f"[finish_reason={finish_reason}]",
                    )
                    return assistant_msg.content or ""

            except openai.APIError as e:
                error_msg = f"LLM API 调用失败: {e}"
                if self.verbose:
                    print(f"  ❌ {error_msg}")
                # 如果是第一步就失败，直接返回错误
                if step_count == 1:
                    return f"抱歉，连接 LLM 服务失败：{error_msg}\n请检查 API Key 和 Base URL 配置。"
                # 否则尝试继续
                messages.append({"role": "assistant", "content": f"[错误] {error_msg}"})
                continue

            except Exception as e:
                error_msg = f"Agent 执行异常: {type(e).__name__}: {e}"
                if self.verbose:
                    print(f"  ❌ {error_msg}")
                return f"分析过程中出现异常：{error_msg}"

        # 达到最大步数
        if self.verbose:
            print(f"⚠️ 达到最大步数限制 ({self.max_steps})")
        # 让 LLM 基于现有信息给出总结
        messages.append({
            "role": "user",
            "content": "你已达到最大推理步数。请基于已收集到的所有信息，给出最终的分析总结和交易建议。用中文回复。",
        })
        try:
            response = self._call_llm(messages)
            final_text = response.choices[0].message.content or ""
            self.memory.add_message("assistant", final_text)
            return final_text
        except Exception:
            return self._build_fallback_summary()

    # ================================================================
    # 内部方法
    # ================================================================

    def _call_llm(self, messages: list[dict]) -> openai.types.chat.ChatCompletion:
        """
        调用 LLM API（OpenAI 兼容格式）。
        返回完整的 ChatCompletion 对象。
        """
        return self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=self.registry.get_openai_tools(),
            tool_choice="auto",  # 让 LLM 自行决定是否调用工具
            temperature=0.3,      # 降低随机性，保证分析一致性
            max_tokens=2000,
        )

    def _auto_update_working_memory(self, tool_name: str, result: dict) -> None:
        """根据工具返回结果自动更新工作记忆"""
        if not result.get("success"):
            return

        ticker = result.get("ticker", "")
        wm = self.memory.get_current_working()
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
            self.memory.update_working(key, result)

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
