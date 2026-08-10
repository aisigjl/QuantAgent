"""
MACD 短线共振策略页面
--------------------
申万二级行业 + 个股 MACD 金叉共振回测。
"""

import threading
import time

import gradio as gr

from web.services.macd_strategy import run_macd_backtest
from web.pages.strategy import _render_progress_bar, _render_loading, _render_error_html
from web.components.styles import render_metric_cards


def build_macd_strategy_page(session_state: gr.State) -> None:
    """构建 MACD 短线共振策略页面"""

    gr.Markdown("## 📡 MACD 短线共振策略")
    gr.Markdown("*行业+个股MACD金叉共振 · 大盘过滤 · 分级止盈止损 · 移动止盈 · 仓位管理 · 交易成本*")

    # ---- 策略说明 ----
    with gr.Accordion("📖 策略说明", open=False):
        gr.Markdown("""
        ### 完整流程
        1. **卖出检查**（7级优先级）：-10%清仓 > -6%清仓 > -3%减半 > 移动止盈 > +10%止盈 > +5%减半 > 死叉
        2. **大盘过滤**：沪深300收盘 > MA20
        3. **行业筛选**：Sina行业MACD金叉+DIF>0，DIF取前5
        4. **个股筛选**：金叉+DIF>0+RSI<75+量能+非ST+高开<2%
        5. **排序**：站上MA20天数↓ > MACD柱强度↓
        6. **买入**：T+1开盘，单只≤20%，现金≥10%，佣金0.03%
        7. **约束**：最小持仓3天(止损除外)，冷却5天，卖出佣金0.13%

        ### 数据源
        沪深300+行业K线：Sina · 个股K线+行业成分股：stockdb本地
        """)

    # ---- 参数区 ----
    gr.Markdown("### ⚙️ 回测参数")

    with gr.Row():
        bt_start = gr.DateTime(label="起始日期", value="2026-07-01", include_time=False, type="string", scale=1)
        bt_end = gr.DateTime(label="结束日期", value="2026-07-31", include_time=False, type="string", scale=1)
        bt_scope = gr.Radio(
            ["所有A股", "剔除创业板、科创板、ST"],
            value="所有A股", label="股票范围", scale=1,
        )

    with gr.Row():
        bt_vol_mult = gr.Slider(0.5, 3.0, 1.0, step=0.1, label="量能确认倍数", scale=1,
                                info="当日量 ≥ N × MA20量")
        bt_sl = gr.Slider(-20, -3, -8, step=1, label="止损线(%)", scale=1)
        bt_tp = gr.Slider(3, 30, 10, step=1, label="止盈线(%)", scale=1)
        bt_max = gr.Slider(1, 10, 5, step=1, label="最大持仓数", scale=1)

    with gr.Row():
        run_btn = gr.Button("🚀 开始回测", variant="primary", scale=1)
        info_md = gr.Markdown("首次运行需构建行业指数（约2-5分钟），后续使用缓存。", scale=2)

    # ---- 进度 ----
    progress_html = gr.HTML(visible=True)

    # ---- 绩效卡片 ----
    metrics_html = gr.HTML(visible=True)

    # ---- 权益曲线 ----
    # equity_plot = gr.Plot(label="权益曲线")

    # ---- 交易明细 ----
    gr.Markdown("### 📋 交易明细")
    trades_table = gr.Dataframe(
        headers=["代码", "名称", "行业", "买入日", "买入价", "卖出日", "卖出价", "收益%", "持日", "出场原因"],
        datatype=["str", "str", "str", "str", "str", "str", "str", "str", "str", "str"],
        value=[], interactive=False, wrap=True,
    )

    # ---- 行业统计 ----
    gr.Markdown("### 🏭 行业统计")
    industry_table = gr.Dataframe(
        headers=["行业", "交易次数", "胜者", "败者", "胜率(%)", "均收益(%)"],
        datatype=["str", "number", "number", "number", "number", "number"],
        value=[], interactive=False, wrap=True,
    )

    trades_count = gr.Markdown("")

    # 停牌记录
    with gr.Accordion("⏸ 停牌记录", open=False):
        susp_table = gr.Dataframe(
            headers=["代码", "名称", "停牌日", "复牌日", "停牌天数"],
            datatype=["str", "str", "str", "str", "str"],
            value=[], interactive=False, wrap=True,
        )

    # ================================================================
    def on_run(start, end, scope, vol_m, sl, tp, max_p):
        """执行回测（generator）"""
        start_s = str(start)[:10] if start else ""
        end_s = str(end)[:10] if end else ""
        scope_key = "exclude_gem_star" if scope.startswith("剔除") else "all"
        label = f"{start_s} ~ {end_s}"

        yield (
            _render_loading(f"正在运行 MACD 共振策略回测：{label}..."),
            "", [], [], [], "",
        )

        ps = {"c": 0, "t": 5, "cur": "", "done": False, "res": None, "err": None}

        def cb(c, t, name=""):
            ps.update(c=c, t=t, cur=name)

        def run():
            try:
                ps["res"] = run_macd_backtest(
                    start_date=start_s, end_date=end_s,
                    stock_scope=scope_key,
                    vol_confirm_mult=float(vol_m),
                    stop_loss_pct=float(sl),
                    take_profit_pct=float(tp),
                    max_positions=int(max_p),
                    progress_cb=cb,
                )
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
            if c == lc:
                continue
            lc = c
            pct = c / ps["t"] * 100 if ps["t"] > 0 else 0
            yield (_render_progress_bar(c, ps["t"], pct, ps["cur"]),
                   "", [], [], [], "")
        t.join()

        if ps["err"]:
            yield (_render_error_html(ps["err"]), "", [], [], [], "")
            return

        r = ps["res"]
        if not r or r.get("error"):
            yield (_render_progress_bar(1, 1, 100, "完成!"),
                   f"❌ {r.get('error', '回测失败')}" if r else "❌ 回测返回空",
                   [], [], [], "")
            return

        s = r["summary"]
        trades = r["trades"]

        # 绩效卡片
        cards = [
            {"label": "总收益", "value": f"{s['total_return_pct']:+.2f}%",
             "class": "positive" if s['total_return_pct'] > 0 else "negative"},
            {"label": "年化收益", "value": f"{s['annual_return_pct']:+.2f}%",
             "class": "positive" if s['annual_return_pct'] > 0 else "negative"},
            {"label": "最大回撤", "value": f"{s['max_drawdown_pct']:.2f}%", "class": "negative"},
            {"label": "夏普比率", "value": f"{s['sharpe_ratio']:.2f}",
             "class": "positive" if s['sharpe_ratio'] > 1 else "neutral"},
            {"label": "胜率", "value": f"{s['win_rate_pct']:.1f}%",
             "class": "positive" if s['win_rate_pct'] > 50 else "neutral"},
            {"label": "交易次数", "value": str(s['total_trades']), "class": "neutral"},
            {"label": "均收益", "value": f"{s['avg_return_pct']:+.2f}%",
             "class": "positive" if s['avg_return_pct'] > 0 else "negative"},
            {"label": "均持日", "value": f"{s['avg_hold_days']:.1f}天", "class": "neutral"},
        ]
        metrics = render_metric_cards(cards)

        # 交易明细
        t_rows = []
        for t in trades:
            t_rows.append([
                t.get("code", ""), t.get("name", ""), t.get("industry", ""),
                t.get("buy_date", ""), f'{t.get("buy_price", 0):.2f}',
                t.get("sell_date", ""), f'{t.get("sell_price", 0):.2f}',
                f'{t.get("return_pct", 0):+.2f}%', str(t.get("hold_days", "")),
                t.get("exit_reason", ""),
            ])

        # 行业统计
        i_rows = []
        for ir in r.get("industry_rows", []):
            i_rows.append([
                ir["industry"], ir["trades"], ir["wins"], ir["losses"],
                ir["win_rate"], round(ir["avg_return"], 2),
            ])

        done_html = _render_progress_bar(1, 1, 100, "完成!")

        # 停牌记录
        susp_rows = []
        for s in r.get("suspensions", []):
            susp_rows.append([
                s.get("code", ""), s.get("name", ""),
                s.get("from_date", ""), s.get("to_date", ""),
                str(s.get("days", "")),
            ])

        count_text = (f"**{label}** · 总交易: **{len(trades)}** 笔 · "
                      f"胜率: **{s['win_rate_pct']:.1f}%** · "
                      f"总收益: **{s['total_return_pct']:+.2f}%** · "
                      f"停牌: **{len(susp_rows)}** 次")

        yield (done_html, metrics, t_rows, i_rows, susp_rows, count_text)

    run_btn.click(
        fn=on_run,
        inputs=[bt_start, bt_end, bt_scope, bt_vol_mult, bt_sl, bt_tp, bt_max],
        outputs=[progress_html, metrics_html, trades_table, industry_table, susp_table, trades_count],
    )
