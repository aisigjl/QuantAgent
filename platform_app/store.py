import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid.uuid4().hex


class Store:
    def __init__(self, path=None):
        self.path = str(path or os.getenv('TRADEAI_DB', 'data/platform.sqlite3'))
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript('''
              PRAGMA journal_mode=WAL;
              CREATE TABLE IF NOT EXISTS objects (
                kind TEXT, id TEXT, version INTEGER, body TEXT NOT NULL,
                PRIMARY KEY(kind,id,version));
              CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, status TEXT NOT NULL, body TEXT NOT NULL,
                request_key TEXT UNIQUE, created_at TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS research_requests (
                request_key TEXT PRIMARY KEY, input_hash TEXT NOT NULL, run_id TEXT NOT NULL);
              CREATE INDEX IF NOT EXISTS recent_research ON research_requests(input_hash,run_id);
              CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, body TEXT NOT NULL);
              CREATE INDEX IF NOT EXISTS event_run ON events(run_id,seq);
              CREATE TABLE IF NOT EXISTS artifacts (
                id TEXT PRIMARY KEY, run_id TEXT, body TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS calls (
                id TEXT PRIMARY KEY, run_id TEXT, node_id TEXT, status TEXT, body TEXT NOT NULL);
            ''')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=20)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def save(self, kind, body, object_id=None, *, create_once=False):
        object_id = object_id or body.get('id') or uid()
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if create_once:
                existing = db.execute('SELECT body FROM objects WHERE kind=? AND id=? ORDER BY version LIMIT 1',
                                      (kind, object_id)).fetchone()
                if existing:
                    return json.loads(existing['body'])
            version = db.execute('SELECT COALESCE(MAX(version),0)+1 FROM objects WHERE kind=? AND id=?', (kind, object_id)).fetchone()[0]
            value = {**body, 'id': object_id, 'version': version, 'updated_at': now()}
            db.execute('INSERT INTO objects VALUES (?,?,?,?)', (kind, object_id, version, json.dumps(value, ensure_ascii=False)))
        return value

    def get(self, kind, object_id, version=None):
        with self.db() as db:
            row = db.execute('SELECT body FROM objects WHERE kind=? AND id=? AND (? IS NULL OR version=?) ORDER BY version DESC LIMIT 1', (kind, object_id, version, version)).fetchone()
        if row is None:
            raise KeyError(f'{kind}/{object_id} 不存在')
        return json.loads(row[0])

    def list(self, kind):
        with self.db() as db:
            rows = db.execute('SELECT o.body FROM objects o JOIN (SELECT id,MAX(version) v FROM objects WHERE kind=? GROUP BY id) m ON o.id=m.id AND o.version=m.v WHERE o.kind=? ORDER BY o.rowid DESC', (kind, kind)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def event(self, run_id, kind, **data):
        value = {'type': kind, 'at': now(), **data}
        with self.db() as db:
            cursor = db.execute('INSERT INTO events(run_id,body) VALUES (?,?)', (run_id, json.dumps(value, ensure_ascii=False)))
        return {'seq': cursor.lastrowid, **value}

    def events(self, run_id, after=0):
        with self.db() as db:
            rows = db.execute('SELECT seq,body FROM events WHERE run_id=? AND seq>? ORDER BY seq', (run_id, after)).fetchall()
        return [{'seq': row[0], **json.loads(row[1])} for row in rows]

    def new_run(self, body, request_key=None, status="queued", *, reuse_hash=None, force_new=False):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            if request_key:
                existing = db.execute('SELECT body FROM runs WHERE request_key=?', (request_key,)).fetchone()
                if not existing:
                    existing = db.execute(
                        'SELECT r.body FROM research_requests q JOIN runs r ON r.id=q.run_id WHERE q.request_key=?',
                        (request_key,),
                    ).fetchone()
                if existing:
                    return json.loads(existing[0])
            if reuse_hash and not force_new:
                cutoff = (datetime.now(timezone.utc) - timedelta(seconds=120)).isoformat()
                recent = db.execute(
                    "SELECT r.id,r.body FROM research_requests q JOIN runs r ON r.id=q.run_id "
                    "WHERE q.input_hash=? AND r.created_at>=? AND r.status IN ('queued','running','succeeded') "
                    "ORDER BY r.created_at DESC LIMIT 1", (reuse_hash, cutoff),
                ).fetchone()
                if recent:
                    db.execute('INSERT INTO research_requests VALUES (?,?,?)', (request_key, reuse_hash, recent['id']))
                    return json.loads(recent['body'])
            value = {**body, 'id': uid(), 'status': status, 'executor': 'api' if status == 'running' else None, 'created_at': now(), 'outputs': {}, 'usage': {'calls': 0, 'cost': 0}, 'completed': []}
            db.execute('INSERT INTO runs VALUES (?,?,?,?,?)', (value['id'], value['status'], json.dumps(value, ensure_ascii=False), request_key, value['created_at']))
            if reuse_hash:
                db.execute('INSERT INTO research_requests VALUES (?,?,?)', (request_key, reuse_hash, value['id']))
        self.event(value['id'], status)
        return value

    def run(self, run_id):
        with self.db() as db:
            row = db.execute('SELECT body FROM runs WHERE id=?', (run_id,)).fetchone()
        if not row:
            raise KeyError('任务不存在')
        value = json.loads(row[0])
        from .execution import usage_summary
        value['usage'] = usage_summary(self, run_id)
        return value

    def runs(self):
        with self.db() as db:
            rows = db.execute('SELECT body FROM runs ORDER BY created_at DESC LIMIT 200').fetchall()
        from .execution import usage_summary
        values = [json.loads(row[0]) for row in rows]
        for value in values:
            value['usage'] = usage_summary(self, value['id'])
        return values

    def update_run(self, run):
        from .execution import usage_summary
        run = {**run, 'usage': usage_summary(self, run['id'])}
        with self.db() as db:
            # A late worker response must never undo cancellation from the API.
            db.execute("UPDATE runs SET status=?,body=? WHERE id=? AND (status != 'cancelled' OR ? = 'cancelled')", (run['status'], json.dumps(run, ensure_ascii=False), run['id'], run['status']))

    def claim(self):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute("SELECT body FROM runs WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if not row:
                return None
            run = json.loads(row[0])
            run['status'] = 'running'
            run['attempt_started_at'] = now()
            run['executor'] = 'worker'
            db.execute('UPDATE runs SET status=?,body=? WHERE id=?', ('running', json.dumps(run, ensure_ascii=False), run['id']))
        return run

    def artifact(self, run_id, title, data, slot="final"):
        item = {'id': uid(), 'run_id': run_id, 'title': title, 'data': data, 'slot': slot, 'created_at': now()}
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute("SELECT body FROM artifacts WHERE run_id=? AND COALESCE(json_extract(body,'$.slot'),'final')=? LIMIT 1", (run_id,slot)).fetchone()
            if existing:
                return json.loads(existing[0])
            db.execute('INSERT INTO artifacts VALUES (?,?,?)', (item['id'], run_id, json.dumps(item, ensure_ascii=False)))
        return item

    def read_artifact(self, artifact_id, run_id=None):
        with self.db() as db:
            row = db.execute('SELECT run_id,body FROM artifacts WHERE id=?',(artifact_id,)).fetchone()
        if not row or (run_id is not None and row['run_id'] != run_id):
            raise KeyError('成果不存在或不属于本次任务')
        return json.loads(row['body'])

    def artifacts(self, run_id=None):
        with self.db() as db:
            rows = db.execute('SELECT body FROM artifacts WHERE (? IS NULL OR run_id=?) ORDER BY rowid DESC', (run_id, run_id)).fetchall()
        return [json.loads(row[0]) for row in rows]
