"""SQLite store. Numbered migrations, each applied once and recorded in schema_migrations; the
same SQL runs on Postgres with the types noted in schema comments. Records are JSON documents in typed collections, so each product
keeps its own domain model and still gets history, search by status and a single backup file."""
import contextlib
import json
import os
import sqlite3
import threading
import time

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS records (
        collection TEXT NOT NULL, id TEXT NOT NULL, status TEXT, data TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL, updated_at REAL NOT NULL,
        PRIMARY KEY (collection, id))""",
    "CREATE INDEX IF NOT EXISTS records_status ON records (collection, status)",
    """CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, payload TEXT NOT NULL,
        idempotency_key TEXT UNIQUE, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
        max_attempts INTEGER NOT NULL DEFAULT 4, run_after REAL NOT NULL, last_error TEXT,
        result TEXT, created_at REAL NOT NULL, finished_at REAL)""",
    "CREATE INDEX IF NOT EXISTS jobs_due ON jobs (status, run_after)",
    """CREATE TABLE IF NOT EXISTS audit (
        seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, actor TEXT NOT NULL, role TEXT,
        action TEXT NOT NULL, target TEXT, detail TEXT, prev_hash TEXT NOT NULL, hash TEXT NOT NULL)""",
    "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at REAL NOT NULL)",
    "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)",
]

# Each migration runs once, in order, inside a transaction. Never edit one that has shipped; add the next.
MIGRATIONS = [
    (1, SCHEMA),
    (2, ["""CREATE TABLE IF NOT EXISTS api_keys (
            id TEXT PRIMARY KEY, user_id TEXT NOT NULL, label TEXT, key_hash TEXT NOT NULL UNIQUE,
            created_at REAL NOT NULL, last_used_at REAL, revoked_at REAL, revoked_by TEXT)""",
         "CREATE INDEX IF NOT EXISTS api_keys_user ON api_keys (user_id)"]),
    (3, ["""CREATE TABLE IF NOT EXISTS webhook_events (
            source TEXT NOT NULL, event_id TEXT NOT NULL, received_at REAL NOT NULL, job_id INTEGER,
            PRIMARY KEY (source, event_id))"""]),
    (4, ["""CREATE TABLE IF NOT EXISTS ops (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, actor TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL)""",
         "CREATE INDEX IF NOT EXISTS records_updated ON records (collection, updated_at)",
         "CREATE INDEX IF NOT EXISTS audit_action ON audit (action, seq)"]),
    # A running job holds a lease, so work a crashed process left behind is picked up again. The
    # journal holds every write to the target with the value before it; one cause writes a record once.
    (5, ["ALTER TABLE jobs ADD COLUMN lease_until REAL",
         """CREATE TABLE IF NOT EXISTS journal (
            seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, actor TEXT NOT NULL, cause TEXT NOT NULL, ref TEXT NOT NULL,
            obj TEXT NOT NULL, record TEXT NOT NULL, op TEXT NOT NULL, changes TEXT NOT NULL,
            UNIQUE (cause, ref, obj, record))""",
         "CREATE INDEX IF NOT EXISTS journal_record ON journal (obj, record, seq)"]),
]
SCHEMA_VERSION = MIGRATIONS[-1][0]


class Result:
    """The rows of one statement, read while the store is locked, so another thread can't disturb them."""

    def __init__(self, cur):
        self.rows, self.lastrowid, self.rowcount = cur.fetchall(), cur.lastrowid, cur.rowcount

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows

    def __iter__(self):
        return iter(self.rows)


class Conflict(Exception):
    """Someone else saved the record first."""


class Store:
    def __init__(self, path=":memory:", clock=time.time):
        self.path, self.clock = path, clock
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=5000")
        if path != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
        self.lock = threading.RLock()
        self._depth = 0
        self.migrate()

    def migrate(self):
        """Apply every migration not yet recorded. Returns the versions applied now."""
        applied = []
        with self.lock:
            self.db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at REAL NOT NULL)")
            done = {r[0] for r in self.db.execute("SELECT version FROM schema_migrations")}
            for version, statements in MIGRATIONS:
                if version in done:
                    continue
                self.db.execute("BEGIN")
                try:
                    for sql in statements:
                        self.db.execute(sql)
                    self.db.execute("INSERT INTO schema_migrations VALUES (?,?)", (version, self.clock()))
                    self.db.execute("DELETE FROM schema_version")
                    self.db.execute("INSERT INTO schema_version VALUES (?)", (version,))
                    self.db.execute("COMMIT")
                except Exception:
                    self.db.execute("ROLLBACK")
                    raise
                applied.append(version)
        return applied

    def schema_version(self):
        return self.x("SELECT MAX(version) FROM schema_migrations").fetchone()[0]

    def x(self, sql, args=()):
        with self.lock:
            return Result(self.db.execute(sql, args))

    @contextlib.contextmanager
    def tx(self):
        """All the statements inside are kept, or none of them. Nested calls join the outer one."""
        with self.lock:
            if self._depth:
                yield
                return
            self.db.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            else:
                self.db.execute("COMMIT")
            finally:
                self._depth = 0

    # records
    def put(self, collection, id, data, status=None, expect_version=None):
        now = self.clock()
        with self.lock:
            row = self.db.execute("SELECT version FROM records WHERE collection=? AND id=?", (collection, id)).fetchone()
            if row is None:
                self.db.execute("INSERT INTO records VALUES (?,?,?,?,1,?,?)", (collection, id, status, json.dumps(data), now, now))
                return 1
            if expect_version is not None and row["version"] != expect_version:
                raise Conflict(f"{collection}/{id} changed (version {row['version']}, you had {expect_version})")
            self.db.execute("UPDATE records SET data=?, status=?, version=version+1, updated_at=? WHERE collection=? AND id=?",
                            (json.dumps(data), status, now, collection, id))
            return row["version"] + 1

    def get(self, collection, id):
        row = self.x("SELECT * FROM records WHERE collection=? AND id=?", (collection, id)).fetchone()
        return None if row is None else dict(json.loads(row["data"]), _status=row["status"], _version=row["version"])

    def list(self, collection, status=None, limit=-1):
        q, a = "SELECT * FROM records WHERE collection=?", [collection]
        if status:
            q, a = q + " AND status=?", a + [status]
        rows = self.x(q + " ORDER BY created_at, id LIMIT ?", a + [limit]).fetchall()
        return [dict(json.loads(r["data"]), _status=r["status"], _version=r["version"]) for r in rows]

    def page(self, collection, status=None, where=None, offset=0, limit=25, newest_first=True):
        """One page of a collection, filtered by status and an optional predicate on the record.
        Returns {items, total, offset, limit, next}; next is the offset of the following page or None."""
        rows = self.list(collection, status)
        if where:
            rows = [r for r in rows if where(r)]
        if newest_first:
            rows.reverse()
        offset, limit = max(0, int(offset)), max(1, min(int(limit), 200))
        items = rows[offset:offset + limit]
        nxt = offset + limit if offset + limit < len(rows) else None
        return {"items": items, "total": len(rows), "offset": offset, "limit": limit, "next": nxt}

    # the operations log: decisions the service replays on start, so a restart forgets nothing
    def op(self, actor, kind, payload):
        self.x("INSERT INTO ops (at, actor, kind, payload) VALUES (?,?,?,?)", (self.clock(), actor, kind, json.dumps(payload, sort_keys=True)))

    def ops(self):
        return [dict(r, payload=json.loads(r["payload"])) for r in self.x("SELECT * FROM ops ORDER BY seq").fetchall()]

    # the journal: what was written to the target, by what, and what was there before
    def journal(self, actor, cause, ref, obj, record, op, changes, at=None):
        """One write. Repeating it for the same cause, ref and record keeps the first entry."""
        self.x("INSERT OR IGNORE INTO journal (at, actor, cause, ref, obj, record, op, changes) VALUES (?,?,?,?,?,?,?,?)",
               (self.clock() if at is None else at, actor, cause, ref, obj, record, op, json.dumps(changes, sort_keys=True)))

    def events(self, obj=None, record=None, cause=None, ref=None):
        where, args = [], []
        for col, v in (("obj", obj), ("record", record), ("cause", cause), ("ref", ref)):
            if v is not None:
                where.append(col + "=?")
                args.append(v)
        q = "SELECT * FROM journal" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY seq"
        return [dict(r, changes=json.loads(r["changes"])) for r in self.x(q, args)]

    def counts(self, collection):
        return {r[0] or "none": r[1] for r in self.x("SELECT status, COUNT(*) FROM records WHERE collection=? GROUP BY status", (collection,))}

    # settings
    def setting(self, key, default=None):
        row = self.x("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return default if row is None else json.loads(row[0])

    def set_setting(self, key, value):
        self.x("INSERT INTO settings VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
               (key, json.dumps(value), self.clock()))
