"""
Gradio Web 应用入口 (App Entry)
-------------------------------
金融交易终端风格的 AI 量化分析面板。
通过 main.py --web 启动。
"""

import os

import gradio as gr

from config.settings import settings
from event_trigger.runtime import get_event_monitor
from web.components.state import AgentSession
from web.components.styles import CUSTOM_CSS, QuantTerminalTheme
from web.pages.home import build_home_page
from web.pages.dashboard import build_dashboard_page
from web.pages.chat import build_chat_page
from web.pages.analysis import build_analysis_page
from web.pages.backtest import build_backtest_page
from web.pages.settings import build_settings_page
from web.pages.multi_agent import build_multi_agent_page


def create_app() -> gr.Blocks:
    """创建并配置 Gradio 应用"""

    event_monitor = get_event_monitor()
    if settings.EVENT_MONITOR_ENABLED:
        event_monitor.start()

    with gr.Blocks(
        title="QuantAgent · 量化分析",
        theme=QuantTerminalTheme(),
        css=CUSTOM_CSS,
        js="""
        function() {
            document.documentElement.classList.add('dark');
            document.body.classList.add('dark');
        }
        """,
    ) as app:

        # ---- 全局会话状态 ----
        session_state = gr.State(AgentSession())

        # ---- 顶部标题 ----
        gr.HTML("""
        <div class="app-title">
            <h1><span class="accent">Quant</span>Agent</h1>
            <p>LLM 驱动 · 多因子分析 · 策略回测</p>
        </div>
        """)

        # ---- Tab 页面 ----
        with gr.Tabs() as tabs:
            with gr.TabItem("首页", id="home"):
                home_load_fn, home_outputs = build_home_page(session_state, event_monitor)

            with gr.TabItem("今日盘面", id="dashboard"):
                dashboard_load_fn, dashboard_outputs = build_dashboard_page(session_state)

            with gr.TabItem("对话", id="chat"):
                build_chat_page(session_state)

            with gr.TabItem("分析", id="analysis"):
                build_analysis_page(session_state)

            with gr.TabItem("回测", id="backtest"):
                build_backtest_page(session_state)

            with gr.TabItem("多Agent", id="multi-agent"):
                build_multi_agent_page()

            with gr.TabItem("配置", id="settings"):
                build_settings_page(session_state)

        # ---- 底部声明 ----
        gr.HTML("""
        <div class="app-footer">
            QuantAgent &nbsp;·&nbsp; 以上分析仅供参考，不构成投资建议
        </div>
        """)

        # Homepage hydration must not wait for dashboard network/LLM work.
        app.load(fn=home_load_fn, outputs=home_outputs, queue=False, show_progress="hidden")
        # ---- 页面加载事件：今日盘面自动加载市场数据 ----
        app.load(
            fn=dashboard_load_fn,
            outputs=dashboard_outputs,
        )

    return app


def launch(host: str = "127.0.0.1", port: int = 7860, share: bool = False) -> None:
    """启动 Gradio 应用"""
    # 某些 VPN/系统代理会误接管 Gradio 的本机启动探测，显式确保回环地址直连。
    loopback_hosts = ["localhost", "127.0.0.1", "::1"]
    if host not in {"0.0.0.0", "::"}:
        loopback_hosts.append(host)
    for variable in ("NO_PROXY", "no_proxy"):
        existing = [item.strip() for item in os.getenv(variable, "").split(",") if item.strip()]
        merged = list(dict.fromkeys([*existing, *loopback_hosts]))
        os.environ[variable] = ",".join(merged)

    app = create_app()
    last_error = None
    port_scan_limit = 100
    for candidate_port in range(port, port + port_scan_limit):
        try:
            app.launch(
                server_name=host,
                server_port=candidate_port,
                share=share,
            )
            return
        except OSError as exc:
            if "Cannot find empty port" not in str(exc):
                raise
            last_error = exc
    raise last_error or OSError(
        f"Cannot find empty port in range {port}-{port + port_scan_limit - 1}"
    )


if __name__ == "__main__":
    launch()
