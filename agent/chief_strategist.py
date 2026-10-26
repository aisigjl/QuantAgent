"""
首席策略师 (Chief Strategist)
-------------------------------
多智能体架构的大脑。不直接调用底层工具，而是：
  1. 唤醒 NewsAnalyst 获取基本面报告
  2. 唤醒 TechAnalyst 获取技术面报告
  3. 唤醒 RiskManager 获取风控评估
  4. 调用 LLM 对三份报告进行逻辑交叉验证
  5. 输出包含仓位管理、买卖点位、止损止盈的结构化交易指令

设计理念：
  - 职责分离: 技术面解决"怎么买"，基本面解决"买什么"，风控解决"买多少"
  - 正交验证: 三份独立报告互相校验，降低单一视角偏差
  - 权限最小: 首席策略师自身不挂载任何底层工具
  - 过程白盒: process_event_stream() 实时 yield 各 Agent 进度
"""

import re
import threading
import queue
from typing import Generator

from agent.base_agent import BaseAgent
from agent.skill_registry import SkillRegistry
from agent.news_analyst import NewsAnalyst
from agent.tech_analyst import TechAnalyst
from agent.risk_manager import RiskManager


def resolve_stock_info(ticker: str) -> dict:
    """
    自动识别股票代码的交易所后缀、对应大盘指数和股票类型。

    Returns:
        {ticker, full_ticker, market_index, market_name, market_type, exchange}
    """
    t = ticker.strip().upper()
    # 去除已有后缀
    t = re.sub(r'\.(SS|SZ|SH|HK)$', '', t)

    if t.isdigit() and len(t) == 6:
        if t.startswith(('600', '601', '603', '605')):
            return {"full_ticker": f"{t}.SS", "market_index": "sh000001",
                    "market_name": "上证指数", "market_type": "A股(上海)", "exchange": "上交所"}
        elif t.startswith(('000', '001', '002', '003', '300', '301')):
            return {"full_ticker": f"{t}.SZ", "market_index": "sz399001",
                    "market_name": "深证成指", "market_type": "A股(深圳)", "exchange": "深交所"}
        elif t.startswith(('688', '689')):
            return {"full_ticker": f"{t}.SS", "market_index": "sh000688",
                    "market_name": "科创50", "market_type": "科创板(上海)", "exchange": "上交所"}
        else:
            return {"full_ticker": f"{t}.SS", "market_index": "sh000001",
                    "market_name": "上证指数", "market_type": "A股(上海)", "exchange": "上交所"}
    elif t.isdigit() and len(t) <= 5:
        return {"full_ticker": f"{t}.HK", "market_index": "^HSI",
                "market_name": "恒生指数", "market_type": "港股", "exchange": "港交所"}
    else:
        return {"full_ticker": t, "market_index": "^GSPC",
                "market_name": "标普500", "market_type": "美股", "exchange": "美股"}

CHIEF_PROMPT = """你是顶级对冲基金的首席策略师。你的职责是汇总下属三份专家报告，输出完整的交易执行计划。

## 你的专家团队
- **情报分析师 (NewsAnalyst)**：基本面/事件/情绪分析
- **技术分析师 (TechAnalyst)**：K 线/指标/形态/趋势分析
- **风控总监 (RiskManager)**：仓位管理/止损设置/风险评估

## 决策框架（必须包含以下4个部分）

### 【1. 核心逻辑】
一句话总结做多/做空/观望的理由。说明三份报告是否指向一致结论（正交验证）。

### 【2. 仓位管理】
采纳或微调风控总监的仓位建议：
- **总仓位上限**：总资金的 X%
- **建仓方式**：一次性 / 分2-3批 / 暂不建仓
- **仓位分配**：如有分批，每批比例是多少

### 【3. 精准点位】
基于技术报告的支撑/阻力位和风控止损逻辑：
- **建仓区间（买点）**：如 150.20 - 152.50
- **止损价 (Stop Loss)**：跌破 X 元无条件清仓
- **止盈目标 (Take Profit)**：
  - 第一目标位：X 元（获利 Y%）
  - 第二目标位：X 元（获利 Y%）

### 【4. 最终评级与跟踪计划】
- **操作方向**: STRONG BUY / BUY / HOLD / SELL / STRONG SELL
- **置信度**: 0% ~ 100%（说明原因）
- **建议持仓周期**：短线(<1周) / 中线(1-4周) / 长线(>1月)
- **后续跟踪**：需要关注哪些指标或事件来动态调整？

## 重要原则
- 你的结论必须基于三份专家报告，不能凭空编造
- 点位必须给出具体数字，禁止模糊表述
- 如果任何一份报告标注了"演示数据"，必须在评级中降级并提醒
- 所有投资建议仅供参考，不构成投资决策依据
- 用中文回复，决策逻辑清晰可追溯"""


class ChiefStrategist(BaseAgent):
    """
    首席策略师 — Supervisor-Worker 模式中的 Supervisor。

    两种使用方式:
      1. analyze(ticker, event) → str           (CLI 模式)
      2. process_event_stream(...) → Generator  (Web UI 流式)

    用法::

        registry = SkillRegistry()
        chief = ChiefStrategist(registry)

        # CLI
        report = chief.analyze(ticker="NVDA", event="美联储降息50bp")
        print(report)

        # Web UI 流式
        for chunk in chief.process_event_stream(
            ticker="NVDA", market_index="SPY",
            event="降息50bp", position="30%", entry_price="150"
        ):
            print(chunk)  # Gradio 会实时渲染
    """

    def __init__(self, registry: SkillRegistry):
        # 首席策略师不挂载底层工具，只负责编排
        super().__init__(
            name="ChiefStrategist",
            system_prompt=CHIEF_PROMPT,
            allowed_skills=[],  # 空列表 —— 无工具权限
            registry=registry,
        )

        # 专家团队
        self.news_analyst = NewsAnalyst(registry)
        self.tech_analyst = TechAnalyst(registry)
        self.risk_manager = RiskManager(registry)

    # ================================================================
    # CLI 模式（同步）
    # ================================================================

    def analyze(self, ticker: str, event: str | None = None) -> str:
        """
        同步多智能体分析流水线（CLI 模式）。

        Args:
            ticker: 股票代码
            event:  可选的事件描述

        Returns:
            首席策略师的综合决策报告
        """
        print("\n" + "=" * 60)
        print(f"🚀 [ChiefStrategist] 启动多智能体分析流水线")
        print(f"   标的: {ticker}")
        if event:
            print(f"   事件: {event}")
        print("=" * 60)

        # Phase 1: 情报分析
        if event:
            news_query = f"请分析以下事件对股票 {ticker} 的基本面影响：{event}"
        else:
            news_query = f"请检索关于股票 {ticker} 的最新公开信息和相关基本面情况"
        print(f"\n📡 >>> 唤醒 NewsAnalyst...")
        news_report = self.news_analyst.run(news_query)
        print(f"\n📡 <<< NewsAnalyst 报告完成")

        # Phase 2: 技术分析
        tech_query = f"请对股票 {ticker} 进行完整的技术面分析（日线，近6个月）"
        print(f"\n📈 >>> 唤醒 TechAnalyst...")
        tech_report = self.tech_analyst.run(tech_query)
        print(f"\n📈 <<< TechAnalyst 报告完成")

        if self.tech_analyst.used_demo_data:
            return "真实行情不可用，已停止交易研判；演示数据不能用于交易结论。"

        risk_report = self.risk_manager.run(
            f"评估 {ticker} 的交易风险。技术报告：{tech_report}\n基本面报告：{news_report}"
        )

        if self.risk_manager.used_demo_data:
            return "大盘真实行情不可用，已停止交易研判。"

        # Phase 3: 综合决策
        synthesis_query = self._build_synthesis_query(
            ticker=ticker,
            news_report=news_report,
            tech_report=tech_report,
            risk_report=risk_report,
            position=None,
            entry_price=None,
            event=event,
        )
        print(f"\n🧠 >>> 首席策略师综合决策中...")
        final_report = self.run(synthesis_query)
        print(f"\n🧠 <<< 决策完成")
        print("\n" + "=" * 60)
        print("🏆 [ChiefStrategist] 最终投资决策报告")
        print("=" * 60)
        return final_report

    # ================================================================
    # Web UI 流式模式（Generator）
    # ================================================================

    def process_event_stream(
        self,
        ticker: str,
        market_index: str = "",
        event: str = "",
        position: str = "",
        entry_price: str = "",
        holding_shares: str = "",
        holding_cost: str = "",
    ) -> Generator[str, None, None]:
        """
        流式多智能体分析流水线（Gradio 用）。
        使用后台线程 + Queue 确保 UI 实时更新。
        market_index 参数已废弃 — 系统自动根据 ticker 识别。

        Args:
            ticker:          股票代码 (如 000066, AAPL, 00700)
            market_index:    (已废弃)
            event:           突发事件描述
            position:        可用资金/仓位比例
            entry_price:     计划买卖价格
            holding_shares:  当前持仓数量（可选）
            holding_cost:    持有成本单价（可选）

        Yields:
            累积的 Markdown 文本，Gradio 逐步渲染
        """
        # 自动识别 ticker 信息
        info = resolve_stock_info(ticker)
        full_ticker = info["full_ticker"]
        market_index = info["market_index"]
        market_name = info["market_name"]
        market_type = info["market_type"]

        msg_queue: queue.Queue = queue.Queue()

        # 初始头部
        context_parts = [
            f"正在研判 **{full_ticker}** ({market_type})",
            f"参考大盘 **{market_name}** ({market_index})",
        ]
        if event:
            context_parts.append(f"事件: _{event}_")
        if position:
            context_parts.append(f"可用资金: **{position}**")
        if entry_price:
            context_parts.append(f"计划价格: **{entry_price}**")

        # 判断是买入还是卖出场景
        has_holding = bool(holding_shares and holding_shares.strip() and holding_cost and holding_cost.strip())
        if has_holding:
            context_parts.append(f"当前持仓: **{holding_shares}股**，成本 **{holding_cost}元/股**")
        if entry_price:
            context_parts.append(f"操作方向: 由策略师综合判断")

        def emit(phase: str, text: str) -> None:
            msg_queue.put((phase, text))

        # 发送初始头部（必须在启动线程前发送，确保 UI 第一时间看到）
        header = (
            f"## 🚀 多智能体研判启动\n\n"
            + " | ".join(context_parts)
            + f"\n\n> 系统已自动识别: **{full_ticker}** ({market_type})，对应大盘 **{market_name}** ({market_index})\n\n---\n"
        )
        emit("header", header)

        def run_pipeline() -> None:
            """后台线程：运行完整的 Agent 流水线。"""
            # 工具名 → 中文描述映射
            _TOOL_LABELS = {
                "fetch_historical_data": "正在获取行情数据...",
                "calculate_technical_indicators": "正在计算技术指标...",
                "analyze_price_action": "正在分析价格形态...",
                "search_financial_web": "正在搜索财经资讯...",
                "search_finance_books": "正在检索知识库...",
                "fetch_financial_source_url": "正在读取来源页面...",
            }

            def agent_step(event: dict) -> None:
                etype = event.get("type", "")
                tool = event.get("tool_name", "")

                if etype == "start":
                    pass
                elif etype == "thinking":
                    pass  # 静默，不输出
                elif etype == "tool_call":
                    label = _TOOL_LABELS.get(tool, f"正在调用 {tool}...")
                    emit("thinking", f"  ⏳ {label}\n")
                elif etype == "tool_result":
                    ok = "✅" if event.get("success") else "⚠️"
                    summary = event.get("summary", "")
                    if summary:
                        emit("thinking", f"  {ok} {summary}\n")
                elif etype == "done":
                    pass  # 静默，阶段完成有统一的 "✅ XX分析完成"

            self.news_analyst._on_step = agent_step
            self.tech_analyst._on_step = agent_step
            self.risk_manager._on_step = agent_step

            try:
                # ═══ Phase 1: NewsAnalyst ═══
                emit("phase", "\n### 📡 情报分析师 (NewsAnalyst)\n")
                emit("progress", "> ⏳ 正在检索全网新闻与基本面数据...\n\n")

                if event:
                    news_query = (
                        f"请分析以下事件对 {market_type}股票 {full_ticker} 的基本面影响。"
                        f"注意：{full_ticker} 是{market_type}股票，请使用合适的关键词搜索中文财经新闻。"
                        f"事件：{event}"
                    )
                else:
                    news_query = (
                        f"请检索关于 {market_type}股票 {full_ticker} 的最新公开信息和基本面情况。"
                        f"建议搜索关键词包括股票代码 {full_ticker}、公司名称、所属行业等。"
                    )

                news_report = self.news_analyst.run(news_query)

                emit("result", f"✅ 情报分析完成\n\n```text\n[NewsAnalyst 报告]\n{news_report[:2000]}\n```\n\n---\n")

                # ═══ Phase 2: TechAnalyst ═══
                emit("phase", "\n### 📈 技术分析师 (TechAnalyst)\n")
                emit("progress", "> ⏳ 正在拉取 K 线数据并计算技术指标...\n\n")

                tech_query = (
                    f"请对股票 {full_ticker} 进行完整的技术面分析（日线，近6个月）。\n"
                    f"【重要】\n"
                    f"- ticker 参数必须使用 '{full_ticker}'，不要自行添加或修改后缀\n"
                    f"- 只分析 {full_ticker} 这一只股票，不要拉取其他股票的数据\n"
                    f"- 每个工具只调用一次，除非前一次失败"
                )

                tech_report = self.tech_analyst.run(tech_query)
                if self.tech_analyst.used_demo_data:
                    emit("error", "\n真实行情不可用，检测到演示数据，已停止交易研判。")
                    emit("done", "")
                    return

                emit("result", f"✅ 技术分析完成\n\n```text\n[TechAnalyst 报告]\n{tech_report[:2000]}\n```\n\n---\n")

                # ═══ Phase 3: RiskManager ═══
                emit("phase", "\n### 🛡️ 风控总监 (RiskManager)\n")
                emit("progress", "> ⏳ 正在进行风险评估与仓位计算...\n\n")

                # 构建持有信息
                holding_info = ""
                if has_holding:
                    holding_info = (
                        f"**当前持仓**: {holding_shares} 股\n"
                        f"**持有成本**: {holding_cost} 元/股\n"
                        f"**持仓市值**: 约 {float(holding_shares) * float(holding_cost):.2f} 元\n"
                        f"（用户已有持仓，请评估是否应该减仓/清仓/加仓）\n"
                    )

                risk_query = f"""请对以下交易进行风险评估：

**标的代码**: {full_ticker}
**标的类型**: {market_type}
**对应大盘**: {market_name} ({market_index}) — 请用 fetch_historical_data(ticker="{market_index}") 获取大盘数据
**用户可用资金**: {position or '未指定'}
**用户计划价格**: {entry_price or '未指定'}
{holding_info}
**技术面摘要**:
{tech_report[:600]}...

**基本面摘要**:
{news_report[:600]}...

请基于以上信息，评估大盘环境、波动率风险、给出仓位/持仓建议和止损点位。
【重要】获取大盘数据时 ticker 请使用 '{market_index}'，只调用一次。"""

                risk_report = self.risk_manager.run(risk_query)
                if self.risk_manager.used_demo_data:
                    emit("error", "\n大盘真实行情不可用，已停止交易研判。")
                    emit("done", "")
                    return

                emit("result", f"✅ 风控评估完成\n\n```text\n[RiskManager 报告]\n{risk_report[:2000]}\n```\n\n---\n")

                # ═══ Phase 4: ChiefStrategist ═══
                emit("phase", "\n### 🧠 首席策略师 (ChiefStrategist)\n")
                emit("progress", "> ⏳ 正在进行逻辑交叉验证，生成最终交易计划...\n\n")

                synthesis_query = self._build_synthesis_query(
                    ticker=full_ticker, news_report=news_report,
                    tech_report=tech_report, risk_report=risk_report,
                    position=position, entry_price=entry_price,
                    holding_shares=holding_shares, holding_cost=holding_cost,
                    event=event,
                )

                final_report = self.run(synthesis_query)

                emit("final", f"\n---\n\n## 🏆 最终交易指令\n\n{final_report}\n\n---\n\n*以上仅供参考，不构成投资决策依据。*")
                emit("done", "")

            except Exception as e:
                import traceback
                emit("error", f"\n\n## ❌ 异常\n```\n{traceback.format_exc()}\n```")

        # 启动后台线程
        thread = threading.Thread(target=run_pipeline, daemon=True)
        thread.start()

        # 主线程：从队列读取并 yield 累积输出
        buf = ""
        while True:
            try:
                phase, text = msg_queue.get(timeout=0.3)
                if phase == "done":
                    break
                buf += text
                yield buf
            except queue.Empty:
                # 超时了也 yield 一次，确保 Gradio 不卡死
                if not thread.is_alive():
                    break
                yield buf

        # 确保最后的内容也被 yield
        yield buf

    # ================================================================
    # 辅助
    # ================================================================

    @staticmethod
    def _build_synthesis_query(
        ticker: str,
        news_report: str,
        tech_report: str,
        risk_report: str | None = None,
        position: str | None = None,
        entry_price: str | None = None,
        holding_shares: str | None = None,
        holding_cost: str | None = None,
        event: str | None = None,
    ) -> str:
        """构建综合决策的提示词。"""
        parts = [
            "请基于以下专家报告进行综合决策，输出完整的交易执行计划（包括仓位管理、买卖点位、止损止盈）。",
            "",
            f"**标的**: {ticker}",
        ]
        if event:
            parts.append(f"**事件背景**: {event}")
        if position:
            parts.append(f"**可用资金/仓位**: {position}")
        if entry_price:
            parts.append(f"**计划买卖价格**: {entry_price}")
        if holding_shares and holding_cost:
            parts.append(f"**当前持仓**: {holding_shares} 股，成本 {holding_cost} 元/股")
            parts.append("（用户已有持仓，请评估是加仓、减仓还是清仓）")

        parts.extend([
            "",
            "═══════════════════════════════════",
            "【情报分析师 — 基本面报告】",
            "═══════════════════════════════════",
            news_report,
            "",
            "═══════════════════════════════════",
            "【技术分析师 — 技术面报告】",
            "═══════════════════════════════════",
            tech_report,
        ])

        if risk_report:
            parts.extend([
                "",
                "═══════════════════════════════════",
                "【风控总监 — 风控报告】",
                "═══════════════════════════════════",
                risk_report,
            ])

        parts.extend([
            "",
            "═══════════════════════════════════",
            "请按照决策框架（核心逻辑 → 仓位管理 → 精准点位 → 最终评级），",
            "进行逻辑交叉验证，给出最终的投资决策报告。",
        ])

        return "\n".join(parts)
