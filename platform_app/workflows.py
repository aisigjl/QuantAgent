"""Validated DAG publications and durable bounded parallel execution."""
import copy
import json
import operator
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from fastapi import APIRouter
from pydantic import BaseModel, Field

from .agents import agent_snapshot, run_agent, BudgetExceeded, RunCancelled
from .runtime import snapshot
from .store import now
from .tools import execute

KINDS = {'input', 'agent', 'tool', 'condition', 'join', 'approval', 'output'}
OPS = {'eq': operator.eq, 'ne': operator.ne, 'gt': operator.gt, 'gte': operator.ge,
       'lt': operator.lt, 'lte': operator.le, 'contains': lambda a, b: b in a}
TERMINAL = {'completed', 'skipped'}


class WorkflowDraft(BaseModel):
    id: str | None = None
    name: str = Field(min_length=1, max_length=200)
    nodes: list[dict] = Field(min_length=1, max_length=100)
    edges: list[dict] = Field(default_factory=list, max_length=400)
    max_parallel: int = Field(default=3, ge=1, le=3)
    max_calls: int = Field(default=50, ge=0, le=500)
    timeout_seconds: int = Field(default=600, ge=1, le=7200)


class WorkflowRun(BaseModel):
    acknowledge_unknown: bool = False
    input: dict = Field(default_factory=dict)
    title: str = Field(default='流程任务', max_length=200)
    request_key: str | None = Field(default=None, max_length=100)


def refs(value):
    if isinstance(value, dict):
        if '$ref' in value:
            if len(value) != 1 or not isinstance(value['$ref'], str):
                raise ValueError('引用必须为单独的 $ref 字符串')
            yield value['$ref']
        else:
            for child in value.values():
                yield from refs(child)
    elif isinstance(value, list):
        for child in value:
            yield from refs(child)


def validate_graph(store, draft):
    nodes, incoming, outgoing = {}, {}, {}
    for node in draft['nodes']:
        key = node.get('id', '')
        if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,79}', key) or key in nodes:
            raise ValueError('节点 ID 必须唯一，且只包含英文、数字、横线、下划线')
        if not isinstance(node.get('type'), str) or node['type'] not in KINDS or not isinstance(node.get('config', {}), dict):
            raise ValueError('未知节点类型或配置非法')
        nodes[key], incoming[key], outgoing[key] = node, [], []
    seen = set()
    for edge in draft['edges']:
        source, target = edge.get('source'), edge.get('target')
        if not isinstance(source, str) or not isinstance(target, str) or source not in nodes or target not in nodes or (source, target) in seen:
            raise ValueError('连线引用未知节点或存在重复连线')
        seen.add((source, target))
        if nodes[source]['type'] == 'condition':
            if edge.get('branch') not in ('true', 'false'):
                raise ValueError('条件节点连线必须选择 true/false 分支')
        elif edge.get('branch') is not None:
            raise ValueError('只有条件节点可以设置分支')
        incoming[target].append(source)
        outgoing[source].append(target)
    roots = [k for k in nodes if not incoming[k]]
    if len(roots) != 1 or nodes[roots[0]]['type'] != 'input' or sum(n['type'] == 'input' for n in nodes.values()) != 1:
        raise ValueError('流程需要唯一输入起点，所有节点必须连接到该起点')
    degree = {k: len(v) for k, v in incoming.items()}
    ready, order, ancestors = list(roots), [], {}
    while ready:
        key = ready.pop(0)
        order.append(key)
        ancestors[key] = set(incoming[key])
        for parent in incoming[key]:
            ancestors[key].update(ancestors[parent])
        for target in outgoing[key]:
            degree[target] -= 1
            if degree[target] == 0:
                ready.append(target)
    if len(order) != len(nodes):
        raise ValueError('流程不能包含循环或脱离起点的节点')
    frozen = {'tools': {}, 'agents': {}, 'skills': {}, 'connections': {}}
    for key in order:
        node = nodes[key]
        config = node.get('config', {})
        if not outgoing[key] and node['type'] != 'output':
            raise ValueError('每条路径必须连接到成果输出节点')
        if node['type'] == 'output' and outgoing[key]:
            raise ValueError('成果输出节点不能再连接后续节点')
        if node['type'] == 'condition':
            if not isinstance(config.get('op'), str) or config['op'] not in OPS or 'left' not in config or 'right' not in config:
                raise ValueError('条件需要预设比较操作及左右值')
            branches = {e.get('branch') for e in draft['edges'] if e['source'] == key}
            if branches != {'true', 'false'}:
                raise ValueError('条件节点需要同时连接真、假分支')
        if node['type'] in ('tool', 'agent'):
            if not isinstance(config.get('arguments', {}), dict):
                raise ValueError('节点输入需要对象或对象引用')
            if node['type'] == 'tool':
                if not isinstance(config.get('tool_id'), str) or not config['tool_id']:
                    raise ValueError('工具节点必须选择已启用工具')
                part = snapshot(store, config['tool_id'])
                if not list(refs(config.get('arguments', {}))):
                    from jsonschema import validate
                    from jsonschema.exceptions import ValidationError
                    try:
                        validate(config.get('arguments', {}), part['tools'][config['tool_id']].get('input_schema', {}))
                    except ValidationError:
                        raise ValueError('工具节点参数不符合工具输入要求') from None
            else:
                if not isinstance(config.get('agent_id'), str) or not config['agent_id']:
                    raise ValueError('Agent 节点必须选择角色')
                part = agent_snapshot(store, store.get('agents', config['agent_id']))
            for kind in frozen:
                frozen[kind].update(part[kind])
        for reference in refs(config):
            bits = reference.split('.')
            if bits[0] == 'input':
                continue
            if len(bits) < 2 or bits[0] != 'nodes' or bits[1] not in ancestors[key]:
                raise ValueError('节点引用只能读取任务输入或当前节点的上游结果')
    return frozen


def resolve(value, context, store=None, run_id=None, materialize_leaf=True):
    if isinstance(value, dict):
        if '$ref' in value:
            current = context
            for part in value['$ref'].split('.'):
                if store and isinstance(current, dict) and current.get('storage') == 'tradeai_artifact_v1':
                    current = store.read_artifact(current['artifact_ref'], run_id)['data']
                if isinstance(current, dict) and part in current:
                    current = current[part]
                elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
                    current = current[int(part)]
                else:
                    raise ValueError('输入引用不存在：' + value['$ref'])
            if materialize_leaf and store and isinstance(current, dict) and current.get('storage') == 'tradeai_artifact_v1':
                current = store.read_artifact(current['artifact_ref'], run_id)['data']
            return copy.deepcopy(current)
        return {k: resolve(v, context, store, run_id, materialize_leaf) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, context, store, run_id, materialize_leaf) for v in value]
    return value


def router(store):
    api = APIRouter(prefix='/api/v1')

    @api.get('/workflows')
    def drafts():
        return store.list('workflows')

    @api.post('/workflows')
    def save(body: WorkflowDraft):
        # Incomplete graphs can be saved for later editing; publish is the gate.
        return store.save('workflows', body.model_dump(exclude={'id'}), body.id)

    @api.post('/workflows/{workflow_id}/publish')
    def publish(workflow_id: str):
        draft = store.get('workflows', workflow_id)
        frozen = validate_graph(store, draft)
        return store.save('workflow_versions', {'workflow_id': workflow_id, 'draft_version': draft['version'],
                          'name': draft['name'], 'graph': draft, 'snapshot': frozen})

    @api.get('/workflow-versions')
    def publications():
        return store.list('workflow_versions')

    @api.post('/workflow-versions/{version_id}/runs', status_code=201)
    def start(version_id: str, body: WorkflowRun):
        version = store.get('workflow_versions', version_id)
        return store.new_run({**body.model_dump(exclude={'request_key', 'acknowledge_unknown'}), 'kind': 'workflow',
                              'workflow_version_id': version_id, 'snapshot': {**version['snapshot'], 'workflow': version['graph']}}, body.request_key)

    @api.post('/runs/{run_id}/rerun', status_code=201)
    def rerun(run_id: str, body: WorkflowRun):
        previous = store.run(run_id)
        if previous['usage'].get('unknown_calls') and not body.acknowledge_unknown:
            raise ValueError('旧任务存在结果不明的请求；重跑可能重复操作或计费，需要明确确认')
        if previous['status'] not in ('succeeded', 'failed', 'cancelled', 'interrupted', 'paused_budget'):
            raise ValueError('请先等待任务结束或取消任务')
        return store.new_run({key: value for key, value in {
            **{k: previous[k] for k in ('kind', 'snapshot', 'agent_id', 'tool_id', 'workflow_version_id', 'capability_draft_format', 'financial_kind', 'demo', 'case_id', 'case_version', 'case_template', 'context', 'origin', 'evaluation_id', 'nl_config', 'mounted_skills_snapshot') if k in previous},
            'title': body.title, 'input': body.input if 'input' in body.model_fields_set else previous['input'],
            'rerun_of': run_id}.items()}, body.request_key)

    @api.post('/runs/{run_id}/approvals/{node_id}')
    def approve(run_id: str, node_id: str, body: dict):
        if type(body.get('approved')) is not bool:
            raise ValueError('请明确选择通过或拒绝')
        with store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body FROM runs WHERE id=?', (run_id,)).fetchone()
            if not row:
                raise KeyError('任务不存在')
            run = json.loads(row[0])
            existing = run.get('approvals', {}).get(node_id)
            if existing:
                if existing['approved'] != body['approved']:
                    raise ValueError('该确认已经作出，不能覆盖')
                return run
            if run['status'] != 'waiting_approval' or run.get('nodes', {}).get(node_id, {}).get('status') != 'waiting_approval':
                raise ValueError('此节点当前不等待确认')
            run.setdefault('approvals', {})[node_id] = {'approved': body['approved'], 'at': now()}
            run['status'] = 'queued' if body['approved'] else 'cancelled'
            if not body['approved']:
                run['nodes'][node_id]['status'] = 'rejected'
            db.execute('UPDATE runs SET status=?,body=? WHERE id=?', (run['status'], json.dumps(run, ensure_ascii=False), run_id))
        store.event(run_id, 'approval_decided', node_id=node_id, approved=body['approved'])
        return run

    return api


def process_workflow(store, run):
    graph = run['snapshot']['workflow']
    states = run.setdefault('nodes', {n['id']: {'status': 'pending'} for n in graph['nodes']})
    run.setdefault('approvals', {})
    run['usage'].setdefault('model_calls', 0)
    run['usage'].setdefault('tool_calls', 0)
    run['usage'].setdefault('prompt_tokens', 0)
    run['usage'].setdefault('completion_tokens', 0)
    nodes = {n['id']: n for n in graph['nodes']}
    incoming = {key: [e for e in graph['edges'] if e['target'] == key] for key in nodes}
    lock = threading.Lock()
    deadline = time.monotonic() + max(0, graph['timeout_seconds'] - run.get('elapsed_seconds', 0))
    started = time.monotonic()

    def persist():
        store.update_run(run)

    def check():
        if store.run(run['id'])['status'] == 'cancelled':
            raise RunCancelled('任务已取消')
        if time.monotonic() >= deadline:
            raise BudgetExceeded('流程达到时间预算')

    def reserve(kind):
        with lock:
            check()
            if run['usage']['calls'] >= graph['max_calls']:
                raise BudgetExceeded('流程达到调用预算')
            run['usage']['calls'] += 1
            run['usage'][kind + '_calls'] += 1
            if kind == 'model':
                run['usage']['cost'], run['usage']['cost_status'] = None, 'unpriced'
            persist()

    def active(edge):
        source = edge['source']
        if states[source]['status'] != 'completed':
            return False
        if nodes[source]['type'] == 'condition':
            return edge['branch'] == ('true' if run['outputs'][source]['matched'] else 'false')
        return True

    def execute_node(key, context, parents):
        check()
        node = nodes[key]
        config = resolve(node.get('config', {}), context, store, run['id'], materialize_leaf=node['type'] != 'agent')
        kind = node['type']
        if kind == 'input':
            return copy.deepcopy(run['input'])
        if kind == 'condition':
            try:
                return {'matched': bool(OPS[config['op']](config['left'], config['right']))}
            except (TypeError, KeyError):
                raise ValueError('条件值类型不支持所选比较') from None
        if kind == 'join':
            return parents
        if kind == 'approval':
            return {'approved': True, 'input': parents}
        if kind == 'output':
            return config.get('value', parents)
        # Every parallel node receives private input/results and only its own permissions.
        local = {'id': run['id'], 'status': 'running', 'input': config.get('arguments', {}), 'outputs': {},
                 'usage': {'calls': 0, 'cost': 0}, 'snapshot': copy.deepcopy(run['snapshot'])}
        if kind == 'tool':
            connection_id = local['snapshot']['tools'][config['tool_id']].get('connection_id')
            if connection_id:
                connection = local['snapshot']['connections'][connection_id]
                connection['timeout'] = min(connection.get('timeout', 30), max(.1, deadline - time.monotonic()))
            result = execute(store, local, key, config['tool_id'], local['input'], reserve=reserve)
            if not result['success']:
                raise ValueError(result['error'])
            return result
        local['agent_id'] = config['agent_id']
        agent = local['snapshot']['agents'][config['agent_id']]
        agent['timeout_seconds'] = min(agent['timeout_seconds'], max(.1, deadline - time.monotonic()))
        local['snapshot']['tools'] = {k: local['snapshot']['tools'][k] for k in agent['tool_ids']}
        local['snapshot']['skills'] = {k: local['snapshot']['skills'][k] for k in agent['skill_ids']}
        latest = {name: states[key].get('usage', {}).get(name, 0) for name in ('prompt_tokens', 'completion_tokens')}

        def progress(child):
            with lock:
                states[key]['usage'] = copy.deepcopy(child['usage'])
                for metric in latest:
                    current = child['usage'].get(metric, 0)
                    run['usage'][metric] += current - latest[metric]
                    latest[metric] = current
                persist()
        return run_agent(store, local, key, persist=progress, reserve=reserve)

    try:
        with ThreadPoolExecutor(max_workers=graph['max_parallel']) as pool:
            while True:
                check()
                ready = []
                for key, node in nodes.items():
                    state = states[key]
                    if state['status'] in TERMINAL:
                        continue
                    edges = incoming[key]
                    if not all(states[e['source']]['status'] in TERMINAL for e in edges):
                        continue
                    selected = [e for e in edges if active(e)]
                    if edges and not selected:
                        state['status'] = 'skipped'
                        store.event(run['id'], 'node_skipped', node_id=key)
                        continue
                    if node['type'] == 'approval' and key not in run['approvals']:
                        if state['status'] != 'waiting_approval':
                            state.update(status='waiting_approval', input={e['source']: copy.deepcopy(run['outputs'][e['source']]) for e in selected},
                                         prompt=node.get('config', {}).get('prompt', '请确认是否继续'))
                            store.event(run['id'], 'approval_requested', node_id=key)
                        continue
                    ready.append((key, selected))
                if not ready:
                    if all(s['status'] in TERMINAL for s in states.values()):
                        run['status'] = 'succeeded'
                        data = {k: run['outputs'][k] for k, node in nodes.items() if node['type'] == 'output' and states[k]['status'] == 'completed'}
                        if not data:
                            raise ValueError('流程没有产出选中分支的成果')
                        check()
                        artifact = store.artifact(run['id'], run['title'], data)
                        run['artifact_id'] = artifact['id']
                    elif any(s['status'] == 'waiting_approval' for s in states.values()):
                        run['status'] = 'waiting_approval'
                    else:
                        raise ValueError('流程无法继续，请检查节点状态')
                    break
                # Schedule bounded waves; every result is persisted before descendants use it.
                futures = {}
                for key, selected in ready[:graph['max_parallel']]:
                    states[key]['status'] = 'running'
                    store.event(run['id'], 'node_started', node_id=key)
                    context = copy.deepcopy({'input': run['input'], 'nodes': run['outputs']})
                    parents = {e['source']: copy.deepcopy(run['outputs'][e['source']]) for e in selected}
                    futures[pool.submit(execute_node, key, context, parents)] = key
                with lock:
                    persist()
                errors = []
                for future in as_completed(futures):
                    key = futures[future]
                    try:
                        result = future.result()
                        serialized = json.dumps(result, ensure_ascii=False)
                        if len(serialized.encode()) > 64000:
                            artifact = store.artifact(run['id'], key+' · 完整节点结果', result, slot='node:'+key)
                            result = {'storage':'tradeai_artifact_v1','artifact_ref':artifact['id'],
                                      'preview':serialized[:4000],'complete_in_context':False}
                        with lock:
                            run['outputs'][key] = result
                            states[key]['status'] = 'completed'
                            if key not in run['completed']:
                                run['completed'].append(key)
                            persist()
                        store.event(run['id'], 'node_completed', node_id=key)
                    except Exception as exc:
                        with lock:
                            states[key].update(status='paused_budget' if isinstance(exc, BudgetExceeded) else 'failed', error=str(exc))
                            persist()
                        store.event(run['id'], 'node_failed', node_id=key, error=str(exc))
                        errors.append(exc)
                if errors:
                    raise errors[0]
    except Exception as exc:
        run['status'] = ('cancelled' if isinstance(exc, RunCancelled) else
                         'paused_budget' if isinstance(exc, BudgetExceeded) else 'failed')
        run['error'] = str(exc)
    finally:
        run['elapsed_seconds'] = run.get('elapsed_seconds', 0) + time.monotonic() - started
        persist()
        store.event(run['id'], store.run(run['id'])['status'])
