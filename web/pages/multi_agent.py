"""Multi-agent workspace: request, public progress, then final report."""
import logging
import queue
import re
from html import escape

import gradio as gr

from agent.skill_registry import SkillRegistry
from agent.chief_strategist import ChiefStrategist
from web.components.chat_trace import TOOL_LABELS

_registry: SkillRegistry | None = None
_chief: ChiefStrategist | None = None
ROLES = (
    ("NewsAnalyst", "情报分析", "核对新闻与基本面"),
    ("TechAnalyst", "技术分析", "观察走势与技术指标"),
    ("RiskManager", "风险评估", "检查仓位与波动风险"),
    ("ChiefStrategist", "综合研判", "整合依据与应对参考"),
)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def _plain_report(text):
    return _EMOJI.sub("", str(text or "")).strip()


def _get_chief() -> ChiefStrategist:
    global _registry
    from config.runtime import runtime_config
    if _registry is None:
        _registry = SkillRegistry()
    return ChiefStrategist(_registry, llm_config=runtime_config.snapshot())


def _progress(states=None, message="填写分析对象，即可开始协同研判", ticker=""):
    states = states or {}
    cards = []
    labels = {"waiting": "待开始", "active": "进行中", "done": "已返回", "error": "未完成"}
    for index, (key, title, description) in enumerate(ROLES, 1):
        state = states.get(key, "waiting")
        cards.append(f'<div class="team-stage {state}"><div class="team-stage-top">'
                     f'<span class="team-number">0{index}</span><span>{labels[state]}</span></div>'
                     f'<strong>{title}</strong><small>{description}</small></div>')
    return ('<section class="team-progress" aria-label="协同分析进度">'
            '<div class="team-progress-heading"><h3>协同进度</h3>'
            f'<span>{escape(ticker)}</span></div><div class="team-stages">' + "".join(cards)
            + f'</div><p role="status" class="team-activity">{escape(message)}</p></section>')


def _validate(ticker, entry_price, holding_shares, holding_cost):
    if not ticker.strip():
        return "请填写股票代码，例如 600519、00700 或 AAPL。"
    for title, value in (("计划价格", entry_price), ("持仓数量", holding_shares), ("持仓成本", holding_cost)):
        if value and (not re.fullmatch(r"\d+(?:\.\d+)?", value.strip()) or float(value) <= 0):
            return f"{title}请填写大于零的数字。"
    if bool(holding_shares.strip()) != bool(holding_cost.strip()):
        return "请同时填写持仓数量和持仓成本；没有持仓时，两项均留空。"
    return ""


def run_multi_agent_analysis(ticker, event, position, entry_price, holding_shares, holding_cost):
    """Queue structured public events; never parse legacy terminal Markdown."""
    ticker, event, position, entry_price, holding_shares, holding_cost = (
        str(value or "").strip() for value in
        (ticker, event, position, entry_price, holding_shares, holding_cost))
    error = _validate(ticker, entry_price, holding_shares, holding_cost)
    if error:
        yield (gr.skip(), gr.skip(), gr.skip(), gr.skip(), gr.skip(), error,
               gr.update(interactive=True, value="开始研判"))
        return
    states, reports = {}, {key: "尚无分项报告。" for key, _, _ in ROLES[:3]}
    message, final = "正在准备分析，请稍候。", "正在分析，完成后将在这里显示综合研判。"
    previous = None

    def output(running=True, notice=""):
        nonlocal previous
        values = (_progress(states, message, ticker.upper()), final,
                  *(reports[key] for key, _, _ in ROLES[:3]), notice,
                  gr.update(interactive=not running, value="研判中…" if running else "开始研判"))
        changed = tuple(gr.skip() if previous and item == previous[i] else item for i, item in enumerate(values))
        previous = values
        return changed

    yield output()
    try:
        chief = _get_chief()
        if not chief.llm_config.api_key:
            message = "尚未连接分析服务"
            final = "请先前往「配置」连接 AI 服务，然后返回开始研判。"
            yield output(False)
            return
        updates = queue.Queue()
        final_chunk = ""
        for chunk in chief.process_event_stream(
            ticker=ticker.upper(), event=event, position=position, entry_price=entry_price,
            holding_shares=holding_shares, holding_cost=holding_cost,
            output_mode="workspace", ui_callback=updates.put,
        ):
            final_chunk = chunk
            while True:
                try:
                    item = updates.get_nowait()
                except queue.Empty:
                    break
                role, kind = item.get("agent"), item.get("type")
                if role not in {key for key, _, _ in ROLES}:
                    continue
                title = next(title for key, title, _ in ROLES if key == role)
                if kind == "phase":
                    states[role] = "active"
                    message = f"{title}正在处理本次请求。"
                elif kind == "report" and role in reports:
                    text = _plain_report(item.get("report"))
                    reports[role] = text or "本次未返回有效内容。"
                    states[role] = "done" if text else "error"
                elif kind == "tool_call":
                    message = f'{title} · {TOOL_LABELS.get(item.get("tool_name"), "查询相关资料")}'
                elif kind == "tool_result":
                    message = f'{title} · ' + ("资料查询已返回，正在整理。" if item.get("success") else "部分资料暂不可用，继续核对其他依据。")
            yield output()
        final = _plain_report(final_chunk)
        if not final:
            raise RuntimeError("empty report")
        states["ChiefStrategist"] = "done"
        message = "综合研判已生成，请结合数据来源与风险提示阅读。"
        yield output(False)
    except Exception:
        logging.getLogger(__name__).exception("Multi-agent workspace failed")
        states = {key: "error" if value == "active" else value for key, value in states.items()}
        message = "本次研判未完成"
        final = "暂时未能生成综合研判。请检查服务连接后重试，已返回的分项报告仍可在下方查看。"
        yield output(False)


def build_multi_agent_page() -> gr.Blocks:
    with gr.Blocks() as page:
        gr.HTML('<header class="team-heading"><h2>多智能体研判</h2>'
                '<p>从新闻、走势与风险三个角度交叉核对，形成一份综合分析。</p></header>', padding=False)
        with gr.Row(elem_classes=["team-workspace"]):
            with gr.Column(scale=1, min_width=280, elem_classes=["team-form"]):
                gr.Markdown("### 分析设置")
                ticker = gr.Textbox(label="股票代码", placeholder="600519 / 00700 / AAPL", value="")
                event = gr.Textbox(label="关注的问题或新闻（选填）", lines=3,
                                  placeholder="例如：最新财报对这只股票有什么影响？")
                position = gr.Textbox(label="计划资金或仓位（选填）", placeholder="例如：5万元或30%")
                with gr.Accordion("持仓与价格（选填）", open=False):
                    gr.Markdown("有持仓时填写数量与成本，可获得更贴合持仓的风险分析。", elem_classes=["team-note"])
                    entry = gr.Textbox(label="计划买卖价格", placeholder="以该股票交易币种填写")
                    shares = gr.Textbox(label="持仓数量（股）", placeholder="例如：1000")
                    cost = gr.Textbox(label="持仓成本（每股）", placeholder="以该股票交易币种填写")
                button = gr.Button("开始研判", variant="primary", elem_id="team-submit")
                notice = gr.Markdown("", elem_classes=["team-validation"])
                gr.Markdown("分析可能需要几分钟。仅供研究参考，不会自动下单。", elem_classes=["team-note"])
            with gr.Column(scale=3, min_width=0, elem_classes=["team-results"]):
                progress = gr.HTML(_progress(), padding=False)
                with gr.Group(elem_classes=["team-final"]):
                    gr.Markdown("### 综合研判")
                    final = gr.Markdown("尚未开始分析。填写分析信息后，综合结论将显示在这里。")
                with gr.Group(elem_classes=["team-details"]):
                    gr.Markdown("### 分项报告")
                    gr.Markdown("分项报告供对照阅读；角色已返回内容，不代表资料已获独立验证。", elem_classes=["team-note"])
                    with gr.Accordion("情报分析 · 新闻与基本面", open=False):
                        news = gr.Markdown("尚无分项报告。")
                    with gr.Accordion("技术分析 · 行情与指标", open=False):
                        tech = gr.Markdown("尚无分项报告。")
                    with gr.Accordion("风险评估 · 仓位与风险", open=False):
                        risk = gr.Markdown("尚无分项报告。")
        button.click(run_multi_agent_analysis, inputs=[ticker, event, position, entry, shares, cost],
                     outputs=[progress, final, news, tech, risk, notice, button],
                     concurrency_limit=1, trigger_mode="once", show_progress="hidden")
    return page
