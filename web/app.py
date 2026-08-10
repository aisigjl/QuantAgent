"""
Gradio Web 应用入口 (App Entry)
-------------------------------
金融交易终端风格的 AI 量化分析面板。
通过 main.py --web 启动。
"""

import gradio as gr

from web.components.state import AgentSession
from web.components.styles import CUSTOM_CSS, QuantTerminalTheme
from web.pages.home import build_home_page
from web.pages.dashboard import build_dashboard_page
from web.pages.chat import build_chat_page
from web.pages.analysis import build_analysis_page
from web.pages.backtest import build_backtest_page
from web.pages.settings import build_settings_page
from web.pages.multi_agent import build_multi_agent_page
from web.pages.strategy import build_strategy_page
from web.pages.macd_strategy import build_macd_strategy_page


def create_app() -> gr.Blocks:
    """创建并配置 Gradio 应用"""

    with gr.Blocks(title="QuantAgent · 量化分析") as app:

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
                build_home_page(session_state)

            with gr.TabItem("仪表盘", id="dashboard"):
                dashboard_load_fn, dashboard_outputs = build_dashboard_page(session_state)

            with gr.TabItem("对话", id="chat"):
                build_chat_page(session_state)

            with gr.TabItem("分析", id="analysis"):
                build_analysis_page(session_state)

            with gr.TabItem("回测", id="backtest"):
                build_backtest_page(session_state)

            with gr.TabItem("三倍量突破策略", id="strategy"):
                build_strategy_page(session_state)

            with gr.TabItem("MACD短线共振", id="macd"):
                build_macd_strategy_page(session_state)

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

        # ---- 页面加载事件：仪表盘自动加载市场数据 ----
        app.load(
            fn=dashboard_load_fn,
            outputs=dashboard_outputs,
        )

    return app


def launch(host: str = "127.0.0.1", port: int = 7860, share: bool = False) -> None:
    """启动 Gradio 应用"""
    app = create_app()
    last_error = None
    port_scan_limit = 100
    for candidate_port in range(port, port + port_scan_limit):
        try:
            app.launch(
                server_name=host,
                server_port=candidate_port,
                share=share,
                theme=QuantTerminalTheme(),
                css=CUSTOM_CSS,
                js="""
                function() {
                    document.documentElement.classList.add('dark');
                    document.body.classList.add('dark');
                }
                """,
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
