"""
回测页面 (Backtest Page)
-----------------------
基于历史数据的策略回测与绩效可视化。
展示权益曲线、回撤面积、绩效指标卡片和交易明细表。
"""

from datetime import datetime, timedelta

import gradio as gr
import plotly.graph_objects as go
import pandas as pd

from skills.data_fetcher import fetch_historical_data
from engine.backtester import Backtester, SimpleMACrossoverStrategy, BacktestResult
from web.components.charts import create_equity_curve_chart
from web.components.styles import render_metric_cards


def build_backtest_page(session_state: gr.State) -> None:
    """构建回测页面"""

    gr.Markdown("## 🔬 策略回测")

    # ---- 输入表单 ----
    with gr.Row():
        ticker_input = gr.Textbox(
            label="股票代码",
            value="000008",
            scale=2,
        )
        start_date = gr.DateTime(
            label="起始日期",
            value=(datetime.now() - timedelta(days=365)).strftime("%Y-%m-%d"),
            include_time=False,
            type="string",
            scale=1,
        )
        end_date = gr.DateTime(
            label="结束日期",
            value=datetime.now().strftime("%Y-%m-%d"),
            include_time=False,
            type="string",
            scale=1,
        )

    with gr.Row():
        short_window = gr.Slider(
            label="短期均线",
            minimum=3,
            maximum=20,
            value=5,
            step=1,
            scale=1,
        )
        long_window = gr.Slider(
            label="长期均线",
            minimum=10,
            maximum=60,
            value=20,
            step=1,
            scale=1,
        )
        initial_capital = gr.Number(
            label="初始资金 ($)",
            value=100_000,
            precision=0,
            scale=1,
        )

    with gr.Row():
        run_btn = gr.Button("🚀 运行回测", variant="primary", scale=1)

    error_msg = gr.Markdown("", visible=True)

    # ---- 绩效指标卡片 ----
    gr.Markdown("### 📊 绩效指标")
    metrics_html = gr.HTML(
        value='<div style="color:#999;text-align:center;padding:20px;">点击"运行回测"开始...</div>'
    )

    # ---- 权益曲线 ----
    gr.Markdown("### 📈 权益曲线")
    equity_chart = gr.Plot(label="权益曲线 + 回撤", value=_empty_plot())

    # ---- 详细指标 ----
    with gr.Accordion("📋 详细指标", open=False):
        details_md = gr.Markdown("")

    # ---- 交易明细 ----
    with gr.Accordion("📝 交易明细", open=False):
        trades_table = gr.Dataframe(
            headers=["日期", "方向", "价格", "股数", "现金流", "持仓", "现金", "总价值"],
            interactive=False,
        )

    # ================================================================
    # 事件处理
    # ================================================================

    def on_run_backtest(
        ticker: str, start: str, end: str,
        short: int, long: int, capital: float,
    ) -> tuple:
        """执行回测"""
        if not ticker or not ticker.strip():
            return (
                '<div style="color:red;">请输入股票代码</div>',
                _empty_plot(), "", None, "❌ 请输入股票代码",
            )

        ticker = ticker.strip().upper()
        # 日期格式化: DateTime 返回 "YYYY-MM-DD" 或 "YYYY-MM-DD HH:MM:SS"
        start_d = str(start)[:10] if start else ""
        end_d = str(end)[:10] if end else ""

        # 获取数据
        raw = fetch_historical_data(ticker, start_d, end_d, "1d")
        if not raw["success"]:
            err = f"❌ {raw.get('error', '数据获取失败')}"
            return (
                f'<div style="color:red;">{err}</div>',
                _empty_plot(), "", None, err,
            )

        if raw.get("_demo") or raw.get("metadata", {}).get("is_demo"):
            err = "❌ 真实行情不可用：演示数据不能用于策略绩效评估"
            return f'<div style="color:red;">{err}</div>', _empty_plot(), "", None, err

        df = pd.DataFrame(raw["data"])

        # 生成信号
        strategy = SimpleMACrossoverStrategy(short_window=short, long_window=long)
        sig_df = strategy.generate_signals(df)

        # 运行回测
        bt = Backtester(initial_capital=capital)
        try:
            result = bt.run(ticker, raw["data"], sig_df)
        except Exception as e:
            err = f"❌ 回测执行失败: {e}"
            return (
                f'<div style="color:red;">{err}</div>',
                _empty_plot(), "", None, err,
            )

        # ---- 绩效指标卡片 ----
        total_ret = result.total_return_pct
        ret_class = "positive" if total_ret >= 0 else "negative"
        ret_sign = "+" if total_ret >= 0 else ""

        ann_ret = result.annualized_return_pct
        ann_class = "positive" if ann_ret >= 0 else "negative"
        ann_sign = "+" if ann_ret >= 0 else ""

        cards = [
            {
                "label": "总收益率",
                "value": f"{ret_sign}{total_ret:.2f}%",
                "class": ret_class,
            },
            {
                "label": "年化收益率",
                "value": f"{ann_sign}{ann_ret:.2f}%",
                "class": ann_class,
            },
            {
                "label": "最大回撤",
                "value": f"{result.max_drawdown_pct:.2f}%",
                "class": "negative",
            },
            {
                "label": "夏普比率",
                "value": f"{result.sharpe_ratio:.2f}",
                "class": "positive" if result.sharpe_ratio > 0 else "negative",
            },
            {
                "label": "胜率",
                "value": f"{result.win_rate_pct:.1f}%",
                "class": "positive" if result.win_rate_pct > 50 else "neutral",
            },
            {
                "label": "交易次数",
                "value": str(result.total_trades),
                "class": "neutral",
            },
        ]
        metrics = render_metric_cards(cards)

        # 演示数据提示
        if raw.get("_demo"):
            metrics = (
                '<div class="demo-banner">'
                '⚠️ <b>当前显示的是演示数据</b> — 系统无法连接金融数据 API。<br>'
                '<small>请关闭系统代理后重试: macOS → 系统设置 → 网络 → 代理 → 关闭 HTTP/HTTPS 代理</small>'
                '</div>'
            ) + metrics

        # ---- 权益曲线 ----
        equity_fig = create_equity_curve_chart(result)

        # ---- 详细指标 ----
        details = (
            f"**回测区间**: {result.start_date} ~ {result.end_date}\n\n"
            f"**初始资金**: ${result.initial_capital:,.2f}\n\n"
            f"**最终资金**: ${result.final_value:,.2f}\n\n"
            f"**总收益率**: {ret_sign}{total_ret:.2f}%\n\n"
            f"**年化收益率**: {ann_sign}{ann_ret:.2f}%\n\n"
            f"**最大回撤**: {result.max_drawdown_pct:.2f}%\n\n"
            f"**夏普比率**: {result.sharpe_ratio}\n\n"
            f"**胜率**: {result.win_rate_pct:.1f}%\n\n"
            f"**交易次数**: {result.total_trades}\n\n"
            f"**策略**: MA{short} / MA{long} 金叉买入，死叉卖出\n\n"
            f"**手续费率**: 0.03% | **滑点**: 0.1%\n\n"
        )

        # ---- 交易明细表 ----
        trades_data = []
        for t in result.trades:
            action_label = "买入" if t.action == "BUY" else "卖出"
            trades_data.append([
                t.date,
                action_label,
                f"${t.price:.2f}",
                t.shares,
                f"${t.cash_flow:+,.2f}",
                t.position_after,
                f"${t.cash_after:,.2f}",
                f"${t.total_value_after:,.2f}",
            ])

        trades_df = pd.DataFrame(
            trades_data,
            columns=["日期", "方向", "价格", "股数", "现金流", "持仓", "现金", "总价值"],
        ) if trades_data else None

        return metrics, equity_fig, details, trades_df, ""

    run_btn.click(
        on_run_backtest,
        inputs=[ticker_input, start_date, end_date, short_window, long_window, initial_capital],
        outputs=[metrics_html, equity_chart, details_md, trades_table, error_msg],
    )


def _empty_plot() -> go.Figure:
    """空图表占位符"""
    fig = go.Figure()
    fig.add_annotation(
        x=0.5, y=0.5,
        text="点击「运行回测」加载图表",
        showarrow=False,
        font=dict(size=14, color="#484F58"),
        xref="paper", yref="paper",
    )
    fig.update_layout(
        height=300,
        template="plotly_dark",
        paper_bgcolor="#0D1117",
        plot_bgcolor="#0D1117",
        xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        margin=dict(l=10, r=10, t=10, b=10),
    )
    return fig
