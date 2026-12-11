"""
决策仪表盘 (Decision Dashboard) v2 — 自主市场分析
------------------------------------------------
页面加载时自动获取市场数据（指数、板块、热股、新闻）并进行 LLM 分析。
结果缓存到 data/market_cache.json，TTL 30 分钟。
"""

import traceback
from datetime import datetime

import gradio as gr

from web.services.market_service import get_cached_market_analysis


def build_dashboard_page(session_state: gr.State):
    """
    构建决策仪表盘页面。
    返回 (on_page_load, outputs) 供 app.py 绑定 demo.load() 事件。
    outputs = [status_msg, metrics_html, market_summary, index_commentary,
               stocks_table, hot_stocks_md, risk_warnings_md,
               news_md, update_time_display]
    """

    gr.HTML("""
        <header class="qa-page-heading">
          <h2>行情仪表盘</h2>
          <p>跟踪市场指数、热门个股和盘面风险。</p>
        </header>
        """, elem_classes=["qa-panel-heading"])

    with gr.Row(elem_id="dashboard-toolbar"):
        status_msg = gr.Markdown("正在获取市场数据…", elem_id="dashboard-status", scale=3)
        update_time_display = gr.Markdown("", elem_id="dashboard-update-time")
        refresh_btn = gr.Button("刷新行情与快讯", variant="primary", size="sm", scale=0, min_width=96)

        analyze_btn = gr.Button("分析已有行情（调用模型）", size="sm", scale=0, min_width=140)

    with gr.Column(elem_classes=["qa-panel"]):
        gr.HTML("<h3>主要指数</h3>", elem_classes=["qa-panel-heading"])
        metrics_html = gr.HTML(
            '<div class="metrics-row">'
            '<div class="metric-card"><div class="metric-label">加载中…</div></div>'
            '</div>'
        )

    with gr.Row(equal_height=False):
        with gr.Column(scale=3, elem_classes=["qa-panel"]):
            gr.HTML("<h3>盘面总览</h3>", elem_classes=["qa-panel-heading"])
            market_summary = gr.Markdown("")
        with gr.Column(scale=2, elem_classes=["qa-panel"]):
            gr.HTML("<h3>风险警示</h3>", elem_classes=["qa-panel-heading"])
            risk_warnings_md = gr.Markdown("")

    with gr.Column(elem_classes=["qa-panel"]):
        gr.HTML("<h3>指数技术点评</h3>", elem_classes=["qa-panel-heading"])
        index_commentary = gr.Markdown("")

    with gr.Column(elem_classes=["qa-panel"]):
        gr.HTML("<h3>热门个股行情</h3>", elem_classes=["qa-panel-heading"])
        stocks_table = gr.Dataframe(
            headers=["股票", "代码", "行业", "现价", "涨跌幅(%)", "成交额(亿)", "操作"],
            datatype=["str", "str", "str", "str", "str", "str", "markdown"],
            value=[],
            interactive=False,
            wrap=True,
        )

    with gr.Row(equal_height=False):
        with gr.Column(elem_classes=["qa-panel"]):
            gr.HTML("<h3>热门个股推荐</h3>", elem_classes=["qa-panel-heading"])
            hot_stocks_md = gr.Markdown("")
        with gr.Column(elem_classes=["qa-panel"]):
            gr.HTML("<h3>财经头条</h3>", elem_classes=["qa-panel-heading"])
            news_md = gr.Markdown("")

    # ================================================================
    # 回调函数
    # ================================================================

    def on_page_load() -> tuple:
        """页面初始加载：从缓存获取分析结果"""
        return _load_and_render(force_refresh=False, cache_only=True)

    def on_refresh() -> tuple:
        """强制刷新：跳过缓存重新获取数据"""
        return _load_and_render(force_refresh=True, analyze=False)

    def _load_and_render(force_refresh: bool = False, cache_only: bool = False, analyze: bool = True, analyze_cached: bool = False) -> tuple:
        """核心渲染逻辑：获取数据 → 渲染所有组件"""
        try:
            analysis = get_cached_market_analysis(force_refresh=force_refresh, cache_only=cache_only, analyze=analyze, analyze_cached=analyze_cached)
        except Exception as e:
            traceback.print_exc()
            return _render_error(str(e))

        market_data = analysis.get("market_data", {})
        ai = analysis.get("ai_analysis", {})
        is_cached = analysis.get("is_cached", False)
        cached_at = analysis.get("cached_at", "")

        # 状态消息
        if analysis.get("cache_missing"):
            status = "尚无本地缓存；点击刷新行情获取最新内容，页面打开本身不会调用模型。"
        elif analysis.get("is_stale"):
            status = "历史缓存可能已过期；请核对更新时间，需要更新时点击刷新行情。"
        elif is_cached:
            cache_time = _format_time(cached_at)
            status = f"✅ 数据来自缓存（{cache_time}）— 点击「刷新行情」获取实时数据"
        else:
            status = f"✅ 数据已更新（{_format_time(cached_at)}）"

        # 指数卡片
        cards_html = _render_index_cards(market_data.get("indices", []))

        # AI 分析各字段
        summary = ai.get("market_summary", "暂无分析数据")
        commentary = ai.get("index_commentary", "暂无分析数据")
        sector_analysis_text = ai.get("sector_analysis", "")

        # 个股行情表
        stocks_data = _render_stocks_table(market_data)

        # 热门个股推荐
        hot_stocks_text = _render_hot_stocks(ai.get("hot_stock_recommendations", []))

        # 风险警示
        risk_text = _render_risk_warnings(ai.get("risk_warnings", []))

        # 财经头条
        news_text = _render_news(market_data.get("news_headlines", []))

        # 更新时间
        update_time = f"数据时间 {_format_time(cached_at)}"

        return (
            status,          # status_msg
            cards_html,      # metrics_html
            summary,         # market_summary
            f"{commentary}\n\n{sector_analysis_text}",  # index_commentary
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
        error_md = f"❌ 数据获取失败: {error_msg}\n\n请检查网络连接后点击「刷新行情」重试。"
        return (
            "⚠️ 数据暂不可用，请点击刷新重试",
            cards_html,
            error_md,
            error_md,
            [],   # stocks_table
            "",   # hot_stocks_md
            "",   # risk_warnings_md
            "",   # news_md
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
    analyze_btn.click(lambda: _load_and_render(analyze_cached=True), inputs=[], outputs=outputs)
    return on_page_load, outputs, refresh_btn, stocks_table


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
            f"[进入作战室](/?stock={hs.get('code','')})",
        ])
    return rows


def _render_hot_stocks(recommendations: list[dict]) -> str:
    """渲染热门个股推荐"""
    if not recommendations:
        return "暂无个股推荐数据"

    lines = []
    for i, rec in enumerate(recommendations[:5], 1):
        name = rec.get("name", rec.get("ticker", "?"))
        ticker = rec.get("ticker", "")
        reason = rec.get("reason", "")
        risk = rec.get("risk", "")
        lines.append(
            f"**{i}. {name}** ({ticker})\n"
            f"> 推荐理由: {reason}\n"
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


def _render_news(news_list: list[dict]) -> str:
    """渲染财经头条列表"""
    if not news_list:
        return "暂无财经头条数据"

    lines = []
    for i, item in enumerate(news_list[:10], 1):
        title = item.get("title", "无标题")
        source = item.get("source", "")
        url = item.get("url", "")
        if url:
            lines.append(f"{i}. [{source}] [{title}]({url})")
        else:
            lines.append(f"{i}. [{source}] {title}")

    return "\n".join(lines)


def _format_time(iso_str: str) -> str:
    """格式化 ISO 时间为可读格式"""
    try:
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, TypeError):
        return iso_str or "未知"
