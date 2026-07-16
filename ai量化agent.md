# AI 量化交易 Agent — 架构设计与技术要点详解

> **项目定位**: 基于 ReAct (Reasoning + Acting) 范式的智能量化交易分析系统，LLM 作为决策中枢，自主调用工具链完成从数据获取到交易信号生成的全流程分析。

---

## 目录

1. [项目概览](#1-项目概览)
2. [系统架构](#2-系统架构)
3. [配置模块 (Config)](#3-配置模块-config)
4. [Agent 决策中枢 (Core)](#4-agent-决策中枢-core)
5. [记忆管理模块 (Memory)](#5-记忆管理模块-memory)
6. [技能库 (Skills)](#6-技能库-skills)
7. [回测引擎 (Backtester)](#7-回测引擎-backtester)
8. [入口与运行模式 (Main)](#8-入口与运行模式-main)
9. [完整数据流与调用链](#9-完整数据流与调用链)
10. [技术栈与依赖](#10-技术栈与依赖)
11. [设计亮点与扩展方向](#11-设计亮点与扩展方向)

---

## 1. 项目概览

### 1.1 项目目录结构

```
chaogu/
├── main.py                  # 项目入口，Agent 初始化与交互式对话
├── agent/
│   ├── __init__.py
│   ├── core.py              # Agent 决策中枢 (ReAct 循环)
│   └── memory.py            # 上下文记忆管理
├── skills/
│   ├── __init__.py
│   ├── data_fetcher.py      # 历史行情数据获取
│   ├── indicators.py        # 技术指标计算 (MA, MACD, RSI...)
│   └── analyzer.py          # 价格形态分析与综合信号生成
├── engine/
│   ├── __init__.py
│   └── backtester.py        # 历史数据回测引擎
├── config/
│   ├── __init__.py
│   └── settings.py          # 全局配置 (LLM endpoint, API Key 等)
├── tests/
│   └── test_skills.py       # 技能库单元测试
├── requirements.txt
├── .env.example
└── README.md
```

### 1.2 核心设计理念

本项目实现了一个 **LLM-Native** 的量化交易 Agent，核心理念是：

- **LLM 是大脑**：负责推理、决策、任务编排
- **Skills 是手脚**：负责执行具体的数据获取、指标计算、信号生成
- **Memory 是记忆**：维护对话上下文与分析中间结果
- **ReAct 是骨架**：通过「观察 → 思考 → 行动 → 观察」的闭环驱动整个流程

---

## 2. 系统架构

### 2.1 分层架构图

```
┌─────────────────────────────────────────────────────────┐
│                       main.py                            │
│   ┌──────────────┐  ┌──────────────┐  ┌──────────────┐  │
│   │  交互模式     │  │  单次分析模式  │  │  回测模式     │  │
│   │  (LLM Agent) │  │  (规则引擎)   │  │  (Backtester)│  │
│   └──────┬───────┘  └──────┬───────┘  └──────┬───────┘  │
└──────────┼──────────────────┼──────────────────┼─────────┘
           │                  │                  │
┌──────────▼──────────────────▼──────────────────▼─────────┐
│                    Agent Layer                            │
│  ┌────────────────────┐  ┌──────────────────────────┐    │
│  │  TradingAgent      │  │  MemoryStore              │    │
│  │  - ReAct 循环       │  │  - 短期记忆 (History)      │    │
│  │  - 双模式工具调用    │  │  - 工作记忆 (Working)      │    │
│  │  - ToolRegistry    │  │  - 摘要记忆 (Summary)      │    │
│  └────────┬───────────┘  └──────────────────────────┘    │
└───────────┼──────────────────────────────────────────────┘
            │
┌───────────▼──────────────────────────────────────────────┐
│                    Skills Layer                           │
│  ┌──────────────┐ ┌──────────────┐ ┌──────────────┐      │
│  │ data_fetcher │ │ indicators   │ │  analyzer    │      │
│  │ - yfinance   │ │ - MA/EMA     │ │ - 支撑/阻力   │      │
│  │ - Pydantic   │ │ - MACD       │ │ - 趋势判断    │      │
│  │   参数校验    │ │ - RSI        │ │ - K线形态     │      │
│  │              │ │ - 布林带      │ │ - 综合信号    │      │
│  └──────────────┘ └──────────────┘ └──────────────┘      │
└──────────────────────────────────────────────────────────┘
            │
┌───────────▼──────────────────────────────────────────────┐
│                    Engine Layer                           │
│  ┌──────────────────────────────────────────────────┐    │
│  │  Backtester                                       │    │
│  │  - 模拟交易执行 (滑点 + 手续费)                     │    │
│  │  - 绩效指标 (收益率/最大回撤/夏普比率/胜率)          │    │
│  │  - SimpleMACrossoverStrategy (示例策略)            │    │
│  └──────────────────────────────────────────────────┘    │
└──────────────────────────────────────────────────────────┘
```

### 2.2 模块依赖关系

```
config/settings.py          ← 被所有模块依赖（全局配置单例）
agent/core.py               ← 依赖 agent/memory.py + skills/* + config/settings.py
agent/memory.py             ← 独立模块（仅依赖 pydantic）
skills/data_fetcher.py      ← 独立模块（仅依赖 yfinance + pydantic）
skills/indicators.py        ← 独立模块（仅依赖 pandas + numpy）
skills/analyzer.py          ← 独立模块（仅依赖 pandas + numpy）
engine/backtester.py        ← 独立模块（仅依赖 pandas + numpy）
main.py                     ← 编排层，依赖所有上述模块
```

---

## 3. 配置模块 (Config)

### 3.1 文件: [config/settings.py](config/settings.py)

配置模块采用 **类级别属性 + 环境变量** 的方式实现全局配置单例：

```python
class Settings:
    LLM_BASE_URL: str = os.getenv("LLM_BASE_URL", "https://api.modelarts-maas.com/openai/v1")
    LLM_API_KEY: str = os.getenv("LLM_API_KEY", "...")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "deepseek-v3")
    MAX_REACT_STEPS: int = int(os.getenv("MAX_REACT_STEPS", "10"))
    VERBOSE: bool = os.getenv("VERBOSE", "true").lower() == "true"
    BACKTEST_INITIAL_CAPITAL: float = float(os.getenv("BACKTEST_INITIAL_CAPITAL", "100000.0"))
```

**技术要点**：

| 要点 | 说明 |
|------|------|
| **配置加载** | 通过 `python-dotenv` 从 `.env` 文件加载，兼容任意 OpenAI-API 格式的 LLM 服务 |
| **单例模式** | 类属性直接作为配置项，模块级 `settings = Settings()` 导出全局单例 |
| **类型安全** | 通过 `int()` / `float()` / `bool()` 显式类型转换，避免环境变量字符串带来的类型问题 |
| **安全展示** | `display()` 方法打印配置时隐藏 API Key 中间部分，仅显示后 6 位 |

---

## 4. Agent 决策中枢 (Core)

### 4.1 文件: [agent/core.py](agent/core.py)

这是整个系统最核心的模块，包含三个关键类：

#### 4.1.1 ToolDefinition — 工具定义模型

```python
class ToolDefinition(BaseModel):
    name: str           # 工具名称
    description: str    # 工具描述（给 LLM 看）
    parameters: dict    # JSON Schema 格式的参数定义
    func: Callable      # 实际执行的 Python 函数
```

每个 Skill 被包装为 `ToolDefinition`，包含 LLM 可见的元数据和实际可调用的 Python 函数。

#### 4.1.2 ToolRegistry — 工具注册表

管理所有 Agent 可调用的工具，提供两种格式的工具列表输出：

| 方法 | 输出格式 | 用途 |
|------|---------|------|
| `get_openai_tools()` | OpenAI Function Calling 格式（JSON） | 原生模式，作为 `tools` 参数传给 LLM |
| `get_tools_text_description()` | 人类可读的 Markdown 文本 | 文本模式，嵌入 System Prompt 让 LLM 按约定格式输出 |

**工具执行机制** (`execute` 方法)：
- 通过工具名称在注册表中查找 → 调用 `func(**arguments)` 执行
- 异常时返回标准化的错误字典而非抛出异常，保证 Agent 循环不中断

#### 4.1.3 TradingAgent — ReAct 循环核心

##### 双模式工具调用 — 核心创新点

系统支持两种工具调用模式，并能在运行时自动降级：

```
尝试原生 Function Calling
    │
    ├── 成功 → 锁定 'native' 模式
    │
    └── 失败 (tool_call_id 校验错误)
         │
         └── 自动切换到 'text' 模式（文本解析）
```

**模式一：原生 Function Calling (`native`)**

```
User → LLM (with tools param) → LLM 返回 tool_calls
    → Agent 执行工具 → Tool Result (role='tool')
    → 反馈给 LLM → 循环...
```

- 使用 OpenAI 标准的 `tools` 参数和 `tool_choice="auto"`
- 工具结果通过 `role='tool'` + `tool_call_id` 反馈给 LLM
- 这是最可靠的模式，利用了 LLM 原生的工具调用能力

**模式二：文本解析模式 (`text`)**

```
User → LLM (无 tools 参数, System Prompt 含工具描述)
    → LLM 输出 <tool_call>{"name":"...","arguments":{...}}</tool_call>
    → Agent 正则解析 → 执行工具
    → 结果以 <tool_result> 标签包装为 user 消息反馈 → 循环...
```

- 不传 `tools` 参数，完全依赖 System Prompt 引导 LLM 按 XML 格式输出
- 工具结果以 `role='user'` 的形式注入（避免 `tool_call_id` 校验问题）
- 兼容不支持原生 Function Calling 的国产 LLM 代理（如 ModelArts、DeepSeek 某些部署）

**自动降级触发条件**：捕获 `openai.BadRequestError`，检测错误消息中是否包含 `tool_call_id` 或 `no matching tool call`，若匹配则自动切换并清理历史消息中的 tool role 记录。

##### ReAct 循环流程

```
while step_count < max_steps:
    1. 构建消息列表 (System Prompt + Memory)
    2. 调用 LLM
    3. 判断 stop_reason:
       - 'stop'        → LLM 完成，返回最终回复
       - 'tool_calls'  → 执行工具，观察结果，继续循环
       - 'length'      → 回复超长，压缩历史后继续
    4. step_count += 1

达到最大步数 → _force_summary() 强制生成摘要
```

##### 工作记忆自动更新

每次工具执行成功后，`_auto_update_working_memory` 根据工具名称自动将结果存入对应的工作记忆槽位：

| 工具名称 | 工作记忆键 |
|---------|-----------|
| `fetch_historical_data` | `raw_data` |
| `calculate_technical_indicators` | `indicators` |
| `analyze_price_action` | `price_action` |
| `generate_trading_signal` | `trading_signal` |

##### 容错设计

| 场景 | 处理方式 |
|------|---------|
| LLM API 调用失败 | 首步失败返回友好错误提示，后续步骤继续尝试 |
| 达到最大步数 | 调用 `_force_summary()` 让 LLM 基于已有数据生成摘要 |
| LLM 全部不可用 | `_build_fallback_summary()` 基于工作记忆中的本地规则数据构建摘要 |
| 工具执行异常 | 返回 `{"success": False, "error": "..."}` 格式，不中断循环 |

---

## 5. 记忆管理模块 (Memory)

### 5.1 文件: [agent/memory.py](agent/memory.py)

#### 5.1.1 三层记忆架构

```
┌─────────────────────────────────────────────┐
│              短期记忆 (Short-term)            │
│        对话历史列表 (self.history)             │
│        每条消息包含 role/content/timestamp     │
│        超过长度阈值 → 自动压缩到摘要记忆         │
├─────────────────────────────────────────────┤
│              工作记忆 (Working)               │
│        WorkingMemory 对象 (按 task_id 索引)    │
│        存储: raw_data / indicators /          │
│              price_action / trading_signal    │
│        可转为纯文本注入 LLM 上下文              │
├─────────────────────────────────────────────┤
│              摘要记忆 (Summary)               │
│        历史过长时自动压缩生成                    │
│        以 system 消息形式放在消息列表前部        │
└─────────────────────────────────────────────┘
```

#### 5.1.2 关键数据结构

**Message 模型** — 单条对话消息：

```python
class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    name: str | None = None          # 工具名称
    tool_call_id: str | None = None  # 工具调用 ID
    timestamp: str                   # ISO 格式时间戳
```

- `to_openai_format()` 方法将消息转为 OpenAI API 兼容格式
- 支持 `name` 和 `tool_call_id` 字段（原生 Function Calling 所需）

**WorkingMemory 模型** — 当前任务的分析中间结果：

```python
class WorkingMemory(BaseModel):
    task_id: str           # 任务 ID（时间戳格式）
    ticker: str            # 当前分析的股票代码
    raw_data: dict         # fetch_historical_data 结果
    indicators: dict       # calculate_technical_indicators 结果
    price_action: dict     # analyze_price_action 结果
    trading_signal: dict   # generate_trading_signal 结果
```

- `to_context_string()` 将工作记忆转为 Markdown 文本，可在 LLM 上下文不足时注入关键信息
- 按 `task_id` 索引，支持多任务并行

#### 5.1.3 自动压缩机制 (`compact`)

当 `history` 长度超过 20 条时触发：
1. 保留最近 15 条消息
2. 从早期消息中提取关键信息（截取 assistant 回复的前 200 字符，跳过过长的 tool 消息）
3. 生成摘要文本存入 `self.summary`
4. 摘要以 system 消息形式注入后续 LLM 调用的上下文

---

## 6. 技能库 (Skills)

### 6.1 数据获取: [skills/data_fetcher.py](skills/data_fetcher.py)

#### 核心函数: `fetch_historical_data`

```
输入:  ticker, start_date, end_date, interval
  ↓
Pydantic 参数校验 (FetchHistoricalDataInput)
  ↓
yfinance 下载数据 (auto_adjust=True)
  ↓
数据清洗: 统一列名 → 日期格式化 → 数值精度控制
  ↓
构建元数据 (行数/日期范围/涨跌幅)
  ↓
输出: 标准化字典 {success, ticker, data, metadata, error}
```

**技术要点**：

| 要点 | 说明 |
|------|------|
| **参数校验** | Pydantic `FetchHistoricalDataInput` 提供字段级校验：ticker 长度限制、日期正则匹配、interval 枚举约束 |
| **auto_adjust** | `yf.Ticker.history(auto_adjust=True)` 自动使用调整后收盘价，消除分红/拆股影响 |
| **数据清洗** | 列名统一小写、日期根据周期选择合适的格式、float 精度统一 4 位小数 |
| **元数据** | 自动计算区间涨跌幅 `(last_close - first_close) / first_close * 100` |
| **错误处理** | 三层 try-except：参数校验层 → 数据获取层 → 清洗加工层，每层返回标准化错误字典 |

#### 辅助函数: `get_current_price`

通过 `yf.Ticker.fast_info` 获取实时价格，返回日内摘要（最新价、前收盘、日内高低、成交量）。

---

### 6.2 技术指标: [skills/indicators.py](skills/indicators.py)

#### 核心函数: `calculate_technical_indicators`

支持 6 类指标的计算，全部基于 pandas 向量化运算：

##### (1) 移动平均线 (MA / SMA)

```python
def _calc_ma(df, periods=[5, 10, 20, 50, 200]):
    for p in periods:
        df[f"ma_{p}"] = close.rolling(window=p).mean()
```

- 返回 MA5/MA10/MA20/MA50/MA200 的最新值
- 用于判断多空排列（如 MA5 > MA20 > MA50 为多头排列）

##### (2) 指数移动平均线 (EMA)

```python
def _calc_ema(df, periods=[12, 26]):
    for p in periods:
        df[f"ema_{p}"] = close.ewm(span=p, adjust=False).mean()
```

- 返回 EMA12/EMA26，是 MACD 计算的基础

##### (3) MACD 指标

```
EMA12 - EMA26 = DIF
DIF 的 9日 EMA = DEA (Signal Line)
2 × (DIF - DEA) = MACD Bar (柱状图)

金叉判断: prev_DIF <= prev_DEA AND current_DIF > current_DEA
死叉判断: prev_DIF >= prev_DEA AND current_DIF < current_DEA
```

##### (4) RSI (相对强弱指标)

使用 **Wilder 平滑算法**（而非简单 SMA）：

```
avg_gain[i] = (avg_gain[i-1] × 13 + gain[i]) / 14
avg_loss[i] = (avg_loss[i-1] × 13 + loss[i]) / 14
RS = avg_gain / avg_loss
RSI = 100 - 100/(1+RS)
```

区间判断：
- RSI > 70 → `overbought` (超买)
- RSI < 30 → `oversold` (超卖)
- 其他 → `neutral`

##### (5) 布林带 (Bollinger Bands)

```
中轨 = MA20
上轨 = MA20 + 2 × σ(20)
下轨 = MA20 - 2 × σ(20)
位置% = (Close - 下轨) / (上轨 - 下轨) × 100
```

位置判断：
- `position > 1.0` → 突破上轨
- `position < 0.0` → 跌破下轨
- `0.8 < position ≤ 1.0` → 接近上轨
- `0.0 ≤ position < 0.2` → 接近下轨
- 其他 → 中轨附近

##### (6) 成交量均线

```
vol_ratio = current_volume / vol_ma_20
> 1.5 → 放量
< 0.5 → 缩量
其他 → 正常
```

---

### 6.3 价格分析与信号生成: [skills/analyzer.py](skills/analyzer.py)

#### 6.3.1 `analyze_price_action` — 价格行为分析

包含三个子分析模块：

| 子模块 | 函数 | 方法 |
|--------|------|------|
| **支撑/阻力位** | `_find_support_resistance()` | 基于最近 N 根 K 线的高低点极值，取前 3 个支撑和阻力位 |
| **趋势判断** | `_analyze_trend()` | 基于 MA20/MA50 排列和 5 日动量判断趋势方向和强度 |
| **K 线形态** | `_recent_price_pattern()` | 识别十字星、大阳线、大阴线、三连阳、三连阴 |

**趋势判断矩阵**：

| 条件 | 趋势 | 强度 |
|------|------|------|
| MA20 > MA50 且 Price > MA20 | `uptrend` | strong/moderate |
| MA20 < MA50 且 Price < MA20 | `downtrend` | strong/moderate |
| MA20 > MA50 但 Price < MA20 | `uptrend` | weak (偏多震荡) |
| MA20 < MA50 但 Price > MA20 | `downtrend` | weak (偏空震荡) |
| 其他 | `sideways` | neutral |

#### 6.3.2 `generate_trading_signal` — 综合交易信号生成

采用 **多因子评分模型**，通过累加各因子的买入/卖出得分来决定最终信号：

```
buy_score  = Σ(各因子的买入得分)
sell_score = Σ(各因子的卖出得分)
net_score  = buy_score - sell_score
```

**评分因子体系**：

| 因子类别 | 条件 | 买入得分 | 卖出得分 |
|---------|------|---------|---------|
| **趋势** | 强上升趋势 | +0.40 | — |
| | 弱上升趋势 | +0.20 | — |
| | 强下降趋势 | — | +0.40 |
| | 弱下降趋势 | — | +0.20 |
| **MACD** | 金叉 | +0.25 | — |
| | 死叉 | — | +0.25 |
| | MACD 柱 > 0 / < 0 | +0.05 | +0.05 |
| **RSI** | 超卖区 (RSI < 30) | +0.15 | — |
| | 超买区 (RSI > 70) | — | +0.15 |
| | RSI > 60 / < 40 | +0.05 | +0.05 |
| **布林带** | 跌破下轨 | +0.10 | — |
| | 突破上轨 | — | +0.10 |
| | 接近下轨/上轨 | +0.05 | +0.05 |
| **支撑/阻力** | 接近支撑 (< 2%) | +0.10 | — |
| | 接近阻力 (< 2%) | — | +0.10 |

**决策阈值**：

| net_score | 信号 | 置信度 |
|-----------|------|--------|
| > 0.3 | BUY | min(0.9, buy_score) |
| < -0.3 | SELL | min(0.9, sell_score) |
| > 0.1 | BUY | min(0.7, buy_score) |
| < -0.1 | SELL | min(0.7, sell_score) |
| 其他 | HOLD | max(buy_score, sell_score) + 0.3 |

---

## 7. 回测引擎 (Backtester)

### 7.1 文件: [engine/backtester.py](engine/backtester.py)

#### 7.1.1 核心类: `Backtester`

模拟在历史 K 线数据上执行交易策略，关键假设：

- **成交价格**：下一根 K 线的开盘价（保守假设）
- **滑点**：默认 0.1%（买入时加价，卖出时减价）
- **手续费**：默认 0.03%（万分之三）

**交易执行逻辑**：

```
for each K线:
    if signal == 1 and 无持仓:
        买入: exec_price = close × (1 + slippage)
              commission = cost × commission_rate
    if signal == -1 and 有持仓:
        卖出: exec_price = close × (1 - slippage)
              commission = revenue × commission_rate

结束后若仍有持仓 → 按最后收盘价强制平仓
```

#### 7.1.2 绩效指标体系

| 指标 | 计算方式 |
|------|---------|
| **总收益率** | `(final_value - initial_capital) / initial_capital × 100%` |
| **年化收益率** | `(final_value / initial_capital)^(252/days) - 1` |
| **最大回撤** | `min(drawdowns) × 100%`，其中 `drawdown = (value - peak) / peak` |
| **夏普比率** | `mean(daily_returns) / std(daily_returns) × √252` |
| **胜率** | 盈利交易对数 / 总交易对数 |

#### 7.1.3 示例策略: `SimpleMACrossoverStrategy`

```
MA5 上穿 MA20 → 买入信号 (signal=1)
MA5 下穿 MA20 → 卖出信号 (signal=-1)
其他          → 持有 (signal=0)
```

信号生成时使用 `.shift(1)` 防止未来数据泄露。

#### 7.1.4 辅助函数: `run_simple_backtest`

一键式快捷函数，组合策略生成和回测执行，并自动打印格式化报告。

---

## 8. 入口与运行模式 (Main)

### 8.1 文件: [main.py](main.py)

项目提供 **三种运行模式**：

#### 模式一：交互模式 (`python main.py`)

```
用户输入自然语言指令
    ↓
TradingAgent.chat(user_input)
    ↓
ReAct 循环: LLM 推理 → 工具调用 → 结果观察
    ↓
Agent 返回中文分析报告
```

支持的命令：
- `<任意问题>` — 向 AI Agent 提问
- `stats` / `s` — 查看 Agent 运行统计（推理步数、工具调用次数、Token 消耗）
- `help` / `h` — 帮助
- `exit` / `quit` — 退出

#### 模式二：单次分析模式 (`python main.py --ticker AAPL --months 3`)

不经过 LLM 决策，直接按固定流程调用 Skills：

```
Step 1: fetch_historical_data → 获取 K 线
Step 2: calculate_technical_indicators → 计算指标
Step 3: analyze_price_action → 分析价格行为
Step 4: generate_trading_signal → 生成信号
    ↓
format_report() → 格式化 Markdown 报告
```

#### 模式三：回测模式 (`python main.py --ticker AAPL --backtest-only`)

直接运行均线交叉策略回测，不调用 LLM。

#### 模式四：本地规则模式（自动降级）

当 LLM 初始化失败时自动切换，用户输入 `TICKER MONTHS` 格式触发本地分析。

---

## 9. 完整数据流与调用链

### 9.1 交互模式完整流程

```
用户: "分析 AAPL 过去三个月的走势并给出交易建议"
    │
    ▼
┌─ TradingAgent.chat(user_message) ─────────────────────┐
│                                                        │
│  memory.add_message("user", user_message)              │
│                                                        │
│  ▼ ReAct Loop (最多 10 步)                              │
│  ┌─────────────────────────────────────────────────┐  │
│  │ Step 1: LLM 推理 → 需要数据                       │  │
│  │   → tool_call: fetch_historical_data(            │  │
│  │       ticker="AAPL", start_date="2026-04-01")    │  │
│  │   → 执行 → 返回 60 根 K 线                        │  │
│  │   → 更新工作记忆: raw_data                        │  │
│  │                                                   │  │
│  │ Step 2: LLM 推理 → 需要技术分析                    │  │
│  │   → tool_call: calculate_technical_indicators(    │  │
│  │       ticker="AAPL", data_json=[...])             │  │
│  │   → 执行 → 返回 MA/MACD/RSI/布林带等              │  │
│  │   → 更新工作记忆: indicators                      │  │
│  │                                                   │  │
│  │ Step 3: LLM 推理 → 需要价格分析                    │  │
│  │   → tool_call: analyze_price_action(              │  │
│  │       ticker="AAPL", data_json=[...])             │  │
│  │   → 执行 → 返回支撑/阻力/趋势/K线形态              │  │
│  │   → 更新工作记忆: price_action                    │  │
│  │                                                   │  │
│  │ Step 4: LLM 推理 → 需要综合信号                    │  │
│  │   → tool_call: generate_trading_signal(           │  │
│  │       ticker="AAPL", context_data={...})          │  │
│  │   → 执行 → 返回 BUY/SELL/HOLD + 置信度            │  │
│  │   → 更新工作记忆: trading_signal                  │  │
│  │                                                   │  │
│  │ Step 5: LLM 推理 → 有足够信息，生成最终回复         │  │
│  │   → finish_reason = "stop"                       │  │
│  │   → 返回中文分析报告                               │  │
│  └─────────────────────────────────────────────────┘  │
│                                                        │
│  返回最终回复给用户                                      │
└────────────────────────────────────────────────────────┘
```

### 9.2 非 LLM 分析模式调用链

```
main.py::run_analysis()
    │
    ├── skills/data_fetcher.py::fetch_historical_data()
    │       内部: FetchHistoricalDataInput 校验 → yfinance 下载 → 清洗
    │       输出: {success, data, metadata}
    │
    ├── skills/indicators.py::calculate_technical_indicators()
    │       内部: DataFrame 转换 → 各指标并行计算 → 摘要生成
    │       输出: {success, indicators, summary}
    │
    ├── skills/analyzer.py::analyze_price_action()
    │       内部: _find_support_resistance / _analyze_trend / _recent_price_pattern
    │       输出: {success, support_resistance, trend_analysis, pattern_analysis}
    │
    ├── skills/analyzer.py::generate_trading_signal()
    │       内部: 多因子评分模型 → TradingSignalOutput 校验
    │       输出: {success, signal, confidence, reasons, warnings}
    │
    └── main.py::format_report()
            输出: Markdown 格式的分析报告
```

---

## 10. 技术栈与依赖

### 10.1 核心依赖

| 类别 | 库 | 版本 | 用途 |
|------|-----|------|------|
| **LLM 接口** | `openai` | ≥1.30.0 | 标准 OpenAI SDK，兼容任意 OpenAI-API 格式的 LLM |
| **Agent 框架** | `langchain` | ≥0.2.0 | 可选的更高层 Agent 封装（本项目用于工具注册辅助） |
| | `langchain-openai` | ≥0.1.0 | LangChain 与 OpenAI 桥接 |
| **结构化校验** | `pydantic` | ≥2.0.0 | 所有 Skill 输入输出的参数校验与模型定义 |
| **数据处理** | `pandas` | ≥2.0.0 | K 线数据处理与指标计算 |
| | `numpy` | ≥1.24.0 | 数值计算 |
| **金融数据** | `yfinance` | ≥0.2.30 | Yahoo Finance 历史 K 线数据获取 |
| **技术指标** | `ta` | ≥0.10.0 | Technical Analysis Library（可选，目前项目自行实现了指标计算） |
| **可视化** | `matplotlib` | ≥3.7.0 | 回测结果绘图 |
| **工具** | `python-dotenv` | ≥1.0.0 | .env 文件解析 |
| | `rich` | ≥13.0.0 | 终端美化输出（Panel、Markdown、颜色） |

### 10.2 环境要求

- Python 3.11+
- 网络连接（用于 yfinance 数据获取和 LLM API 调用）

---

## 11. 设计亮点与扩展方向

### 11.1 设计亮点

#### 1. 双模式工具调用自动降级

这是项目最大的创新点。通过自动检测 LLM 代理是否支持原生 Function Calling，实现了从 OpenAI 官方 API 到国产 LLM 代理（如 ModelArts、DeepSeek）的无缝兼容。降级过程对用户透明，首次失败后自动切换且持久化模式选择。

#### 2. 标准化的错误处理协议

所有 Skill 函数统一返回 `{"success": bool, "error": str | None, ...}` 格式的字典，而非抛出异常。这使得 Agent 循环可以稳定运行，即使某个工具失败也不会中断整个分析流程。

#### 3. 三层记忆架构

短期记忆（对话历史）+ 工作记忆（分析中间结果）+ 摘要记忆（自动压缩）的设计，既保证了 Agent 的多轮对话能力，又通过自动压缩机制控制了 Token 消耗。

#### 4. 多因子评分交易信号

交易信号不是简单的规则判断，而是通过 6 大类因子（趋势/MACD/RSI/布林带/支撑阻力/成交量）的加权评分来生成，每个因子的权重经过精心设计，置信度计算也有明确公式。

#### 5. Pydantic 全覆盖

从 Skill 参数校验 → 返回结果模型 → 回测交易记录 → 消息结构，全链路使用 Pydantic 进行结构化校验，确保数据类型安全和 API 兼容。

#### 6. 灵活的入口设计

四种运行模式覆盖不同场景：交互式 AI 对话、单次自动化分析、纯回测、本地规则降级。

### 11.2 可扩展方向

| 方向 | 说明 |
|------|------|
| **新增 Skills** | 注册新工具只需：(1) 实现 Python 函数 → (2) 创建 `ToolDefinition` → (3) `registry.register()` |
| **多资产支持** | 当前支持美股/A股/港股，可通过扩展 data_fetcher 支持加密货币、期货等 |
| **高级策略回测** | `SimpleMACrossoverStrategy` 是示例策略，可添加更多策略类注册到 Backtester |
| **实时行情** | 结合 `get_current_price` 可实现日内交易信号监控 |
| **持久化记忆** | 当前 Memory 仅在内存中，可扩展为 SQLite/Redis 持久化存储 |
| **多 Agent 协作** | 可扩展为多个专业 Agent 协作（如数据 Agent + 分析 Agent + 风控 Agent） |
| **策略参数优化** | 添加网格搜索/遗传算法对策略参数进行自动优化 |
| **Web 界面** | 使用 Gradio/Streamlit 构建可视化交互界面 |
| **风险模型** | 在 `generate_trading_signal` 中增加仓位管理和风险评估模块 |
| **新闻情感分析** | 新增 Skill 抓取财经新闻并进行 NLP 情感分析 |

---

## 附录 A: 环境变量配置参考

| 变量名 | 默认值 | 说明 |
|--------|--------|------|
| `LLM_BASE_URL` | `https://api.modelarts-maas.com/openai/v1` | LLM API 地址（兼容 OpenAI 格式） |
| `LLM_API_KEY` | — | API 密钥 |
| `LLM_MODEL` | `deepseek-v3` | 模型名称 |
| `MAX_REACT_STEPS` | `10` | Agent 最大推理步数 |
| `VERBOSE` | `true` | 是否输出详细日志 |
| `BACKTEST_INITIAL_CAPITAL` | `100000.0` | 回测初始资金 |

## 附录 B: 工具列表速查

| 工具名称 | 文件 | 功能 |
|---------|------|------|
| `fetch_historical_data` | [skills/data_fetcher.py](skills/data_fetcher.py) | 获取历史 K 线数据 |
| `calculate_technical_indicators` | [skills/indicators.py](skills/indicators.py) | 计算 MA/MACD/RSI/布林带/成交量均线 |
| `analyze_price_action` | [skills/analyzer.py](skills/analyzer.py) | 支撑阻力 + 趋势判断 + K 线形态 |
| `generate_trading_signal` | [skills/analyzer.py](skills/analyzer.py) | 多因子综合交易信号 |

## 附录 C: 项目文件清单

| 文件 | 行数 | 说明 |
|------|------|------|
| `main.py` | 405 | 项目入口，4 种运行模式 |
| `agent/core.py` | 771 | ReAct 循环，双模式工具调用 |
| `agent/memory.py` | 183 | 三层记忆管理 |
| `skills/data_fetcher.py` | 214 | yfinance 数据获取 |
| `skills/indicators.py` | 355 | 6 类技术指标计算 |
| `skills/analyzer.py` | 483 | 价格分析 + 多因子信号 |
| `engine/backtester.py` | 329 | 回测引擎 + 绩效计算 |
| `config/settings.py` | 60 | 全局配置单例 |
| `tests/test_skills.py` | 156 | 4 个单元测试 |

---

*本文档基于项目源码全面分析生成，涵盖架构设计、核心模块实现细节、数据流、技术栈及扩展指南。*
