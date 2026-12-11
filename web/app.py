"""
Gradio Web 应用入口 (App Entry)
-------------------------------
QuantAgent 量化研究工作台。
通过 main.py --web 启动。
"""

import gradio as gr

from web.components.state import AgentSession
from web.components.styles import CUSTOM_CSS, QuantTerminalTheme
from web.pages.home import build_home_page, build_skill_controls, _skill_choices, UPLOADED_SKILLS_DIR
from web.pages.dashboard import build_dashboard_page
from web.pages.chat import build_chat_page
from web.pages.analysis import build_analysis_page
from web.pages.settings import build_settings_page
from web.pages.multi_agent import build_multi_agent_page


def frame(page, title, revision=""):
    from html import escape
    return f'<iframe class="qa-embed" src="/embed/{page}?theme=warm-sand&amp;embed=1&amp;rev={escape(str(revision))}" title="{title}" loading="lazy"></iframe>'


def create_app(store=None) -> gr.Blocks:
    from platform_app.store import Store
    from platform_app.finance import research_accounts, fact_pack
    from html import escape
    import json
    store = store or Store()
    with store.db() as db:
        securities = [(f"{code} · {name}", code) for code, name in
                      db.execute("SELECT symbol,name FROM security_master ORDER BY symbol")]
    with gr.Blocks(title="QuantAgent", analytics_enabled=False) as app:
        session = gr.State(AgentSession())
        gr.HTML('<header class="qa-masthead"><span class="qa-brand">QuantAgent</span><span class="qa-product">量化研究工作台</span></header>',
                js_on_load="""window.addEventListener("message", e => {
                  if(e.origin !== location.origin || e.data?.type !== "quant-height") return;
                  for(const f of document.querySelectorAll("iframe.qa-embed"))
                    if(f.contentWindow === e.source) f.style.height = Math.max(160,e.data.height)+"px";
                });""")
        choices = _skill_choices([{"name": p.parent.name} for p in UPLOADED_SKILLS_DIR.glob("*/SKILL.md")])
        skills = gr.CheckboxGroup(label="用于事件研判的技能", choices=choices, value=choices, render=False)
        with gr.Tabs(elem_id="quant-shell", overflow_behavior="wrap") as tabs:
            with gr.Tab("市场与驾驶舱", id="market"):
                briefing = gr.Radio(["早盘前瞻","盘中快评","收盘复盘"],value="盘中快评",show_label=False)
                brief_text = gr.Markdown()
                load, outputs, refresh, stocks = build_dashboard_page(session)
                build_home_page(session, app, skills, refresh)
            with gr.Tab("个股作战室", id="stock") as stock_tab:
                symbol = gr.Dropdown(choices=securities, value="000001", label="股票代码或名称",filterable=True)
                handoff = gr.Button("发送到研究对话")
                room = gr.HTML(frame("stock/000001", "个股作战室"))
                with gr.Accordion("扩展技术指标与价格行为",open=False):
                    build_analysis_page(session, symbol)
                cash, shares, cost = build_multi_agent_page(symbol)
            with gr.Tab("研究对话", id="chat"):
                composer = build_chat_page(session)
            with gr.Tab("策略与因子回测", id="lab"):
                lab = gr.HTML(frame("lab","策略与因子回测"))
            with gr.Tab("我的资产与复盘", id="assets") as assets_tab:
                assets_frame = gr.HTML(frame("assets","我的资产与复盘"))
            with gr.Tab("技能与模型配置", id="settings"):
                build_settings_page(session)
                build_skill_controls(skills)
                gr.HTML(frame("skills","确定性技能"))
        def account_values(code):
            account = research_accounts.describe(store, "real_synced")
            holding = next((h for h in account["holdings"] if h["ticker"] == code), {})
            return str(account["account"]["cash"]), str(holding.get("quantity",0)), str(holding.get("cost",0))
        def stock_changed(code):
            return frame("stock/"+escape(code),"个股作战室"), *account_values(code), frame("lab/"+escape(code),"策略与因子回测")
        symbol.change(stock_changed,symbol,[room,cash,shares,cost,lab])
        from time import time_ns
        def reopen_stock(code):
            return frame("stock/"+escape(code),"个股作战室",time_ns()), *account_values(code)
        stock_tab.select(reopen_stock,symbol,[room,cash,shares,cost])
        assets_tab.select(lambda: frame("assets","我的资产与复盘",time_ns()),outputs=assets_frame)
        def open_stock(table, evt: gr.SelectData):
            row = table.iloc[evt.index[0]]
            return str(row.iloc[1]).zfill(6), gr.Tabs(selected="stock")
        stocks.select(open_stock,stocks,[symbol,tabs])
        def to_chat(code):
            pack = fact_pack.get_pack(store,code)
            data = {k:pack[k] for k in ("name","symbol","quote","facts","news","dimensions")}
            data["账户资金、持仓股数、成本"] = account_values(code)
            from platform_app.finance import stock_room
            if pack["quote"].get("price"):
                data["风控试算"] = stock_room.size(pack,research_accounts.describe(store,"real_synced"),stock_room.Sizing(mode="343"))
            return "请结合本地金融书籍与以下个股事实包分析，引用对应证据编号。\n"+json.dumps(data,ensure_ascii=False),gr.Tabs(selected="chat")
        handoff.click(to_chat,symbol,[composer,tabs])
        def landing(request: gr.Request):
            code = request.query_params.get("stock", "")
            if code in codes:
                return code, gr.Tabs(selected="stock")
            view = request.query_params.get("view")
            if view in {"assets","lab","market","settings","chat"}:
                return gr.skip(), gr.Tabs(selected=view)
            return gr.skip(), gr.skip()
        codes = {code for _,code in securities}
        app.load(landing,outputs=[symbol,tabs])
        app.load(load,outputs=outputs)
        def brief(mode):
            from platform_app.finance.dashboard import build
            key = {"早盘前瞻":"pre_market","盘中快评":"intraday","收盘复盘":"post_market"}[mode]
            view = build(store,key,analyze=False)
            return "\n\n".join("**"+section["title"]+"**　"+"；".join(section["items"]) for section in view["sections"].values())
        briefing.change(brief,briefing,brief_text)
        refresh.click(brief,briefing,brief_text)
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
