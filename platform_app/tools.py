"""Single audited entry point for all executable capabilities."""
import json
from .store import now, uid

BUILTINS = [
    {'id':'research.oos','name':'样本外与参数研究','kind':'research','enabled':True,'description':'执行已冻结窗口和参数邻域的研究，不调用模型。','input_schema':{'type':'object','properties':{'study_id':{'type':'string'},'version':{'type':'integer','minimum':1}},'required':['study_id','version'],'additionalProperties':False}},
    {'id':'research.evaluate','name':'研究员增量评测','kind':'research','enabled':True,'description':'用冻结证据与预算比较规则、单Agent、多Agent，真实模型调用可能计费。','input_schema':{'type':'object','properties':{'benchmark_id':{'type':'string'},'version':{'type':'integer','minimum':1}},'required':['benchmark_id','version'],'additionalProperties':False}},
    {'id':'builtin.read_artifact','name':'读取本任务成果片段','kind':'builtin','enabled':True,
     'description':'读取本次任务已保存大结果的文本片段；不能读取其他任务的成果。',
     'input_schema':{'type':'object','properties':{'artifact_id':{'type':'string'},'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':8000}},'required':['artifact_id'],'additionalProperties':False}},
    {'id': 'builtin.echo', 'name': '输入整理', 'kind': 'builtin', 'enabled': True, 'input_schema': {'type': 'object'}, 'description': '整理输入，验证任务和成果链路'},
]

DEFAULT_ACCOUNTS = [
    ('preset-conservative', {
        'name': '稳健研究账户（示例）', 'cash': 50000, 'positions': [],
        'policy': {'max_position_pct': 15, 'max_exposure_pct': 60, 'risk_per_trade_pct': .5,
                   'commission_rate': .0003, 'minimum_commission': 5},
    }),
    ('preset-balanced', {
        'name': '平衡研究账户（示例）', 'cash': 100000, 'positions': [],
        'policy': {'max_position_pct': 25, 'max_exposure_pct': 80, 'risk_per_trade_pct': 1,
                   'commission_rate': .0003, 'minimum_commission': 5},
    }),
    ('preset-growth', {
        'name': '进取研究账户（示例）', 'cash': 200000, 'positions': [],
        'policy': {'max_position_pct': 35, 'max_exposure_pct': 90, 'risk_per_trade_pct': 1.5,
                   'commission_rate': .0003, 'minimum_commission': 5},
    }),
]


def seed(store):
    from .finance.service import BUILTINS as FINANCIAL_BUILTINS
    from .finance.quant import TOOLS as QUANT_TOOLS
    for tool in BUILTINS + FINANCIAL_BUILTINS + QUANT_TOOLS:
        try:
            existing = store.get('tools', tool['id'])
            if any(existing.get(key) != value for key, value in tool.items()):
                # Built-in definitions are versioned on upgrade, preserving old run snapshots.
                store.save('tools', tool, tool['id'])
        except KeyError:
            store.save('tools', tool, tool['id'])
    if not store.list('accounts'):
        from .finance.rules import Account
        for object_id, value in DEFAULT_ACCOUNTS:
            account = Account.model_validate(value).model_dump()
            store.save('accounts', {'account': account, 'system_preset': True}, object_id)


def execute(store, run, node_id, tool_id, arguments, reserve=None):
    if tool_id not in run['snapshot']['tools']:
        raise ValueError('工具未获任务授权')
    tool = run['snapshot']['tools'][tool_id]
    if not tool.get('enabled'):
        raise ValueError('工具尚未启用')
    from jsonschema import validate
    from jsonschema.exceptions import ValidationError, SchemaError
    try:
        validate(arguments, tool.get('input_schema', {'type': 'object'}))
    except ValidationError:
        raise ValueError('工具输入校验失败，请检查必填字段、类型及参数名') from None
    except SchemaError:
        raise ValueError('工具输入定义非法，请重新核对工具配置') from None
    from .execution import request_hash, lookup, begin, finish
    connection = run['snapshot']['connections'].get(tool.get('connection_id'), {})
    key = request_hash('tool', {'tool': tool, 'connection': {k:v for k,v in connection.items() if k != 'timeout'}}, arguments)
    cached = lookup(store, run['id'], node_id, key)
    if cached:
        store.event(run['id'], 'tool_reused', node_id=node_id, call_id=cached[0])
        return {k:v for k,v in cached[1].items() if k != 'request_hash'}
    if reserve:
        reserve('tool')
    call_id = begin(store, run['id'], node_id, key, {'kind':'tool','tool_id':tool_id})
    store.event(run['id'], 'tool_started', node_id=node_id, tool_id=tool_id, call_id=call_id)
    try:
        if tool_id == 'builtin.echo':
            data = {'input': arguments, 'message': '内置工具已完成输入整理'}
        elif tool_id == 'builtin.read_artifact':
            artifact = store.read_artifact(arguments['artifact_id'], run['id'])
            text = json.dumps(artifact['data'], ensure_ascii=False)
            offset, limit = arguments.get('offset', 0), arguments.get('limit', 4000)
            data = {'content':text[offset:offset+limit], 'total_characters':len(text), 'offset':offset,
                    'next_offset':offset+limit if offset+limit < len(text) else None}
        elif tool['kind'] == 'quant':
            from .finance.quant import run_stage
            data = run_stage(store,run,tool_id,arguments)
        elif tool_id == 'research.oos':
            from .finance.research import execute as research_execute
            data = research_execute(store,run,arguments)
        elif tool_id == 'research.evaluate':
            from .finance.evaluation import execute as evaluation_execute
            data = evaluation_execute(store,run,arguments)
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
        serialized = json.dumps(data, ensure_ascii=False)
        if len(serialized.encode()) > 64000:
            artifact = store.artifact(run['id'], tool.get('name',tool_id)+' · 完整结果',data,slot='call:'+call_id)
            data = {'storage':'tradeai_artifact_v1', 'artifact_ref':artifact['id'], 'preview':serialized[:4000], 'bytes':len(serialized.encode()),
                    'complete_in_context':False, 'note':'完整结果已保存。可在成果档案查看；Agent 需授权读取本任务成果工具才能读取后续片段。'}
        result = {'success': True, 'data': data, 'error': None, 'source': {'tool_id': tool_id, 'version': tool['version'], 'at': now()}}
    except Exception as exc:
        result = {'success': False, 'data': None, 'error': str(exc), 'source': {'tool_id': tool_id, 'at': now()}}
    # HTTP/MCP failures may have reached a remote service; never retry them automatically.
    uncertain = not result['success'] and tool['kind'] in ('http', 'mcp')
    finish(store, call_id, key, result, 'unknown' if uncertain else 'completed')
    store.event(run['id'], 'tool_completed', node_id=node_id, call_id=call_id, success=result['success'])
    return result


def test_model(connection):
    import httpx
    from .security import get_secret, use_environment_proxy
    key = get_secret(connection.get('credential_ref'))
    headers = {'Authorization': f'Bearer {key}'} if key else {}
    try:
        response = httpx.get(connection['base_url'] + '/models', headers=headers, trust_env=use_environment_proxy(connection['base_url']), timeout=connection.get('timeout', 30))
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get('data'), list):
            raise ValueError('模型列表响应不符合兼容协议')
        return {'success': True, 'models': [x.get('id') for x in data['data'] if isinstance(x, dict)]}
    except (httpx.HTTPError, ValueError):
        return {'success': False, 'error': '模型连接测试失败，请检查地址、权限与响应格式'}
