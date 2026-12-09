"""Declarative capability import. Uploaded code is never executed."""
import base64
import io
import json
import re
import zipfile
from pathlib import PurePosixPath
import httpx
from .security import use_environment_proxy
import yaml
from jsonschema import Draft202012Validator
from .security import get_secret, redact

MAX_BYTES = 2_000_000


def import_skill(store, name, content, encoding='text', object_id=None):
    files = {}
    if encoding == 'base64zip':
        raw = base64.b64decode(content, validate=True)
        if len(raw) > MAX_BYTES:
            raise ValueError('包体过大')
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.infolist()) > 100 or sum(x.file_size for x in archive.infolist()) > MAX_BYTES:
                raise ValueError('解压内容超出限制')
            for entry in archive.infolist():
                path = PurePosixPath(entry.filename)
                if path.is_absolute() or '..' in path.parts or '\\' in entry.filename:
                    raise ValueError('ZIP 路径不安全')
                if entry.is_dir():
                    continue
                if path.suffix.lower() in ('.md', '.txt', '.json', '.yaml', '.yml'):
                    files[str(path)] = archive.read(entry).decode('utf-8')
        candidates = [k for k in files if PurePosixPath(k).name == 'SKILL.md']
        if len(candidates) != 1:
            raise ValueError('ZIP 必须包含唯一 SKILL.md')
        content = files[candidates[0]]
    elif encoding != 'text':
        raise ValueError('不支持的导入编码')
    if len(content.encode()) > MAX_BYTES:
        raise ValueError('Skill 过大')
    dependencies = []
    metadata = {}
    from .security import redact_document
    content = redact_document(content)
    files = {name:redact_document(value) for name,value in files.items()}
    content = content.replace('\r\n', '\n')
    if content.startswith('---\n'):
        parts = content.split('---', 2)
        if len(parts) == 3:
            metadata = yaml.safe_load(parts[1]) or {}
            if not isinstance(metadata, dict):
                raise ValueError('Skill 元信息必须是对象')
            dependencies = metadata.get('tools', metadata.get('dependencies', []))
    if not isinstance(dependencies, list) or any(not isinstance(x, str) for x in dependencies):
        raise ValueError('依赖工具需要字符串列表')
    return store.save('skills', {'name': str(metadata.get('name', name)), 'content': content, 'references': files, 'required_tools': dependencies, 'status': 'draft', 'confirmed': False, 'tested': False, 'draft_source': 'parsed', 'notes': '仅作为分析资料，不执行包内脚本；请确认依赖工具'}, object_id)


def skill_status(store, skill):
    available = {t['id'] for t in store.list('tools') if t.get('enabled')}
    missing = sorted(set(skill['required_tools']) - available)
    return {**skill, 'missing_tools': missing, 'effective_status': 'pending_configuration' if missing else skill['status']}


def validate_tool(store, body):
    name = body.get('name', '')
    if not re.fullmatch('[A-Za-z][A-Za-z0-9_.-]{0,99}', name):
        raise ValueError('工具名需为英文、数字、点、横线或下划线')
    if any(t['name'] == name and t['id'] != body.get('id') for t in store.list('tools')):
        raise ValueError('工具名称冲突，请使用服务前缀')
    connection = store.get('connections', body['connection_id'])
    if connection['kind'] != body['kind'] or body['kind'] not in ('http', 'mcp'):
        raise ValueError('工具与连接类型不匹配')
    schema = body.get('input_schema', {'type': 'object'})
    Draft202012Validator.check_schema(schema)
    if body['kind'] == 'http':
        if body.get('method') not in ('GET', 'POST'):
            raise ValueError('仅支持 GET/POST JSON 请求')
        path = body.get('path', '')
        if not path.startswith('/') or path.startswith('//') or any(c in path for c in ('?', '#', '..', '://')):
            raise ValueError('需要安全的相对接口路径')
        for field in ('query_params', 'path_params', 'headers'):
            value = body.get(field, {})
            if not isinstance(value, dict) or any(not isinstance(v, str) for v in value.values()):
                raise ValueError(f'{field} 需要字符串映射')
        # Credentials are references on the connection, never literal headers.
        if any(re.search('authorization|token|key|secret|cookie', k, re.I) for k in body.get('headers', {})):
            raise ValueError('认证请使用连接的凭据引用')
    allowed = {'id','name','kind','connection_id','description','input_schema','method','path','query_params','path_params','headers','response_path','remote_name'}
    if any(re.search(r'api.?key|authorization|password|secret|token',key,re.I) for key in body if key not in allowed):
        raise ValueError('凭据只能保存在连接的系统凭据库引用中')
    return {**{k:v for k,v in body.items() if k in allowed}, 'enabled': False, 'tested': False, 'confirmed': False}


def auth_headers(connection):
    secret = get_secret(connection.get('credential_ref'))
    headers = {'Accept': 'application/json'}
    if secret and connection.get('auth_type', 'bearer') == 'bearer':
        headers['Authorization'] = 'Bearer ' + secret
    elif secret and connection.get('auth_type') == 'header':
        headers[connection['auth_name']] = secret
    return headers, secret


def parse_json_response(response):
    response.raise_for_status()
    if len(response.content) > MAX_BYTES:
        raise ValueError('响应过大，请缩小查询范围')
    value = response.json()
    if not isinstance(value, (dict, list)):
        raise ValueError('响应必须是 JSON 对象或数组')
    return value


def http_call(connection, tool, arguments):
    from urllib.parse import quote
    headers, secret = auth_headers(connection)
    path = tool['path']
    for name, arg in tool.get('path_params', {}).items():
        if arg not in arguments:
            raise ValueError('缺少路径参数 ' + arg)
        path = path.replace('{' + name + '}', quote(str(arguments[arg]), safe=''))
    if '{' in path or '}' in path:
        raise ValueError('路径参数未配置')
    query = {name: arguments[arg] for name, arg in tool.get('query_params', {}).items() if arg in arguments}
    if secret and connection.get('auth_type') == 'query':
        query[connection['auth_name']] = secret
    body = {k: v for k, v in arguments.items() if k not in set(tool.get('query_params', {}).values()) | set(tool.get('path_params', {}).values())} if tool['method'] == 'POST' else None
    try:
        with httpx.Client(trust_env=use_environment_proxy(connection['base_url']), timeout=connection.get('timeout', 30), follow_redirects=False) as client:
            response = client.request(tool['method'], connection['base_url'] + path, params=query, json=body, headers={**tool.get('headers', {}), **headers})
        value = redact(parse_json_response(response), [secret])
        for part in tool.get('response_path', '').split('.'):
            if part:
                value = value[int(part)] if isinstance(value, list) else value[part]
        return value
    except httpx.TimeoutException:
        raise ValueError('请求超时，结果不明；不会自动重发') from None
    except httpx.HTTPStatusError as exc:
        raise ValueError(f'服务返回 HTTP {exc.response.status_code}；不会自动重发') from None
    except (httpx.HTTPError, KeyError, IndexError, TypeError, json.JSONDecodeError):
        raise ValueError('服务连接失败或响应映射非法') from None


class MCPClient:
    """Streamable HTTP JSON-RPC with initialization, session and SSE support."""
    def __init__(self, connection):
        self.connection = connection
        self.headers, self.secret = auth_headers(connection)
        self.headers['Accept'] = 'application/json, text/event-stream'
        import time
        self.deadline = time.monotonic() + connection.get('timeout', 30)
        self.counter = 0
        self.client = httpx.Client(trust_env=use_environment_proxy(connection['base_url']), timeout=connection.get('timeout', 30), follow_redirects=False)

    def __enter__(self):
        try:
            result = self.rpc('initialize', {'protocolVersion': '2025-03-26', 'capabilities': {}, 'clientInfo': {'name': 'TradeAI', 'version': '0.1'}})
            if result.get('protocolVersion') not in ('2024-11-05', '2025-03-26', '2025-06-18') or 'tools' not in result.get('capabilities', {}):
                raise ValueError('服务未声明受支持的 MCP 工具能力')
            self.headers['MCP-Protocol-Version'] = result['protocolVersion']
            self.rpc('notifications/initialized', notification=True)
            return self
        except BaseException:
            self.client.close()
            raise

    def __exit__(self, *args):
        self.client.close()

    def rpc(self, method, params=None, notification=False):
        self.counter += 1
        payload = {'jsonrpc': '2.0', 'method': method}
        if not notification:
            payload['id'] = self.counter
        if params is not None:
            payload['params'] = params
        import time
        try:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError('MCP 连接超过总时限')
            with self.client.stream('POST', self.connection['base_url'], json=payload, headers=self.headers, timeout=remaining) as response:
                response.raise_for_status()
                if response.headers.get('mcp-session-id'):
                    self.headers['Mcp-Session-Id'] = response.headers['mcp-session-id']
                if notification and response.status_code in (200, 202, 204):
                    return {}
                size = 0
                result = None
                if 'text/event-stream' in response.headers.get('content-type', ''):
                    import codecs
                    decoder = codecs.getincrementaldecoder('utf-8')()
                    buffer, data_lines = '', []
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > MAX_BYTES or time.monotonic() >= self.deadline:
                            raise ValueError('MCP 流式响应超过大小或时间限制')
                        buffer += decoder.decode(chunk)
                        while '\n' in buffer:
                            line, buffer = buffer.split('\n', 1)
                            line = line.rstrip('\r')
                            if line.startswith('data:'):
                                data_lines.append(line[5:].lstrip(' '))
                            elif not line and data_lines:
                                message = json.loads('\n'.join(data_lines))
                                data_lines = []
                                if isinstance(message, dict) and message.get('id') == self.counter:
                                    result = message
                                    break
                        if result is not None:
                            break
                else:
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        size += len(chunk)
                        if size > MAX_BYTES or time.monotonic() >= self.deadline:
                            raise ValueError('MCP 响应超过大小或时间限制')
                        raw.extend(chunk)
                    result = json.loads(raw)
                if not isinstance(result, dict) or result.get('jsonrpc') != '2.0' or result.get('id') != self.counter or 'error' in result:
                    raise ValueError('MCP 协议或调用响应非法')
                value = result.get('result')
                if not isinstance(value, dict):
                    raise ValueError('MCP 工具响应需要对象')
                return redact(value, [self.secret])
        except (httpx.HTTPError, KeyError, UnicodeError, json.JSONDecodeError):
            raise ValueError('MCP 请求失败或结果不明；不会自动重发') from None

    def discover(self):
        tools, cursor, seen = [], None, set()
        for _ in range(20):
            page = self.rpc('tools/list', {'cursor': cursor} if cursor else {})
            tools.extend(page.get('tools', []))
            cursor = page.get('nextCursor')
            if not cursor:
                return tools
            if cursor in seen:
                break
            seen.add(cursor)
        raise ValueError('MCP 工具分页超出限制或循环')


def import_openapi(store, connection_id, content):
    if len(content.encode()) > MAX_BYTES:
        raise ValueError('OpenAPI 文档过大')
    document = yaml.safe_load(content)
    if not isinstance(document, dict) or not str(document.get('openapi', '')).startswith('3.'):
        raise ValueError('需要 OpenAPI 3.x JSON/YAML 文档')
    def resolve(value):
        if isinstance(value, dict):
            if '$ref' in value:
                ref = value['$ref']
                if not ref.startswith('#/'):
                    raise ValueError('不支持外部 schema 引用')
                target = document
                for key in ref[2:].split('/'):
                    target = target[key.replace('~1', '/').replace('~0', '~')]
                # cyclic references are rejected below by recursion limit
                return resolve(target)
            return {k: resolve(v) for k, v in value.items()}
        if isinstance(value, list):
            return [resolve(x) for x in value]
        return value
    drafts = []
    try:
        for path, path_item in document.get('paths', {}).items():
            for method in ('get', 'post'):
                if method not in path_item:
                    continue
                op = resolve(path_item[method])
                params = resolve(path_item.get('parameters', [])) + op.get('parameters', [])
                schema = {'type': 'object', 'properties': {}, 'required': []}
                query, paths = {}, {}
                for param in params:
                    if param.get('in') not in ('query', 'path'):
                        continue
                    key = param['name']
                    schema['properties'][key] = param.get('schema', {})
                    if param.get('required') or param['in'] == 'path':
                        schema['required'].append(key)
                    (query if param['in'] == 'query' else paths)[key] = key
                if method == 'post':
                    body_schema = op.get('requestBody', {}).get('content', {}).get('application/json', {}).get('schema')
                    if body_schema:
                        if params:
                            raise ValueError('首期 POST body 与路径/查询参数请手动分别配置')
                        schema = body_schema
                name = op.get('operationId') or re.sub('[^a-zA-Z0-9_]', '_', method + path)
                draft = validate_tool(store, {'name': name, 'description': op.get('summary', ''), 'kind': 'http', 'connection_id': connection_id, 'method': method.upper(), 'path': path, 'query_params': query, 'path_params': paths, 'input_schema': schema})
                drafts.append(draft)
        if len({d['name'] for d in drafts}) != len(drafts):
            raise ValueError('导入的 operationId 重复')
    except (KeyError, TypeError, RecursionError):
        raise ValueError('OpenAPI schema 非法或存在循环引用') from None
    return [store.save('tools', draft) for draft in drafts]
