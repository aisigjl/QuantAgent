import re
from urllib.parse import urlsplit
import keyring

SERVICE = 'TradeAI'


def set_secret(ref, value):
    if not re.fullmatch(r'[a-zA-Z0-9_.-]{1,100}', ref):
        raise ValueError('凭据引用只允许字母、数字、点、横线和下划线')
    keyring.set_password(SERVICE, ref, value)


def get_secret(ref):
    if not ref:
        return None
    value = keyring.get_password(SERVICE, ref)
    if not value:
        raise ValueError('凭据尚未在系统凭据库配置')
    return value


def use_environment_proxy(url):
    """Keep local connectors local even when macOS supplies a system proxy."""
    from ipaddress import ip_address
    host = urlsplit(url).hostname or ''
    if host.lower().rstrip('.') == 'localhost':
        return False
    try:
        return not ip_address(host).is_loopback
    except ValueError:
        return True


def validate_url(value):
    url = urlsplit(value)
    if url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError('连接需要不含凭据、查询或片段的 HTTP(S) 地址')
    return value.rstrip('/')


def redact(value, secrets=()):
    if isinstance(value, dict):
        return {k: ('[REDACTED]' if re.search(r'api.?key|authorization|password|secret|token', k, re.I) and not k.endswith('_ref') else redact(v, secrets)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, '[REDACTED]')
        return redact_document(value)
    return value


def redact_document(text):
    """Strip credential-shaped values from pasted docs and JSON embedded in prose."""
    import json
    sensitive = re.compile(r'api.?key|authorization|password|secret|(?:^|_)token$', re.I)
    def scrub(value):
        if isinstance(value,dict):
            return {k:('[REDACTED]' if sensitive.search(k) and not k.endswith('_ref') else scrub(v)) for k,v in value.items()}
        if isinstance(value,list):return [scrub(v) for v in value]
        if isinstance(value,str):return patterns(value)
        return value
    def patterns(value):
        value = re.sub(r'(?i)\bBearer\s+[A-Za-z0-9._-]+','Bearer [REDACTED]',value)
        value = re.sub(r'\bsk-[A-Za-z0-9_-]{12,}','[REDACTED]',value)
        value = re.sub(r'''(?im)((?:api[_-]?key|llm_api_key|authorization|password|client_secret|access_token)\s*[:=]\s*)["']?[^\s,"'\n}]+["']?''',r'\1[REDACTED]',value)
        return value
    if not isinstance(text,str):return text
    try:
        parsed=json.loads(text)
        if isinstance(parsed,(dict,list)):
            return json.dumps(scrub(parsed),ensure_ascii=False)
    except (ValueError,TypeError):pass
    return patterns(text)
