"""
Plotly 图表工厂 (Chart Factory)
-------------------------------
所有可视化图表均由此模块生成，返回 plotly.graph_objects.Figure 对象。
Gradio 通过 gr.Plot 直接渲染这些 Figure。

图表列表:
  - create_candlestick_chart()   K线图 + MA 叠加 + 成交量副图
  - create_macd_chart()          MACD 柱状图 (DIF/DEA/Bar)
  - create_rsi_chart()           RSI 线 + 超买超卖区间
  - create_bollinger_chart()     布林带 (价格 + 上中下轨)
  - create_equity_curve_chart()  权益曲线 + 回撤 (双 Y 轴)
  - create_signal_gauge()        交易信号仪表盘
"""

import pandas as pd
import numpy as np
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from web.components.styles import PALETTE


# ============================================================
# 图表颜色与工作台主题对齐
# ============================================================

COLORS = {
    "up": PALETTE["gain"],
    "down": PALETTE["loss"],
    "neutral": PALETTE["warning"],
    "ma5": "#4078A2",
    "ma10": "#765DA0",
    "ma20": "#647072",
    "ma50": "#A0782E",
    "ma200": "#846251",
    "volume_up": "rgba(40,99,71,0.34)",
    "volume_down": "rgba(161,62,59,0.30)",
    "dif": "#4078A2",
    "dea": "#A0782E",
    "bar_up": "rgba(40,99,71,0.62)",
    "bar_down": "rgba(161,62,59,0.59)",
    "rsi_line": "#765DA0",
    "overbought": "rgba(161,62,59,0.08)",
    "oversold": "rgba(40,99,71,0.08)",
    "bb_upper": "rgba(161,62,59,0.65)",
    "bb_mid": "rgba(100,112,114,0.75)",
    "bb_lower": "rgba(40,99,71,0.65)",
    "equity": PALETTE["gain"],
    "drawdown": "rgba(161,62,59,0.25)",
    "buy_green": PALETTE["gain"],
    "sell_red": PALETTE["loss"],
    "hold_yellow": PALETTE["warning"],
    "grid": PALETTE["line"],
    "bg_plot": PALETTE["surface"],
    "bg_paper": PALETTE["surface"],
    "text_primary": PALETTE["ink"],
    "text_secondary": PALETTE["muted"],
    "text_muted": PALETTE["muted"],
}

CHART_LAYOUT = dict(
    template="plotly_white",
    paper_bgcolor=COLORS["bg_paper"],
    plot_bgcolor=COLORS["bg_plot"],
    font=dict(color=COLORS["text_secondary"], size=11),
    title=dict(font=dict(color=COLORS["text_primary"], size=13), x=0.01),
    hovermode="x unified",
)

CHART_HEIGHT = 500
SUBCHART_HEIGHT = 280


# ============================================================
# K 线图 + MA + 成交量
# ============================================================

def create_candlestick_chart(
    df: pd.DataFrame,
    ma_periods: list[int] = None,
    ticker: str = "",
    height: int = CHART_HEIGHT,
) -> go.Figure:
    """
    K 线图 + MA 叠加线 + 成交量副图。

    Args:
        df:          包含 date, open, high, low, close, volume 列的 DataFrame
        ma_periods:  需要显示的 MA 周期列表，默认 [5, 10, 20, 50]
        ticker:      股票代码（图表标题）
        height:      图表总高度
    """
    if ma_periods is None:
        ma_periods = [5, 10, 20, 50]

    if df.empty:
        return _empty_figure("无数据可显示")

    # 使用 make_subplots 创建双行布局
    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.7, 0.3],
        subplot_titles=None,
    )

    # ---- K 线 ----
    fig.add_trace(
        go.Candlestick(
            x=df["date"],
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            name="K线",
            increasing_line_color=COLORS["up"],
            decreasing_line_color=COLORS["down"],
            showlegend=True,
        ),
        row=1, col=1,
    )

    # ---- MA 线 ----
    close_vals = df["close"].values
    ma_colors = {5: COLORS["ma5"], 10: COLORS["ma10"], 20: COLORS["ma20"], 50: COLORS["ma50"], 200: COLORS["ma200"]}

    for p in ma_periods:
        if len(close_vals) < p:
            continue
        ma_vals = pd.Series(close_vals).rolling(window=p).mean().round(2).values
        color = ma_colors.get(p, "#888888")
        fig.add_trace(
            go.Scatter(
                x=df["date"],
                y=ma_vals,
                name=f"MA{p}",
                line=dict(color=color, width=1.2),
                showlegend=True,
            ),
            row=1, col=1,
        )

    # ---- 成交量柱 ----
    if "volume" in df.columns:
        vol_colors = [
            COLORS["volume_up"] if df["close"].iloc[i] >= df["open"].iloc[i]
            else COLORS["volume_down"]
            for i in range(len(df))
        ]
        fig.add_trace(
            go.Bar(
                x=df["date"],
                y=df["volume"],
                name="成交量",
                marker_color=vol_colors,
                showlegend=True,
            ),
            row=2, col=1,
        )

    # ---- 布局 ----
    title = ticker if ticker else ""
    fig.update_layout(
        **CHART_LAYOUT,
        height=height,
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    fig.update_layout(title=dict(text=title, font=dict(size=14, color=COLORS["text_primary"]), x=0.01))
    fig.update_xaxes(gridcolor=COLORS["grid"], showgrid=True, row=1, col=1)
    fig.update_xaxes(gridcolor=COLORS["grid"], showgrid=True, row=2, col=1)
    fig.update_yaxes(title_text="Price", gridcolor=COLORS["grid"], row=1, col=1)
    fig.update_yaxes(title_text="Vol", gridcolor=COLORS["grid"], row=2, col=1)

    return fig


# ============================================================
# MACD 图表
# ============================================================

def create_macd_chart(
    df: pd.DataFrame,
    height: int = SUBCHART_HEIGHT,
) -> go.Figure:
    """
    MACD 指标图：DIF 线、DEA 线、柱状图。

    Args:
        df: 包含 close 列的 DataFrame (含 date 列则用做 X 轴)
    """
    if df.empty or "close" not in df.columns:
        return _empty_figure("无数据可显示")

    # 计算 MACD
    from web.utils.adapters import compute_macd_series
    macd = compute_macd_series(df)
    dif = macd["dif"]
    dea = macd["dea"]
    bar = macd["bar"]
    dates = df["date"] if "date" in df.columns else list(range(len(df)))

    # 柱状图颜色分离
    bar_colors = [COLORS["bar_up"] if v >= 0 else COLORS["bar_down"] for v in bar]

    fig = make_subplots(rows=1, cols=1)

    # 柱状图
    fig.add_trace(
        go.Bar(
            x=dates, y=bar,
            name="MACD 柱",
            marker_color=bar_colors,
            showlegend=True,
        )
    )

    # DIF 线
    fig.add_trace(
        go.Scatter(
            x=dates, y=dif,
            name="DIF",
            line=dict(color=COLORS["dif"], width=1.5),
            showlegend=True,
        )
    )

    # DEA 线
    fig.add_trace(
        go.Scatter(
            x=dates, y=dea,
            name="DEA",
            line=dict(color=COLORS["dea"], width=1.5),
            showlegend=True,
        )
    )

    # 零线
    fig.add_hline(y=0, line_dash="dash", line_color="gray", opacity=0.5)

    fig.update_layout(
        **CHART_LAYOUT,
        height=height,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    fig.update_xaxes(gridcolor=COLORS["grid"])
    fig.update_yaxes(gridcolor=COLORS["grid"])

    return fig


# ============================================================
# RSI 图表
# ============================================================

def create_rsi_chart(
    df: pd.DataFrame,
    period: int = 14,
    height: int = SUBCHART_HEIGHT,
) -> go.Figure:
    """
    RSI 指标图：RSI 线 + 超买/超卖区间着色。

    Args:
        df:      包含 close 列的 DataFrame
        period:  RSI 计算周期
    """
    if df.empty or "close" not in df.columns:
        return _empty_figure("无数据可显示")

    from web.utils.adapters import compute_rsi_series
    rsi_vals = compute_rsi_series(df, period)
    dates = df["date"] if "date" in df.columns else list(range(len(df)))

    fig = go.Figure()

    # 超买区间着色 (RSI > 70)
    fig.add_trace(
        go.Scatter(
            x=dates, y=[70] * len(dates),
            fill=None,
            mode="lines",
            line=dict(color=COLORS["down"], width=1, dash="dash"),
            name="超买线 (70)",
            showlegend=True,
        )
    )

    # 超卖区间着色 (RSI < 30)
    fig.add_trace(
        go.Scatter(
            x=dates, y=[30] * len(dates),
            fill=None,
            mode="lines",
            line=dict(color=COLORS["up"], width=1, dash="dash"),
            name="超卖线 (30)",
            showlegend=True,
        )
    )

    # 超买区域着色
    fig.add_trace(
        go.Scatter(
            x=list(dates) + list(dates)[::-1],
            y=[70] * len(dates) + [100] * len(dates),
            fill="toself",
            fillcolor=COLORS["overbought"],
            line=dict(color="rgba(0,0,0,0)"),
            name="超买区",
            showlegend=True,
            hoverinfo="skip",
        )
    )

    # 超卖区域着色
    fig.add_trace(
        go.Scatter(
            x=list(dates) + list(dates)[::-1],
            y=[30] * len(dates) + [0] * len(dates),
            fill="toself",
            fillcolor=COLORS["oversold"],
            line=dict(color="rgba(0,0,0,0)"),
            name="超卖区",
            showlegend=True,
            hoverinfo="skip",
        )
    )

    # RSI 线
    fig.add_trace(
        go.Scatter(
            x=dates, y=rsi_vals,
            name=f"RSI({period})",
            line=dict(color=COLORS["rsi_line"], width=1.8),
            showlegend=True,
        )
    )

    # 中轴线
    fig.add_hline(y=50, line_dash="dot", line_color="gray", opacity=0.4)

    fig.update_layout(
        **CHART_LAYOUT,
        height=height,
        yaxis=dict(range=[0, 100], tickvals=[0, 30, 50, 70, 100]),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    fig.update_xaxes(gridcolor=COLORS["grid"])
    fig.update_yaxes(gridcolor=COLORS["grid"])

    return fig


# ============================================================
# 布林带图表
# ============================================================

def create_bollinger_chart(
    df: pd.DataFrame,
    period: int = 20,
    std_multiplier: float = 2.0,
    height: int = 400,
) -> go.Figure:
    """
    布林带图：价格线 + 上轨/中轨/下轨 + 带状填充。

    Args:
        df:              包含 close 列的 DataFrame
        period:          布林带周期
        std_multiplier:  标准差倍数
    """
    if df.empty or "close" not in df.columns:
        return _empty_figure("无数据可显示")

    from web.utils.adapters import compute_bollinger_series
    bb = compute_bollinger_series(df, period, std_multiplier)
    dates = df["date"] if "date" in df.columns else list(range(len(df)))

    fig = go.Figure()

    # 上轨
    fig.add_trace(
        go.Scatter(
            x=dates, y=bb["upper"],
            name="上轨",
            line=dict(color=COLORS["bb_upper"], width=1.2, dash="dash"),
            showlegend=True,
        )
    )

    # 中轨
    fig.add_trace(
        go.Scatter(
            x=dates, y=bb["mid"],
            name="中轨 (MA20)",
            line=dict(color=COLORS["bb_mid"], width=1.5),
            showlegend=True,
        )
    )

    # 下轨
    fig.add_trace(
        go.Scatter(
            x=dates, y=bb["lower"],
            name="下轨",
            line=dict(color=COLORS["bb_lower"], width=1.2, dash="dash"),
            fill="tonexty",
            fillcolor=COLORS["bb_lower"].replace("0.30)", "0.06)"),
            showlegend=True,
        )
    )

    # 价格线
    fig.add_trace(
        go.Scatter(
            x=dates, y=df["close"],
            name="收盘价",
            line=dict(color=COLORS["text_primary"], width=1.8),
            showlegend=True,
        )
    )

    fig.update_layout(
        **CHART_LAYOUT,
        height=height,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    fig.update_xaxes(gridcolor=COLORS["grid"])
    fig.update_yaxes(gridcolor=COLORS["grid"], title_text="Price")

    return fig


# ============================================================
# 权益曲线 + 回撤
# ============================================================

def create_equity_curve_chart(
    result,
    height: int = 450,
) -> go.Figure:
    """
    权益曲线 + 回撤面积图（双 Y 轴）。

    Args:
        result: BacktestResult 对象
    """
    from web.utils.adapters import convert_backtest_to_plot_data
    data = convert_backtest_to_plot_data(result)

    if not data["dates"]:
        return _empty_figure("无交易记录")

    dates = data["dates"]
    equity = data["equity_values"]
    drawdowns = data["drawdowns"]

    initial_capital = result.initial_capital if hasattr(result, "initial_capital") else equity[0] if equity else 100000

    fig = make_subplots(specs=[[{"secondary_y": True}]])

    # 权益曲线
    fig.add_trace(
        go.Scatter(
            x=dates, y=equity,
            name="权益曲线",
            line=dict(color=COLORS["equity"], width=2),
            fill="tozeroy",
            fillcolor="rgba(30,136,229,0.05)",
        ),
        secondary_y=False,
    )

    # 初始资金参考线
    fig.add_hline(
        y=initial_capital,
        line_dash="dash",
        line_color="gray",
        opacity=0.6,
        annotation_text="初始资金",
    )

    # 回撤面积
    fig.add_trace(
        go.Scatter(
            x=dates, y=drawdowns,
            name="回撤 (%)",
            line=dict(color="rgba(239,83,80,0.4)", width=1),
            fill="tozeroy",
            fillcolor=COLORS["drawdown"],
        ),
        secondary_y=True,
    )

    # 标注最大回撤
    if drawdowns:
        min_dd_idx = np.argmin(drawdowns)
        fig.add_annotation(
            x=dates[min_dd_idx],
            y=drawdowns[min_dd_idx],
            text=f"最大回撤: {drawdowns[min_dd_idx]:.1f}%",
            showarrow=True,
            arrowhead=1,
            arrowsize=1,
            arrowcolor="red",
            font=dict(color="red", size=11),
            yshift=-15,
        )

    ticker = result.ticker if hasattr(result, "ticker") else ""
    title = result.ticker if hasattr(result, "ticker") else ""

    fig.update_layout(
        **CHART_LAYOUT,
        height=height,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    fig.update_layout(title=dict(text=title, font=dict(size=14, color=COLORS["text_primary"]), x=0.01))
    fig.update_xaxes(gridcolor=COLORS["grid"])
    fig.update_yaxes(title_text="Equity ($)", gridcolor=COLORS["grid"], secondary_y=False)
    fig.update_yaxes(title_text="DD (%)", gridcolor=COLORS["grid"], secondary_y=True, showgrid=False)

    return fig


# ============================================================
# 交易信号仪表盘
# ============================================================

def create_signal_gauge(
    signal: str,
    coverage: float,
    height: int = 250,
) -> go.Figure:
    """
    半圆形仪表盘显示交易信号与行情字段完整度。

    Args:
        signal:      "BUY" / "SELL" / "HOLD"
        coverage:  0.0 ~ 1.0
    """
    signal_map = {
        "BUY": ("买入", COLORS["buy_green"]),
        "SELL": ("卖出", COLORS["sell_red"]),
        "HOLD": ("持有", COLORS["hold_yellow"]),
    }
    label, color = signal_map.get(signal, (signal, "#888888"))

    conf_pct = coverage * 100

    fig = go.Figure()

    fig.add_trace(
        go.Indicator(
            mode="gauge+number",
            value=conf_pct,
            number=dict(
                suffix="%",
                font=dict(size=32, color=color),
            ),
            title=dict(
                text=f"<b>{label} · 行情字段完整度</b>",
                font=dict(size=22, color=color),
            ),
            gauge=dict(
                shape="angular",
                axis=dict(
                    range=[0, 100],
                    tickvals=[0, 25, 50, 75, 100],
                    tickfont=dict(size=10),
                ),
                bar=dict(color=color, thickness=0.25),
                bgcolor=COLORS["bg_plot"],
                borderwidth=1,
                bordercolor=COLORS["grid"],
                steps=[
                    dict(range=[0, 33], color="rgba(239,83,80,0.15)"),
                    dict(range=[33, 66], color="rgba(251,140,0,0.15)"),
                    dict(range=[66, 100], color="rgba(38,166,154,0.15)"),
                ],
                threshold=dict(
                    line=dict(color=color, width=3),
                    thickness=0.25,
                    value=conf_pct,
                ),
            ),
        )
    )

    fig.update_layout(
        **CHART_LAYOUT,
        height=height,
        margin=dict(l=20, r=20, t=60, b=20),
    )

    return fig


# ============================================================
# 辅助
# ============================================================

def _empty_figure(message: str = "无数据", height: int = 200) -> go.Figure:
    """生成空图表占位符"""
    fig = go.Figure()
    fig.add_annotation(
        x=0.5, y=0.5,
        text=message,
        showarrow=False,
        font=dict(size=14, color=COLORS["text_muted"]),
        xref="paper", yref="paper",
    )
    fig.update_layout(
        **CHART_LAYOUT,
        height=height,
        xaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        yaxis=dict(showgrid=False, zeroline=False, showticklabels=False),
        margin=dict(l=10, r=10, t=10, b=10),
    )
    return fig
