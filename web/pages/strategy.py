"""
选股策略页 (Strategy Screener)
-----------------------------
实现基于成交量的双 Panel 选股策略:

Panel 1 — 三倍成交量个股:
  当日成交量 >= 前 X 天均量 × 倍数

Panel 2 — 缩量阳线突破:
  三倍量日 N 之后，出现收盘价突破 N 日收盘价、
  同时成交量缩至 N 日成交量的一定比例以下的个股。

支持全 A 股市场扫描（通过 akshare 动态获取股票列表）和精选池模式。
"""

import threading
import time

import gradio as gr

from web.services.screener_service import (
    run_screener,
    get_a_share_list,
    export_panel1_csv,
    export_panel2_csv,
    write_csv_file,
    SCREENER_WATCHLIST,
)


def build_strategy_page(session_state: gr.State) -> None:
    """构建选股策略页面"""

    gr.Markdown("## 🎯 选股策略")

    # ---- 策略说明 ----
    with gr.Accordion("📖 策略说明", open=False):
        gr.Markdown("""
        ### Panel 1: 三倍成交量个股
        筛选当日成交量达到前 **X** 日均量 **N** 倍及以上的个股。
        - **X (均量天数)**: 计算平均成交量的回溯天数，默认 20 天
        - **N (倍数)**: 当日成交量需达到均量的最小倍数，默认 3 倍

        ### Panel 2: 缩量阳线突破
        在过去 20 个交易日内出现过三倍成交量的个股中，寻找「缩量阳线突破」信号：
        - **收盘价**突破了三倍量日（第 N 天）的收盘价
        - **成交量**没有超过三倍量日成交量的 **阈值%**（默认 50%）

        这种形态通常表示：主力资金在三倍量日完成建仓后，用较少资金即可推动股价突破，
        是潜在的强势信号。
        """)

    # ---- 参数设置 ----
    gr.Markdown("### ⚙️ 筛选参数")

    with gr.Row():
        volume_multiplier = gr.Slider(
            minimum=1.5,
            maximum=10.0,
            value=3.0,
            step=0.5,
            label="📊 成交量倍数 (N)",
            info="当日成交量需达到均量的多少倍",
            scale=1,
        )
        avg_days = gr.Slider(
            minimum=5,
            maximum=60,
            value=20,
            step=1,
            label="📅 均量天数 (X)",
            info="计算平均成交量的回溯天数",
            scale=1,
        )
        volume_threshold_pct = gr.Slider(
            minimum=10,
            maximum=100,
            value=50,
            step=5,
            label="📉 缩量阈值 (%)",
            info="缩量阳线的成交量不得超过三倍量日成交量的百分比",
            scale=1,
        )
        surge_mult = gr.Slider(
            minimum=1.0, maximum=5.0, value=2.0, step=0.1,
            label="📈 突发量比 (M)",
            info="三倍量日成交量须≥M×前一日成交量（默认2）",
            scale=1,
        )

    with gr.Row():
        min_price = gr.Number(0, label="最低股价 (0=不限)", precision=2, scale=1)
        max_price = gr.Number(0, label="最高股价 (0=不限)", precision=2, scale=1)
        min_change_pct = gr.Number(-20, label="最低涨跌幅%", precision=1, scale=1)
        max_change_pct = gr.Number(20, label="最高涨跌幅%", precision=1, scale=1)

    with gr.Row():
        scan_mode = gr.Radio(
            choices=["全市场 (所有A股)", "精选池 (50只代表性个股)", "剔除创业板、科创板、ST (全市场)"],
            value="全市场 (所有A股)",
            label="📋 扫描范围",
            info="全市场扫描约5000只A股，首次运行较慢（使用缓存+预过滤加速）；精选池仅扫描50只",
            scale=1,
        )
        run_btn = gr.Button("🚀 开始筛选", variant="primary", scale=1)

    # 股票数量动态提示
    scan_info = gr.Markdown(
        "💡 点击「开始筛选」后将自动获取全 A 股列表并执行筛选",
        visible=True,
    )

    # ---- 进度与状态 ----
    progress_html = gr.HTML(
        value='<div style="color:#8B949E;text-align:center;padding:12px;">点击「开始筛选」运行选股策略</div>',
        visible=True,
    )
    status_msg = gr.Markdown("", visible=True)

    # ---- Panel 1: 三倍成交量个股 ----
    gr.Markdown("---")
    gr.Markdown("## 📊 Panel 1: 三倍成交量个股")
    gr.Markdown("*当日成交量 ≥ 前X日均量 × N倍*")

    with gr.Row():
        panel1_table = gr.Dataframe(
            headers=[
                "股票代码", "股票名称", "行业", "日期",
                "收盘价", "当日成交量", "均量", "量比", "涨跌幅(%)",
            ],
            datatype=["str", "str", "str", "str", "str", "str", "str", "str", "str"],
            value=[],
            interactive=False,
            wrap=True,
        )

    with gr.Row():
        panel1_count = gr.Markdown("共筛选出 **0** 只个股")
        download_panel1_btn = gr.Button("📥 下载 Panel 1 CSV", variant="secondary")
        panel1_csv_file = gr.File(label="", visible=True)

    # ---- Panel 2: 缩量阳线突破 ----
    gr.Markdown("---")
    gr.Markdown("## 📈 Panel 2: 缩量阳线突破")
    gr.Markdown("*三倍量日之后，收盘价突破 + 成交量萎缩至阈值以下*")

    with gr.Row():
        panel2_table = gr.Dataframe(
            headers=[
                "股票代码", "股票名称", "行业",
                "三倍量日期", "三倍量日收盘价", "三倍量日成交量", "三倍量日量比",
                "突破日期", "突破日收盘价", "突破日成交量",
                "缩量比例(%N)", "涨幅(%vs N日)",
            ],
            datatype=["str", "str", "str", "str", "str", "str", "str", "str", "str", "str", "str", "str"],
            value=[],
            interactive=False,
            wrap=True,
        )

    with gr.Row():
        panel2_count = gr.Markdown("共筛选出 **0** 条信号")
        download_panel2_btn = gr.Button("📥 下载 Panel 2 CSV", variant="secondary")
        panel2_csv_file = gr.File(label="", visible=True)

    # ---- 缓存最新结果 ----
    screener_cache = gr.State({})

    # ============================================================

    # ================================================================
    # 事件处理
    # ================================================================

    def on_run_screener(
        multiplier: float, days: int, threshold: float, surge: float,
        min_p: float, max_p: float, min_chg: float, max_chg: float,
        mode: str, cache: dict,
    ):
        """执行选股筛选（generator：实时推送进度）"""
        if not cache:
            cache = {}

        if mode.startswith("全市场"):
            use_full_market, exclude_gem = True, False
        elif mode.startswith("剔除"):
            use_full_market, exclude_gem = True, True
        else:
            use_full_market, exclude_gem = False, False

        # ---- 获取股票列表 ----
        if use_full_market:
            yield (
                gr.skip(), gr.skip(),
                _render_loading("正在获取全 A 股列表..."),
                "", gr.skip(), gr.skip(), gr.skip(),
                gr.skip(), gr.skip(),
            )
            stocks = get_a_share_list()
            total = len(stocks)
            scan_info_text = f"📋 全 A 股市场共 **{total}** 只股票待筛选"
        else:
            stocks = list(SCREENER_WATCHLIST)
            total = len(stocks)
            scan_info_text = f"📋 精选池共 **{total}** 只股票"

        # ---- 共享进度状态 ----
        progress_state = {
            "completed": 0,
            "total": total,
            "current_stock": "",
            "done": False,
            "result": None,
            "error": None,
        }

        def progress_callback(completed: int, total_count: int, stock_name: str = ""):
            """由工作线程调用，更新进度"""
            progress_state["completed"] = completed
            progress_state["total"] = total_count
            progress_state["current_stock"] = stock_name

        def run_in_thread():
            """在后台线程中执行筛选"""
            try:
                result = run_screener(
                    volume_multiplier=float(multiplier),
                    avg_days=int(days),
                    volume_threshold_pct=float(threshold),
                    volume_surge_mult=float(surge),
                    min_price=float(min_p or 0), max_price=float(max_p or 0),
                    min_change_pct=float(min_chg), max_change_pct=float(max_chg),
                    exclude_gem_star_st=exclude_gem,
                    use_full_market=use_full_market,
                    watchlist=stocks if not use_full_market else None,
                    progress_callback=progress_callback,
                )
                progress_state["result"] = result
            except Exception as exc:
                progress_state["error"] = str(exc)
            finally:
                progress_state["done"] = True

        thread = threading.Thread(target=run_in_thread, daemon=True)
        thread.start()

        # ---- 轮询进度并 yield 更新 ----
        last_completed = 0
        # 进度更新节流：股票数多时降低更新频率
        throttle = max(1, total // 100)  # 最多 100 次进度更新

        while not progress_state["done"]:
            time.sleep(0.5)

            completed = progress_state["completed"]
            if completed - last_completed < throttle and completed < total:
                continue
            last_completed = completed

            pct = completed / total * 100 if total > 0 else 0
            current = progress_state["current_stock"]
            eta_str = _estimate_eta(completed, total, pct)

            progress_bar_html = _render_progress_bar(completed, total, pct, current, eta_str)

            yield (
                gr.skip(),          # panel1_table
                gr.skip(),          # panel1_count
                progress_bar_html,  # progress_html
                scan_info_text,     # status_msg
                gr.skip(),          # screener_cache
                gr.skip(),          # panel2_table
                gr.skip(),          # panel2_count
                gr.skip(),          # panel1_csv_file
                gr.skip(),          # panel2_csv_file
            )

        thread.join()

        # ---- 检查错误 ----
        if progress_state["error"]:
            error_html = _render_error_html(progress_state["error"])
            yield (
                [], "", error_html, "", cache,
                [], "", gr.update(visible=False), gr.update(visible=False),
            )
            return

        result = progress_state["result"]
        if result is None:
            yield (
                [], "", _render_error_html("筛选返回空结果"), "", cache,
                [], "", gr.update(visible=False), gr.update(visible=False),
            )
            return

        # ---- 格式化 Panel 1 ----
        p1_rows = []
        for r in result["panel1"]:
            p1_rows.append([
                r.get("code", ""),
                r.get("name", ""),
                r.get("sector", ""),
                r.get("date", ""),
                f"{r.get('close', 0):.2f}",
                f"{r.get('volume', 0):,.0f}",
                f"{r.get('avg_volume', 0):,.0f}",
                f"{r.get('volume_ratio', 0):.1f}",
                f"{r.get('change_pct', 0):+.2f}%",
            ])

        # ---- 格式化 Panel 2 ----
        p2_rows = []
        for r in result["panel2"]:
            p2_rows.append([
                r.get("code", ""),
                r.get("name", ""),
                r.get("sector", ""),
                r.get("triple_vol_date", ""),
                f"{r.get('triple_vol_close', 0):.2f}",
                f"{r.get('triple_vol_volume', 0):,.0f}",
                f"{r.get('triple_vol_ratio', 0):.1f}",
                r.get("breakout_date", ""),
                f"{r.get('breakout_close', 0):.2f}",
                f"{r.get('breakout_volume', 0):,.0f}",
                f"{r.get('volume_pct_of_n', 0):.1f}%",
                f"{r.get('price_change_from_n_pct', 0):+.2f}%",
            ])

        # ---- 生成 CSV 文件 ----
        p1_csv_path = None
        p2_csv_path = None
        if result["panel1"]:
            csv_content = export_panel1_csv(result["panel1"])
            p1_csv_path = write_csv_file(csv_content, "panel1_triple_volume.csv")
        if result["panel2"]:
            csv_content = export_panel2_csv(result["panel2"])
            p2_csv_path = write_csv_file(csv_content, "panel2_shrinking_breakout.csv")

        # ---- 状态消息 ----
        error_count = len(result.get("errors", []))
        scanned = result.get("scanned_count", total)
        prefiltered = result.get("params", {}).get("prefiltered", False)
        full_market = result.get("full_market_count", total)

        status_parts = [
            f"✅ 筛选完成",
        ]
        if prefiltered:
            status_parts.append(f"预过滤 {full_market} → {scanned} 只")
        else:
            status_parts.append(f"扫描 **{scanned}** 只股票")

        if result["panel1"]:
            status_parts.append(f"Panel 1: **{len(result['panel1'])}** 只三倍量个股")
        else:
            status_parts.append("Panel 1: 无三倍量个股")
        if result["panel2"]:
            status_parts.append(f"Panel 2: **{len(result['panel2'])}** 条缩量阳线信号")
        else:
            status_parts.append("Panel 2: 无缩量阳线信号")
        if error_count > 0:
            status_parts.append(f"⚠️ **{error_count}** 只失败")
        status_text = "  |  ".join(status_parts)

        # 错误详情
        if error_count > 0:
            status_text += "\n\n### ⚠️ 获取失败的股票\n"
            for e in result["errors"][:20]:
                status_text += f"- {e.get('code', '?')} {e.get('name', '?')}: {e.get('error', '未知错误')}\n"
            if error_count > 20:
                status_text += f"\n...还有 {error_count - 20} 只\n"

        # 进度条显示完成
        done_html = _render_progress_bar(scanned, scanned, 100, "完成!", "")

        # 缓存结果
        cache = {
            "panel1": result["panel1"],
            "panel2": result["panel2"],
            "params": result["params"],
        }

        p1_count_text = f"共筛选出 **{len(result['panel1'])}** 只个股"
        p2_count_text = f"共筛选出 **{len(result['panel2'])}** 条信号"

        yield (
            p1_rows,            # panel1_table
            p1_count_text,      # panel1_count
            done_html,           # progress_html
            status_text,         # status_msg
            cache,               # screener_cache
            p2_rows,             # panel2_table
            p2_count_text,       # panel2_count
            gr.update(value=p1_csv_path, visible=p1_csv_path is not None) if p1_csv_path else gr.update(visible=False),
            gr.update(value=p2_csv_path, visible=p2_csv_path is not None) if p2_csv_path else gr.update(visible=False),
        )

    run_btn.click(
        fn=on_run_screener,
        inputs=[volume_multiplier, avg_days, volume_threshold_pct, surge_mult,
                min_price, max_price, min_change_pct, max_change_pct,
                scan_mode, screener_cache],
        outputs=[
            panel1_table, panel1_count, progress_html, status_msg, screener_cache,
            panel2_table, panel2_count,
            panel1_csv_file, panel2_csv_file,
        ],
    )

    # ---- CSV 下载按钮 ----
    def on_download_panel1(cache: dict) -> tuple:
        panel1 = cache.get("panel1", [])
        if not panel1:
            return gr.update(visible=False), "Panel 1 结果为空，无法下载"
        csv_content = export_panel1_csv(panel1)
        path = write_csv_file(csv_content, "panel1_triple_volume.csv")
        return gr.update(value=path, visible=True), "✅ CSV 已生成"

    download_panel1_btn.click(
        fn=on_download_panel1,
        inputs=[screener_cache],
        outputs=[panel1_csv_file, status_msg],
    )

    def on_download_panel2(cache: dict) -> tuple:
        panel2 = cache.get("panel2", [])
        if not panel2:
            return gr.update(visible=False), "Panel 2 结果为空，无法下载"
        csv_content = export_panel2_csv(panel2)
        path = write_csv_file(csv_content, "panel2_shrinking_breakout.csv")
        return gr.update(value=path, visible=True), "✅ CSV 已生成"

    download_panel2_btn.click(
        fn=on_download_panel2,
        inputs=[screener_cache],
        outputs=[panel2_csv_file, status_msg],
    )

    # ---- 回测已移至 backtest.py 均线回测 ----

    # ============================================================

# 进度渲染
# ============================================================

def _render_loading(message: str) -> str:
    """渲染加载中提示"""
    return f"""
    <div style="
        color:#58A6FF;
        text-align:center;
        padding:12px;
        font-family:JetBrains Mono,monospace;
        font-size:13px;
    ">
        ⏳ {message}
    </div>
    """


def _render_progress_bar(
    completed: int, total: int, pct: float,
    current_stock: str = "", eta_str: str = "",
) -> str:
    """渲染进度条 HTML"""
    pct_display = min(int(pct), 100)

    if pct_display < 100:
        spinner = (
            '<span style="display:inline-block;width:14px;height:14px;border:2px solid #21262D;'
            'border-top-color:#39D353;border-radius:50%;animation:spin 0.8s linear infinite;'
            'margin-right:8px;vertical-align:middle;"></span>'
        )
        current_info = (
            f'<span style="color:#8B949E;font-size:12px;margin-left:12px;">'
            f'正在处理: <b style="color:#F0F6FC;">{current_stock}</b></span>'
            if current_stock else ""
        )
        eta_display = (
            f'<span style="color:#8B949E;font-size:11px;margin-left:12px;">⏱ {eta_str}</span>'
            if eta_str else ""
        )
    else:
        spinner = '<span style="color:#39D353;margin-right:8px;font-size:16px;">✅</span>'
        current_info = ""
        eta_display = ""

    return f"""
    <style>
        @keyframes spin {{ 0% {{ transform: rotate(0deg); }} 100% {{ transform: rotate(360deg); }} }}
        .screener-progress {{
            margin: 8px 0;
            font-family: 'JetBrains Mono', 'Courier New', monospace;
        }}
        .screener-progress .progress-track {{
            width: 100%;
            height: 6px;
            background: #21262D;
            border-radius: 3px;
            overflow: hidden;
            margin-top: 6px;
        }}
        .screener-progress .progress-fill {{
            height: 100%;
            background: linear-gradient(90deg, #39D353, #58A6FF);
            border-radius: 3px;
            transition: width 0.3s ease;
        }}
    </style>
    <div class="screener-progress">
        <div style="display:flex;align-items:center;flex-wrap:wrap;">
            {spinner}
            <span style="color:#F0F6FC;font-size:13px;">
                <b>{completed:,}</b> / <b>{total:,}</b> 只已完成
            </span>
            <span style="color:#39D353;font-weight:600;margin-left:8px;">({pct_display}%)</span>
            {current_info}
            {eta_display}
        </div>
        <div class="progress-track">
            <div class="progress-fill" style="width:{pct_display}%;"></div>
        </div>
    </div>
    """


def _estimate_eta(completed: int, total: int, pct: float) -> str:
    """估算剩余时间"""
    if completed < 3 or pct <= 0:
        return ""
    import time as _time
    elapsed = _time.time() - _ESTIMATE_START_TIME
    rate = completed / elapsed if elapsed > 0 else 0
    remaining = total - completed
    if rate > 0:
        eta_seconds = remaining / rate
        if eta_seconds < 60:
            return f"约 {int(eta_seconds)} 秒"
        elif eta_seconds < 3600:
            return f"约 {int(eta_seconds / 60)} 分钟"
        else:
            return f"约 {eta_seconds / 3600:.1f} 小时"
    return ""


_ESTIMATE_START_TIME = time.time()


def _render_error_html(error: str) -> str:
    """渲染错误提示 HTML"""
    return f"""
    <div style="
        background:rgba(218,54,51,0.08);
        border:1px solid rgba(218,54,51,0.25);
        border-radius:4px;
        padding:12px 16px;
        color:#DA3633;
        font-family:JetBrains Mono,monospace;
        font-size:13px;
        text-align:center;
    ">
        ❌ 筛选失败: {error}
    </div>
    """
