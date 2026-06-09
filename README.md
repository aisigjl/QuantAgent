# AI 炒股与历史数据分析 Agent

> 基于 ReAct (Reasoning and Acting) 逻辑的智能量化交易分析系统。
> Agent 能自主调用不同的 Skills（工具函数）完成复杂的市场分析和决策。

---

## 🏗 项目架构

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
└── README.md
```

## 🚀 快速开始

### 1. 环境准备

```bash
cd chaogu
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. 配置 LLM

复制并编辑环境变量：

```bash
cp .env.example .env
# 编辑 .env 填入你的 API Key 和 Base URL
```

### 3. 运行

```bash
python main.py
```

然后输入指令，例如：
> 请分析 AAPL 过去三个月的走势，并给出交易建议

---

## 🧠 核心模块说明

| 模块 | 功能 |
|------|------|
| **Agent Core** (`agent/core.py`) | ReAct 决策循环：观察 → 思考 → 行动 → 观察，支持工具调用 |
| **Memory** (`agent/memory.py`) | 对话历史与市场分析结果的多轮记忆管理 |
| **Skills** (`skills/`) | Agent 可调用的工具函数集合，全部带有 Pydantic 参数校验 |
| **Backtester** (`engine/backtester.py`) | 基于历史数据的策略回测沙盒 |

## 🛠 Skills 工具列表

1. `fetch_historical_data` - 获取股票历史 K 线
2. `calculate_technical_indicators` - 计算 MA/MACD/RSI 等技术指标
3. `analyze_price_action` - 支撑阻力位 / 形态识别
4. `generate_trading_signal` - 综合信号输出 (Buy/Sell/Hold + 置信度)

---

## 📋 技术栈

- **Python** 3.11+
- **LLM 接口**: OpenAI SDK 格式 (兼容任何 OpenAI-API 服务)
- **数据处理**: pandas, numpy
- **金融数据**: yfinance
- **技术指标**: ta (Technical Analysis Library)
- **结构化校验**: pydantic v2
