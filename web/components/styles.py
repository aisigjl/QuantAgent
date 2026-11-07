"""
自定义样式 (Custom Styles)
--------------------------
金融交易终端风格: 深色背景 + 单一绿色强调 + 宋体正文与黑体辅助说明。
两层控制:
  1. Gradio Theme 子类 (QuantTerminalTheme) — 组件级背景/文字 Token
  2. CUSTOM_CSS — 布局/动画/自定义 HTML 组件
"""

import gradio as gr

# ============================================================
# 设计 Token
# ============================================================

T = {
    "bg_primary":    "#0D1117",
    "bg_elevated":   "#161B22",
    "bg_surface":    "#21262D",
    "text_primary":  "#F0F6FC",
    "text_secondary":"#8B949E",
    "text_muted":    "#484F58",
    "accent":        "#39D353",
    "loss":          "#DA3633",
    "warning":       "#D29922",
    "info":          "#58A6FF",
    "font_display":  "'Songti SC', 'SimSun', 'Noto Serif CJK SC', serif",
    "font_body":     "'Songti SC', 'SimSun', 'Noto Serif CJK SC', serif",
    "font_note":     "'Microsoft YaHei', 'PingFang SC', system-ui, sans-serif",
    "font_code":     "'SF Mono', 'Cascadia Code', 'Consolas', monospace",
}


# ============================================================
# Gradio Theme 子类 — 根治所有组件白底问题
# ============================================================

class QuantTerminalTheme(gr.themes.Base):
    """
    量化交易终端深色主题。
    覆盖所有 Gradio 组件 token 的 _dark 变体，确保全局无白色背景。
    """

    def __init__(self):
        super().__init__()

        # ---- 全局背景 ----
        self.background_fill_primary = T["bg_primary"]
        self.background_fill_primary_dark = T["bg_primary"]
        self.background_fill_secondary = T["bg_elevated"]
        self.background_fill_secondary_dark = T["bg_elevated"]
        self.body_background_fill = T["bg_primary"]
        self.body_background_fill_dark = T["bg_primary"]

        # ---- 文字 ----
        self.body_text_color = T["text_primary"]
        self.body_text_color_dark = T["text_primary"]
        self.body_text_color_subdued = T["text_secondary"]
        self.body_text_color_subdued_dark = T["text_secondary"]

        # ---- 强调色 ----
        self.color_accent = T["accent"]
        self.color_accent_soft = T["accent"]
        self.color_accent_soft_dark = T["accent"]

        # ---- 面板 ----
        self.panel_background_fill = T["bg_elevated"]
        self.panel_background_fill_dark = T["bg_elevated"]
        self.panel_border_color = T["bg_surface"]
        self.panel_border_color_dark = T["bg_surface"]

        # ---- Block (组件容器) ----
        self.block_background_fill = T["bg_elevated"]
        self.block_background_fill_dark = T["bg_elevated"]
        self.block_border_color = T["bg_surface"]
        self.block_border_color_dark = T["bg_surface"]
        self.block_title_background_fill = T["bg_elevated"]
        self.block_title_background_fill_dark = T["bg_elevated"]
        self.block_title_text_color = T["text_primary"]
        self.block_title_text_color_dark = T["text_primary"]
        self.block_info_text_color = T["text_secondary"]
        self.block_info_text_color_dark = T["text_secondary"]
        self.block_label_background_fill = T["bg_elevated"]
        self.block_label_background_fill_dark = T["bg_elevated"]
        self.block_label_text_color = T["text_primary"]
        self.block_label_text_color_dark = T["text_primary"]
        self.block_label_border_color = T["bg_surface"]
        self.block_label_border_color_dark = T["bg_surface"]

        # ---- 输入框 ----
        self.input_background_fill = T["bg_primary"]
        self.input_background_fill_dark = T["bg_primary"]
        self.input_background_fill_focus = T["bg_primary"]
        self.input_background_fill_focus_dark = T["bg_primary"]
        self.input_background_fill_hover = T["bg_elevated"]
        self.input_background_fill_hover_dark = T["bg_elevated"]
        self.input_border_color = T["bg_surface"]
        self.input_border_color_dark = T["bg_surface"]
        self.input_border_color_focus = T["accent"]
        self.input_border_color_focus_dark = T["accent"]
        self.input_border_color_hover = T["text_muted"]
        self.input_border_color_hover_dark = T["text_muted"]
        self.input_placeholder_color = T["text_muted"]
        self.input_placeholder_color_dark = T["text_muted"]

        # ---- 按钮 (Primary) ----
        self.button_primary_background_fill = T["accent"]
        self.button_primary_background_fill_dark = T["accent"]
        self.button_primary_background_fill_hover = "#4AE068"
        self.button_primary_background_fill_hover_dark = "#4AE068"
        self.button_primary_text_color = T["bg_primary"]
        self.button_primary_text_color_dark = T["bg_primary"]
        self.button_primary_text_color_hover = T["bg_primary"]
        self.button_primary_text_color_hover_dark = T["bg_primary"]
        self.button_primary_border_color = T["accent"]
        self.button_primary_border_color_dark = T["accent"]

        # ---- 按钮 (Secondary) ----
        self.button_secondary_background_fill = T["bg_surface"]
        self.button_secondary_background_fill_dark = T["bg_surface"]
        self.button_secondary_background_fill_hover = "#2d333b"
        self.button_secondary_background_fill_hover_dark = "#2d333b"
        self.button_secondary_text_color = T["text_primary"]
        self.button_secondary_text_color_dark = T["text_primary"]
        self.button_secondary_border_color = T["bg_surface"]
        self.button_secondary_border_color_dark = T["bg_surface"]

        # ---- 按钮 (Cancel) ----
        self.button_cancel_background_fill = T["bg_elevated"]
        self.button_cancel_background_fill_dark = T["bg_elevated"]
        self.button_cancel_text_color = T["text_secondary"]
        self.button_cancel_text_color_dark = T["text_secondary"]

        # ---- 边框 ----
        self.border_color_primary = T["bg_surface"]
        self.border_color_primary_dark = T["bg_surface"]
        self.border_color_accent = T["accent"]
        self.border_color_accent_dark = T["accent"]

        # ---- 链接 ----
        self.link_text_color = T["info"]
        self.link_text_color_dark = T["info"]
        self.link_text_color_hover = T["accent"]
        self.link_text_color_hover_dark = T["accent"]
        self.link_text_color_active = T["accent"]
        self.link_text_color_active_dark = T["accent"]
        self.link_text_color_visited = T["info"]
        self.link_text_color_visited_dark = T["info"]

        # ---- 代码 ----
        self.code_background_fill = T["bg_surface"]
        self.code_background_fill_dark = T["bg_surface"]

        # ---- 加载器 ----
        self.loader_color = T["accent"]
        self.loader_color_dark = T["accent"]

        # ---- 表格 ----
        self.table_odd_background_fill = T["bg_elevated"]
        self.table_odd_background_fill_dark = T["bg_elevated"]
        self.table_even_background_fill = T["bg_primary"]
        self.table_even_background_fill_dark = T["bg_primary"]
        self.table_border_color = T["bg_surface"]
        self.table_border_color_dark = T["bg_surface"]
        self.table_text_color = T["text_primary"]
        self.table_text_color_dark = T["text_primary"]

        # ---- 滑动条 ----
        self.slider_color = T["accent"]
        self.slider_color_dark = T["accent"]

        # ---- 勾选框 ----
        self.checkbox_background_color = T["bg_surface"]
        self.checkbox_background_color_dark = T["bg_surface"]
        self.checkbox_background_color_selected = T["accent"]
        self.checkbox_background_color_selected_dark = T["accent"]
        self.checkbox_border_color = T["text_muted"]
        self.checkbox_border_color_dark = T["text_muted"]
        self.checkbox_label_text_color = T["text_primary"]
        self.checkbox_label_text_color_dark = T["text_primary"]

        # ---- 错误 ----
        self.error_background_fill = "rgba(218,54,51,0.10)"
        self.error_background_fill_dark = "rgba(218,54,51,0.10)"
        self.error_border_color = T["loss"]
        self.error_border_color_dark = T["loss"]
        self.error_text_color = T["loss"]
        self.error_text_color_dark = T["loss"]

        # ---- 统计卡片 ----
        self.stat_background_fill = T["bg_elevated"]
        self.stat_background_fill_dark = T["bg_elevated"]

        # ---- 字体 ----
        self.font = T["font_body"]
        self.font_mono = T["font_code"]

        # ---- 圆角 ----
        self.radius_sm = "3px"
        self.radius_md = "4px"
        self.radius_lg = "6px"


# ============================================================
# 自定义 CSS (动画/布局/自定义 HTML 组件)
# ============================================================

CUSTOM_CSS = f"""
footer {{ display: none !important; }}

/* === 后备深色: .dark 类加载前先覆盖根变量 === */
:root {{
    --body-background-fill: {T["bg_primary"]} !important;
    --body-text-color: {T["text_primary"]} !important;
    --background-fill-primary: {T["bg_primary"]} !important;
    --background-fill-secondary: {T["bg_elevated"]} !important;
    --block-background-fill: {T["bg_elevated"]} !important;
    --panel-background-fill: {T["bg_elevated"]} !important;
    --input-background-fill: {T["bg_primary"]} !important;
    --color-accent: {T["accent"]} !important;
    --border-color-primary: {T["bg_surface"]} !important;
}}

/* === 全局容器 === */
.gradio-container {{
    max-width: 100% !important;
    margin: 0 !important;
    padding: 0 !important;
    font-family: {T["font_body"]} !important;
    --font: {T["font_body"]};
    --font-mono: {T["font_code"]};
}}
.gradio-container :is(h1,h2,h3,h4,h5,h6,p,li,label,button,input,textarea,select,th,td),
.gradio-container .prose {{ font-family: {T["font_body"]} !important; }}
.gradio-container :is(pre,code,kbd,samp),
.gradio-container :is(pre,code,kbd,samp) * {{ font-family: {T["font_code"]} !important; }}
.gradio-container :is(input,textarea,button):focus-visible {{ outline-offset: 3px; }}
.home-banner {{ padding: 0 !important; border: 0 !important; }}
.home-banner .html-container {{ padding: 0 !important; }}

/* === Markdown 段落 === */
.prose p, .prose li, .prose span, .md p, .md li, .md span {{
    color: {T["text_primary"]} !important;
}}
.prose h1, .prose h2, .prose h3, .prose h4,
.md h1, .md h2, .md h3, .md h4 {{
    color: {T["text_primary"]} !important;
}}
.prose code, .md code {{
    color: {T["accent"]} !important;
    background: {T["bg_surface"]} !important;
}}

/* === Tab 导航 === */
.tabs {{
    border-bottom: 1px solid {T["bg_surface"]} !important;
}}
.tabs [role="tablist"] > button {{
    font-family: {T["font_display"]} !important;
    font-size: 13px !important;
    padding: 10px 20px !important;
    border-bottom: 2px solid transparent !important;
    letter-spacing: 0.3px;
    transition: border-color 0.2s;
}}
.tabs [role="tablist"] > button.selected {{
    border-bottom-color: {T["accent"]} !important;
}}

/* === 下拉弹出菜单 === */
.options-menu, .dropdown-options, [role="listbox"] {{
    background: {T["bg_elevated"]} !important;
    border: 1px solid {T["bg_surface"]} !important;
}}
.options-menu div, .dropdown-options div {{
    color: {T["text_primary"]} !important;
}}
.options-menu div:hover, .dropdown-options div:hover {{
    background: {T["bg_surface"]} !important;
}}

/* === 日期选择器弹出 === */
.dark [data-testid="datepicker"], .datepicker-popup {{
    background: {T["bg_elevated"]} !important;
    color: {T["text_primary"]} !important;
}}

/* === 聊天框 (Chatbot) — 覆盖 Gradio 内部各类元素 === */
.chatbot, [class*="chatbot"] {{ background: transparent !important; }}
.bubble-wrap {{ background: transparent !important; }}
.message-row {{ background: transparent !important; }}
.message-row.user .bubble {{
    background: {T["bg_surface"]} !important;
    color: {T["text_primary"]} !important;
    border-radius: 8px 8px 2px 8px !important;
}}
.message-row.bot .bubble {{
    background: {T["bg_elevated"]} !important;
    color: {T["text_primary"]} !important;
    border-radius: 8px 8px 8px 2px !important;
    border: 1px solid {T["bg_surface"]} !important;
}}
.message-row .text {{
    color: {T["text_primary"]} !important;
}}
/* Chatbot 容器背景 */
[class*="chatbot"] > div,
[class*="chatbot"] > div > div {{
    background: {T["bg_primary"]} !important;
}}

/* === Tab 内容区域 === */
.tabitem, .tab-item, [class*="tab_item"] {{
    background: {T["bg_primary"]} !important;
}}

/* === 聊天输入区 === */
.chatbot-input, .input-container {{
    background: {T["bg_primary"]} !important;
    border-color: {T["bg_surface"]} !important;
}}

/* === Conversation workspace: scoped, with native accessible controls === */
.chat-workspace {{ display: grid !important; grid-template-columns: 210px minmax(0, 1fr) 280px; align-items: start; max-width: 1720px; margin: 12px auto 0; gap: 24px !important; }}
.chat-sidebar {{
    flex: 0 0 230px !important; min-width: 0 !important; gap: 14px !important;
    padding: 18px 16px; border: 1px solid {T["bg_surface"]}; border-radius: 16px;
    background: {T["bg_elevated"]};
}}
.chat-sidebar-title h3 {{ font-size: 17px !important; margin: 0 !important; }}
.chat-sidebar button {{ border-radius: 10px !important; min-height: 36px; }}
.chat-history-list {{ padding: 0 !important; border: 0 !important; background: transparent !important; }}
.chat-history-list > .wrap:not(.hide):not(.hidden) {{ display: flex; flex-flow: column nowrap; gap: 6px; max-height: 430px; overflow-y: auto; overflow-x: hidden; padding: 2px; background: transparent !important; }}
.chat-history-list label {{
    width: 100%; flex-shrink: 0; box-sizing: border-box; margin: 0 !important; padding: 10px 12px !important;
    background: transparent !important; border: 1px solid transparent !important;
    border-radius: 10px !important; cursor: pointer; transition: background 140ms ease, border-color 140ms ease;
}}
.chat-history-list label:hover {{ background: {T["bg_surface"]} !important; }}
.chat-history-list label:has(input:checked) {{ background: rgba(57,211,83,.08) !important; border-color: rgba(57,211,83,.25) !important; }}
.chat-history-list label:focus-within {{ outline: 2px solid {T["accent"]}; outline-offset: 1px; }}
.chat-history-list input {{ position: absolute; opacity: 0; width: 1px; height: 1px; }}
.chat-history-list label span {{ white-space: pre-line; overflow-wrap: anywhere; font-size: 13px !important; line-height: 1.7; }}
.chat-action-bridge {{ display: none !important; }}
.chat-history-list label {{ position: relative; padding-right: 38px !important; }}
.chat-history-list .chat-row-more {{
    position: absolute; right: 5px; top: 50%; transform: translateY(-50%);
    width: 28px; height: 28px; min-height: 28px; padding: 0 !important;
    border: 0 !important; background: transparent !important; color: {T["text_secondary"]};
    font: 20px/1 {T["font_note"]}; opacity: 0; cursor: pointer;
}}
.chat-history-list label:hover .chat-row-more,
.chat-history-list label:focus-within .chat-row-more,
.chat-row-more[aria-expanded="true"] {{ opacity: 1; }}
.chat-row-more:hover {{ color: {T["text_primary"]}; background: {T["bg_surface"]} !important; }}
.quant-chat-menu, .quant-chat-dialog, .quant-chat-toast {{
    box-sizing: border-box; background: {T["bg_elevated"]}; color: {T["text_primary"]};
    border: 1px solid #353e48; font-family: {T["font_note"]};
    box-shadow: 0 16px 48px rgba(0,0,0,.35);
}}
.quant-chat-menu {{ position: fixed; z-index: 10000; min-width: 156px; padding: 6px; border-radius: 12px; }}
.quant-chat-menu[hidden], .quant-chat-toast[hidden] {{ display: none; }}
.quant-chat-menu button {{ display: block; width: 100%; padding: 10px 14px; border: 0; border-radius: 8px; text-align: left; background: transparent; color: inherit; cursor: pointer; font: 14px/1.4 {T["font_note"]}; }}
.quant-chat-menu button:hover, .quant-chat-menu button:focus-visible {{ background: #28303a; outline: none; }}
.quant-chat-menu .danger {{ color: #f28b82; }}
.quant-chat-dialog {{ width: min(420px, calc(100vw - 32px)); margin: auto; padding: 24px; border-radius: 18px; }}
.quant-chat-dialog::backdrop {{ background: rgba(0,0,0,.5); }}
.quant-chat-dialog h3 {{ margin: 0 0 12px; font: 20px/1.5 {T["font_display"]}; }}
.quant-chat-dialog p {{ font-size: 13px; line-height: 1.7; overflow-wrap: anywhere; color: {T["text_secondary"]}; margin: 0 0 16px; }}
.quant-chat-dialog label {{ display: block; font-size: 12px; margin-bottom: 8px; }}
.quant-chat-dialog [hidden] {{ display: none; }}
.quant-chat-dialog input {{ box-sizing: border-box; width: 100%; border: 1px solid #46525e; border-radius: 10px; padding: 10px 12px; background: {T["bg_primary"]}; color: inherit; font: 14px/1.5 {T["font_note"]}; }}
.quant-chat-dialog input:focus {{ outline: 2px solid #52755b; outline-offset: 1px; }}
.quant-chat-dialog .quant-chat-error {{ color: #f28b82; margin: 8px 0; min-height: 0; }}
.quant-chat-dialog-actions {{ display: flex; justify-content: flex-end; gap: 10px; margin-top: 22px; }}
.quant-chat-dialog button {{ padding: 9px 16px; border: 1px solid #46525e; border-radius: 9px; background: #252d36; color: inherit; font: 13px/1.4 {T["font_note"]}; cursor: pointer; }}
.quant-chat-dialog button[data-confirm] {{ background: {T["accent"]}; color: #0d1117; border-color: transparent; }}
.quant-chat-dialog button.danger {{ background: #9c3535; color: #fff; }}
.quant-chat-dialog button:focus-visible {{ outline: 2px solid {T["text_primary"]}; outline-offset: 3px; }}
.quant-chat-dialog button:disabled {{ opacity: .5; cursor: wait; }}
.quant-chat-toast {{ position: fixed; bottom: 24px; left: 50%; transform: translateX(-50%); padding: 10px 18px; border-radius: 10px; font-size: 13px; z-index: 10001; }}
@media (hover: none), (max-width: 800px) {{ .chat-history-list .chat-row-more {{ opacity: 1; }} }}
.chat-main {{ flex: 1 1 0 !important; min-width: 0 !important; max-width: 980px; margin-inline: auto; gap: 12px !important; }}
.chat-heading {{ padding: 0 12px 8px; }}
.chat-heading h3 {{ font-size: 21px !important; margin: 0 0 6px !important; }}
.chat-heading p, .chat-caption, .chat-caption p, .chat-welcome p {{
    color: {T["text_secondary"]} !important; font-family: {T["font_note"]} !important;
    font-size: 12px !important; line-height: 1.6; margin: 0 !important;
}}
.chat-transcript {{ border: 0 !important; box-shadow: none !important; padding: 0 !important; background: transparent !important; }}
.chat-transcript > .wrapper, .chat-transcript .bubble-wrap {{ background: transparent !important; }}
.chat-transcript .top-panel {{ display: none !important; }}
.chat-transcript .bubble-wrap {{ padding: 12px 14px !important; }}
.chat-transcript .message-row {{ margin-bottom: 8px; }}
.chat-transcript .user-row .user.message {{ border-radius: 18px !important; padding: 12px 18px !important; background: #20362a !important; color: {T["text_primary"]} !important; border: 0 !important; }}
.chat-transcript .bot-row {{ width: 100% !important; max-width: 100% !important; margin-inline: 0 !important; }}
.chat-transcript .bot-row .flex-wrap {{ width: 100%; }}
.chat-transcript .bot.message {{ width: 100%; background: transparent !important; border: 0 !important; padding: 8px 0 !important; }}
.chat-transcript .message-buttons {{ margin-bottom: 18px; }}
.chat-transcript .message p, .chat-transcript .message li {{ font-size: 15px !important; line-height: 1.85 !important; }}
.chat-transcript .message h1, .chat-transcript .message h2, .chat-transcript .message h3 {{ font-size: 19px !important; line-height: 1.6 !important; }}
.chat-transcript pre {{ overflow-x: auto; max-width: 100%; }}
.chat-welcome {{ padding: 36px 12px; text-align: center; }}
.chat-welcome h3 {{ font-size: 24px !important; margin-bottom: 12px; }}
.chat-progress {{ border: 0 !important; background: transparent !important; }}
.chat-progress > button {{ padding: 8px 12px !important; font-size: 12px !important; color: {T["text_secondary"]} !important; }}
.chat-progress .steps-container {{ max-height: 220px; overflow-y: auto; padding: 4px 8px; }}
.chat-progress .react-step {{ padding: 8px 10px; margin-bottom: 5px; }}
.chat-main {{ width: 100%; }}
.chat-trace-rail {{ min-width: 0 !important; position: sticky; top: 20px; }}
.chat-trace-rail .chat-progress {{ border: 1px solid #29333c !important; border-radius: 16px; background: {T["bg_elevated"]} !important; overflow: hidden; }}
.chat-trace-rail .chat-progress > button {{ padding: 16px 18px !important; color: {T["text_primary"]} !important; font-size: 15px !important; }}
.chat-trace-view {{ padding: 0 6px 8px; }}
.trace-summary {{ padding: 16px; border-radius: 12px; background: rgba(0,0,0,.14); border: 1px solid #29333c; }}
.trace-eyebrow, .trace-counter, .trace-item-meta, .trace-footnote, .trace-summary p {{ font-family: {T["font_note"]} !important; font-size: 12px !important; line-height: 1.7; color: {T["text_secondary"]}; }}
.trace-eyebrow {{ display: flex; align-items: center; gap: 8px; }}
.trace-status-dot {{ width: 6px; height: 6px; border-radius: 50%; background: #7c8795; }}
.chat-trace-view.active .trace-status-dot {{ background: {T["accent"]}; box-shadow: 0 0 0 4px rgba(57,211,83,.1); }}
.chat-trace-view.complete .trace-status-dot {{ background: {T["accent"]}; }}
.chat-trace-view.warning .trace-status-dot {{ background: #d3a65a; }}
.trace-summary h4 {{ font-size: 18px !important; line-height: 1.5; margin: 10px 0 6px !important; }}
.trace-summary p {{ margin: 0 !important; }}
.trace-counter {{ padding: 16px 2px 10px; }}
.trace-timeline {{ list-style: none !important; margin: 0 !important; padding: 0 !important; max-height: clamp(220px, 48dvh, 520px); overflow-y: auto; }}
.trace-item {{ position: relative; display: flex; gap: 12px; padding: 10px 4px 18px !important; margin: 0 !important; }}
.trace-item:not(:last-child)::after {{ content: ''; position: absolute; left: 17px; top: 38px; bottom: -6px; width: 1px; background: #303b45; }}
.trace-marker {{ flex: 0 0 27px; height: 27px; display: grid; place-items: center; border-radius: 50%; border: 1px solid #36424b; color: #8f9ca9; font: 10px/1 monospace; }}
.trace-item-title {{ font-size: 14px; line-height: 1.7; color: #aab5c1; }}
.trace-item.active .trace-marker {{ border-color: {T["accent"]}; color: {T["accent"]}; background: rgba(57,211,83,.08); }}
.trace-item.active .trace-item-title {{ color: {T["text_primary"]}; }}
.trace-item.warning .trace-marker, .trace-item.unknown .trace-marker {{ color: #d3a65a; border-color: #806837; }}
.trace-footnote {{ font-size: 11px !important; padding-top: 16px; border-top: 1px solid #29333c; margin-top: 6px; }}
@media (max-width: 1179px) {{
    .chat-workspace {{ grid-template-columns: 190px minmax(0, 1fr); gap: 20px !important; }}
    .chat-trace-rail {{ grid-column: 2; position: static; }}
}}
.chat-composer {{
    border: 1px solid #303841; border-radius: 20px; padding: 12px 16px !important;
    background: {T["bg_elevated"]}; box-shadow: 0 8px 24px rgba(0,0,0,.12); gap: 8px !important;
}}
.chat-composer:focus-within {{ border-color: #52755b; }}
.chat-composer > .form {{ background: transparent !important; border: 0 !important; }}
.chat-message-input, .chat-message-input .input-container, .chat-message-input label {{ background: transparent !important; border: 0 !important; box-shadow: none !important; }}
.chat-message-input textarea {{ background: transparent !important; border: 0 !important; box-shadow: none !important; padding: 6px 0 !important; min-height: 76px; font-size: 16px !important; line-height: 1.6 !important; }}
.chat-message-input textarea::placeholder {{ color: {T["text_secondary"]} !important; font-family: {T["font_note"]} !important; font-size: 13px; }}
.chat-composer-footer {{ align-items: center !important; gap: 12px !important; }}
.chat-composer-footer > button {{ border-radius: 12px !important; min-height: 38px; }}
.chat-suggestions {{ gap: 8px !important; justify-content: flex-start; }}
.chat-suggestions > button {{ flex: 0 1 auto !important; border-radius: 999px !important; padding: 6px 12px !important; min-height: 30px; background: transparent !important; color: {T["text_secondary"]} !important; font-family: {T["font_note"]} !important; font-size: 12px !important; }}
@media (max-width: 800px) {{
    .chat-workspace {{ grid-template-columns: minmax(0, 1fr); gap: 20px !important; }}
    .chat-trace-rail {{ grid-column: 1; }}
    .chat-sidebar {{ flex-basis: auto !important; width: 100%; box-sizing: border-box; }}
    .chat-history-list > .wrap:not(.hide):not(.hidden) {{ max-height: 150px; }}
    .chat-main {{ width: 100%; }}
    .chat-composer {{ padding: 10px 12px !important; }}
}}
@media (prefers-reduced-motion: reduce) {{ .chat-history-list label {{ transition: none; }} }}

/* === 图表容器 (gr.Plot) === */
.plot-container, .plotly {{
    background: {T["bg_primary"]} !important;
}}

/* === Dataframe 表格内部样式 === */
table {{ background: transparent !important; }}
thead th {{
    background: {T["bg_surface"]} !important;
    color: {T["text_secondary"]} !important;
    font-family: {T["font_display"]} !important;
    font-size: 11px !important;
}}
tbody td {{
    background: {T["bg_elevated"]} !important;
    color: {T["text_primary"]} !important;
    font-family: {T["font_display"]} !important;
    font-size: 12px !important;
}}
tbody tr:nth-child(even) td {{
    background: {T["bg_primary"]} !important;
}}

/* === Accordion === */
.panel, [class*="accordion"] {{
    background: {T["bg_elevated"]} !important;
    border-color: {T["bg_surface"]} !important;
}}
.panel > button, [class*="accordion"] > button {{
    color: {T["text_primary"]} !important;
}}

/* === 指标卡片 === */
.metrics-row {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
    gap: 1px;
    background: {T["bg_surface"]};
    border: 1px solid {T["bg_surface"]};
    border-radius: 4px;
    overflow: hidden;
    margin-bottom: 16px;
}}
.metric-card {{
    background: {T["bg_elevated"]};
    padding: 14px 16px;
    text-align: center;
    transition: background 0.15s;
}}
.metric-card:hover {{ background: #1a2029; }}
.metric-label {{
    font-family: {T["font_display"]};
    font-size: 10px;
    font-weight: 500;
    color: {T["text_secondary"]};
    text-transform: uppercase;
    letter-spacing: 0.6px;
    margin-bottom: 6px;
}}
.metric-value {{
    font-family: {T["font_display"]};
    font-size: 22px;
    font-weight: 600;
    tabular-nums: true;
    color: {T["text_primary"]};
}}
.metric-value.positive {{ color: {T["accent"]}; }}
.metric-value.negative {{ color: {T["loss"]};   }}
.metric-value.neutral  {{ color: {T["warning"]};  }}
.metric-delta {{
    font-size: 12px;
    margin-top: 3px;
    font-family: {T["font_display"]};
}}
.metric-delta.up   {{ color: {T["accent"]}; }}
.metric-delta.down {{ color: {T["loss"]}; }}

/* === 金融终端首页 === */
.terminal-hero {{
    border: 1px solid {T["bg_surface"]};
    background:
        linear-gradient(180deg, rgba(88,166,255,0.06), rgba(13,17,23,0.0)),
        {T["bg_elevated"]};
    margin: 0 0 14px 0;
    overflow: hidden;
}}
.terminal-hero-topline {{
    display: flex;
    justify-content: space-between;
    gap: 16px;
    padding: 9px 14px;
    border-bottom: 1px solid {T["bg_surface"]};
    color: {T["text_secondary"]};
    font-family: {T["font_display"]};
    font-size: 11px;
}}
.terminal-hero-main {{
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(260px, 420px);
    gap: 18px;
    align-items: end;
    padding: 22px 18px;
}}
.terminal-kicker {{
    font-family: {T["font_display"]};
    color: {T["accent"]};
    font-size: 11px;
    letter-spacing: 1px;
    margin-bottom: 8px;
}}
.terminal-hero h2 {{
    color: {T["text_primary"]};
    font-family: {T["font_display"]};
    font-size: 28px;
    line-height: 1.2;
    margin: 0;
    letter-spacing: 0;
}}
.terminal-hero p {{
    color: {T["text_secondary"]};
    font-size: 14px;
    max-width: 780px;
    margin: 10px 0 0;
}}
.terminal-hero-metrics {{
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    border: 1px solid {T["bg_surface"]};
}}
.terminal-hero-metrics div {{
    padding: 12px;
    border-right: 1px solid {T["bg_surface"]};
    background: rgba(13,17,23,0.45);
}}
.terminal-hero-metrics div:last-child {{ border-right: 0; }}
.terminal-hero-metrics b {{
    display: block;
    font-family: {T["font_display"]};
    font-size: 20px;
    color: {T["accent"]};
}}
.terminal-hero-metrics span {{
    display: block;
    margin-top: 3px;
    color: {T["text_secondary"]};
    font-family: {T["font_display"]};
    font-size: 10px;
}}
.terminal-section-title {{
    color: {T["text_secondary"]};
    font-family: {T["font_display"]};
    font-size: 11px;
    letter-spacing: 0.8px;
    text-transform: uppercase;
    margin: 8px 0;
}}
.news-flash-table table tbody tr {{
    cursor: pointer;
}}
.news-flash-table table tbody tr:hover td {{
    background: rgba(57,211,83,0.08) !important;
}}
/* News is a read-only list, not a spreadsheet selection editor. */
.news-flash-table .selection-button,
.news-flash-table .cell-menu-button {{ display: none !important; }}
.news-flash-table td.cell-selected {{ outline: none !important; box-shadow: none !important; }}
.news-flash-table tr:has(td.cell-selected) td {{
    background: rgba(57,211,83,0.08) !important;
}}
.news-flash-table td:focus-visible {{
    outline: 2px solid {T["accent"]} !important; outline-offset: -2px;
}}
.news-flash-table td .text {{ font-family: {T["font_body"]}; line-height: 1.6; }}
.news-flash-table td[data-col="3"] .text {{
    display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical;
    overflow: hidden;
}}
.skill-controls {{ display: grid !important; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px !important; }}
.skill-controls > .form {{ display: contents !important; }}
.skill-toggle {{ padding: 0 !important; min-width: 0 !important; overflow: visible !important; border: 0 !important; background: transparent !important; }}
.skill-toggle label {{
    display: flex !important; align-items: center; gap: 12px;
    width: 100%; min-height: 78px; box-sizing: border-box;
    padding: 16px !important; border: 1px solid {T["text_muted"]};
    border-radius: 10px; background: {T["bg_elevated"]}; cursor: pointer;
}}
.skill-toggle label:hover {{ border-color: {T["accent"]}; background: {T["bg_surface"]}; }}
.skill-toggle label:has(input:checked) {{ border-color: rgba(57,211,83,.45); background: rgba(57,211,83,.06); }}
.skill-toggle label:has(input:focus-visible) {{ outline: 2px solid {T["accent"]}; outline-offset: 3px; }}
.skill-toggle input[type="checkbox"] {{
    appearance: none !important; -webkit-appearance: none !important;
    flex: 0 0 38px; width: 38px !important; height: 22px !important;
    border: 1px solid {T["text_muted"]} !important; border-radius: 99px !important;
    background: {T["bg_surface"]} !important; position: relative; cursor: pointer;
}}
.skill-toggle input[type="checkbox"]::before {{
    content: ""; position: absolute; width: 14px; height: 14px;
    top: 3px; left: 3px; border-radius: 50%; background: {T["text_secondary"]};
    transform: none !important;
}}
.skill-toggle input[type="checkbox"]:checked {{ background: {T["accent"]} !important; border-color: {T["accent"]} !important; }}
.skill-toggle input[type="checkbox"]:checked::before {{ left: 19px; background: {T["bg_primary"]}; }}
.skill-toggle label > span {{ font-size: 12px; font-weight: 400; white-space: pre-line; line-height: 1.7; }}
.skill-toggle label > span::first-line {{ font-size: 13px; font-weight: 600; }}
.skill-toggle label > span::after {{ content: "已关闭"; display: block; margin-top: 5px; font-size: 11px; font-weight: 400; color: {T["text_secondary"]}; }}
.skill-toggle label:has(input:checked) > span::after {{ content: "已开启"; color: {T["accent"]}; }}
.dashboard-toolbar {{ align-items: center !important; }}
.team-heading {{ padding: 8px 0 24px; max-width: 1520px; margin: 0 auto; }}
.team-heading h2 {{ margin: 0 0 10px; font-size: 28px; font-weight: 600; }}
.team-heading p, .team-note p, .team-stage small, .team-activity, .team-stage-top {{
    font-family: {T["font_note"]} !important; color: {T["text_secondary"]};
    font-size: 12px !important; line-height: 1.8; font-weight: 400 !important;
}}
.team-heading p {{ margin: 0; font-size: 13px !important; }}
.team-workspace {{ display: grid !important; grid-template-columns: minmax(280px, 320px) minmax(0, 1fr);
    align-items: start; gap: 28px !important; max-width: 1520px; margin: 0 auto !important; }}
.team-form {{ padding: 22px !important; border: 1px solid {T["bg_surface"]} !important;
    background: {T["bg_elevated"]} !important; border-radius: 14px !important;
    gap: 16px !important; min-width: 0 !important; }}
.team-form > .form {{ border: 0 !important; padding: 0 !important; background: transparent !important; }}
.team-form .form {{ gap: 16px !important; }}
.team-form .block {{ border: 0 !important; background: transparent !important; padding: 0 !important; }}
.team-form input, .team-form textarea {{ border: 1px solid {T["bg_surface"]} !important;
    border-radius: 8px !important; padding: 12px !important; }}
.team-form input:focus, .team-form textarea:focus {{ border-color: {T["accent"]} !important; }}
.team-form input::placeholder, .team-form textarea::placeholder {{ color: {T["text_secondary"]} !important; opacity: .8; }}
.team-form h3 {{ margin-top: 0 !important; }}
#team-submit {{ border-radius: 8px !important; min-height: 44px; }}
#team-submit:disabled {{ opacity: .6; cursor: wait; }}
.team-validation p {{ color: {T["warning"]}; font-size: 12px; }}
.team-results {{ min-width: 0 !important; gap: 22px !important; }}
.team-progress {{ padding: 22px; border: 1px solid {T["bg_surface"]}; border-radius: 14px;
    background: {T["bg_elevated"]}; }}
.team-progress-heading {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; gap: 16px; }}
.team-progress-heading h3 {{ margin: 0 !important; font-size: 18px !important; }}
.team-progress-heading > span {{ color: {T["text_secondary"]}; overflow-wrap: anywhere; }}
.team-stages {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px; }}
.team-stage {{ border: 1px solid {T["bg_surface"]}; border-radius: 9px; padding: 14px 12px;
    background: {T["bg_primary"]}; min-width: 0; }}
.team-stage-top {{ display: flex; justify-content: space-between; gap: 8px; margin-bottom: 12px; font-size: 11px !important; }}
.team-number {{ font-variant-numeric: tabular-nums; letter-spacing: .08em; }}
.team-stage strong {{ display: block; font-size: 16px; margin-bottom: 7px; }}
.team-stage small {{ display: block; font-size: 11px !important; }}
.team-stage.active {{ border-color: {T["accent"]}; background: rgba(57,211,83,.04); }}
.team-stage.active .team-stage-top, .team-stage.done .team-number {{ color: {T["accent"]}; }}
.team-stage.error .team-stage-top {{ color: {T["warning"]}; }}
.team-activity {{ margin: 16px 0 0 !important; min-height: 22px; overflow-wrap: anywhere; }}
.team-final {{ border: 1px solid {T["bg_surface"]} !important; border-radius: 14px !important;
    background: {T["bg_elevated"]} !important; padding: 24px 28px !important; min-height: 260px; }}
.team-final > .block {{ border: 0 !important; padding: 0 !important; background: transparent !important; }}
.team-final > .styler {{ background: transparent !important; }}
.team-final h3 {{ margin-top: 0 !important; }}
.team-final .prose {{ max-width: 860px; line-height: 1.9; overflow-wrap: anywhere; }}
.team-details {{ border: 1px solid {T["bg_surface"]} !important; border-radius: 12px !important;
    padding: 20px 24px !important; background: {T["bg_elevated"]} !important; }}
.team-details > .styler {{ background: transparent !important; }}
.team-details .block {{ border: 0 !important; background: transparent !important; }}
.team-details .prose {{ line-height: 1.85; overflow-wrap: anywhere; }}
@media (max-width: 1100px) {{
    .team-workspace {{ grid-template-columns: 280px minmax(0, 1fr); gap: 18px !important; }}
    .team-stages {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
}}
@media (max-width: 760px) {{
    .team-workspace {{ grid-template-columns: minmax(0, 1fr); }}
    .team-form, .team-progress, .team-final {{ padding: 18px !important; }}
    .team-final {{ min-height: 180px; }}
    .team-heading h2 {{ font-size: 24px; }}
}}
#dashboard-update-time {{
    display: flex; align-items: center; align-self: stretch;
    padding-block: 0 !important; min-height: 40px;
}}
#dashboard-update-time p {{ margin-block: 0 !important; }}
.recent-news-note, .recent-news-empty, .recent-news-source, .finance-sites small {{
    font-family: "Microsoft YaHei", sans-serif !important;
    font-size: 12px; line-height: 1.7; color: {T["text_secondary"]};
}}
.recent-news-note {{ margin: 0 0 8px; }}
.recent-news-empty {{ padding: 24px; border: 1px solid {T["bg_surface"]}; border-radius: 10px; }}
.recent-news-scroll {{
    max-height: 480px; overflow-y: auto; overscroll-behavior: contain;
    scrollbar-width: thin; scrollbar-gutter: stable;
    scrollbar-color: {T["text_muted"]} {T["bg_primary"]}; color-scheme: dark;
    border: 1px solid {T["bg_surface"]}; border-radius: 10px; padding: 0 20px 12px;
}}
.recent-news-date {{
    position: sticky; top: 0; background: {T["bg_primary"]}; z-index: 1;
    margin: 0 !important; padding: 16px 0 10px; font-size: 14px !important;
    color: {T["text_secondary"]};
}}
.recent-news-item {{ display: grid; grid-template-columns: 52px minmax(0, 1fr); gap: 16px;
    padding: 16px 0; border-bottom: 1px solid {T["bg_surface"]}; }}
.recent-news-item time {{ font-size: 13px; color: {T["text_secondary"]}; padding-top: 3px; }}
.recent-news-item a {{ color: {T["text_primary"]} !important; font-size: 16px; line-height: 1.8;
    text-decoration: none !important; overflow-wrap: anywhere; }}
.recent-news-item a:hover {{ color: {T["accent"]} !important; }}
.recent-news-source {{ display: block; margin-top: 5px; }}
.recent-news-scroll:focus-visible, .recent-news-item a:focus-visible, .finance-sites a:focus-visible {{
    outline: 2px solid {T["accent"]}; outline-offset: 3px;
}}
.finance-sites {{ display: flex; flex-wrap: wrap; gap: 12px; margin-bottom: 12px; }}
.finance-sites a {{ flex: 1 1 160px; border: 1px solid {T["bg_surface"]}; border-radius: 10px;
    padding: 16px 20px; background: {T["bg_elevated"]}; color: {T["text_primary"]} !important;
    text-decoration: none !important; transition: border-color 150ms ease; }}
.finance-sites a:hover {{ border-color: {T["accent"]}; }}
.finance-sites small {{ display: block; margin-top: 5px; }}
.news-toolbar {{ align-items: center !important; gap: 16px !important; }}
.news-toolbar > button {{ border-radius: 3px !important; min-height: 40px; font-size: 15px !important; }}
.news-option-row {{ align-items: center !important; gap: 8px 16px !important; }}
.news-toolbar > .form, .news-option-row > .form {{ flex: 0 0 auto !important; min-width: 0 !important; border: 0 !important; background: transparent !important; }}
.news-option-row .news-auto-toggle label {{ padding-left: 0 !important; }}
.news-option-note {{ flex: 1 1 180px !important; min-width: 0 !important; }}
.gradio-container .news-option-note p {{
    margin: 0 !important; color: {T["text_muted"]} !important;
    font-size: 12px !important; line-height: 1.65 !important;
}}
.news-auto-toggle label {{
    min-height: 36px; padding: 4px 8px !important; gap: 10px;
    border: 0 !important; background: transparent !important;
}}
.news-auto-toggle label > span {{ order: 0; font-size: 13px; white-space: nowrap; }}
.news-auto-toggle input {{ order: 1; }}
.news-auto-toggle label > span::after {{ display: none !important; }}
.news-analysis-toggle, .form:has(> .news-analysis-toggle) {{
    background: transparent !important; border: 0 !important; padding: 0 !important;
    box-shadow: none !important;
}}
.news-analysis-toggle label {{ padding-left: 0 !important; }}
@media (max-width: 480px) {{ .skill-controls {{ grid-template-columns: 1fr; }} }}
.news-action-help {{
    margin: -2px 0 8px;
    color: {T["text_muted"]};
    font-size: 12px;
    line-height: 1.65;
}}
.news-action-help b {{ color: {T["text_secondary"]}; }}
.gradio-container .news-action-help,
.gradio-container .news-action-help :is(p,span,b,strong),
.gradio-container :is(.step-body,.event-agent-header p,.terminal-section-title,.event-trace-empty span),
.gradio-container :is(.info,.description,.helper-text) {{
    font-family: {T["font_note"]} !important;
    font-size: 12px !important; font-weight: 400; line-height: 1.7;
    color: {T["text_secondary"]} !important;
}}
.skill-toggle:not(.news-auto-toggle) label > span {{ font-family: {T["font_note"]}; color: {T["text_secondary"]}; }}
.skill-toggle:not(.news-auto-toggle) label > span::first-line {{ font-family: {T["font_body"]}; color: {T["text_primary"]}; font-size: 15px; }}
.monitor-status-badges {{
    display: flex;
    flex-wrap: wrap;
    gap: 7px;
    align-items: center;
    margin: 4px 0 12px;
}}
.monitor-badge {{
    display: inline-flex;
    align-items: center;
    min-height: 28px;
    padding: 4px 10px;
    border: 1px solid {T["bg_surface"]};
    border-radius: 999px;
    background: {T["bg_elevated"]};
    color: {T["text_secondary"]};
    font-size: 12px;
    line-height: 1.2;
    white-space: nowrap;
}}
.monitor-badge.good {{
    color: {T["accent"]};
    border-color: rgba(57,211,83,0.35);
    background: rgba(57,211,83,0.07);
}}
.monitor-badge.analyzing {{
    color: {T["info"]};
    border-color: rgba(88,166,255,0.4);
    background: rgba(88,166,255,0.08);
}}
.monitor-badge.error {{
    color: {T["loss"]};
    border-color: rgba(218,54,51,0.4);
    background: rgba(218,54,51,0.07);
}}
.monitor-badge.waiting, .monitor-badge.time {{ color: {T["text_secondary"]}; }}
.monitor-badge.queue, .monitor-badge.warning {{
    color: {T["warning"]};
    border-color: rgba(210,153,34,0.4);
    background: rgba(210,153,34,0.07);
}}
.skill-grid {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1px;
    background: {T["bg_surface"]};
    border: 1px solid {T["bg_surface"]};
    margin-top: 8px;
}}
.skill-chip {{
    background: {T["bg_elevated"]};
    padding: 11px 12px;
    min-height: 86px;
}}
.skill-chip b {{
    display: block;
    color: {T["text_primary"]};
    font-size: 13px;
}}
.skill-chip span {{
    display: block;
    color: {T["text_muted"]};
    font-family: {T["font_display"]};
    font-size: 10px;
    margin-top: 2px;
}}
.skill-chip em {{
    display: inline-block;
    margin-top: 8px;
    font-style: normal;
    font-family: {T["font_display"]};
    font-size: 10px;
    padding: 2px 6px;
    border: 1px solid currentColor;
}}
.skill-chip.on em {{ color: {T["accent"]}; }}
.skill-chip.off em {{ color: {T["loss"]}; }}
.skill-chip p {{
    margin: 8px 0 0;
    color: {T["text_secondary"]};
    font-size: 12px;
    line-height: 1.35;
}}
.event-agent-header {{
    display: flex;
    justify-content: space-between;
    gap: 18px;
    align-items: flex-start;
    border: 1px solid {T["bg_surface"]};
    background: {T["bg_elevated"]};
    padding: 14px 16px;
    margin-bottom: 8px;
}}
.event-agent-header h3 {{
    color: {T["text_primary"]};
    font-family: {T["font_display"]};
    font-size: 18px;
    line-height: 1.35;
    margin: 0;
    letter-spacing: 0;
}}
.event-agent-header p {{
    color: {T["text_secondary"]};
    font-family: {T["font_display"]};
    font-size: 11px;
    margin: 6px 0 0;
    word-break: break-all;
}}
.impact-pill {{
    font-family: {T["font_display"]};
    font-size: 11px;
    padding: 4px 9px;
    border: 1px solid currentColor;
    white-space: nowrap;
}}
.event-agent-header .impact-high {{ color: {T["warning"]} !important; }}
.event-agent-header .impact-med {{ color: {T["info"]} !important; }}
.event-agent-header .impact-low {{ color: {T["text_secondary"]} !important; }}
.impact-pill {{ display: inline-flex; align-items: center; gap: 8px; border-radius: 6px; }}
.importance-help {{ position: relative; display: inline-flex; }}
.importance-help-trigger {{
    appearance: none; border: 0 !important; background: transparent !important;
    color: {T["text_secondary"]} !important; padding: 0 !important;
    min-width: 20px; width: 20px; height: 20px; font-size: 12px !important;
    line-height: 20px; font-weight: 400; cursor: help; opacity: .65;
}}
.importance-help-trigger:hover, .importance-help-trigger:focus-visible {{ opacity: 1; }}
.importance-help-trigger:focus-visible {{ outline: 1px solid {T["text_secondary"]}; outline-offset: 2px; border-radius: 3px; }}
.importance-help > [role="tooltip"] {{
    visibility: hidden; opacity: 0; pointer-events: none;
    position: absolute; right: 0; top: 26px; z-index: 10;
    width: min(230px, 65vw); padding: 12px; white-space: normal; line-height: 1.7;
    background: {T["bg_surface"]}; color: {T["text_primary"]} !important;
    border-radius: 8px; box-shadow: 0 8px 24px #0006;
}}
.importance-help:hover > [role="tooltip"],
.importance-help-trigger:focus-visible + [role="tooltip"] {{ visibility: visible; opacity: 1; }}
@media (max-width: 650px) {{ .event-agent-header {{ flex-wrap: wrap; }} }}
.impact-idle {{ color: {T["text_muted"]}; }}
.event-trace {{
    min-height: 0;
    max-height: 430px;
    border: 1px solid {T["bg_surface"]};
    background: {T["bg_primary"]};
}}
.event-trace-empty {{
    min-height: 200px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 8px;
    border: 1px solid {T["bg_surface"]};
    background: {T["bg_primary"]};
    color: {T["text_muted"]};
    font-family: {T["font_display"]};
    font-size: 12px;
}}
.event-trace-empty b {{ color: {T["text_secondary"]}; }}
.block.event-report {{
    border: 1px solid {T["bg_surface"]};
    background: {T["bg_elevated"]};
    padding: 12px 14px;
    margin-top: 8px;
}}
.event-report .prose {{ line-height: 1.85; }}
.event-report .prose :is(h2,h3) {{ line-height: 1.5; }}
.event-report .prose blockquote p {{ font-family: {T["font_note"]} !important; color: {T["text_secondary"]} !important; font-size: 12px; }}
.gradio-container :is(.connection-help p,.connection-help li,.ui-note p,.app-footer,.app-title p,.terminal-hero p) {{
    font-family: {T["font_note"]} !important; font-size: 12px !important;
    color: {T["text_secondary"]} !important; line-height: 1.7;
}}

@media (max-width: 900px) {{
    .terminal-hero-main {{ grid-template-columns: 1fr; }}
    .terminal-hero-metrics {{ grid-template-columns: 1fr; }}
    .terminal-hero-metrics div {{ border-right: 0; border-bottom: 1px solid {T["bg_surface"]}; }}
    .terminal-hero-metrics div:last-child {{ border-bottom: 0; }}
    .skill-grid {{ grid-template-columns: 1fr; }}
}}

/* === ReAct 步骤面板 === */
.steps-container {{
    max-height: 480px;
    overflow-y: auto;
}}
.steps-container::-webkit-scrollbar {{ width: 4px; }}
.steps-container::-webkit-scrollbar-thumb {{
    background: {T["bg_surface"]}; border-radius: 2px;
}}
.react-step {{
    padding: 10px 14px; margin: 2px 0; font-size: 13px;
    border-left: 2px solid transparent;
    background: {T["bg_elevated"]};
}}
.react-step.thinking {{
    border-left-color: {T["info"]};
    background: rgba(88,166,255,0.04);
}}
.react-step.tool_call {{
    border-left-color: {T["accent"]};
    background: rgba(57,211,83,0.04);
}}
.react-step.tool_result {{ border-left-color: {T["text_muted"]}; }}
.react-step.tool_result.success {{ border-left-color: {T["accent"]}; }}
.react-step.tool_result.failure {{
    border-left-color: {T["loss"]};
    background: rgba(218,54,51,0.04);
}}
.react-step.pending {{ opacity: 0.52; }}
.react-step.pending .step-header {{ color: {T["text_muted"]}; }}
.react-step.error {{
    border-left-color: {T["loss"]};
    background: rgba(218,54,51,0.05);
}}
.react-step .step-header {{
    font-family: {T["font_display"]};
    font-size: 11px; font-weight: 600;
    color: {T["text_secondary"]};
    margin-bottom: 3px;
}}
.react-step.thinking  .step-header {{ color: {T["info"]};   }}
.react-step.tool_call .step-header {{ color: {T["accent"]}; }}
.react-step.tool_result .step-header {{ color: {T["text_muted"]}; }}
.react-step.tool_result.success .step-header {{ color: {T["accent"]}; }}
.react-step.tool_result.failure .step-header {{ color: {T["loss"]}; }}
.react-step.error .step-header {{ color: {T["loss"]}; }}
.react-step .step-body {{
    color: {T["text_secondary"]};
    font-family: {T["font_code"]};
    font-size: 12px; line-height: 1.5;
    word-break: break-all;
}}

/* === 信号徽章 === */
.signal-badge {{
    display: inline-block;
    font-family: {T["font_display"]};
    font-size: 14px; font-weight: 700;
    letter-spacing: 0.5px;
    padding: 4px 14px; border-radius: 3px;
    text-transform: uppercase;
}}
.signal-badge.buy  {{ color: {T["bg_primary"]}; background: {T["accent"]}; }}
.signal-badge.sell {{ color: {T["bg_primary"]}; background: {T["loss"]};   }}
.signal-badge.hold {{ color: {T["bg_primary"]}; background: {T["warning"]}; }}

/* === 预测/横幅 === */
.demo-banner {{
    background: rgba(210,153,34,0.08);
    border: 1px solid rgba(210,153,34,0.25);
    border-radius: 3px;
    padding: 10px 16px; margin-bottom: 16px;
    font-size: 13px; color: {T["warning"]};
    text-align: center;
}}
.demo-banner small {{ color: {T["text_secondary"]}; }}
.status-error {{
    background: rgba(218,54,51,0.08);
    border: 1px solid rgba(218,54,51,0.25);
    border-radius: 3px;
    padding: 10px 16px;
    color: {T["loss"]};
    font-family: {T["font_code"]};
    font-size: 13px;
}}

/* === 行情条 — 签名元素 === */
.ticker-bar {{
    display: flex; align-items: center; justify-content: space-between;
    padding: 10px 24px;
    background: {T["bg_elevated"]};
    border-bottom: 1px solid {T["bg_surface"]};
    font-family: {T["font_display"]};
}}
.ticker-bar .ticker-left  {{ display: flex; align-items: baseline; gap: 12px; }}
.ticker-bar .ticker-symbol {{ font-size: 18px; font-weight: 700; color: {T["accent"]}; letter-spacing: 0.5px; }}
.ticker-bar .ticker-price  {{ font-size: 22px; font-weight: 600; color: {T["text_primary"]}; }}
.ticker-bar .ticker-change {{ font-size: 14px; font-weight: 500; padding: 2px 8px; border-radius: 3px; }}
.ticker-bar .ticker-change.up   {{ color: {T["accent"]}; background: rgba(57,211,83,0.10); }}
.ticker-bar .ticker-change.down {{ color: {T["loss"]};   background: rgba(218,54,51,0.10); }}
.ticker-bar .ticker-right {{ display: flex; align-items: center; gap: 16px; font-size: 12px; color: {T["text_secondary"]}; }}
.ticker-bar .ticker-stat  {{ text-align: right; }}
.ticker-bar .ticker-stat .stat-value {{ font-size: 15px; color: {T["text_primary"]}; font-family: {T["font_display"]}; }}

/* === 标题 === */
.app-title {{
    text-align: center;
    padding: 24px 20px 16px 20px;
    background: {T["bg_primary"]};
}}
.app-title h1 {{
    font-family: {T["font_display"]};
    font-size: 22px; font-weight: 700;
    color: {T["text_primary"]};
    margin: 0; letter-spacing: 0.5px;
}}
.app-title h1 .accent {{ color: {T["accent"]}; }}
.app-title p {{
    font-size: 13px; color: {T["text_secondary"]};
    margin: 6px 0 0;
}}

/* === 底部 === */
.app-footer {{
    text-align: center;
    padding: 16px;
    color: {T["text_muted"]};
    font-size: 11px;
    font-family: {T["font_display"]};
    border-top: 1px solid {T["bg_surface"]};
    margin-top: 24px;
}}

/* === AI connection settings === */
.provider-select {{ overflow: visible !important; border: 0 !important; background: transparent !important; }}
.provider-select .wrap {{ border-radius: 12px; background: transparent !important; }}
.provider-select .wrap-inner {{
    border-radius: 12px !important; padding: 10px 14px !important;
    border: 1px solid {T["text_muted"]} !important;
    background: {T["bg_surface"]} !important;
    transition: border-color 160ms ease, background-color 160ms ease, box-shadow 160ms ease;
}}
.provider-select .wrap-inner:hover {{ border-color: {T["text_secondary"]} !important; }}
.provider-select .wrap-inner:focus-within {{ border-color: {T["accent"]} !important; box-shadow: 0 0 0 3px rgba(57,211,83,.08); }}
.provider-select :is(.wrap-inner,.secondary-wrap,.icon-wrap,input,[role="option"],.inner-item) {{ cursor: default !important; }}
.provider-select input[role="listbox"] {{
    background: transparent !important; border: 0 !important; box-shadow: none !important;
    padding: 0 !important; caret-color: transparent; font-size: 15px !important;
}}
.provider-select .dropdown-arrow {{ transition: transform 160ms ease; }}
.provider-select .show_options .dropdown-arrow {{ transform: rotate(180deg); }}
.provider-select ul[role="listbox"] {{
    box-sizing: border-box; margin-top: 6px; padding: 6px !important;
    background: {T["bg_surface"]} !important; border: 1px solid {T["text_muted"]} !important;
    border-radius: 16px !important; box-shadow: 0 16px 40px rgba(0,0,0,.35);
    animation: provider-menu-enter 140ms ease-out both !important;
}}
.provider-select li[role="option"] {{
    box-sizing: border-box; width: 100% !important; min-height: 42px;
    margin: 2px 0; padding: 10px 12px !important; border-radius: 10px;
    background: transparent !important; color: {T["text_primary"]} !important;
    user-select: none; font-size: 14px !important;
    transition: background-color 130ms ease;
}}
.provider-select li[aria-selected="true"] {{ background: {T["bg_elevated"]} !important; }}
.provider-select li[aria-selected="true"] .inner-item {{ color: {T["accent"]}; }}
.provider-select li[role="option"]:hover,
.provider-select li[role="option"].active {{ background: {T["bg_primary"]} !important; font-weight: 600; }}
@keyframes provider-menu-enter {{ from {{ opacity: 0; transform: translateY(-4px); }} to {{ opacity: 1; transform: translateY(0); }} }}
@media (prefers-reduced-motion: reduce) {{
    .provider-select *, .provider-select ul[role="listbox"] {{ animation: none !important; transition: none !important; }}
}}
.connection-settings {{ max-width: 1100px; margin: 0 auto; gap: 20px; }}
.connection-status {{
    padding: 14px 18px !important;
    border: 1px solid {T["accent"]}; border-radius: 12px;
    background: {T["bg_surface"]};
}}
.connection-help {{
    padding: 20px !important; border-radius: 12px;
    background: {T["bg_surface"]}; line-height: 1.8;
}}

/* === 所有滚动条 === */
::-webkit-scrollbar {{ width: 6px; height: 6px; }}
::-webkit-scrollbar-track {{ background: {T["bg_primary"]}; }}
::-webkit-scrollbar-thumb {{ background: {T["bg_surface"]}; border-radius: 3px; }}
"""


# ============================================================
# HTML 辅助函数
# ============================================================

def render_metric_card(label: str, value: str, css_class: str = "neutral", delta: str = "") -> str:
    delta_html = f'<div class="metric-delta {css_class}">{delta}</div>' if delta else ""
    return f"""<div class="metric-card"><div class="metric-label">{label}</div><div class="metric-value {css_class}">{value}</div>{delta_html}</div>"""


def render_metric_cards(cards: list[dict]) -> str:
    html = '<div class="metrics-row">'
    for c in cards:
        html += render_metric_card(c.get("label",""), c.get("value",""), c.get("class","neutral"), c.get("delta",""))
    html += '</div>'
    return html


def render_signal_badge(signal: str) -> str:
    m = {"BUY": "buy", "SELL": "sell", "HOLD": "hold"}
    return f'<span class="signal-badge {m.get(signal, "hold")}">{signal}</span>'
