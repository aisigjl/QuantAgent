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
        result = redact(parse_json_response(response), [secret])
        message = result['choices'][0]['message']
        if not isinstance(message, dict):
            raise ValueError('模型消息非法')
        return message, result.get('usage', {})
    except (httpx.HTTPError, KeyError, IndexError, TypeError):
        raise ValueError('模型调用失败或结果不明；不会自动重发') from None
