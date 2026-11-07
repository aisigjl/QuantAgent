"""
今日智能盘面概览 (Intelligent Market Overview) v2 — 自主市场分析
------------------------------------------------
页面加载时自动获取市场数据（指数、板块、热股、新闻）并进行 LLM 分析。
结果缓存到 data/market_cache.json，TTL 30 分钟。
"""

import traceback
from datetime import datetime

import gradio as gr

from web.services.market_service import get_cached_market_analysis
from web.components.recent_news import load_recent_news, refresh_recent_news, finance_sites


def build_dashboard_page(session_state: gr.State):
    """
    构建今日智能盘面概览页面。
    返回 (on_page_load, outputs) 供 app.py 绑定 demo.load() 事件。
    outputs = [status_msg, metrics_html, market_summary, index_commentary,
               stocks_table, hot_stocks_md, risk_warnings_md,
               news_md, update_time_display]
    """

    gr.Markdown("## 今日智能盘面概览")

    # ---- 操作栏 ----
    with gr.Row(elem_classes=["dashboard-toolbar"]):
        refresh_btn = gr.Button("更新行情与解读", variant="primary", scale=1)
        update_time_display = gr.Markdown("正在获取市场数据…", visible=True, elem_id="dashboard-update-time")

    status_msg = gr.Markdown("", visible=False)

    # ---- 大盘指数卡片 ----
    metrics_html = gr.HTML(
        value='<div class="metrics-row">'
        '<div class="metric-card"><div class="metric-label">加载中...</div></div>'
        '</div>'
    )

    # ---- AI 盘面总览 ----
    gr.Markdown("### 盘面总览")
    market_summary = gr.Markdown("")

    # ---- 今日市场解读 ----
    gr.Markdown("### 今日市场解读")
    index_commentary = gr.Markdown("")

    # ---- 关注列表行情表 ----
    gr.Markdown("### 关注列表行情")
    stocks_table = gr.Dataframe(
        headers=["股票", "代码", "行业", "现价", "涨跌幅(%)", "成交额(亿)"],
        datatype=["str", "str", "str", "str", "str", "str"],
        value=[],
        interactive=False,
        wrap=True,
    )

    # ---- 活跃个股观察 ----
    gr.Markdown("### 活跃个股观察")
    hot_stocks_md = gr.Markdown("")

    # ---- 风险警示 ----
    gr.Markdown("### 风险警示")
    risk_warnings_md = gr.Markdown("")

    # News hydration is independent of market-data / LLM work and its 30-minute cache.
    gr.Markdown("### 近日要闻")
    news_md = gr.HTML(value=load_recent_news, elem_id="dashboard-recent-news")
    news_signature = gr.State("")
    gr.Timer(30).tick(refresh_recent_news, inputs=[news_signature],
                      outputs=[news_md, news_signature], queue=False, show_progress="hidden")
    gr.Markdown("### 常用财经网站")
    gr.HTML(finance_sites())

    # ================================================================
    # 回调函数
    # ================================================================

    def on_page_load() -> tuple:
        """页面初始加载：从缓存获取分析结果"""
        return _load_and_render(force_refresh=False)

    def on_refresh() -> tuple:
        """强制刷新：跳过缓存重新获取数据"""
        return _load_and_render(force_refresh=True)

    def _load_and_render(force_refresh: bool = False) -> tuple:
        """核心渲染逻辑：获取数据 → 渲染所有组件"""
        try:
            analysis = get_cached_market_analysis(force_refresh=force_refresh, cache_only=not force_refresh)
        except Exception as e:
            traceback.print_exc()
            return _render_error(str(e))

        market_data = analysis.get("market_data", {})
        ai = analysis.get("ai_analysis", {})
        is_cached = analysis.get("is_cached", False)
        cached_at = analysis.get("cached_at", "")

        # A single timestamp is enough; reserve the separate status for errors.
        status = gr.update(value="", visible=False)

        # 指数卡片
        cards_html = _render_index_cards(market_data.get("indices", []))

        # AI 分析各字段
        summary = ai.get("market_summary", "暂无分析数据")
        commentary = ai.get("index_commentary", "暂无分析数据")
        sector_analysis_text = ai.get("sector_analysis", "")

        # 个股行情表
        stocks_data = _render_stocks_table(market_data)

        # 活跃个股观察
        hot_stocks_text = _render_hot_stocks(ai.get("hot_stock_recommendations", []))

        # 风险警示
        risk_text = _render_risk_warnings(ai.get("risk_warnings", []))

        # Never overwrite independently hydrated news with an old market snapshot.
        news_text = gr.skip()

        # 更新时间
        update_time = f"更新时间：{_format_time(cached_at)}" + ("（缓存）" if is_cached else "")
        if not cached_at:
            update_time = "尚未生成解读"
        elif analysis.get("is_stale"):
            update_time += " · 可手动更新"

        return (
            status,          # status_msg
            cards_html,      # metrics_html
            summary,         # market_summary
            f"#### 指数当日走势\n\n{commentary}\n\n"
            f"#### 关注列表板块表现\n\n{sector_analysis_text}",  # index_commentary
            stocks_data,     # stocks_table
            hot_stocks_text, # hot_stocks_md
            risk_text,       # risk_warnings_md
            news_text,       # news_md
            update_time,     # update_time_display
        )

    def _render_error(error_msg: str) -> tuple:
        """渲染错误降级状态"""
        cards_html = (
            '<div class="metrics-row">'
            '<div class="metric-card">'
            '<div class="metric-label">数据暂不可用</div>'
            '<div class="metric-value neutral">--</div>'
            '</div>'
            '</div>'
        )
        error_md = f"数据获取失败: {error_msg}\n\n请检查网络连接后点击「刷新数据」重试。"
        return (
            gr.update(value="数据暂不可用，请点击刷新重试", visible=True),
            cards_html,
            error_md,
            error_md,
            [],   # stocks_table
            "",   # hot_stocks_md
            "",   # risk_warnings_md
            gr.skip(),   # Preserve news even if market data is unavailable.
            "",   # update_time_display
        )

    # ---- 事件绑定 ----
    refresh_btn.click(
        on_refresh,
        inputs=[],
        outputs=[
            status_msg, metrics_html, market_summary, index_commentary,
            stocks_table, hot_stocks_md, risk_warnings_md,
            news_md, update_time_display,
        ],
    )

    # 返回回调函数和输出组件供 app.py 使用
    outputs = [
        status_msg, metrics_html, market_summary, index_commentary,
        stocks_table, hot_stocks_md, risk_warnings_md,
        news_md, update_time_display,
    ]
    return on_page_load, outputs


# ================================================================
# 渲染辅助函数
# ================================================================

def _render_index_cards(indices: list[dict]) -> str:
    """渲染 4 个大盘指数卡片"""
    if not indices:
        return (
            '<div class="metrics-row">'
            '<div class="metric-card"><div class="metric-label">暂无指数数据</div></div>'
            '</div>'
        )

    cards = []
    for idx in indices:
        name = idx.get("name", "?")
        price = idx.get("price", 0)
        change_pct = idx.get("change_pct", 0)
        change_amount = idx.get("change_amount", 0)

        change_class = "positive" if change_pct > 0 else "negative" if change_pct < 0 else "neutral"
        sign = "+" if change_pct > 0 else ""
        delta = f"{sign}{change_pct:.2f}%"

        cards.append({
            "label": name,
            "value": f"{price:.2f}" if price else "--",
            "class": change_class,
            "delta": delta,
        })

    from web.components.styles import render_metric_cards
    return render_metric_cards(cards)


def _render_stocks_table(market_data: dict) -> list:
    """渲染热门个股行情表"""
    hot_stocks = market_data.get("hot_stocks", [])
    rows = []
    for hs in hot_stocks:
        change = hs.get("change_pct", 0)
        sign = "+" if change > 0 else ""
        amount_yi = hs.get("amount", 0) / 1e8 if hs.get("amount", 0) else 0
        rows.append([
            hs.get("name", ""),
            hs.get("code", ""),
            hs.get("sector", ""),
            f"{hs.get('price', 0):.2f}",
            f"{sign}{change:.2f}%",
            f"{amount_yi:.1f}",
        ])
    return rows


def _render_hot_stocks(recommendations: list[dict]) -> str:
    """渲染活跃个股观察"""
    if not recommendations:
        return "暂无活跃个股观察数据"

    lines = []
    for i, rec in enumerate(recommendations[:5], 1):
        name = rec.get("name", rec.get("ticker", "?"))
        ticker = rec.get("ticker", "")
        reason = rec.get("reason", "")
        risk = rec.get("risk", "")
        lines.append(
            f"**{i}. {name}** ({ticker})\n"
            f"> 入选原因: {reason}\n"
            f"> ⚠️ 风险提示: {risk}\n"
        )

    return "\n".join(lines)


def _render_risk_warnings(warnings: list[str]) -> str:
    """渲染风险警示列表"""
    if not warnings:
        return "暂无特定风险提示"

    lines = []
    for w in warnings:
        lines.append(f"- 🔴 {w}")

    return "\n".join(lines)


def _format_time(iso_str: str) -> str:
    """格式化 ISO 时间为可读格式"""
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return iso_str or "未知"
