"""
多智能体协同决策终端 (Multi-Agent Decision Terminal)
----------------------------------------------------
Supervisor-Worker 模式的 Web 前端。系统自动识别 ticker 的交易所和对应大盘指数。
用户可输入持仓成本、计划买卖价格等信息，系统流式展示 4 个 Agent 的实时分析过程。

Agent 流水线（后台线程 + Queue → 前端 Generator）:
  NewsAnalyst → TechAnalyst → RiskManager → ChiefStrategist
"""

import traceback

import gradio as gr

from agent.skill_registry import SkillRegistry
from agent.chief_strategist import ChiefStrategist

def _get_chief() -> ChiefStrategist:
    """每个任务独立专家实例，避免工作记忆及进度回调跨请求共享。"""
    return ChiefStrategist(SkillRegistry())


def run_multi_agent_analysis(
    ticker: str,
    event: str,
    position: str,
    entry_price: str,
    holding_shares: str,
    holding_cost: str,
) -> str:
    """
    流式执行多智能体分析。yield 累积的 Markdown 文本供 gr.Markdown 渲染。
    """


    if not ticker or not ticker.strip():
        yield "## ⚠️ 请输入目标标的代码"
        return

    ticker = ticker.strip().upper()

    try:
        from platform_app.store import Store
        from platform_app.finance import fact_pack, stock_room
        import json
        pack = fact_pack.get_pack(Store(), ticker)
        limits = stock_room.redlines(pack)
        evidence = json.dumps(stock_room.evidence(pack), ensure_ascii=False)
        event = (event or "") + "\n引用以下事实包中实际存在的编号：\n" + evidence
        appendix = "\n\n**证据核对** " + " · ".join("["+r["id"]+"] "+r["label"] for r in pack["facts"][:2])
        if pack["news"]:
            appendix += " · [N1] "+pack["news"][0]["title"]
        appendix += "\n\n**空头证伪红线** " + ("；".join(f"{r['label']} {r['value']} [{r['ref']}]" for r in limits) or "暂无可核验的技术位")
        from platform_app.finance.research_accounts import describe
        acct = describe(Store(),"real_synced")
        price = pack["quote"].get("price")
        if price:
            execution = stock_room.size(pack, acct, stock_room.Sizing(mode="343"))
            verdict = {"APPROVED":"通过","CLAMPED":"裁剪","REJECTED":"拒绝"}[execution["status"]]
            appendix += f"\n\n**风控总监裁决（实盘账本）** {verdict} · 允许上限 {execution['shares']} 股 · 止损预算 {execution['budget']} 元"
        else:
            appendix += "\n\n**风控总监裁决** 拒绝 · 缺少可核验报价"
        yield "已核对事实包与实盘账本。" + appendix
        chief = _get_chief()
        for accumulated_output in chief.process_event_stream(
            ticker=ticker,
            event=event,
            position=position,
            entry_price=entry_price,
            holding_shares=holding_shares,
            holding_cost=holding_cost,
        ):
            yield accumulated_output
        yield accumulated_output + appendix
    except Exception as e:
        yield f"研判未完成（{type(e).__name__}）。" + locals().get("appendix","")


def build_multi_agent_page(symbol=None) -> gr.Blocks:
    """构建多智能体协同决策页面。"""

    with gr.Blocks() as page:
        gr.Markdown("""
## 🧠 多智能体协同决策终端

模拟对冲基金内部的多角色协同研判流程：
**📡 情报分析师** → **📈 技术分析师** → **🛡️ 风控总监** → **🧠 首席策略师**

输入以下信息，系统将实时展示各 Agent 的分析过程并给出研究摘要。
        """)

        with gr.Row(equal_height=False):
            # ═══════════════════════════════════════
            # 左侧：输入面板
            # ═══════════════════════════════════════
            with gr.Column(scale=1):
                gr.Markdown("### 📋 交易参数")

                ticker_input = symbol if symbol is not None else gr.Textbox(
                    label="🎯 目标标的",
                    placeholder="A股: 000066/600519  港股: 00700  美股: AAPL",
                    value="000066",
                )

                event_input = gr.Textbox(
                    label="📰 突发事件快讯（可选）",
                    placeholder="如: 美联储降息、公司财报超预期、行业政策利好...",
                    lines=2,
                )

                gr.Markdown("**💰 资金与仓位**")
                with gr.Row():
                    position_input = gr.Textbox(
                        label="可用资金/仓位",
                        placeholder="如: 30% 或 50万",
                        value="30%",
                    )
                    entry_input = gr.Textbox(
                        label="计划买卖价格（可选）",
                        placeholder="如: 16.00",
                    )

                gr.Markdown("**📦 当前持仓（可选，有持仓时填写）**")
                with gr.Row():
                    shares_input = gr.Textbox(
                        label="持仓数量（股）",
                        placeholder="如: 1000",
                    )
                    cost_input = gr.Textbox(
                        label="持有成本（元/股）",
                        placeholder="如: 15.50",
                    )

                analyze_btn = gr.Button(
                    "⚡ 立即启动多智能体研判",
                    variant="primary",
                    size="lg",
                )

                gr.Markdown("""
---
### 🔧 系统能力
- 📡 全网财经资讯检索
- 📚 金融书籍知识库
- 📈 K线形态 + 技术指标
- 🛡️ 仓位管理 + 止损计算
- 🧠 多维度交叉验证决策
                """)

            # ═══════════════════════════════════════
            # 右侧：Markdown 终端输出（原生支持 Generator 流式渲染）
            # ═══════════════════════════════════════
            with gr.Column(scale=2):
                gr.Markdown("### 🖥️ Agent 协同工作流实时追踪")

                terminal_output = gr.Markdown(
                    value="""
## ⏳ 等待事件触发...

*系统就绪，请在左侧填写交易参数后点击「启动研判」*

| 角色 | 状态 | 专长 |
|------|------|------|
| 📡 情报分析师 | 🟢 就绪 | 新闻/基本面/情绪 |
| 📈 技术分析师 | 🟢 就绪 | K线/指标/形态 |
| 🛡️ 风控总监 | 🟢 就绪 | 仓位/止损/风险 |
| 🧠 首席策略师 | 🟢 就绪 | 综合决策/交易指令 |
""",
                    elem_classes=["terminal-box"],
                )

        # 绑定点击事件 → 生成器函数
        analyze_btn.click(
            fn=run_multi_agent_analysis,
            inputs=[ticker_input, event_input, position_input, entry_input, shares_input, cost_input],
            outputs=terminal_output,
        )

    return position_input, shares_input, cost_input
