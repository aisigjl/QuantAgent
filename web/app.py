"""
Gradio Web 应用入口 (App Entry)
-------------------------------
QuantAgent 量化研究工作台。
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


def create_app(integrated: bool = False) -> gr.Blocks:
    """创建并配置 Gradio 应用"""

    with gr.Blocks(title="QuantAgent", analytics_enabled=False) as app:

        # ---- 全局会话状态 ----
        session_state = gr.State(AgentSession())

        gr.HTML("""
        <header class="qa-masthead">
            <span class="qa-brand-mark" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="qa-brand">QuantAgent</span>
            <span class="qa-product">量化研究工作台</span>
        </header>
        """, elem_id="quant-masthead")

        with gr.Tabs(elem_id="quant-shell", overflow_behavior="wrap"):
            with gr.TabItem("首页", id="home"):
                build_home_page(session_state, app)

            with gr.TabItem("行情仪表盘", id="dashboard"):
                dashboard_load_fn, dashboard_outputs = build_dashboard_page(session_state)

            with gr.TabItem("研究对话", id="chat"):
                build_chat_page(session_state)

            with gr.TabItem("技术分析", id="analysis"):
                build_analysis_page(session_state)

            with gr.TabItem("策略回测", id="backtest"):
                build_backtest_page(session_state)

            with gr.TabItem("多智能体", id="multi-agent"):
                build_multi_agent_page()

            with gr.TabItem("研究平台", id="studio"):
                if integrated:
                    gr.Markdown("[进入 QuantAgent 研究平台](/studio/market)")
                else:
                    gr.Markdown("运行 `python -m platform_app` 后，[进入 QuantAgent 研究平台](http://127.0.0.1:8000/studio/market)。")

            with gr.TabItem("模型配置", id="settings"):
                build_settings_page(session_state)

        # ---- 底部声明 ----
        gr.HTML("""
        <div class="qa-footer">QuantAgent · 以上分析仅供参考，不构成投资建议</div>
        """, elem_id="quant-footer")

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
