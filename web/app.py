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
from web.pages.settings import build_settings_page
from web.pages.multi_agent import build_multi_agent_page


def create_app(platform_url: str | None = None) -> gr.Blocks:
    """创建并配置 Gradio 应用"""

    with gr.Blocks(title="QuantAgent · 量化分析", analytics_enabled=False) as app:

        # ---- 全局会话状态 ----
        session_state = gr.State(AgentSession())

        # ---- 顶部标题 ----
        gr.HTML("""
        <div class="app-title">
            <h1><span class="accent">Quant</span>Agent</h1>
            <p>LLM 驱动 · 多因子分析 · 策略回测</p>
        </div>
        """)

        # Business navigation preserves the original components and their state.
        def studio(page, section='', kind=''):
            if not platform_url:
                gr.Markdown('此功能需要统一启动入口：`python -m platform_app`。')
                return
            from html import escape
            from urllib.parse import urlencode
            url = platform_url + '&' + urlencode({'page': page, 'section': section, 'kind': kind})
            gr.HTML('<iframe title="' + escape(section or page) + '" src="' + escape(url, quote=True) +
                    '" loading="lazy" style="width:100%;height:85vh;min-height:560px;border:0;background:#0D1117"></iframe>')

        with gr.Tabs():
            with gr.TabItem('总览', id='home'):
                if platform_url:
                    gr.Markdown("[打开平安银行年报公告研究](/studio/?page=总览)")
                build_home_page(session_state, app)
            with gr.TabItem('行情与研究', id='research'):
                with gr.Tabs():
                    with gr.TabItem('市场仪表盘'):
                        dashboard_load_fn, dashboard_outputs = build_dashboard_page(session_state)
                    with gr.TabItem('K线与经典分析'):
                        build_analysis_page(session_state)
                    with gr.TabItem('证据研究'):
                        studio('行情与研究')
            with gr.TabItem('策略实验', id='strategy'):
                gr.Markdown('## 策略实验')
                gr.Markdown('冻结证据与研究窗口，记录全部参数尝试、走步验证、费用压力测试和最终留出结果。')
                studio('策略实验', '策略实验', 'strategy')
            with gr.TabItem('账户与复盘', id='portfolio'):
                studio('账户与复盘', '账户与自选', 'portfolio')
            with gr.TabItem('Agent 工作室', id='agents'):
                with gr.Tabs():
                    with gr.TabItem('对话'):
                        build_chat_page(session_state)
                    with gr.TabItem('经典多Agent研判'):
                        build_multi_agent_page()
                    with gr.TabItem('案例与编排'):
                        studio('Agent 工作室')
            with gr.TabItem('任务与成果', id='runs'):
                studio('任务与成果')
            with gr.TabItem('设置', id='settings'):
                with gr.Tabs():
                    with gr.TabItem('原功能模型配置'):
                        build_settings_page(session_state)
                    with gr.TabItem('平台连接与数据'):
                        studio('设置')

        # ---- 底部声明 ----
        gr.HTML("""
        <div class="app-footer">
            QuantAgent &nbsp;·&nbsp; 以上分析仅供参考，不构成投资建议
        </div>
        """)

        # ---- 页面加载事件：读取仪表盘缓存，主动刷新才请求数据与模型 ----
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
