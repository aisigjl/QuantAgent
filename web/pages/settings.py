"""AI connection settings for the local single-user application."""
from html import escape
import gradio as gr
import openai
from config.runtime import runtime_config, local_config, web_config

LLM_PRESETS = {
    "DeepSeek": {"base_url": "https://api.deepseek.com", "model": "deepseek-v4-flash"},
    "OpenAI": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o"},
    "通义千问（阿里云百炼）": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus"},
    "智谱 GLM": {"base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-5.3"},
    "硅基流动 SiliconFlow": {"base_url": "https://api.siliconflow.cn/v1", "model": "deepseek-ai/DeepSeek-V4-Flash"},
    "ModelArts (华为云)": {"base_url": "https://api.modelarts-maas.com/openai/v1", "model": "deepseek-v3"},
    "Ollama (本地)": {"base_url": "http://localhost:11434/v1", "model": "llama3"},
    "自定义": {"base_url": "", "model": ""},
}

PROVIDER_LABELS = {"OpenAI": "OpenAI（官方）", "自定义": "其他服务（OpenAI 兼容）"}
PROVIDER_HINTS = {
    "DeepSeek": "使用 DeepSeek 开放平台的密钥，模型名称可按需修改。",
    "OpenAI": "使用 OpenAI 官方 API 密钥；其他平台请选择对应服务商或“其他服务”。",
    "通义千问（阿里云百炼）": "默认北京地域的按量付费接口。其他地域请修改地址，勿使用 Coding Plan / Token Plan 密钥。",
    "智谱 GLM": "使用智谱开放平台的 API 密钥，模型名称以账户可用列表为准。",
    "硅基流动 SiliconFlow": "使用硅基流动的密钥；模型名称需包含平台列出的完整前缀。",
    "ModelArts (华为云)": "请按华为云控制台核对服务地址、密钥和模型名称。",
    "Ollama (本地)": "先启动 Ollama 并下载模型；无鉴权的本地服务可填写 ollama 作为密钥占位。",
    "自定义": "填写服务商提供的地址、密钥和模型，服务需支持 OpenAI 兼容的 Chat Completions 接口。",
}


def provider_for_url(base_url):
    url = str(base_url or "").rstrip("/")
    return next((name for name, item in LLM_PRESETS.items()
                 if item["base_url"] and item["base_url"].rstrip("/") == url), "自定义")


def select_provider(name):
    preset = LLM_PRESETS.get(name)
    if preset is None:
        return gr.skip(), gr.skip(), gr.skip(), "请选择服务商。", gr.skip()
    # Do not transfer credentials to a different provider or apply on selection.
    return (preset["base_url"], preset["model"], "", PROVIDER_HINTS[name],
            "已切换服务商。请填写密钥并测试连接，再应用设置。")


def restore_connection_form():
    values = restore_connection()
    provider = provider_for_url(values[3])
    return (*values, gr.update(value=provider), PROVIDER_HINTS[provider])


def connection_status():
    config = runtime_config.snapshot()
    if not config.api_key:
        return "**基础模式** · 连接 AI 服务后，即可使用对话和深度研判。"
    label = "网页设置" if config.source == "web" else "本机设置"
    return f"**已配置 · {label}** · 模型：{escape(config.model)}"


def apply_connection(base_url, api_key, model, max_steps, temperature):
    try:
        config = web_config(base_url, api_key, model, max_steps, temperature) if api_key.strip() else None
    except ValueError as exc:
        return str(exc), connection_status(), gr.skip()
    runtime_config.apply(config)
    message = "已应用。下一次分析将使用新设置。" if config else "已恢复使用本机设置。"
    return message, connection_status(), gr.skip()


def restore_connection():
    runtime_config.apply(None)
    config = local_config()
    return ("已恢复使用本机设置。", connection_status(), "", config.base_url,
            config.model, config.max_steps, config.temperature)


def test_connection(base_url, api_key, model, max_steps, temperature):
    try:
        config = web_config(base_url, api_key, model, max_steps, temperature) if api_key.strip() else local_config()
    except ValueError as exc:
        return str(exc)
    if not config.api_key:
        return "请先填写 API Key，再测试连接。"
    try:
        with openai.OpenAI(base_url=config.base_url, api_key=config.api_key, timeout=10, max_retries=0) as client:
            client.chat.completions.create(model=config.model,
                messages=[{"role": "user", "content": "ping"}], max_tokens=8)
        return "连接成功。点击「应用设置」开始使用。"
    except openai.AuthenticationError:
        return "验证未通过，请检查 API Key 是否正确或已过期。"
    except openai.APIConnectionError:
        return "暂时无法连接，请检查服务地址和网络后重试。"
    except Exception:
        return "连接未成功，请检查服务地址、模型名称及账户额度后重试。"


def build_settings_page(session_state: gr.State) -> None:
    config = runtime_config.snapshot()
    selected_provider = provider_for_url(config.base_url)
    with gr.Column(elem_classes=["connection-settings"]):
        gr.Markdown("## 连接 AI 服务\n选择服务商并填写 API Key，为市场分析开启更多能力。")
        summary = gr.Markdown(connection_status(), elem_classes=["connection-status"])
        with gr.Row(equal_height=False):
            with gr.Column(scale=3, min_width=320):
                preset = gr.Dropdown(
                    label="服务商", choices=[(PROVIDER_LABELS.get(name, name), name) for name in LLM_PRESETS],
                    value=selected_provider, filterable=False, allow_custom_value=False,
                    elem_classes=["provider-select"],
                )
                provider_hint = gr.Markdown(PROVIDER_HINTS[selected_provider], elem_classes=["ui-note"])
                api_key = gr.Textbox(label="API Key", type="password", placeholder="粘贴服务商提供的 API Key")
                gr.Markdown("密钥仅在本次运行期间使用，关闭应用后需重新填写。留空并应用将使用本机设置。", elem_classes=["ui-note"])
                with gr.Row():
                    base_url = gr.Textbox(label="服务地址", value=config.base_url, placeholder="https://api.deepseek.com", scale=2)
                    model = gr.Textbox(label="模型名称", value=config.model, scale=1)
                with gr.Accordion("高级设置", open=False):
                    max_steps = gr.Slider(label="分析深度", info="越高可进行更多分析步骤，也可能耗时更久。", minimum=3, maximum=20, step=1, value=config.max_steps)
                    temperature = gr.Slider(label="回答灵活度", info="较低更稳定，较高更多样。", minimum=0, maximum=1, step=0.05, value=config.temperature)
                with gr.Row():
                    apply_btn = gr.Button("应用设置", variant="primary", scale=2)
                    test_btn = gr.Button("测试连接", scale=1)
                restore_btn = gr.Button("恢复本机设置", variant="secondary")
                feedback = gr.Markdown("")
            with gr.Column(scale=1, min_width=230):
                gr.Markdown("### 如何开始\n\n1. 选择你使用的 AI 服务商。\n2. 从服务商账户获取并粘贴 API Key。\n3. 测试连接后，点击应用设置。\n\n更换服务商时，请一起更新密钥和模型。\n\n### 尚未连接？\n\n你仍可查看基础事件报告，使用行情分析和策略回测。", elem_classes=["connection-help"])
        inputs = [base_url, api_key, model, max_steps, temperature]
        preset.input(select_provider, inputs=preset, outputs=[base_url, model, api_key, provider_hint, feedback], show_progress="hidden")
        apply_btn.click(apply_connection, inputs=inputs, outputs=[feedback, summary, api_key])
        test_btn.click(test_connection, inputs=inputs, outputs=feedback)
        restore_btn.click(restore_connection_form, outputs=[feedback, summary, api_key, base_url, model, max_steps, temperature, preset, provider_hint])
