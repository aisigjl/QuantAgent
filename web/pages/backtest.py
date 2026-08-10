"""
回测页面 (Backtest Page)
-----------------------
包含：均线交叉策略回测 + 缩量阳线突破策略回测（均线回测）
"""

import threading
import time
from datetime import datetime, timedelta

import gradio as gr
import plotly.graph_objects as go
import pandas as pd

from skills.data_fetcher import fetch_historical_data
from engine.backtester import Backtester, SimpleMACrossoverStrategy, BacktestResult
from web.components.charts import create_equity_curve_chart
from web.components.styles import render_metric_cards
from web.services.screener_service import backtest_range, SCREENER_WATCHLIST, get_a_share_list
from web.pages.strategy import _render_progress_bar, _render_loading, _render_error_html


def build_backtest_page(session_state: gr.State) -> None:
    """构建回测页面"""

    gr.Markdown("## 📊 均线回测")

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

    # ================================================================
    # 均线回测 — 缩量阳线突破策略
    # ================================================================
    gr.Markdown("---")
    gr.Markdown("## 🔬 三倍量突破回测")
    gr.Markdown("*缩量阳线突破策略：自定义日期区间，批量回测并以次日开盘价模拟买入*")

    with gr.Row():
        v_bt_mult = gr.Slider(1.5, 10, 3.0, step=0.5, label="成交量倍数", scale=1)
        v_bt_days = gr.Slider(5, 60, 20, step=1, label="均量天数", scale=1)
        v_bt_th = gr.Slider(10, 100, 50, step=5, label="缩量阈值%", scale=1)
        v_bt_surge = gr.Slider(1.0, 5.0, 2.0, step=0.1, label="突发量比(M)", scale=1)

    with gr.Row():
        v_bt_start = gr.DateTime(label="起始日期", value="2026-07-15", include_time=False, type="string", scale=1)
        v_bt_end = gr.DateTime(label="结束日期", value="2026-07-16", include_time=False, type="string", scale=1)
        v_bt_mode = gr.Radio(["全市场 (所有A股)", "精选池 (50只代表性个股)", "剔除创业板、科创板、ST"], value="全市场 (所有A股)", label="扫描范围", scale=1)
        v_bt_btn = gr.Button("🔬 开始回测", variant="primary", scale=1)

    v_bt_progress = gr.HTML(visible=True)
    v_bt_summary = gr.HTML(visible=True)

    gr.Markdown("### 📋 每日信号分布")
    v_bt_daily = gr.Dataframe(
        headers=["日期", "信号数", "1日胜率", "1日均收益", "5日胜率", "5日均收益"],
        datatype=["str", "str", "str", "str", "str", "str"],
        value=[], interactive=False, wrap=True,
    )

    gr.Markdown("### 🏭 申万一级行业（5日收益）")
    v_bt_sw1 = gr.Dataframe(
        headers=["行业", "总信号数", "胜者数", "败者数", "净胜者", "胜率(%)", "5日均收益(%)"],
        datatype=["str", "number", "number", "number", "number", "number", "number"],
        value=[], interactive=False, wrap=True,
    )

    gr.Markdown("### 🏭 申万一级行业（1日收益）")
    v_bt_sw1_d1 = gr.Dataframe(
        headers=["行业", "总信号数", "胜者数", "败者数", "净胜者", "胜率(%)", "1日均收益(%)"],
        datatype=["str", "number", "number", "number", "number", "number", "number"],
        value=[], interactive=False, wrap=True,
    )

    with gr.Accordion("🔍 展开申万二级明细（5日收益）", open=True):
        v_bt_sw2 = gr.Dataframe(
            headers=["一级行业", "二级行业", "总信号数", "胜者数", "败者数", "净胜者", "胜率(%)", "5日均收益(%)"],
            datatype=["str", "str", "number", "number", "number", "number", "number", "number"],
            value=[], interactive=False, wrap=True,
        )

    with gr.Accordion("🔍 展开申万二级明细（1日收益）", open=False):
        v_bt_sw2_d1 = gr.Dataframe(
            headers=["一级行业", "二级行业", "总信号数", "胜者数", "败者数", "净胜者", "胜率(%)", "1日均收益(%)"],
            datatype=["str", "str", "number", "number", "number", "number", "number", "number"],
            value=[], interactive=False, wrap=True,
        )

    with gr.Accordion("📋 个股回测明细", open=False):
        v_bt_detail = gr.Dataframe(
            headers=["代码", "名称", "突破日期", "突破收盘", "买入日期", "买入价", "1日", "2日", "3日", "5日"],
            datatype=["str", "str", "str", "str", "str", "str", "str", "str", "str", "str"],
            value=[], interactive=False, wrap=True,
        )
    v_bt_count = gr.Markdown("")

    def on_ma_backtest(mult, days, th, surge, start, end, mode):
        """均线回测 handler（generator）"""
        use_full = mode.startswith("全市场") or mode.startswith("剔除")
        start = str(start)[:10] if start else ""
        end = str(end)[:10] if end else ""
        label = f"{start} ~ {end}"

        yield (_render_loading(f"正在回测 {label}..."), gr.skip(), [], [], [], [], [], [], "", "")

        ps = {"c": 0, "t": 0, "cur": "", "done": False, "res": None, "err": None}

        def cb(c, t, name=""): ps.update(c=c, t=t, cur=name)

        def run():
            try:
                ps["res"] = backtest_range(start_date=start, end_date=end,
                    volume_multiplier=float(mult), avg_days=int(days),
                    volume_threshold_pct=float(th), volume_surge_mult=float(surge),
                    use_full_market=use_full, progress_callback=cb)
            except Exception as e:
                ps["err"] = str(e)
            finally:
                ps["done"] = True

        t = threading.Thread(target=run, daemon=True)
        t.start()
        lc = 0
        while not ps["done"]:
            time.sleep(0.5)
            c = ps["c"]
            if c == lc: continue
            lc = c
            pct = c / ps["t"] * 100 if ps["t"] > 0 else 0
            yield (_render_progress_bar(c, ps["t"], pct, ps["cur"]), gr.skip(), [], [], [], [], [], [], "", "")
        t.join()

        if ps["err"]:
            yield (_render_error_html(ps["err"]), gr.skip(), [], [], [], [], [], [], "", "")
            return

        r = ps["res"]
        if not r or r.get("total_signals", 0) == 0:
            yield (_render_progress_bar(1, 1, 100, "完成!"),
                   f"❌ **{label}** 未找到任何信号", [], [], [], [], [], [], f"共 **0** 条", "")
            return

        sigs = r["signals"]
        sm = r["summary"]
        tds = r.get("trading_days", [])

        def _card(l, s):
            wr = s.get("win_rate", 0); avg = s.get("avg_return", 0)
            c = "#39D353" if avg > 0 else "#DA3633"
            return f'<div class="metric-card"><div class="metric-label">{l}</div><div class="metric-value" style="color:{c}">{avg:+.2f}%</div><div class="metric-delta" style="color:#8B949E">胜率 {wr:.0%} ({s.get("win_count",0)}/{s.get("total",0)})</div></div>'

        summary_html = ('<div class="metrics-row">' + _card("1日", sm["day1"]) + _card("2日", sm["day2"]) + _card("3日", sm["day3"]) + _card("5日(一周)", sm["day5"]) + '</div>'
            + f'<div style="color:#8B949E;font-size:12px;text-align:center;margin-top:4px;">区间: <b>{label}</b> · 有信号交易日: <b>{len(tds)}</b> · 总信号: <b>{len(sigs)}</b> · 扫描: <b>{r.get("scanned_count",0)}</b> 只</div>')

        # Daily breakdown
        daily_rows = []
        for ds in sorted(r.get("daily_summary", {}).keys()):
            d = r["daily_summary"][ds]
            sc = d.get("signal_count", 0)
            d1, d5 = d.get("day1", {}), d.get("day5", {})
            if sc > 0:
                daily_rows.append([ds, str(sc),
                    f'{d1.get("win_rate",0):.0%}' if d1.get("total",0) > 0 else "-",
                    f'{d1.get("avg_return",0):+.2f}%' if d1.get("total",0) > 0 else "-",
                    f'{d5.get("win_rate",0):.0%}' if d5.get("total",0) > 0 else "-",
                    f'{d5.get("avg_return",0):+.2f}%' if d5.get("total",0) > 0 else "-"])

        # Industry stats (shared helper)
        def _ind_stats(sigs, key, hold_key="day5"):
            st = {}
            for s in sigs:
                k = s.get(key, "") or "未知"
                ret = s.get(hold_key, {}).get("return_pct")
                if k not in st: st[k] = {"t": 0, "w": 0, "l": 0, "r": []}
                st[k]["t"] += 1
                if ret is not None:
                    st[k]["r"].append(ret)
                    if ret > 0: st[k]["w"] += 1
                    else: st[k]["l"] += 1
            return st

        def _format_ind_rows(sw1s, sigs, key, hold_key):
            rows = []
            st = _ind_stats(sigs, key, hold_key)
            for ind, v in sorted(st.items(), key=lambda x: x[1]["w"] - x[1]["l"], reverse=True):
                n = v["w"] - v["l"]
                wr = v["w"] / v["t"] if v["t"] > 0 else 0
                ar = sum(v["r"]) / len(v["r"]) if v["r"] else 0
                rows.append([ind, v["t"], v["w"], v["l"], n, round(wr * 100, 1), round(ar, 2)])
            return rows

        def _format_sw2_rows(sw1s, sigs, key, hold_key):
            sw1_to_sw2 = {}
            for s in sigs:
                s1, s2 = s.get("industry", "未知"), s.get(key, "未知")
                sw1_to_sw2.setdefault(s1, set()).add(s2)
            rows = []
            for sw1, _ in sorted(sw1s.items(), key=lambda x: x[1]["w"] - x[1]["l"], reverse=True):
                sub = [s for s in sigs if s.get("industry") == sw1]
                ss = _ind_stats(sub, key, hold_key)
                for sw2, st in sorted(ss.items(), key=lambda x: (x[1]["w"] / x[1]["t"] if x[1]["t"] > 0 else 0), reverse=True):
                    n = st["w"] - st["l"]
                    wr = st["w"] / st["t"] if st["t"] > 0 else 0
                    ar = sum(st["r"]) / len(st["r"]) if st["r"] else 0
                    rows.append([sw1, sw2, st["t"], st["w"], st["l"], n, round(wr * 100, 1), round(ar, 2)])
            return rows

        # SW1/SW2 - 5日收益
        sw1s_5d = _ind_stats(sigs, "industry", "day5")
        sw1_rows = _format_ind_rows(sw1s_5d, sigs, "industry", "day5")
        sw2_rows = _format_sw2_rows(sw1s_5d, sigs, "industry_sw2", "day5")

        # SW1/SW2 - 1日收益
        sw1s_1d = _ind_stats(sigs, "industry", "day1")
        sw1_d1_rows = _format_ind_rows(sw1s_1d, sigs, "industry", "day1")
        sw2_d1_rows = _format_sw2_rows(sw1s_1d, sigs, "industry_sw2", "day1")

        # Detail
        d_rows = []
        for s in sigs:
            d_rows.append([s.get("code",""), s.get("name",""), s.get("breakout_date",""),
                f'{s.get("breakout_close",0):.2f}', s.get("entry_date",""), f'{s.get("entry_open",0):.2f}',
                f'{s.get("day1",{}).get("return_pct",0):+.2f}%' if s.get("day1",{}).get("return_pct") is not None else "N/A",
                f'{s.get("day2",{}).get("return_pct",0):+.2f}%' if s.get("day2",{}).get("return_pct") is not None else "N/A",
                f'{s.get("day3",{}).get("return_pct",0):+.2f}%' if s.get("day3",{}).get("return_pct") is not None else "N/A",
                f'{s.get("day5",{}).get("return_pct",0):+.2f}%' if s.get("day5",{}).get("return_pct") is not None else "N/A"])

        count_text = f"**{label}** · 有信号: **{len(tds)}** 天 · 总信号: **{len(sigs)}** 条"
        yield (_render_progress_bar(1, 1, 100, "完成!"), summary_html, daily_rows,
               sw1_rows, sw1_d1_rows, sw2_rows, sw2_d1_rows, d_rows, count_text, "")

    v_bt_btn.click(
        fn=on_ma_backtest,
        inputs=[v_bt_mult, v_bt_days, v_bt_th, v_bt_surge, v_bt_start, v_bt_end, v_bt_mode],
        outputs=[v_bt_progress, v_bt_summary, v_bt_daily, v_bt_sw1, v_bt_sw1_d1,
                 v_bt_sw2, v_bt_sw2_d1, v_bt_detail, v_bt_count, v_bt_count],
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
