"""Isolated visual QA for news controls; no network feeds or model calls.

Run from the repo root: python -m scripts.preview_context_controls
Uses a temporary monitor state and port 7879, leaving the main app untouched.
"""
import os
from pathlib import Path
import tempfile

os.environ["GRADIO_ANALYTICS_ENABLED"] = "false"

import gradio as gr
import openai
from event_trigger.monitor import EventMonitor
from web.components.styles import CUSTOM_CSS, QuantTerminalTheme
from web.pages.home import build_home_page
from web.pages.dashboard import build_dashboard_page
from web.services import market_service


def no_model(*args, **kwargs):
    raise RuntimeError("Model calls are disabled in the isolated UI preview")


def main():
    openai.resources.chat.completions.Completions.create = no_model
    with tempfile.TemporaryDirectory(prefix="quantagent-context-preview-") as directory:
        market_service.CACHE_FILE = Path(directory) / "market.json"
        market_service.fetch_market_data = no_model
        monitor = EventMonitor([], state_file=Path(directory) / "state.json")
        monitor.start()
        try:
            with gr.Blocks(theme=QuantTerminalTheme(), css=CUSTOM_CSS,
                           js="() => { document.documentElement.classList.add('dark'); }") as app:
                with gr.Tabs():
                    with gr.Tab("首页"):
                        home_load, home_outputs = build_home_page(gr.State(), monitor)
                    with gr.Tab("今日盘面"):
                        market_load, market_outputs = build_dashboard_page(gr.State())
                app.load(home_load, outputs=home_outputs, queue=False)
                app.load(market_load, outputs=market_outputs, queue=False)
            app.launch(server_name="127.0.0.1", server_port=7879, inbrowser=False, share=False)
        finally:
            monitor.stop()


if __name__ == "__main__":
    main()
