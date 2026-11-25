"""Single audited entry point for all executable capabilities."""
from .store import now, uid

BUILTINS = [
    {'id': 'builtin.echo', 'name': '输入整理', 'kind': 'builtin', 'enabled': True, 'input_schema': {'type': 'object'}, 'description': '整理输入，验证任务和成果链路'},
]


def seed(store):
    from .finance.service import BUILTINS as FINANCIAL_BUILTINS
    for tool in BUILTINS + FINANCIAL_BUILTINS:
        try:
            store.get('tools', tool['id'])
        except KeyError:
            store.save('tools', tool, tool['id'])


def execute(store, run, node_id, tool_id, arguments):
    if tool_id not in run['snapshot']['tools']:
        raise ValueError('工具未获任务授权')
    tool = run['snapshot']['tools'][tool_id]
    if not tool.get('enabled'):
        raise ValueError('工具尚未启用')
    from jsonschema import validate
    validate(arguments, tool.get('input_schema', {'type': 'object'}))
    call_id = uid()
    with store.db() as db:
        db.execute('INSERT INTO calls VALUES (?,?,?,?,?)', (call_id, run['id'], node_id, 'pending', '{}'))
    store.event(run['id'], 'tool_started', node_id=node_id, tool_id=tool_id, call_id=call_id)
    try:
        if tool_id == 'builtin.echo':
            data = {'input': arguments, 'message': '内置工具已完成输入整理'}
        elif tool['kind'] == 'financial':
            from .finance.service import execute_financial
            data = execute_financial(store, run, tool_id, arguments)
        elif tool['kind'] == 'http':
            from .capabilities import http_call
            data = http_call(run['snapshot']['connections'][tool['connection_id']], tool, arguments)
        elif tool['kind'] == 'mcp':
            from .capabilities import MCPClient
            with MCPClient(run['snapshot']['connections'][tool['connection_id']]) as client:
                data = client.rpc('tools/call', {'name': tool['remote_name'], 'arguments': arguments})
                if data.get('isError'):
                    raise ValueError('MCP 工具返回执行失败')
        else:
            raise ValueError('不支持的工具类型')
        result = {'success': True, 'data': data, 'error': None, 'source': {'tool_id': tool_id, 'version': tool['version'], 'at': now()}}
    except Exception as exc:
        result = {'success': False, 'data': None, 'error': str(exc), 'source': {'tool_id': tool_id, 'at': now()}}
    import json
    with store.db() as db:
        db.execute('UPDATE calls SET status=?,body=? WHERE id=?', ('completed', json.dumps(result, ensure_ascii=False), call_id))
    store.event(run['id'], 'tool_completed', node_id=node_id, call_id=call_id, success=result['success'])
    return result


def test_model(connection):
    import httpx
    from .security import get_secret
    key = get_secret(connection.get('credential_ref'))
    headers = {'Authorization': f'Bearer {key}'} if key else {}
    try:
        response = httpx.get(connection['base_url'] + '/models', headers=headers, timeout=connection.get('timeout', 30))
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get('data'), list):
            raise ValueError('模型列表响应不符合兼容协议')
        return {'success': True, 'models': [x.get('id') for x in data['data'] if isinstance(x, dict)]}
    except (httpx.HTTPError, ValueError):
        return {'success': False, 'error': '模型连接测试失败，请检查地址、权限与响应格式'}
