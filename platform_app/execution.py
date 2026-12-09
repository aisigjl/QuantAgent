"""Durable request identity and conservative replay of completed calls only."""
import hashlib
import json
from decimal import Decimal

from .store import uid, now


def request_hash(kind, configuration, payload):
    # Deadlines vary during recovery; identity follows frozen definitions and inputs.
    config = {k: v for k, v in configuration.items() if k != 'timeout'}
    raw = json.dumps([kind, config, payload], sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def lookup(store, run_id, node_id, key):
    with store.db() as db:
        rows = db.execute('SELECT id,status,body FROM calls WHERE run_id=? AND node_id=? ORDER BY rowid', (run_id,node_id)).fetchall()
    for row in rows:
        body = json.loads(row['body'])
        if row['status'] == 'interrupted_local':
            continue
        if body.get('request_hash') == key:
            if row['status'] != 'completed':
                raise ValueError('相同请求结果不明，禁止自动重发；请先核查服务方记录')
            return row['id'], body
    return None


def begin(store, run_id, node_id, key, metadata):
    call_id = uid()
    body = {'request_hash': key, 'started_at': now(), **metadata}
    with store.db() as db:
        db.execute('INSERT INTO calls VALUES (?,?,?,?,?)', (call_id,run_id,node_id,'pending',json.dumps(body,ensure_ascii=False)))
    return call_id


def finish(store, call_id, key, body, status='completed'):
    with store.db() as db:
        db.execute('UPDATE calls SET status=?,body=? WHERE id=?', (status,json.dumps({**body,'request_hash':key},ensure_ascii=False),call_id))


def usage_summary(store, run_id):
    with store.db() as db:
        rows = db.execute('SELECT status,body FROM calls WHERE run_id=?', (run_id,)).fetchall()
        record = db.execute('SELECT body FROM runs WHERE id=?', (run_id,)).fetchone()
    result = {'calls':len(rows),'model_calls':0,'tool_calls':0,'prompt_tokens':0,'completion_tokens':0,
              'cost':0,'cost_status':'no_model_calls','currency':None,'unknown_calls':0,'tokens_known':True}
    total, complete, currency = Decimal(0), True, None
    amounts = {}
    legacy = json.loads(record[0]) if record else {}
    if not rows and 'model' in legacy.get('snapshot', {}):
        # Earlier document-draft runs billed a model without a per-call trace.
        count = legacy.get('usage', {}).get('calls', 0)
        result.update(calls=count, model_calls=count, cost=None, cost_status='legacy_untracked')
        return result
    for row in rows:
        body=json.loads(row['body'])
        if row['status'] in ('pending','unknown'):
            result['unknown_calls']+=1
        if body.get('kind')!='model':
            result['tool_calls']+=1
            continue
        result['model_calls']+=1
        tokens=body.get('usage',{})
        for name in ('prompt_tokens','completion_tokens'):
            if name not in tokens: result['tokens_known']=False
            value=tokens.get(name,0)
            if type(value) is int and value>=0:result[name]+=value
        price=body.get('pricing')
        if row['status']!='completed' or not price or any(type(tokens.get(k)) is not int for k in ('prompt_tokens','completion_tokens')):
            complete=False
            continue
        if currency and currency!=price['currency']:
            complete=False
        currency=currency or price['currency']
        amount=(Decimal(tokens['prompt_tokens'])*Decimal(str(price['input_per_million']))+
                Decimal(tokens['completion_tokens'])*Decimal(str(price['output_per_million'])))/1_000_000
        total+=amount
        amounts[price['currency']]=amounts.get(price['currency'],Decimal(0))+amount
    if result['model_calls']:
        result.update(cost=float(total) if complete else None,known_cost=float(total) if len(amounts)<=1 else None,currency=currency if len(amounts)<=1 else None,
                      cost_breakdown={k:float(v) for k,v in amounts.items()},
                      cost_status='estimated' if complete else 'unpriced_or_incomplete')
    return result
