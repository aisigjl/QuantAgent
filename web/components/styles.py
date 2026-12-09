"""
自定义样式 (Custom Styles)
--------------------------
金融交易终端风格: 深色背景 + 单一绿色强调 + 等宽排版。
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
    "font_display":  "'JetBrains Mono', 'Courier New', monospace",
    "font_body":     "-apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif",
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
        self.font_mono = T["font_display"]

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
}}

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
.tabs button {{
    font-family: {T["font_display"]} !important;
    font-size: 13px !important;
    padding: 10px 20px !important;
    border-bottom: 2px solid transparent !important;
    letter-spacing: 0.3px;
    transition: border-color 0.2s;
}}
.tabs button.selected {{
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
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 140px), 1fr));
    gap: 1px;
    background: {T["bg_surface"]};
    border: 1px solid {T["bg_surface"]};
    border-radius: 4px;
    overflow: hidden;
    margin-bottom: 16px;
}}
.metric-card {{
    min-width: 0;
    overflow-wrap: anywhere;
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
    font-variant-numeric: tabular-nums;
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
.terminal-hero-metrics div,
.terminal-hero-metrics a {{
    padding: 12px;
    border-right: 1px solid {T["bg_surface"]};
    background: rgba(13,17,23,0.45);
    text-decoration: none !important;
}}
.terminal-hero-metrics div:last-child,
.terminal-hero-metrics a:last-child {{ border-right: 0; }}
.terminal-metric-link:hover {{
    background: rgba(57,211,83,0.08);
}}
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
.skill-count-bar {{
    border: 1px solid {T["bg_surface"]};
    border-bottom: 0;
    padding: 8px 10px;
    color: {T["text_secondary"]};
    background: {T["bg_primary"]};
    font-family: {T["font_display"]};
    font-size: 11px;
    margin-top: 8px;
}}
.skill-count-bar b {{
    color: {T["accent"]};
    font-size: 14px;
}}
.skill-upload-rules {{
    border: 1px solid rgba(88,166,255,0.25);
    background: rgba(88,166,255,0.06);
    padding: 10px 12px;
    margin: 10px 0;
    color: {T["text_secondary"]};
    font-size: 12px;
    line-height: 1.45;
}}
.skill-upload-rules b {{
    display: block;
    color: {T["info"]};
    font-family: {T["font_display"]};
    font-size: 11px;
    letter-spacing: 0.7px;
    text-transform: uppercase;
    margin-bottom: 5px;
}}
.skill-upload-rules code {{
    color: {T["accent"]};
    background: {T["bg_surface"]};
    padding: 1px 4px;
    border-radius: 3px;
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
.skill-grid {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 1px;
    background: {T["bg_surface"]};
    border: 1px solid {T["bg_surface"]};
    margin-top: 0;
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
.impact-high {{ color: {T["loss"]}; }}
.impact-med {{ color: {T["warning"]}; }}
.impact-low {{ color: {T["info"]}; }}
.impact-idle {{ color: {T["text_muted"]}; }}
.event-trace {{
    min-height: 330px;
    max-height: 430px;
    border: 1px solid {T["bg_surface"]};
    background: {T["bg_primary"]};
}}
.event-trace-empty {{
    min-height: 330px;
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
.event-report {{
    border: 1px solid {T["bg_surface"]};
    background: {T["bg_elevated"]};
    padding: 12px 14px;
    margin-top: 8px;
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
