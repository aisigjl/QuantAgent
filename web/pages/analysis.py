"""
分析仪表板 (Analysis Dashboard)
------------------------------
不走 LLM Agent，直接调用 Skill 管线生成交互式图表和交易信号。
快速、确定性强的可视化分析。
"""

from datetime import datetime, timedelta

import gradio as gr
import plotly.graph_objects as go

from skills.data_fetcher import fetch_historical_data, _is_a_share, _is_hk_stock
from skills.indicators import calculate_technical_indicators
from skills.analyzer import analyze_price_action, generate_trading_signal
from web.utils.adapters import extract_ohlc_data
from web.components.charts import (
    create_candlestick_chart,
    create_macd_chart,
    create_rsi_chart,
    create_bollinger_chart,
    create_signal_gauge,
)
from web.components.styles import render_metric_cards, render_signal_badge


INDICATOR_LABELS = {
    "bullish": "偏多", "bearish": "偏空", "neutral": "中性",
    "strong": "强趋势", "developing": "趋势形成中", "weak": "弱趋势",
    "high_volatility": "高波动", "normal_volatility": "正常波动", "low_volatility": "低波动",
    "high": "高波动", "normal": "正常波动", "low": "低波动",
    "overbought": "超买", "oversold": "超卖", "strong_bullish": "强烈偏多",
    "strong_bearish": "强烈偏空", "golden_cross": "金叉", "death_cross": "死叉",
    "positive": "正向", "negative": "负向", "none": "无",
    "accumulation": "资金累积", "distribution": "资金派发", "insufficient_data": "样本不足",
}


def indicator_label(value):
    return INDICATOR_LABELS.get(value, "暂无分类")


def display_price(value, ticker, currency=None):
    if not isinstance(value, (int, float)):
        return "暂无报价"
    symbol = ticker.strip().upper()
    if currency:
        unit = {"CNY": "元", "HKD": "港元", "USD": "美元"}.get(currency, str(currency))
    elif _is_a_share(symbol):
        unit = "元"
    elif _is_hk_stock(symbol):
        unit = "港元"
    elif symbol.isalpha() or symbol in {"BRK-B", "BRK-A"}:
        unit = "美元"
    else:
        unit = ""
    return f"{value:.2f}{unit}"


def build_analysis_page(session_state: gr.State) -> None:
    """构建分析仪表板页面"""

    gr.Markdown("## 📊 分析仪表板")

    # ---- 输入表单 ----
    with gr.Row():
        ticker_input = gr.Textbox(
            label="股票代码",
            placeholder="000008 / 600519.SS / 00700.HK",
            value="000008",
            scale=2,
        )
        start_date = gr.DateTime(
            label="起始日期",
            value=(datetime.now() - timedelta(days=180)).strftime("%Y-%m-%d"),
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
        interval_dd = gr.Dropdown(
            label="K线周期",
            choices=["1d", "1wk", "1mo", "1h"],
            value="1d",
            scale=1,
        )

    with gr.Row():
        run_btn = gr.Button("🚀 运行分析", variant="primary", scale=1)
        send_chat_btn = gr.Button("💬 发送到对话", variant="secondary", scale=1)

    error_msg = gr.Markdown("", visible=True)

    # ---- 指标卡片行 ----
    gr.Markdown("")
    metrics_html = gr.HTML(value='<div style="color:#999;text-align:center;padding:20px;">点击"运行分析"开始...</div>')

    # ---- 信号仪表盘 ----
    with gr.Row():
        with gr.Column(scale=1):
            signal_gauge = gr.Plot(label="交易信号")
        with gr.Column(scale=2):
            signal_details = gr.Markdown("")

    # ---- 图表区 ----
    gr.Markdown("### 📉 技术图表")

    candlestick_chart = gr.Plot(label="K线图 + 均线 + 成交量", value=_empty_plot())

    with gr.Row():
        macd_chart = gr.Plot(label="MACD", value=_empty_plot())
        rsi_chart = gr.Plot(label="RSI", value=_empty_plot())

    bollinger_chart = gr.Plot(label="布林带", value=_empty_plot())

    # ---- 价格行为摘要 ----
    with gr.Accordion("📋 价格行为详情", open=False):
        pa_summary = gr.Markdown("")

    with gr.Accordion("🧭 扩展指标矩阵", open=False):
        advanced_summary = gr.Markdown("")

    # ---- 缓存最新分析结果（供"发送到对话"使用） ----
    analysis_cache = gr.State({})

    # ================================================================
    # 事件处理
    # ================================================================

    def on_run_analysis(ticker: str, start: str, end: str, interval: str, session) -> tuple:
        """执行完整分析管线"""
        if not ticker or not ticker.strip():
            return (
                _empty_plot(), _empty_plot(), _empty_plot(), _empty_plot(),
                '<div style="color:#999;text-align:center;">请输入股票代码</div>',
                "", "❌ 请输入股票代码", {}, _empty_plot(), "", "", session,
            )

        ticker = ticker.strip().upper()
        # 日期格式化: DateTime 返回 "YYYY-MM-DD" 或 "YYYY-MM-DD HH:MM:SS"，统一取前10位
        start_d = str(start)[:10] if start else ""
        end_d = str(end)[:10] if end else ""

        # Step 1: 数据获取
        raw = fetch_historical_data(ticker, start_d, end_d, interval)
        if not raw["success"]:
            err = raw.get("error", "数据获取失败")
            return (
                _empty_plot(), _empty_plot(), _empty_plot(), _empty_plot(),
                f'<div style="color:red;">❌ {err}</div>',
                "", f"❌ {err}", {}, _empty_plot(), "", "", session,
            )
        if raw.get("_demo") or raw.get("metadata", {}).get("is_demo"):
            meta = raw.get("metadata", {})
            source_errors = meta.get("source_errors") or []
            err = raw.get("error") or meta.get("warning") or "真实金融数据源不可用"
            if source_errors:
                err += "\n\n**数据源失败详情**:\n" + "\n".join(f"- {item}" for item in source_errors)
            return (
                _empty_plot(), _empty_plot(), _empty_plot(), _empty_plot(),
                '<div class="demo-banner">⚠️ <b>未获取到真实行情数据，已停止分析</b><br>'
                '<small>请检查网络、代理或稍后重试；系统不会基于演示数据生成走势结论。</small></div>',
                "", f"❌ {err}", {}, _empty_plot(), "", "", session,
            )

        df = extract_ohlc_data(raw)

        # Step 2: 技术指标
        ind = calculate_technical_indicators(ticker, raw["data"])
        if not ind["success"]:
            return (
                _empty_plot(), _empty_plot(), _empty_plot(), _empty_plot(),
                f'<div style="color:red;">❌ 指标计算失败: {ind.get("error")}</div>',
                "", f"❌ {ind.get('error')}", {}, _empty_plot(), "", "", session,
            )

        # Step 3: 价格分析
        pa = analyze_price_action(ticker, raw["data"])
        if not pa["success"]:
            return (
                _empty_plot(), _empty_plot(), _empty_plot(), _empty_plot(),
                f'<div style="color:red;">❌ 价格分析失败: {pa.get("error")}</div>',
                "", f"❌ {pa.get('error')}", {}, _empty_plot(), "", "", session,
            )

        # Step 4: 交易信号
        ts = generate_trading_signal(ticker, {"indicators": ind, "price_action": pa})

        # ---- 生成指标卡片 ----
        meta = raw.get("metadata", {})
        rsi_data = ind.get("indicators", {}).get("rsi", {})
        all_indicators = ind.get("indicators", {})
        trend_data = pa.get("trend_analysis", {})
        sr_data = pa.get("support_resistance", {})
        macd_data = ind.get("indicators", {}).get("macd", {})
        adx_data = all_indicators.get("adx", {})
        atr_data = all_indicators.get("atr", {})
        stoch_data = all_indicators.get("stochastic", {})
        mfi_data = all_indicators.get("mfi", {})
        obv_data = all_indicators.get("obv", {})
        roc_data = all_indicators.get("roc", {})
        hv_data = all_indicators.get("volatility", {})

        # 涨跌幅
        change_pct = meta.get("change_pct", 0)
        change_class = "positive" if change_pct and change_pct > 0 else "negative" if change_pct and change_pct < 0 else "neutral"
        change_sign = "+" if change_pct and change_pct > 0 else ""

        # RSI
        rsi_val = rsi_data.get("rsi", "N/A")
        rsi_zone = rsi_data.get("zone", "")
        rsi_class = "negative" if rsi_zone == "overbought" else "positive" if rsi_zone == "oversold" else "neutral"

        # 趋势
        trend_label = trend_data.get("trend", "N/A")
        trend_labels = {"uptrend": "上升趋势 📈", "downtrend": "下降趋势 📉", "sideways": "横盘震荡 ↔️"}
        trend_display = trend_labels.get(trend_label, trend_label)
        trend_class = "positive" if trend_label == "uptrend" else "negative" if trend_label == "downtrend" else "neutral"

        # MACD
        cross = macd_data.get("cross_signal", "none")
        cross_labels = {"golden_cross": "金叉 🟢", "death_cross": "死叉 🔴", "none": "无"}
        cross_display = cross_labels.get(cross, str(cross))
        cross_class = "positive" if cross == "golden_cross" else "negative" if cross == "death_cross" else "neutral"

        # 当前价格
        current_price = sr_data.get("current_price", "N/A")
        price_display = display_price(current_price, ticker, meta.get("currency"))

        cards = [
            {"label": "区间涨跌幅", "value": f"{change_sign}{change_pct}%", "class": change_class},
            {"label": "当前价格", "value": price_display, "class": "neutral"},
            {"label": f"RSI(14)", "value": f"{rsi_val:.1f}" if isinstance(rsi_val, (int, float)) else str(rsi_val), "class": rsi_class},
            {"label": "趋势", "value": trend_display, "class": trend_class},
            {"label": "MACD", "value": cross_display, "class": cross_class},
            {"label": "ADX强度", "value": f"{adx_data.get('adx', 0):.1f}" if isinstance(adx_data.get("adx"), (int, float)) else "N/A", "class": "positive" if adx_data.get("direction") == "bullish" else "negative" if adx_data.get("direction") == "bearish" else "neutral"},
            {"label": "ATR波动", "value": f"{atr_data.get('atr_pct', 0):.2f}%" if isinstance(atr_data.get("atr_pct"), (int, float)) else "N/A", "class": "negative" if atr_data.get("regime") == "high_volatility" else "positive" if atr_data.get("regime") == "low_volatility" else "neutral"},
            {"label": "MFI资金流", "value": f"{mfi_data.get('mfi', 0):.1f}" if isinstance(mfi_data.get("mfi"), (int, float)) else "N/A", "class": "negative" if mfi_data.get("zone") == "overbought" else "positive" if mfi_data.get("zone") == "oversold" else "neutral"},
            {"label": "OBV量价", "value": indicator_label(obv_data.get("trend")), "class": "positive" if obv_data.get("trend") == "accumulation" else "negative" if obv_data.get("trend") == "distribution" else "neutral"},
        ]
        metrics = render_metric_cards(cards)

        source_name = meta.get("source_name") or meta.get("source") or "未知数据源"
        source_url = meta.get("source_url")
        source_note = (
            '<div class="source-banner">'
            f'真实行情数据源: <b>{source_name}</b>'
            f'{f" · <span>{source_url}</span>" if source_url else ""}'
            '</div>'
        )
        metrics = source_note + metrics

        # 演示数据提示
        demo_banner = ""
        if raw.get("_demo"):
            demo_banner = (
                '<div class="demo-banner">'
                '⚠️ <b>当前显示的是演示数据</b> — 系统无法连接金融数据 API。<br>'
                '<small>数据源恢复后可重新运行分析以取得真实行情。</small>'
                '</div>'
            )
        metrics = demo_banner + metrics

        # ---- 信号仪表盘 ----
        signal = ts.get("signal", "HOLD")
        coverage = float(df.reindex(columns=["open", "high", "low", "close", "volume"]).notna().mean().mean())
        gauge = create_signal_gauge(signal, coverage)

        # ---- 信号详情 ----
        reasons = ts.get("reasons", [])
        warnings = ts.get("warnings", [])
        signal_html = render_signal_badge(signal)
        details = f"### {signal_html} · 行情字段完整度 {coverage:.0%}\n\n"
        details += "#### ✅ 决策理由\n"
        for r in reasons:
            details += f"- {r}\n"
        if warnings:
            details += "\n#### ⚠️ 风险提示\n"
            for w in warnings:
                details += f"- {w}\n"

        # ---- 图表 ----
        candle_fig = create_candlestick_chart(df, ticker=ticker)
        macd_fig = create_macd_chart(df)
        rsi_fig = create_rsi_chart(df)
        bb_fig = create_bollinger_chart(df)

        # ---- 价格行为摘要 ----
        currency = meta.get("currency")
        pa_text = f"**趋势**: {trend_data.get('description', 'N/A')}\n\n"
        pa_text += f"**支撑位**: {', '.join(display_price(s, ticker, currency) for s in sr_data.get('support_levels', [])[:3])}\n\n"
        pa_text += f"**阻力位**: {', '.join(display_price(r, ticker, currency) for r in sr_data.get('resistance_levels', [])[:3])}\n\n"
        patterns = pa.get("pattern_analysis", {}).get("recent_patterns", [])
        pa_text += f"**近期形态**: {', '.join(patterns) if patterns else '无明显特殊形态'}\n\n"
        pa_text += f"**最近支撑**: {display_price(sr_data.get('nearest_support'), ticker, currency)} (距离 {sr_data.get('dist_to_support_pct', 'N/A')}%)\n\n"
        pa_text += f"**最近阻力**: {display_price(sr_data.get('nearest_resistance'), ticker, currency)} (距离 {sr_data.get('dist_to_resistance_pct', 'N/A')}%)\n\n"

        adv_text = "#### 趋势强度与波动\n"
        adv_text += f"- **ADX**: {adx_data.get('adx', 'N/A')}，方向 {indicator_label(adx_data.get('direction', 'N/A'))}，强度 {indicator_label(adx_data.get('strength', 'N/A'))}\n"
        adv_text += f"- **ATR**: {atr_data.get('atr', 'N/A')}，占价格 `{atr_data.get('atr_pct', 'N/A')}%`，波动状态 {indicator_label(atr_data.get('regime', 'N/A'))}\n"
        adv_text += f"- **20日年化波动率**: {hv_data.get('historical_volatility_pct', 'N/A')}%，状态 {indicator_label(hv_data.get('regime', 'N/A'))}\n\n"
        adv_text += "#### 动量与摆动\n"
        adv_text += f"- **KDJ/Stochastic**: K={stoch_data.get('k', 'N/A')}，D={stoch_data.get('d', 'N/A')}，J={stoch_data.get('j', 'N/A')}，区域 {indicator_label(stoch_data.get('zone', 'N/A'))}，交叉 {indicator_label(stoch_data.get('cross_signal', 'N/A'))}\n"
        adv_text += f"- **ROC**: {roc_data.get('roc', 'N/A')}%，动量 {indicator_label(roc_data.get('momentum', 'N/A'))}\n"
        adv_text += f"- **CCI**: {all_indicators.get('cci', {}).get('cci', 'N/A')}，区域 {indicator_label(all_indicators.get('cci', {}).get('zone'))}\n\n"
        adv_text += "#### 量价与资金流\n"
        adv_text += f"- **MFI**: {mfi_data.get('mfi', 'N/A')}，区域 {indicator_label(mfi_data.get('zone', 'N/A'))}\n"
        adv_text += f"- **OBV**: {obv_data.get('obv', 'N/A')}，MA20={obv_data.get('obv_ma20', 'N/A')}，趋势 {indicator_label(obv_data.get('trend', 'N/A'))}\n"
        adv_text += f"- **Williams %R**: {all_indicators.get('williams_r', {}).get('williams_r', 'N/A')}，区域 {indicator_label(all_indicators.get('williams_r', {}).get('zone'))}\n"

        # 缓存分析结果
        cache = {
            "ticker": ticker,
            "raw_data": raw,
            "indicators": ind,
            "price_action": pa,
            "trading_signal": ts,
        }
        if session is not None:
            session.current_analysis = cache

        return (
            candle_fig, macd_fig, rsi_fig, bb_fig,
            metrics, details, "", cache, gauge, pa_text, adv_text, session,
        )

    run_btn.click(
        on_run_analysis,
        inputs=[ticker_input, start_date, end_date, interval_dd, session_state],
        outputs=[
            candlestick_chart, macd_chart, rsi_chart, bollinger_chart,
            metrics_html, signal_details, error_msg, analysis_cache, signal_gauge, pa_summary, advanced_summary, session_state,
        ],
    )

    def on_send_to_chat(cache: dict, session) -> tuple:
        """将分析摘要发送到聊天页"""
        if not cache or not cache.get("ticker"):
            return cache, "❌ 请先运行分析"

        ticker = cache.get("ticker", "")
        ts = cache.get("trading_signal", {})
        pa = cache.get("price_action", {})
        ind = cache.get("indicators", {})
        raw = cache.get("raw_data", {})

        signal = ts.get("signal", "HOLD")
        meta = raw.get("metadata", {})

        # 构建给 LLM 的上下文消息
        context_msg = (
            f"我刚对 **{ticker}** 进行了技术分析，以下是关键数据摘要：\n\n"
            f"📊 **数据概览**: {meta.get('row_count', '?')} 根K线，"
            f"区间 {meta.get('date_start', '?')} ~ {meta.get('date_end', '?')}，"
            f"涨跌幅 {meta.get('change_pct', 'N/A')}%\n\n"
            f"📈 **技术指标**: {ind.get('summary', 'N/A')}\n\n"
            f"📉 **价格行为**: {pa.get('summary', 'N/A')}\n\n"
            f"🎯 **交易信号**: **{signal}**\n\n"
            f"请基于这些数据，用通俗易懂的中文给我一个全面的分析解读和操作建议，包括风险提示。"
        )

        # 生成通知消息（用户可复制到聊天页）
        notification = (
            f"✅ **分析摘要已生成** — 请切换到 💬 智能对话 标签页，粘贴以下内容：\n\n"
            f"---\n{context_msg}\n---"
        )

        return cache, notification

    send_chat_btn.click(
        on_send_to_chat,
        inputs=[analysis_cache, session_state],
        outputs=[analysis_cache, error_msg],
    )


def _empty_plot() -> go.Figure:
    """空图表占位符"""
    fig = go.Figure()
    fig.add_annotation(
        x=0.5, y=0.5,
        text="点击「运行分析」加载图表",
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
