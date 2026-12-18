"""SQLite and PostgreSQL stores with atomic queue admission and claims."""
import hashlib
import json
import sqlite3
import uuid
from threading import local
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

TERMINAL = {'succeeded', 'failed', 'cancelled'}

class QueueFull(Exception):
    pass


class ReviewConflict(Exception):
    pass


def digest(patch):
    return hashlib.sha256(patch.encode('utf-8')).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()

class PostgresSession:
    """Adapt the store's static qmark SQL to psycopg. Values stay bound parameters."""

    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        return self.connection.execute(sql.replace('?', '%s'), params)


class Store:
    def __init__(self, path: Path, database_url: str = ''):
        self.database_url = database_url
        self._worker = local()
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        event_key = 'BIGSERIAL PRIMARY KEY' if database_url else 'INTEGER PRIMARY KEY AUTOINCREMENT'
        schema = f"""
                CREATE TABLE IF NOT EXISTS investigations (
                    id TEXT PRIMARY KEY, scenario TEXT NOT NULL, mode TEXT NOT NULL,
                    status TEXT NOT NULL, phase TEXT NOT NULL, repository TEXT NOT NULL,
                    commit_sha TEXT NOT NULL, branch TEXT NOT NULL, title TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    diagnosis TEXT NOT NULL DEFAULT '', patch TEXT NOT NULL DEFAULT '',
                    tests_before TEXT NOT NULL DEFAULT '', tests_after TEXT NOT NULL DEFAULT '',
                    duration_seconds DOUBLE PRECISION NOT NULL DEFAULT 0, tool_calls INTEGER NOT NULL DEFAULT 0,
                    cancel_requested INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL DEFAULT 'manual'
                );
                CREATE INDEX IF NOT EXISTS queue_status ON investigations(status, created_at);
                CREATE TABLE IF NOT EXISTS events (
                    id {event_key}, investigation_id TEXT NOT NULL,
                    created_at TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, detail TEXT NOT NULL,
                    FOREIGN KEY(investigation_id) REFERENCES investigations(id)
                );
                CREATE INDEX IF NOT EXISTS trace_order ON events(investigation_id, id);
                CREATE TABLE IF NOT EXISTS patch_reviews (
                    investigation_id TEXT PRIMARY KEY REFERENCES investigations(id),
                    sha256 TEXT NOT NULL, reviewer TEXT NOT NULL, reviewed_at TEXT NOT NULL,
                    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected')),
                    comment TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS trials (
                    investigation_id TEXT PRIMARY KEY REFERENCES investigations(id),
                    batch TEXT NOT NULL, model TEXT NOT NULL, heldout INTEGER,
                    input_tokens INTEGER, output_tokens INTEGER
                );
                CREATE INDEX IF NOT EXISTS trial_batch ON trials(batch);
                CREATE TABLE IF NOT EXISTS snapshots (
                    investigation_id TEXT PRIMARY KEY REFERENCES investigations(id), payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS deliveries (
                    delivery_id TEXT PRIMARY KEY, received_at TEXT NOT NULL, investigation_id TEXT,
                    outcome TEXT NOT NULL
                );
        """
        with self.connect() as db:
            if self.database_url:
                self.lock(db)
                for statement in schema.split(';'):
                    if statement.strip():
                        db.execute(statement)
            else:
                db.executescript('PRAGMA journal_mode=WAL;' + schema)

    def _postgres(self, autocommit=False):
        import psycopg
        from psycopg.rows import dict_row

        return psycopg.connect(self.database_url, row_factory=dict_row, connect_timeout=5,
                               autocommit=autocommit)

    @contextmanager
    def owned_job(self, identifier):
        """A session lock spans the job, but each write commits independently.

        All worker writes use this exact connection. If it dies, this attempt
        loses the lock and cannot reconnect to overwrite its replacement.
        """
        with self._postgres(autocommit=True) as conn:
            row = conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 42)) AS owned",
                               (identifier,)).fetchone()
            if not row['owned']:
                yield None
                return
            self._worker.connection = conn
            try:
                yield self.claim(identifier)
            finally:
                del self._worker.connection
        # Closing the connection releases its session advisory lock.

    @contextmanager
    def connect(self):
        owned = getattr(self._worker, 'connection', None)
        if owned is not None:
            with owned.transaction():
                yield PostgresSession(owned)
            return
        if self.database_url:
            with self._postgres() as conn:
                yield PostgresSession(conn)
            return
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def _serialize(self, row):
        result = dict(row)
        result['metrics'] = {'duration_seconds': result.pop('duration_seconds'), 'tool_calls': result.pop('tool_calls')}
        result.pop('cancel_requested', None)
        return result

    def lock(self, db):
        # Serialize only short transactions (schema, admission, claim and dedupe).
        if self.database_url:
            db.execute('SELECT pg_advisory_xact_lock(843101)')
        else:
            db.execute('BEGIN IMMEDIATE')

    def reserve(self, db, size):
        self.lock(db)
        count = db.execute(
            "SELECT COUNT(*) AS active FROM investigations WHERE status IN ('queued','running')"
        ).fetchone()['active']
        if count + size > 30:
            raise QueueFull

    @staticmethod
    def insert(db, scenario, mode, repository, commit_sha, branch, title, source, status, diagnosis):
        identifier, timestamp = uuid.uuid4().hex[:12], now()
        db.execute("""INSERT INTO investigations
            (id,scenario,mode,status,phase,repository,commit_sha,branch,title,created_at,updated_at,source,diagnosis)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (identifier, scenario, mode, status, 'queued' if status == 'queued' else 'blocked', repository,
             commit_sha, branch, title, timestamp, timestamp, source, diagnosis))
        return identifier

    def create(self, scenario, mode, repository, commit_sha, branch, title, source='manual', status='queued', diagnosis='', snapshot=None):
        with self.connect() as db:
            self.reserve(db, 1 if status == 'queued' else 0)
            identifier = self.insert(db, scenario, mode, repository, commit_sha, branch, title, source, status, diagnosis)
            if snapshot is not None:
                db.execute('INSERT INTO snapshots VALUES (?, ?)', (identifier, json.dumps(snapshot)))
        return self.get(identifier)

    def start_batch(self, cases, mode, model):
        batch = uuid.uuid4().hex[:12]
        with self.connect() as db:
            self.reserve(db, len(cases))
            for case in cases:
                job = self.insert(db, case.id, mode, 'traceci-demo/commerce-api', case.commit_sha,
                                  case.branch, case.name, 'evaluation', 'queued', '')
                db.execute('INSERT INTO trials (investigation_id,batch,model) VALUES (?,?,?)',
                           (job, batch, model))
        return batch

    def add_usage(self, identifier, usage):
        if not all(isinstance(usage.get(key), int) for key in ('input_tokens', 'output_tokens')):
            return
        with self.connect() as db:
            db.execute("""UPDATE trials SET input_tokens=COALESCE(input_tokens,0)+?,
                          output_tokens=COALESCE(output_tokens,0)+? WHERE investigation_id=?""",
                       (usage['input_tokens'], usage['output_tokens'], identifier))

    def holdout(self, identifier, passed):
        with self.connect() as db:
            db.execute('UPDATE trials SET heldout=? WHERE investigation_id=?', (int(passed), identifier))

    def trials(self, batch):
        with self.connect() as db:
            return db.execute("""SELECT t.*, i.mode, i.scenario, i.status, i.created_at, i.tool_calls,
                                   i.duration_seconds, i.commit_sha
                                   FROM trials t JOIN investigations i ON i.id=t.investigation_id
                                   WHERE batch=? ORDER BY i.created_at""", (batch,)).fetchall()

    def batches(self):
        with self.connect() as db:
            return [r['batch'] for r in db.execute(
                """SELECT batch FROM trials JOIN investigations ON investigations.id=trials.investigation_id
                   GROUP BY batch ORDER BY MAX(created_at) DESC, batch DESC LIMIT 12""")]

    def snapshot(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT payload FROM snapshots WHERE investigation_id=?', (identifier,)).fetchone()
            return json.loads(row['payload']) if row else None

    def list(self):
        with self.connect() as db:
            return [self._serialize(row) for row in db.execute("""
                SELECT i.id, i.scenario, i.mode, i.status, i.phase, i.repository, i.commit_sha,
                       i.branch, i.title, i.created_at, i.updated_at, i.diagnosis, i.source,
                       i.duration_seconds, i.tool_calls,
                       CASE WHEN i.status='succeeded' AND i.patch<>'' THEN
                           COALESCE(r.decision, 'pending') END AS review_status
                FROM investigations i LEFT JOIN patch_reviews r ON i.id=r.investigation_id
                ORDER BY i.created_at DESC LIMIT 100""")]

    def get(self, identifier, after=0, since=None):
        with self.connect() as db:
            if since is not None:
                stamp = db.execute('SELECT updated_at FROM investigations WHERE id=?', (identifier,)).fetchone()
                if stamp and stamp['updated_at'] == since:
                    return None
            row = db.execute('SELECT * FROM investigations WHERE id=?', (identifier,)).fetchone()
            if not row:
                return None
            result = self._serialize(row)
            if row['status'] == 'succeeded' and row['patch']:
                review = db.execute('SELECT * FROM patch_reviews WHERE investigation_id=?', (identifier,)).fetchone()
                result['patch_sha256'] = digest(row['patch'])
                result['review'] = dict(review) if review else None
                result['review_status'] = review['decision'] if review else 'pending'
            result['events'] = [dict(event) for event in db.execute(
                'SELECT id,created_at,kind,title,detail FROM events WHERE investigation_id=? AND id>? ORDER BY id', (identifier, after))]
            return result

    def review(self, identifier, sha256, decision, comment, reviewer):
        with self.connect() as db:
            self.lock(db)
            row = db.execute('SELECT patch, status FROM investigations WHERE id=?', (identifier,)).fetchone()
            if not row:
                raise KeyError(identifier)
            if row['status'] != 'succeeded' or not row['patch']:
                raise ReviewConflict('Only a verified patch can be reviewed.')
            if sha256 != digest(row['patch']):
                raise ReviewConflict('The patch changed. Reload before reviewing.')
            previous = db.execute('SELECT * FROM patch_reviews WHERE investigation_id=?', (identifier,)).fetchone()
            if previous:
                if (previous['decision'], previous['comment'], previous['reviewer'], previous['sha256']) == (
                        decision, comment, reviewer, sha256):
                    return
                raise ReviewConflict('This patch already has a final review. Start a new run to try again.')
            db.execute("""INSERT INTO patch_reviews
                          (investigation_id, sha256, reviewer, reviewed_at, decision, comment)
                          VALUES (?, ?, ?, ?, ?, ?)""", (identifier, sha256, reviewer, now(), decision, comment))
            self.append_event(db, identifier, 'success' if decision == 'approved' else 'warning',
                              f'Patch {decision} by {reviewer}', f'SHA-256 {sha256}\n{comment}'.strip())

    def update(self, identifier, **values):
        allowed = {'status','phase','diagnosis','patch','tests_before','tests_after','duration_seconds','tool_calls','cancel_requested'}
        if not set(values) <= allowed:
            raise ValueError('Invalid investigation fields')
        with self.connect() as db:
            names = list(values) + ['updated_at']
            db.execute('UPDATE investigations SET ' + ','.join(f'{name}=?' for name in names) + " WHERE id=? AND status<>'cancelled'",
                       [*values.values(), now(), identifier])

    @staticmethod
    def append_event(db, identifier, kind, title, detail='', *, active_only=False):
        # Lock the row before appending. A stale worker cannot write past cancellation.
        query = "UPDATE investigations SET updated_at=? WHERE id=?"
        if active_only:
            query += " AND status IN ('queued','running')"
        if db.execute(query, (now(), identifier)).rowcount:
            db.execute('INSERT INTO events(investigation_id,created_at,kind,title,detail) VALUES(?,?,?,?,?)',
                       (identifier, now(), kind, title, str(detail)[:24000]))

    def event(self, identifier, kind, title, detail=''):
        with self.connect() as db:
            self.append_event(db, identifier, kind, title, detail, active_only=True)

    def pending(self):
        with self.connect() as db:
            return {r['id']: datetime.fromisoformat(r['created_at']).timestamp()
                    for r in db.execute("SELECT id, created_at FROM investigations WHERE status='queued'")}

    def claim(self, identifier=None):
        with self.connect() as db:
            self.lock(db)
            query = "SELECT * FROM investigations WHERE status='queued'"
            if identifier is None:
                row = db.execute(query + " ORDER BY created_at LIMIT 1").fetchone()
            else:
                row = db.execute(query + " AND id=?", (identifier,)).fetchone()
            if not row:
                return None
            db.execute("UPDATE investigations SET status='running',phase='checkout',updated_at=? WHERE id=?", (now(), row['id']))
            return self._serialize(row)

    def cancel(self, identifier):
        with self.connect() as db:
            self.lock(db)
            result = db.execute("""UPDATE investigations SET cancel_requested=1, status='cancelled',
                                   phase='cancelled', updated_at=?
                                   WHERE id=? AND status IN ('queued','running')""", (now(), identifier))
            if not result.rowcount:
                return False
            self.append_event(db, identifier, 'warning', 'Investigation cancelled', 'Cancellation requested; any active test process will be stopped.')
        return True

    def cancelled(self, identifier):
        with self.connect() as db:
            row = db.execute('SELECT cancel_requested FROM investigations WHERE id=?', (identifier,)).fetchone()
            return not row or bool(row['cancel_requested'])

    def recover(self):
        with self.connect() as db:
            self.lock(db)
            rows = db.execute("SELECT id FROM investigations WHERE status='running'").fetchall()
            for row in rows:
                identifier = row['id']
                if self.database_url:
                    # Never steal a live external worker's session lock.
                    free = db.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(?, 42)) AS free",
                                      (identifier,)).fetchone()['free']
                    if not free:
                        continue
                changed = db.execute("""UPDATE investigations SET status='queued',phase='queued',updated_at=?
                                        WHERE id=? AND status='running'""", (now(), identifier))
                if changed.rowcount:
                    db.execute('INSERT INTO events(investigation_id,created_at,kind,title,detail) VALUES(?,?,?,?,?)',
                               (identifier, now(), 'warning', 'Recovered after restart',
                                'Restarting from the original files. Previous evidence remains in the trace.'))

    def delivery(self, delivery_id):
        with self.connect() as db:
            row = db.execute('SELECT * FROM deliveries WHERE delivery_id=?', (delivery_id,)).fetchone()
            return dict(row) if row else None

    def record_webhook(self, delivery_id, metadata=None):
        """Delivery dedupe and optional blocked record are one transaction."""
        with self.connect() as db:
            self.lock(db)
            previous = db.execute('SELECT * FROM deliveries WHERE delivery_id=?', (delivery_id,)).fetchone()
            if previous:
                return dict(previous), True
            identifier = None
            if metadata:
                identifier, timestamp = uuid.uuid4().hex[:12], now()
                diagnosis = ('Webhook accepted and signature verified. Waiting for manual review. '
                             'No remote code was downloaded or executed. Inspect the failed workflow on the GitHub tab.')
                db.execute('''INSERT INTO investigations
                    (id,scenario,mode,status,phase,repository,commit_sha,branch,title,created_at,updated_at,source,diagnosis)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''',
                    (identifier, metadata.get('run_id', 'external'), 'demo', 'failed', 'blocked', metadata['repository'],metadata['commit_sha'],
                     metadata['branch'], metadata['title'],timestamp,timestamp,'github',diagnosis))
                db.execute('INSERT INTO events(investigation_id,created_at,kind,title,detail) VALUES(?,?,?,?,?)',
                           (identifier,timestamp,'warning','External execution disabled',diagnosis))
            outcome = 'recorded' if metadata else 'ignored'
            db.execute('INSERT INTO deliveries VALUES(?,?,?,?)', (delivery_id,now(),identifier,outcome))
            return {'delivery_id':delivery_id,'investigation_id':identifier,'outcome':outcome}, False

    def finish(self, identifier, status, phase, diagnosis, duration_seconds, final_event):
        with self.connect() as db:
            result = db.execute('''UPDATE investigations SET status=?,phase=?,diagnosis=?,duration_seconds=?,updated_at=?
                WHERE id=? AND status='running' AND cancel_requested=0''',
                (status,phase,diagnosis,duration_seconds,now(),identifier))
            if result.rowcount:
                self.append_event(db, identifier, *final_event)
            return result.rowcount > 0
