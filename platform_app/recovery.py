"""Single-worker ownership and explicit recovery with unknown-call protection."""
import fcntl
import json
from datetime import datetime, timezone
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter

from .store import now


@contextmanager
def worker_lock(store, owner="worker"):
    path = Path(str(Path(store.path).resolve()) + '.' + owner + '.lock')
    with path.open('a+') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('该数据库已有工作进程，不能重复启动') from None
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def mark_interrupted(store, executor='worker'):
    # Called only after obtaining the OS lock, proving previous worker ownership ended.
    with store.db() as db:
        db.execute('BEGIN IMMEDIATE')
        rows = db.execute("SELECT body FROM runs WHERE status='running'").fetchall()
        ids = []
        for row in rows:
            run = json.loads(row[0])
            if (run.get('executor') or 'worker') != executor:
                continue
            if run.get('attempt_started_at'):
                elapsed = (datetime.now(timezone.utc) - datetime.fromisoformat(run['attempt_started_at'])).total_seconds()
                run['elapsed_seconds'] = run.get('elapsed_seconds', 0) + max(0, elapsed)
            run.update(status='interrupted', error='工作进程中断；请检查调用记录后选择恢复或重跑', interrupted_at=now())
            db.execute('UPDATE runs SET status=?,body=? WHERE id=?', ('interrupted',json.dumps(run,ensure_ascii=False),run['id']))
            db.execute("UPDATE calls SET status='unknown' WHERE run_id=? AND status='pending'",(run['id'],))
            # A local pure research stage can be replayed from frozen inputs.
            # Keep the interrupted attempt visible. Remote calls retain unknown status.
            pure_tools = [k for k,v in run.get('snapshot',{}).get('tools',{}).items() if v.get('kind') == 'quant']
            for tool_id in pure_tools:
                db.execute("""UPDATE calls SET status='interrupted_local' WHERE run_id=? AND status='unknown'
                           AND json_extract(body,'$.tool_id')=? AND json_extract(body,'$.kind')='tool'""",
                           (run['id'], tool_id))
            ids.append(run['id'])
    for run_id in ids:
        store.event(run_id, 'interrupted')
    return ids


def router(store):
    api = APIRouter(prefix='/api/v1')

    @api.post('/runs/{run_id}/resume')
    def resume(run_id: str):
        with store.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT body FROM runs WHERE id=?',(run_id,)).fetchone()
            if not row:
                raise KeyError('任务不存在')
            run = json.loads(row[0])
            if run['status'] != 'interrupted':
                raise ValueError('只能恢复已确认中断的任务')
            calls = db.execute('SELECT node_id,status,body FROM calls WHERE run_id=?',(run_id,)).fetchall()
            for call in calls:
                if call['status'] in ('pending','unknown'):
                    raise ValueError('存在结果不明的请求，禁止恢复重发；请核查服务方记录，必要时手动新建任务')
                node_complete = run.get('nodes', {}).get(call['node_id'], {}).get('status') == 'completed'
                if not node_complete and not json.loads(call['body']).get('request_hash'):
                    raise ValueError('旧调用记录缺少可复用标识，不能安全恢复；可明确选择重新运行')
            for node in run.get('nodes',{}).values():
                if node['status'] == 'running':
                    node['status'] = 'pending'
            run['status'] = 'queued'
            run.pop('error',None)
            run['resume_count'] = run.get('resume_count',0)+1
            db.execute('UPDATE runs SET status=?,body=? WHERE id=?',('queued',json.dumps(run,ensure_ascii=False),run_id))
        store.event(run_id, 'resume_requested')
        return run

    @api.get('/system/status')
    def status():
        try:
            with worker_lock(store):
                active = False
        except ValueError:
            active = True
        return {'worker_active':active,'database':str(Path(store.path).resolve()),'recovery_policy':'completed_only',
                'legacy_ui':'maintained_primary_interface'}
    return api
