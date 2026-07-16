"""
设置页面 (Settings Page)
-----------------------
LLM 配置管理：Base URL、API Key、模型、推理步数、温度参数。
支持预设提供商、连接测试、保存/加载配置。
"""

import gradio as gr

from web.utils.persistence import load_settings, save_settings, DEFAULT_SETTINGS


# 预设提供商
LLM_PRESETS = {
    "OpenAI": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o",
    },
    "DeepSeek": {
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
    },
    "ModelArts (华为云)": {
        "base_url": "https://api.modelarts-maas.com/openai/v1",
        "model": "deepseek-v3",
    },
    "Ollama (本地)": {
        "base_url": "http://localhost:11434/v1",
        "model": "llama3",
    },
    "自定义": {
        "base_url": "",
        "model": "",
    },
}


def build_settings_page(session_state: gr.State) -> None:
    """构建设置页面"""

    gr.Markdown("## ⚙️ LLM 配置")

    # ---- 预设选择 ----
    preset_dropdown = gr.Dropdown(
        label="提供商预设",
        choices=list(LLM_PRESETS.keys()),
        value="ModelArts (华为云)",
        interactive=True,
    )

    with gr.Row():
        with gr.Column(scale=2):
            base_url = gr.Textbox(
                label="API Base URL",
                placeholder="https://api.openai.com/v1",
                value="https://api.modelarts-maas.com/openai/v1",
                interactive=True,
            )
        with gr.Column(scale=1):
            model = gr.Textbox(
                label="模型名称",
                placeholder="gpt-4o",
                value="deepseek-v3",
                interactive=True,
            )

    with gr.Row():
        with gr.Column(scale=2):
            api_key = gr.Textbox(
                label="API Key",
                placeholder="sk-...",
                type="password",
                interactive=True,
            )
        with gr.Column(scale=1):
            test_btn = gr.Button("🔍 测试连接", variant="secondary")
            test_result = gr.Textbox(label="连接状态", interactive=False, show_label=True)

    with gr.Row():
        max_steps = gr.Slider(
            label="最大推理步数",
            minimum=3,
            maximum=20,
            value=10,
            step=1,
            interactive=True,
        )
        temperature = gr.Slider(
            label="Temperature",
            minimum=0.0,
            maximum=1.0,
            value=0.3,
            step=0.05,
            interactive=True,
        )

    with gr.Row():
        save_btn = gr.Button("💾 保存设置", variant="primary")
        load_defaults_btn = gr.Button("🔄 加载默认值", variant="secondary")

    status_msg = gr.Markdown("")

    # ---- 当前配置摘要 ----
    config_summary = gr.Markdown("### 当前配置\n*尚未加载*")

    # ---- 数据源状态 ----
    with gr.Accordion("🌐 数据源与网络", open=False):
        gr.Markdown("""
**数据源策略**:
1. **akshare** (东方财富) — 国内数据源，A 股优先使用
2. **yfinance** (Yahoo Finance) — 国际数据源，美股优先使用

**网络问题排查**:
- 如果多次看到 "演示数据" 提示，说明金融数据 API 无法连接
- **macOS 用户**: 检查 系统设置 → 网络 → 代理，关闭 HTTP/HTTPS 代理
- **代理软件**: Clash/V2Ray 等可能拦截金融 API，请将 `*.eastmoney.com` 加入直连规则
- 数据成功获取后会缓存 4 小时，减少重复请求
        """)

    # ================================================================
    # 事件处理
    # ================================================================

    def on_preset_change(preset_name: str) -> tuple:
        """预设选择时自动填充 Base URL 和 Model"""
        preset = LLM_PRESETS.get(preset_name, {})
        return (
            preset.get("base_url", ""),
            preset.get("model", ""),
        )

    preset_dropdown.change(
        on_preset_change,
        inputs=[preset_dropdown],
        outputs=[base_url, model],
    )

    def on_test_connection(base_url_val: str, api_key_val: str, model_val: str) -> str:
        """测试 LLM 连接"""
        if not base_url_val:
            return "❌ 请输入 Base URL"
        if not api_key_val:
            return "❌ 请输入 API Key"
        if not model_val:
            return "❌ 请输入模型名称"

        try:
            import openai
            client = openai.OpenAI(
                base_url=base_url_val,
                api_key=api_key_val,
                timeout=10.0,
            )
            response = client.chat.completions.create(
                model=model_val,
                messages=[
                    {"role": "user", "content": "ping"},
                ],
                max_tokens=8,
                temperature=0,
            )
            content = response.choices[0].message.content or ""
            return f"✅ 连接成功！模型响应: {content[:40] or 'OK'}"
        except Exception as e:
            error_str = str(e)
            if len(error_str) > 200:
                error_str = error_str[:200] + "..."
            return f"❌ 连接失败: {error_str}"

    test_btn.click(
        on_test_connection,
        inputs=[base_url, api_key, model],
        outputs=[test_result],
    )

    def on_save(base_url_val: str, api_key_val: str, model_val: str,
                max_steps_val: int, temp_val: float) -> tuple:
        """保存设置并更新会话"""
        settings = {
            "llm_base_url": base_url_val,
            "llm_api_key": api_key_val,
            "llm_model": model_val,
            "max_react_steps": max_steps_val,
            "temperature": temp_val,
        }

        success = save_settings(settings)

        if success:
            # 更新会话
            session = session_state.value
            if session is not None:
                session.llm_config = settings
                try:
                    session.reset_agent()
                except Exception:
                    pass

            summary = (
                f"### 当前配置 ✅\n"
                f"- Base URL: `{base_url_val}`\n"
                f"- Model: `{model_val}`\n"
                f"- API Key: `{'*' * 12}{api_key_val[-4:] if len(api_key_val) > 4 else 'N/A'}`\n"
                f"- Max Steps: `{max_steps_val}`\n"
                f"- Temperature: `{temp_val}`\n"
            )
            return "✅ 设置已保存并生效", summary

        return "❌ 保存失败，请检查文件权限", ""

    save_btn.click(
        on_save,
        inputs=[base_url, api_key, model, max_steps, temperature],
        outputs=[status_msg, config_summary],
    )

    def on_load_defaults() -> tuple:
        """加载默认设置"""
        return (
            DEFAULT_SETTINGS["llm_base_url"],
            DEFAULT_SETTINGS["llm_api_key"],
            DEFAULT_SETTINGS["llm_model"],
            DEFAULT_SETTINGS["max_react_steps"],
            DEFAULT_SETTINGS["temperature"],
        )

    load_defaults_btn.click(
        on_load_defaults,
        outputs=[base_url, api_key, model, max_steps, temperature],
    )

    # 页面加载时恢复持久化设置（通过 load_defaults_btn 也可手动触发）
