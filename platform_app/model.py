"""OpenAI-compatible model transport; no provider error bodies enter logs."""
import httpx
from .capabilities import auth_headers, parse_json_response
from .security import redact


def complete(connection, messages, tools=None):
    headers, secret = auth_headers(connection)
    payload = {'model': connection.get('model', ''), 'messages': messages, 'max_tokens': 1500}
    if not payload['model']:
        raise ValueError('模型连接未设置模型名称')
    if tools:
        payload['tools'] = tools
    try:
        with httpx.Client(timeout=connection.get('timeout', 30), follow_redirects=False) as client:
            response = client.post(connection['base_url'] + '/chat/completions', headers=headers, json=payload)
        # parse_json_response redacts fields named *token*, including usage counters.
        # Validate transport first, but preserve numeric usage separately.
        parse_json_response(response)
        result = response.json()
        message = redact(result['choices'][0]['message'], [secret])
        if not isinstance(message, dict):
            raise ValueError('模型消息非法')
        usage = result.get('usage', {})
        counters = {key: value for key, value in usage.items()
                    if key in ('prompt_tokens', 'completion_tokens', 'total_tokens')
                    and isinstance(value, int) and value >= 0} if isinstance(usage, dict) else {}
        return message, counters
    except (httpx.HTTPError, KeyError, IndexError, TypeError):
        raise ValueError('模型调用失败或结果不明；不会自动重发') from None
