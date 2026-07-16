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
from typing import Any, Callable

import openai
from pydantic import BaseModel, Field

from config.settings import settings
from agent.memory import MemoryStore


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

    def get_tools_text_description(self) -> str:
        """
        生成工具列表的纯文本描述（用于文本解析模式）。
        将 JSON Schema 转为人类可读的格式嵌入 System Prompt。
        """
        lines = []
        for i, td in enumerate(self._tools.values(), 1):
            lines.append(f"{i}. **{td.name}**")
            lines.append(f"   描述: {td.description}")
            # 提取参数信息
            props = td.parameters.get("properties", {})
            required = td.parameters.get("required", [])
            if props:
                lines.append("   参数:")
                for pname, pinfo in props.items():
                    req_mark = " [必填]" if pname in required else " [可选]"
                    ptype = pinfo.get("type", "string")
                    pdesc = pinfo.get("description", "")
                    # 处理 enum
                    if "enum" in pinfo:
                        pdesc += f" (可选值: {', '.join(repr(e) for e in pinfo['enum'])})"
                    lines.append(f"     - {pname} ({ptype}){req_mark}: {pdesc}")
            lines.append("")
        return "\n".join(lines)

    def execute(self, name: str, arguments: dict) -> dict:
        """
        执行指定的工具。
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

# ---- 原生 Function Calling 模式的系统提示词 ----
SYSTEM_PROMPT_NATIVE = """你是一位专业量化交易分析师 AI 助手。你的任务是帮助用户分析股票市场数据并给出交易建议。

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
def _build_text_mode_system_prompt(tool_registry: ToolRegistry) -> str:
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

    def __init__(self):
        """初始化 Agent：创建 LLM 客户端、工具注册表、记忆模块"""
        # ---------- LLM 客户端 ----------
        import os

        base_url = os.getenv("LLM_BASE_URL") or settings.LLM_BASE_URL
        api_key = os.getenv("LLM_API_KEY") or settings.LLM_API_KEY
        self.model = os.getenv("LLM_MODEL") or settings.LLM_MODEL
        self.max_steps = int(os.getenv("MAX_REACT_STEPS") or settings.MAX_REACT_STEPS)
        self.temperature = float(os.getenv("LLM_TEMPERATURE", "0.3"))
        self.llm_timeout = float(os.getenv("LLM_TIMEOUT") or settings.LLM_TIMEOUT)

        self.client = openai.OpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=self.llm_timeout,
            max_retries=1,
        )
        self.verbose = settings.VERBOSE

        # ---------- 工具注册 ----------
        self.registry = ToolRegistry()
        self._register_all_tools()

        # ---------- 记忆 ----------
        self.memory = MemoryStore()

        # ---------- 统计 ----------
        self.stats: dict[str, int] = {"total_steps": 0, "tool_calls": 0, "total_tokens": 0}

        # ---------- 模式控制 ----------
        # 'native': 使用 OpenAI 原生 Function Calling
        # 'text':   使用文本解析模式（兼容国产代理）
        # None:     尚未确定，首次调用时自动探测
        self._mode: str | None = None
        self._current_task_id: str | None = None

    # ================================================================
    # 工具注册
    # ================================================================

    def _register_all_tools(self) -> None:
        """将所有 Skills 注册为 Agent 可调用的工具。"""
        from skills.data_fetcher import fetch_historical_data
        from skills.indicators import calculate_technical_indicators
        from skills.analyzer import analyze_price_action, generate_trading_signal
        from skills.book_knowledge import search_finance_books
        from skills.web_sources import fetch_financial_source_url, search_financial_web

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
                "计算股票的技术分析指标，包括 MA/EMA、MACD、RSI、布林带、成交量均线、"
                "ATR、ADX、KDJ/Stochastic、CCI、OBV、MFI、Williams %R、ROC、历史波动率等。"
                "需要先通过 fetch_historical_data 获取数据；如果 Agent 已经获取过数据，可只传 ticker 和 indicators。"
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
                        "items": {
                            "type": "string",
                            "enum": [
                                "ma", "ema", "macd", "rsi", "bollinger", "volume_ma",
                                "atr", "adx", "stochastic", "kdj", "cci", "obv", "mfi",
                                "williams_r", "roc", "volatility", "all",
                            ],
                        },
                        "description": "需要计算的指标列表，传 ['all'] 表示全部计算",
                    },
                },
                "required": ["ticker"],
            },
            func=calculate_technical_indicators,
        ))

        # ---- Tool 3: 价格行为分析 ----
        self.registry.register(ToolDefinition(
            name="analyze_price_action",
            description=(
                "分析股票的价格行为，包括支撑位/阻力位识别、趋势方向判断、"
                "近期K线形态识别（十字星、大阳线、连阳等）。"
                "需要先通过 fetch_historical_data 获取数据；如果 Agent 已经获取过数据，可只传 ticker 和 lookback_bars。"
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
                "required": ["ticker"],
            },
            func=analyze_price_action,
        ))

        # ---- Tool 4: 生成交易信号 ----
        self.registry.register(ToolDefinition(
            name="generate_trading_signal",
            description=(
                "综合技术指标和价格行为分析结果，生成最终交易信号。"
                "输出包含: 操作方向(BUY/SELL/HOLD)、置信度(0~1)、决策理由和风险提示。"
                "需要先完成 calculate_technical_indicators 和 analyze_price_action；如果 Agent 已经完成上述分析，可只传 ticker。"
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
                "required": ["ticker"],
            },
            func=generate_trading_signal,
        ))

        # ---- Tool 5: 本地金融书籍知识库检索 ----
        self.registry.register(ToolDefinition(
            name="search_finance_books",
            description=(
                "检索本地金融书籍知识库，适合查询技术分析理论、趋势线、形态、"
                "支撑阻力、风险控制、交易心理、纪律和止损等内容。"
                "返回相关书籍片段摘要和来源页码。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "要检索的主题或问题，如 '趋势线突破怎么确认'、'交易心理 止损纪律'",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "返回结果数量，默认5，范围1~8",
                    },
                },
                "required": ["query"],
            },
            func=search_finance_books,
        ))

        # ---- Tool 6: 白名单金融网站检索 ----
        self.registry.register(ToolDefinition(
            name="search_financial_web",
            description=(
                "检索白名单金融网站公开信息。仅允许访问财联社(cls.cn)、新浪财经"
                "(finance.sina.com.cn)、Quantpedia、Wind官网、万方数据官网。"
                "第一阶段中 Wind 和万方会返回需要账号/API 的说明。"
                "返回标题、摘要、URL、来源和抓取时间。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "检索关键词或问题，如 'A股 半导体 政策'、'momentum strategy'",
                    },
                    "sources": {
                        "type": "array",
                        "items": {
                            "type": "string",
                            "enum": ["all", "cls", "sina", "quantpedia", "wind", "wanfang"],
                        },
                        "description": "指定来源，默认 all。可选 cls/sina/quantpedia/wind/wanfang/all",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "返回结果数量，默认8，范围1~12",
                    },
                },
                "required": ["query"],
            },
            func=search_financial_web,
        ))

        # ---- Tool 7: 白名单金融网页抓取 ----
        self.registry.register(ToolDefinition(
            name="fetch_financial_source_url",
            description=(
                "抓取白名单金融网站单个公开 URL 的页面文本。仅允许访问财联社、"
                "新浪财经、Quantpedia、Wind官网、万方数据官网域名。"
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "要抓取的白名单 URL",
                    },
                    "max_chars": {
                        "type": "integer",
                        "description": "返回正文最大字符数，默认1800，范围200~4000",
                    },
                },
                "required": ["url"],
            },
            func=fetch_financial_source_url,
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
        step_count = 0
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
                    return result

            except openai.APIError as e:
                error_msg = f"LLM API 调用失败: {e}"
                if self.verbose:
                    print(f"  ❌ {error_msg}")
                if step_count == 1:
                    return f"抱歉，连接 LLM 服务失败：{error_msg}\n请检查 API Key 和 Base URL 配置。"
                # step_count > 1: 持久性错误，尝试切换到文本模式或返回摘要
                if self._mode == "native" and _is_native_tooling_error(e):
                    if self.verbose:
                        print("  🔄 自动切换到文本解析模式...")
                    self._mode = "text"
                    self._cleanup_tool_messages_for_text_mode()
                    continue
                return self._force_summary()

            except Exception as e:
                error_msg = f"Agent 执行异常: {type(e).__name__}: {e}"
                if self.verbose:
                    print(f"  ❌ {error_msg}")
                return f"分析过程中出现异常：{error_msg}"

        # 达到最大步数
        if self.verbose:
            print(f"⚠️ 达到最大步数限制 ({self.max_steps})")
        return self._force_summary()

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
            response = self._call_llm_native(messages)
        except openai.BadRequestError as e:
            if _is_native_tooling_error(e):
                if self.verbose:
                    print("  ⚠️ 检测到 LLM 代理不支持原生 Function Calling")
                    print(f"  🔄 自动切换到文本解析模式...")
                self._mode = "text"
                # 清理记忆中已有的 tool 消息，避免污染文本模式的消息历史
                self._cleanup_tool_messages_for_text_mode()
                return None  # 继续循环，下次走文本模式
            raise

        choice = response.choices[0]
        finish_reason = choice.finish_reason
        assistant_msg = choice.message

        if response.usage:
            self.stats["total_tokens"] += response.usage.total_tokens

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
                result_parts = []
                for tc in leaked_tool_calls:
                    tool_name = tc["name"]
                    result = self._execute_and_record_tool(tool_name, tc["arguments"])
                    result_str = json.dumps(_compact_result_for_llm(tool_name, result), ensure_ascii=False, default=str)
                    if len(result_str) > 3000:
                        result_str = result_str[:3000] + "...[truncated]"
                    result_parts.append(
                        f'<tool_result name="{tc["name"]}">\n{result_str}\n</tool_result>'
                    )
                feedback = "以下是工具执行结果：\n\n" + "\n\n".join(result_parts)
                self.memory.add_message("user", feedback)
                return None

            final_text = sanitize_model_content(content)
            self.memory.add_message("assistant", final_text)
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
            )

            for tc in tool_calls:
                tool_name = tc.function.name
                tool_args = _safe_json_loads(tc.function.arguments, tool_name)
                self._execute_and_record_tool(tool_name, tool_args, tool_call_id=tc.id)

            return None  # 继续循环

        elif finish_reason == "length":
            if self.verbose:
                print("⚠️ LLM 回复超长被截断，尝试压缩历史...")
            self.memory.compact()
            return None

        else:
            self.memory.add_message(
                "assistant",
                assistant_msg.content or f"[finish_reason={finish_reason}]",
            )
            return sanitize_model_content(assistant_msg.content or "")

    def _call_llm_native(self, messages: list[dict]) -> openai.types.chat.ChatCompletion:
        """原生模式 LLM 调用：带 tools 参数"""
        return self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            tools=self.registry.get_openai_tools(),
            tool_choice="auto",
            temperature=self.temperature,
            max_tokens=2000,
        )

    def _build_messages_native(self) -> list[dict]:
        """构建原生模式的消息列表"""
        messages = [{"role": "system", "content": self._runtime_system_prompt(SYSTEM_PROMPT_NATIVE)}]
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

        response = self._call_llm_text(messages)

        choice = response.choices[0]
        assistant_msg = choice.message
        content = assistant_msg.content or ""

        if response.usage:
            self.stats["total_tokens"] += response.usage.total_tokens

        # ---- 解析文本中的 <tool_call> 标签 ----
        tool_calls_parsed = self._parse_tool_calls_from_text(content)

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
                result_str = json.dumps(_compact_result_for_llm(tool_name, result), ensure_ascii=False, default=str)
                if len(result_str) > 3000:
                    result_str = result_str[:3000] + "...[truncated]"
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
        return self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            # 不传 tools 参数 —— 这是关键区别
            temperature=self.temperature,
            max_tokens=2000,
        )

    def _build_messages_text(self) -> list[dict]:
        """构建文本模式的消息列表"""
        system_prompt = _build_text_mode_system_prompt(self.registry)
        messages = [{"role": "system", "content": self._runtime_system_prompt(system_prompt)}]
        messages.extend(self.memory.build_messages())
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
        new_history = []
        for msg in self.memory.history:
            if msg.role == "tool":
                # 将 tool 消息转为 user 消息
                new_history.append(type(msg)(
                    role="user",
                    content=f"[工具结果] {msg.name}: {msg.content[:1000]}",
                ))
            else:
                new_history.append(msg)
        self.memory.history = new_history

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
            args_preview = json.dumps(tool_args, ensure_ascii=False)
            if len(args_preview) > 200:
                args_preview = args_preview[:200] + "..."
            print(f"  🔧 调用工具: {tool_name}({args_preview})")

        tool_args = self._prepare_tool_args(tool_name, tool_args)
        result = self.registry.execute(tool_name, tool_args)
        self.stats["tool_calls"] += 1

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

        llm_result = _compact_result_for_llm(tool_name, result)
        result_str = json.dumps(llm_result, ensure_ascii=False, default=str)[:4000]

        # 存入记忆：原生模式用 tool role，文本模式用 user role
        if self._mode == "native":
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
