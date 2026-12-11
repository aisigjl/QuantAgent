"""Shared colors, Gradio theme, and HTML components for the research workspace."""

from html import escape
from pathlib import Path

import gradio as gr


PALETTE = {
    "canvas": "#F6F3EC",
    "surface": "#FFFFFF",
    "inset": "#EFECE4",
    "line": "#E5DFD3",
    "ink": "#231F20",
    "muted": "#5C564E",
    "accent": "#8C4A32",
    "accent-hover": "#733B27",
    "accent-soft": "#F5EAE3",
    "gain": "#B9382C",
    "loss": "#2B6E4F",
    "warning": "#C2410C",
    "info": "#385D76",
}

FONT_BODY = ("Inter", "PingFang SC", "Microsoft YaHei", "system-ui", "sans-serif")
FONT_MONO = ("SFMono-Regular", "Consolas", "Liberation Mono", "monospace")


class QuantTerminalTheme(gr.themes.Base):
    """Use the same workspace palette in all Gradio color modes."""

    def __init__(self):
        super().__init__(font=FONT_BODY, font_mono=FONT_MONO)
        canvas, surface, inset = (PALETTE[key] for key in ("canvas", "surface", "inset"))
        ink, muted, line = (PALETTE[key] for key in ("ink", "muted", "line"))
        accent, hover, accent_soft = (PALETTE[key] for key in ("accent", "accent-hover", "accent-soft"))
        colors = {
            "background_fill_primary": surface,
            "background_fill_secondary": canvas,
            "body_background_fill": canvas,
            "body_text_color": ink,
            "body_text_color_subdued": muted,
            "border_color_primary": line,
            "border_color_accent": accent,
            "color_accent_soft": accent_soft,
            "panel_background_fill": surface,
            "panel_border_color": line,
            "block_background_fill": surface,
            "block_border_color": line,
            "block_title_text_color": ink,
            "block_label_text_color": muted,
            "block_label_background_fill": surface,
            "block_label_border_color": line,
            "block_info_text_color": muted,
            "input_background_fill": surface,
            "input_background_fill_focus": surface,
            "input_background_fill_hover": surface,
            "input_border_color": line,
            "input_border_color_hover": muted,
            "input_border_color_focus": accent,
            "input_placeholder_color": muted,
            "button_primary_background_fill": accent,
            "button_primary_background_fill_hover": hover,
            "button_primary_text_color": surface,
            "button_primary_text_color_hover": surface,
            "button_primary_border_color": accent,
            "button_secondary_background_fill": surface,
            "button_secondary_background_fill_hover": inset,
            "button_secondary_text_color": ink,
            "button_secondary_border_color": line,
            "button_cancel_background_fill": inset,
            "button_cancel_text_color": ink,
            "link_text_color": PALETTE["info"],
            "link_text_color_hover": accent,
            "link_text_color_visited": PALETTE["info"],
            "table_odd_background_fill": surface,
            "table_even_background_fill": surface,
            "table_border_color": line,
            "table_text_color": ink,
            "code_background_fill": inset,
            "loader_color": accent,
            "slider_color": accent,
            "checkbox_background_color": surface,
            "checkbox_background_color_selected": accent,
            "checkbox_border_color": muted,
            "checkbox_label_text_color": ink,
            "error_background_fill": "#FAECE8",
            "error_border_color": PALETTE["loss"],
            "error_text_color": PALETTE["loss"],
        }
        self.set(color_accent=accent, **colors, **{f"{name}_dark": value for name, value in colors.items()})


CSS_VARIABLES = "\n".join(f"  --qa-{name}: {value};" for name, value in PALETTE.items())
CUSTOM_CSS = (
    Path(__file__).with_name("warm-sand.css").read_text() + ":root {\n" + CSS_VARIABLES + "\n}\n"
    + Path(__file__).with_name("theme.css").read_text(encoding="utf-8")
)


def render_metric_card(label: str, value: str, css_class: str = "neutral", delta: str = "") -> str:
    tone = escape(css_class)
    delta_html = f'<div class="metric-delta {tone}">{escape(delta)}</div>' if delta else ""
    return (
        '<div class="metric-card">'
        f'<div class="metric-label">{escape(label)}</div>'
        f'<div class="metric-value {tone}">{escape(value)}</div>'
        f"{delta_html}</div>"
    )


def render_metric_cards(cards: list[dict]) -> str:
    cards_html = "".join(
        render_metric_card(card.get("label", ""), card.get("value", ""),
                           card.get("class", "neutral"), card.get("delta", ""))
        for card in cards
    )
    return f'<div class="metrics-row">{cards_html}</div>'


def render_signal_badge(signal: str) -> str:
    tone = {"BUY": "buy", "SELL": "sell", "HOLD": "hold"}.get(signal, "hold")
    return f'<span class="signal-badge {tone}">{escape(signal)}</span>'
