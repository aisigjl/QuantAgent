from .tools import execute


def snapshot(store, tool_id):
    tool = store.get('tools', tool_id)
    if not tool.get('enabled'):
        raise ValueError('工具尚未启用')
    connections = {}
    if tool.get('connection_id'):
        c = store.get('connections', tool['connection_id'])
        if tool.get('tested_connection_version') != c['version']:
            raise ValueError('连接已修改，需要重新测试工具')
        connections[c['id']] = c
    return {'tools': {tool_id: tool}, 'agents': {}, 'skills': {}, 'connections': connections}


def process(store, run):
    store.event(run['id'], 'running')
    try:
        result = execute(store, run, 'tool', run['tool_id'], run['input'])
        if store.run(run['id'])['status'] == 'cancelled':
            return
        run['usage']['calls'] += 1
        run['outputs']['tool'] = result
        if not result['success']:
            raise ValueError(result['error'])
        artifact = store.artifact(run['id'], run.get('title', '任务成果'), result['data'])
        run['artifact_id'] = artifact['id']
        run['status'] = 'succeeded'
    except Exception as exc:
        run['status'] = 'failed'
        run['error'] = str(exc)
    store.update_run(run)
    store.event(run['id'], run['status'])
