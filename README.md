# AI 量化交易分析 Agent

> 基于 ReAct (Reasoning and Acting) 逻辑的智能量化分析系统。
> Agent 自主调用 Skills 完成多维度市场分析，支持 CLI / Web UI 双模式。

---

## 界面预览

![QuantAgent 首页：财经快讯、重要事件解读与分析进度](docs/images/quantagent-home.png)

首页汇总财经快讯，并展示重要事件的资料检索与分析进度。

## 项目架构

```
QuantAgent/
├── main.py                              # 入口：CLI 交互 / 单次分析 / Web UI
├── agent/
│   ├── __init__.py
│   ├── core.py                          # Agent 决策中枢 (ReAct 循环，双模式)
│   ├── streaming.py                     # 流式 Agent (Gradio 实时渲染 Reasoning Trace)
│   ├── memory.py                        # 三级记忆 (短期 / 工作 / 摘要)
│   └── skill_registry.py               # 技能注册中心 (JSON Schema 自动发现)
├── event_trigger/                       # 突发新闻监听、去重队列与证据编排
├── skills/
│   ├── __init__.py
│   ├── data_fetcher.py                  # 历史 K 线 + 实时价格
│   ├── fetch_historical_data.json       #  └─ Schema
│   ├── indicators.py                    # 技术指标 (MA/MACD/RSI/布林带/ATR/ADX/KDJ/CCI 等)
│   ├── calculate_technical_indicators.json  # └─ Schema
│   ├── analyzer.py                      # 价格行为分析 + 交易信号
│   ├── analyze_price_action.json        #  └─ 分析 Schema
│   ├── generate_trading_signal.json     #  └─ 信号 Schema
│   ├── book_knowledge.py                # FAISS + BM25 混合书籍知识库检索
│   ├── historical_analogs.py            # 利率事件历史 K 线复盘
│   ├── search_finance_books.json        #  └─ Schema
│   ├── web_sources.py                   # 白名单金融网站检索 + 抓取
│   ├── search_financial_web.json        #  └─ 检索 Schema
│   └── fetch_financial_source_url.json  #  └─ 抓取 Schema
├── engine/
│   ├── __init__.py
│   └── backtester.py                    # 历史回测引擎 (MA Crossover)
├── web/
│   ├── app.py                           # Gradio 入口
│   ├── components/                      # state, styles, charts
│   ├── pages/                           # dashboard, chat, analysis, backtest, settings
│   ├── services/                        # market_service (新浪行情 + LLM 分析)
│   └── utils/                           # adapters, persistence
├── config/
│   ├── __init__.py
│   └── settings.py                      # 全局配置 (LLM / Agent / 回测)
├── data/
│   ├── books/                           # 原始书籍 PDF 与使用说明
│   └── knowledge/                       # 预构建书籍检索语料与宏观事件数据
├── docs/
│   ├── architecture.md                 # 架构设计说明
│   └── images/                         # 项目界面截图
├── scripts/                            # 知识库构建、检查等开发工具
├── evaluation/                         # 可复现的评测代码与用例
├── tests/
│   └── test_skills.py
├── requirements.txt
└── README.md
```

项目文档：[架构设计说明](docs/architecture.md) · [离线评测指南](evaluation/README.md)。

## 快速开始

### 1. 环境准备

克隆或下载本仓库后，在项目根目录打开终端。推荐使用 Python 3.13（与 CI 一致）。

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Windows PowerShell：

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### 2. 配置 LLM

支持 OpenAI / DeepSeek / ModelArts / Ollama 等兼容端点。

```bash
cp .env.example .env
# 编辑 .env 填入:
#   LLM_BASE_URL=https://api.deepseek.com
#   LLM_API_KEY=sk-xxx
#   LLM_MODEL=deepseek-v4-flash
```

也可以在 Web UI 的 Settings 页面配置连接；API Key 仅用于当前运行，不写入配置文件。

### 3. 运行

```bash
# CLI 交互模式
python main.py

# 命令行单次分析
python main.py --ticker AAPL --months 3

# Web UI (Gradio)
python main.py --web
```

Web 启动后，首页默认每 30 秒轮询财联社和新浪财经，**默认只获取新闻，不自动调用模型解读**。
首次轮询只建立新闻基线；开启“自动解读重要新闻”后，后续符合去重、时效与冷却条件的 HIGH
事件才会自动执行混合 RAG、历史复盘和多 Agent 分析。调试时可在 `.env` 设置 `EVENT_TRIGGER_DEBUG=true`，首页会显示
“注入测试事件”按钮。

首页新闻区提供“一键检查新快讯”按钮和“自动刷新”开关，两者使用同一套
新闻检查逻辑。自动刷新每 30 秒执行一次；关闭后仍可手动检查。
“自动解读重要新闻”是独立的模型调用开关，默认关闭；关闭后不启动新的自动分析，
当前解读继续完成。用户点击新闻仍可主动请求解读；仅手动检查新闻不会在此开关关闭时触发分析。
自动分析在执行前再次检查时效；开启后不会追溯分析关闭期间已获取的新闻。
开关作用于当前本地应用进程；自动解读重启默认关闭，可用 `.env` 的 `EVENT_AUTO_ANALYZE_ENABLED=true`
明确改为启动时开启。新闻列表保留 LOW/MED/HIGH，右侧用“新闻重要性：低/中/高”说明等级。

今日盘面在页面打开或浏览器刷新时**仅读取缓存**，没有缓存时显示待生成状态；
旧缓存附时间标识，不隐式重新调用模型。点击“更新行情与解读”才会主动获取行情并生成新解读。

首页每次打开或浏览器刷新都从监控器读取当前快讯，列表、数量和状态使用同一份快照；
不再先显示后台启动时的网页搜索结果。尚未取得数据时显示加载或空状态，不填充演示新闻。
发布时间和抓取时间分开保存：统一按北京时间显示，当天显示时分秒，非当天带日期；
来源未提供有效发布时间时显示“时间未知”，不使用抓取时间替代，也不自动触发重要事件分析。
新浪网页检索目前可能无法提供发布时间，因此这部分内容可能显示“时间未知”；用户仍可主动点击解读。

今日盘面的“近日要闻”复用首页采集并判定为 HIGH 的新闻，按北京时间展示今天及前四个自然日，
按发布时间倒序、日期分组，点击标题在新标签页打开原文；较长列表可滚动，下方独立展示“常用财经网站”。
首次采集建立基线时也会归档，不必等分析完成。时间不明、未来时间、没有有效原文链接的新闻不收录，
不会拿抓取时间代替发布时间，也不会为凑数量填充旧闻或普通新闻。
记录保存在 `data/news/YYYY-MM-DD/high_events.json`（按发布日期），采用原子替换与同源去重，已加入 Git 忽略。
页面打开时直接读取归档，每 30 秒检查本地记录，仅在内容变化时更新；不额外抓取、不触发模型调用，
也不受盘面分析的 30 分钟缓存影响。关闭首页自动刷新后仍可查看已有归档，手动检查取得的要闻同样同步。
重启后保留已归档内容；首次启用时不会自动补齐过去五日历史，后续随实际采集积累。旧日期文件保留在后台，
前台只展示近五日；读取损坏记录会提示部分记录不可用，其余日期仍可展示。
同源文章按稳定 ID 或去除跟踪参数的链接去重，标题更新保留为同一篇；没有稳定标识时才按
来源、日期和完整标题兜底。同源、同发布时间且正文完全一致的记录也会合并并复用报告标识；
不会仅因主题相似就合并不同文章。快讯列表过滤已识别的汇总页和栏目链接，
按真实发布时间倒序，时间未知的排在末尾。

#### 首页解读如何生成

- **普通新闻**：按所选 SKILL 收集可选资料，再使用当前连接设置进行一次模型综合解读；点击新闻可能产生调用费用。技术与风险开关控制解读关注点，普通新闻不自动计算实时技术指标。
- **重要事件**：先检索参考资料和历史样本，再由新闻、技术、风控模块分析，最后使用独立的新闻编辑提示词汇总。只引用直接相关的书籍，不强制拼接摘录，也不要求缺乏依据的价格或仓位建议。
- **显示时机**：分析中只更新真实进度；报告生成并通过章节及内部信息检查后，一次性显示。检查不是事实核验，模型结论仍需结合原始来源与实际行情判断。
- **回退条件**：无 Key、模型请求失败、或输出不符合要求时才生成明确标注的基础摘要。基础摘要不按行业标签判断利好，也不因检索到书籍而提高置信评级；重要事件的检索片段放在折叠阅读区，不冒充已验证依据。
- **专家分析容错**：输出超长时仅缩短历史正文，保留原始任务和完整工具调用／返回记录。接口明确不支持工具参数与工具消息格式错误分别记录；文本降级和达到步数上限的最后一次汇总，会将工具记录转换为带来源的参考数据。空白、仍被截断或调用失败的报告抛出失败状态，不作为成功的专家意见交给汇总，首页转入上述基础摘要回退。
- **重复查询控制**：同一专家、同一次分析中，相同参数的成功历史行情查询只实际执行一次，重复调用复用结果；失败查询允许重试，不同参数仍独立查询。新分析清空查询缓存和行情工作记忆，不跨新闻复用。

全站正文与标题使用本机宋体风格字体，辅助说明采用较小的灰色黑体；代码保留等宽字体，无需下载网络字体。

#### 服务商与接口兼容

配置页的服务商列表是地址和模型的快捷预设，并不是对全部模型能力的保证：

- `OpenAI（官方）` 使用 OpenAI 官方地址，不包含其他平台的密钥或服务。底层调用的是 [Chat Completions](https://developers.openai.com/api/reference/resources/chat)。
- 已增加[通义千问／百炼](https://help.aliyun.com/zh/model-studio/base-url)、[智谱 GLM](https://docs.bigmodel.cn/cn/guide/develop/openai/introduction)和[硅基流动](https://docs.siliconflow.cn/docs/api/chat-completions-post)的兼容接口预设，模型名称仍可修改。百炼默认北京按量付费地址，其他地域需配套修改；Coding Plan / Token Plan 不用于本项目后台调用。
- 其他平台可选“其他服务（OpenAI 兼容）”，填写完整 Base URL、对应平台的 Key 和模型名称。仅支持其他原生协议或仅支持 Responses 的接口不能直接代入；流式输出、工具调用及参数支持还需由具体模型确认。
- 切换服务商只更新表单并清空密钥，不会自动应用或发起请求；恢复本机设置会同步恢复下拉框。连接测试验证基础请求，不能替代全部分析功能的兼容性测试。

下拉框使用 Gradio 原生选择逻辑与局部 CSS：关闭输入过滤、保留键盘导航，设置圆角、箭头光标、深色悬浮高亮及短过渡动画；系统开启“减少动态效果”时停用动画。

---

## 上下文预算与自动整理

普通对话、流式对话、多智能体专家共用 `agent/context.py`。每次请求前计算
系统指令、工具定义、历史消息和工具结果的总预算。当前采用保守的 UTF-8 多语言估算，
并根据 API 返回的本次输入用量向上校准；**不是精确 tokenizer，也不把累计计费用量当成当前上下文**。

| 配置 | 默认值与作用 |
|---|---|
| `CONTEXT_WINDOW_TOKENS` | `0`：DeepSeek 官方接口采用 128K 工作窗口；未知兼容接口保守采用 32K。可按实际服务能力显式覆盖 |
| `LLM_OUTPUT_TOKENS` | 普通对话 8K 输出额度 |
| `LLM_EXPERT_OUTPUT_TOKENS` | 专家 16K 输出额度 |
| `LLM_RECOVERY_OUTPUT_TOKENS` | 输出不完整时最多扩大一次，最高 32K |

输出额度还会根据工作窗口收紧，避免小窗口接口无法容纳输入；上述值是请求上限，不代表每次都会用满。
128K 窗口下，专家约在 88K 输入、普通对话约在 96K 输入时主动整理，预留输出、安全余量及下一批工具结果。
较小窗口按比例预留。最大 ReAct 步数仍独立生效，输出恢复不重新执行已经成功的工具。

整理分层进行：大工具结果先转换为完整 JSON 预览与本地引用；较早工具正文进一步缩短；
仍接近预算时，调用当前模型生成结构化摘要，合并上一版摘要，保留原始任务、用户约束及最近完整交互组。
优先保留最近六组，体积过大时按完整组调整，至少保留两组；不会切断并行 tool calls 与 tool results。
DeepSeek 返回的 `reasoning_content` 在保留的原生消息中完整回传，不作为前端分析过程展示。
摘要仅作为历史资料，不提升为系统指令；完整对话记录与行情计算数据不会因整理被删除。

摘要有 45 秒超时与一次重试；失败时不提交新摘要，每轮最多四次摘要请求，持续失败会停止重复整理。
如果预算确实不足，明确停止生成并保留已有记录，不静默删证据、执行半截工具参数或发布半截报告。
异常大且无法容纳的原始请求／待整理历史会安全停止，**目前不做无限递归或无上限的分块摘要**。
普通模型请求与摘要请求分别计数；日志带上下文编号、角色、输入估算、输出上限及实际 token 用量。
自动新闻解读另带事件标识、来源和标题，便于定位后台任务。

超大工具结果及被整理的历史保存在 `data/context_artifacts/<会话编号>/`，已加入 Git 忽略；
模型只能通过本会话的 `read_context_artifact` 读取，不能传任意文件路径，也不能读取其他对话的结果。
这些文件含分析资料，保存在本机，不应上传或公开；本次不自动清理已有文件。
同一对话更换模型保留文件引用，切换对话建立新的访问范围。
重启后文件仍保留以供审计，但目前不自动恢复旧工具上下文的访问索引；前端历史对话按原机制恢复。

自动整理会额外调用当前模型并产生用量。离线回归使用模拟响应，不消耗真实 API；
新服务商的窗口能力、特殊字段兼容性和摘要质量仍需在受控的真实请求中验证。

## 核心模块

| 模块 | 功能 |
|---|---|
| **Agent Core** (`agent/core.py`) | ReAct 决策循环，支持原生 Function Calling + 文本解析双模式自动切换 |
| **Streaming Agent** (`agent/streaming.py`) | 流式推理，yield 事件供 Gradio 实时渲染 Reasoning Trace |
| **Memory / Context** (`agent/memory.py`, `agent/context.py`) | 完整历史与计算数据分离保存；统一 token 预算、工具结果归档、完整交互组校验与 LLM 摘要 |
| **SkillRegistry** (`agent/skill_registry.py`) | 启动时扫描 `skills/*.json`，动态加载对应模块，实现技能即插即用 |
| **Backtester** (`engine/backtester.py`) | 历史回测引擎，MA 交叉策略，含佣金/滑点/夏普比率/最大回撤 |

## 🛠 Skills 工具列表

| 工具名 | 功能 | 数据源 |
|---|---|---|
| `fetch_historical_data` | 获取股票历史 K 线 (OHLCV) | 东方财富/搜狐/Yahoo Chart/akshare/yfinance → demo |
| `get_current_price` | 获取实时价格 | akshare / yfinance |
| `calculate_technical_indicators` | MA/EMA/MACD/RSI/布林带/ATR/ADX/KDJ/CCI/OBV/MFI 等 | pandas/numpy |
| `analyze_price_action` | 支撑阻力位 / 趋势判定 / K 线形态识别 | 纯规则引擎 |
| `generate_trading_signal` | 综合评分 → BUY/SELL/HOLD + 置信度 + 理由 | 多因子打分 |
| `search_finance_books` | FAISS 向量 + BM25 融合检索金融书籍 | 离线知识库 |
| `analyze_historical_analogs` | 最近三次加息/降息的 D+1/D+3/D+5 与回撤复盘 | FOMC 日历 + Yahoo Chart |
| `search_financial_web` | 白名单金融网站检索 | 财联社/新浪/Quantpedia |
| `fetch_financial_source_url` | 抓取单个白名单 URL 正文 | urllib + HTMLParser |
| `read_analysis_artifact`（内部） | RiskManager 按不可猜测 ID 分块读取本次任务的临时专家报告 | 进程级临时目录 |

---

## 如何新增一个 Skill

Skill 由 **一份 JSON Schema + 一个 Python 函数** 组成，Agent 启动时自动发现并挂载，无需修改 `core.py`。

### Step 1: 编写 Python 函数

在 `skills/` 下新建或使用已有的 `.py` 文件，实现工具函数：

```python
# skills/my_tools.py

def get_sentiment(ticker: str, source: str = "news") -> dict:
    """
    获取指定股票的市场情绪分析。

    Args:
        ticker: 股票代码
        source: 数据来源，'news' 或 'social'

    Returns:
        {"success": True, "ticker": "...", "sentiment": "bullish", "score": 0.75}
    """
    return {
        "success": True,
        "ticker": ticker.upper(),
        "sentiment": "bullish",
        "score": 0.75,
        "source": source,
    }
```

**函数名会作为工具名，参数名会暴露给 LLM，请用清晰的英文命名。**

### Step 2: 创建 JSON Schema

在 `skills/` 下创建 JSON 文件，描述工具给 LLM：

```json
{
  "module": "skills.my_tools",
  "type": "function",
  "function": {
    "name": "get_sentiment",
    "description": "获取指定股票的市场情绪分析，返回市场情绪方向和置信度分数。",
    "parameters": {
      "type": "object",
      "properties": {
        "ticker": {
          "type": "string",
          "description": "股票代码，如 'AAPL' 或 '600519.SS'"
        },
        "source": {
          "type": "string",
          "enum": ["news", "social"],
          "description": "数据来源，默认 'news'"
        }
      },
      "required": ["ticker"]
    }
  }
}
```

| 字段 | 说明 |
|---|---|
| `module` | 函数所在的 Python 模块路径 |
| `function.name` | **必须**与 Python 函数名完全一致 |
| `function.description` | LLM 据此判断何时调用该工具 |
| `function.parameters` | OpenAI Function Calling 格式 JSON Schema |
| `internal` | 可选；设为 `true` 时不暴露给通用 Agent，只能由多 Agent 白名单显式授权 |

**一个 `.py` 可以导出多个函数** — 为每个函数各创建一个 `.json`，指向同一个 `module`。

### Step 3: 导出（可选）

如需 Web UI 直接导入，在 `skills/__init__.py` 中添加：

```python
from skills.my_tools import get_sentiment
```

### Step 4: 重启即生效

```bash
python main.py          # CLI
python main.py --web    # Web
```

启动日志会显示：

```
=== [SkillRegistry] 开始动态加载技能库 ===
    ✅ 已挂载: [get_sentiment] (来自 skills.my_tools)
=== [SkillRegistry] 注册完成，共成功挂载 N 个技能 ===
```

### 返回结果约定

```python
# 成功
{"success": True, ...}

# 失败
{"success": False, "error": "具体错误描述"}
```

---

## 技术栈

- **Python** 3.11+
- **LLM**: OpenAI SDK (DeepSeek / OpenAI / ModelArts / Ollama)
- **Web UI**: Gradio + Plotly
- **数据处理**: pandas, numpy
- **金融数据**: akshare (东方财富), yfinance (Yahoo Finance)
- **校验**: pydantic v2

---

## Web UI 页面

| 页面 | 功能 |
|---|---|
| **今日盘面** | 实时行情概览（新浪财经 API）+ AI 市场解读 + 近五日重要新闻与财经入口 |
| **Home** | 快讯监听、事件证据和自动报告 |
| **Chat** | 左侧历史对话支持右键或“…”重命名／删除；中央对话与输入框，右侧动态 ReAct 进度；窄屏纵向排列并支持折叠 |
| **Analysis** | 确定性分析（无 LLM）：K 线图 + 指标图表 + 信号仪表盘 |
| **Backtest** | next-open MA Crossover 回测 + 权益曲线 + 回撤图 |
| **Multi-Agent** | 紧凑参数卡、四角色实时进度、综合研判与可展开的完整分项报告 |
| **Settings** | LLM 配置、Provider 预设、连接测试 |

多智能体页面只要求填写股票代码，关注问题、资金和持仓信息按需填写；持仓数量与成本须同时填写。
运行期间禁用重复提交，综合报告完成后才展示，已返回的分项报告可在下方展开阅读。
页面通过 `process_event_stream(output_mode="workspace", ui_callback=...)` 接收结构化角色阶段、
工具查询状态与完整分项报告，复用原有研判提示词，不解析终端日志，也不展示私有推理、Token 或异常堆栈。
无变化的输出使用 `gr.skip()` 保留，避免心跳导致反复重绘；异常时保留分项报告并恢复开始按钮。
角色状态“已返回”仅表示内容已返回，不表示事实已独立验证。页面不执行自动交易。

---

## 书籍与知识库

仓库包含 [`data/books/`](data/books/README.md) 中的两本原始 PDF，以及
`data/knowledge/books.jsonl` 和 `books_meta.json` 中的预构建检索语料。
安装项目依赖后即可使用书籍检索，无需先安装 OCR 工具或重新处理 PDF。
`data/knowledge/macro_events.json` 提供宏观事件复盘数据。

普通使用不需要重新构建。修改原始书籍后，可在项目根目录运行：

```bash
python scripts/build_book_knowledge.py
```

构建脚本读取以下文件，并重新生成书籍检索语料：

- `data/books/金融市场技术分析(（美）约翰·墨菲).pdf`
- `data/books/交易心理分析(马克道格拉斯).pdf`

仅在重新构建时需要安装 Poppler（`pdftotext`、`pdfinfo`、`pdftoppm`）并加入 PATH；
扫描版 PDF 还需 Tesseract 和中文 OCR 语言包 `chi_sim`，语言包可放在 `data/tessdata/`。
新增书籍时需更新 `scripts/build_book_knowledge.py` 中的 `PDF_FILES` 列表；
构建完成后重启应用，使检索加载新的语料。

`.env`、本机设置、聊天记录和行情缓存不会随仓库提供，
运行数据会按需生成。用户需从 `.env.example` 创建自己的 `.env` 并配置模型服务；
实时行情和新闻获取需要网络连接。评测结果可按[离线评测指南](evaluation/README.md)
在本机生成，输出保存在 `evaluation/reports/`，默认不纳入 Git。

## 安全配置

- 仓库不提供任何默认 API Key。真实调用必须通过本地 `.env` 或进程环境提供。
- 本地单用户模式下，网页应用的整组连接设置（服务地址、Key、模型）优先于本地环境变量 / `.env`；网页 Key 留空并应用，或点击“恢复本机设置”，会取消网页覆盖。两处均无 Key 时，首页与今日盘面使用基础报告。
- 网页设置供本次应用运行使用，不写入 `data/settings.json` 或 `.env`。重启后恢复本地配置。设置变化从下一次分析生效，已开始的分析保持原配置；聊天记录保留。
- 如果凭据曾进入 Git、截图或聊天记录，必须先在供应商控制台撤销；仅从代码删除不够。
- 提交前执行：

```bash
python scripts/scan_secrets.py .
```

## 测试与正确性约定

```bash
# 离线测试（默认排除 network marker）
python -m pytest -q

# 两种入口应得到相同结果
pytest -q

# 单独运行实时数据测试
python -m pytest -m network -q
```

回测采用明确的日线时序：`t` 日收盘后生成信号，在 `t+1` 日开盘按滑点后的
价格成交。信号和 K 线长度不一致时直接报错，不再静默截断。该回测仍是教学/验证
沙盒，未完整模拟复权、停牌、涨跌停、部分成交和幸存者偏差。

## Trace 与离线评测

Agent 运行时使用 `TraceEvent` 记录 run id、Agent、步骤、工具、成功状态、延迟、
Token 和错误类型；不会保存隐藏思维链、完整 API Key 或工具参数正文。

```bash
# 校验 36 条 Agent 评测 case
python -m evaluation.cli --validate-only

# 对已经导出的 <case-id>.jsonl 评分
python -m evaluation.cli --trace-dir evaluation/traces/native

# 离线比较 BM25 / vector / hybrid
python -m evaluation.rag_eval --output-dir evaluation/reports/rag
```


