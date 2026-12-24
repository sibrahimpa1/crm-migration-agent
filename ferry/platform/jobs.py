"""Background jobs. Enqueue with an idempotency key and the same work is never queued twice.
A worker runs due jobs; a failure is retried with exponential backoff until max_attempts, then it
is parked as dead for a person to retry or drop from the admin view. Errors that can't succeed
on retry (bad input, permission) raise Permanent and go straight to dead.

A running job holds a lease. If the process dies in the middle, the lease runs out and the job is
taken again, so handlers must be safe to repeat. The finish is written only by the attempt that
still holds the job, so a slow worker can't overwrite the result of the one that replaced it."""
import json
import logging
import threading
import traceback

log = logging.getLogger("jobs")


class Permanent(Exception):
    """Retrying won't help."""


class Jobs:
    def __init__(self, store, audit=None, base_delay=30.0, lease=120.0):
        self.s, self.audit, self.base_delay, self.lease, self.handlers = store, audit, base_delay, lease, {}

    def handler(self, kind):
        def wrap(fn):
            self.handlers[kind] = fn
            return fn
        return wrap

    def enqueue(self, kind, payload, key=None, max_attempts=4, delay=0.0):
        now = self.s.clock()
        with self.s.lock:
            if key:
                row = self.s.x("SELECT id, status FROM jobs WHERE idempotency_key=?", (key,)).fetchone()
                if row:
                    return {"id": row["id"], "status": row["status"], "duplicate": True}
            cur = self.s.x("INSERT INTO jobs (kind, payload, idempotency_key, status, max_attempts, run_after, created_at) VALUES (?,?,?,?,?,?,?)",
                           (kind, json.dumps(payload), key, "queued", max_attempts, now + delay, now))
            return {"id": cur.lastrowid, "status": "queued", "duplicate": False}

    def get(self, job_id):
        r = self.s.x("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return None if r is None else self._row(r)

    def _row(self, r):
        d = dict(r)
        d["payload"] = json.loads(d["payload"])
        d["result"] = json.loads(d["result"]) if d["result"] else None
        return d

    def list(self, status=None, limit=200):
        q, a = "SELECT * FROM jobs", []
        if status:
            q, a = q + " WHERE status=?", [status]
        return [self._row(r) for r in self.s.x(q + " ORDER BY id DESC LIMIT ?", a + [limit]).fetchall()]

    def counts(self):
        return {r[0]: r[1] for r in self.s.x("SELECT status, COUNT(*) FROM jobs GROUP BY status")}

    def run_due(self, limit=100):
        """Run every job that is due now. Returns what happened, for logs and tests."""
        done = []
        for _ in range(limit):
            job = self._claim()
            if job is None:
                break
            done.append(self._run(job))
        return done

    def _claim(self):
        """Take the next due job, or one whose worker stopped. One UPDATE decides who gets it."""
        now = self.s.clock()
        due = "((status IN ('queued','retry') AND run_after<=?) OR (status='running' AND COALESCE(lease_until,0)<=?))"
        with self.s.tx():
            while True:
                r = self.s.x(f"SELECT * FROM jobs WHERE {due} ORDER BY run_after, id LIMIT 1", (now, now)).fetchone()
                if not r:
                    return None
                if r["status"] == "running" and r["attempts"] >= r["max_attempts"]:
                    self.s.x("UPDATE jobs SET status='dead', last_error=?, lease_until=NULL WHERE id=?",
                             ("The worker stopped while running this job.", r["id"]))
                    if self.audit:
                        self.audit.record("system", "job.dead", f"job:{r['id']}", {"kind": r["kind"], "error": "worker stopped"})
                    continue
                if r["status"] == "running":
                    log.warning("lease expired", extra={"ctx": {"job": r["id"], "kind": r["kind"], "attempt": r["attempts"]}})
                self.s.x("UPDATE jobs SET status='running', attempts=attempts+1, lease_until=? WHERE id=?", (now + self.lease, r["id"]))
                job = self._row(r)
                job["attempts"] += 1
                return job

    def _finish(self, job, status, **cols):
        cols = dict(cols, status=status, lease_until=None)
        q = "UPDATE jobs SET " + ", ".join(f"{c}=?" for c in cols) + " WHERE id=? AND status='running' AND attempts=?"
        held = self.s.x(q, list(cols.values()) + [job["id"], job["attempts"]]).rowcount == 1
        if not held:
            log.warning("result ignored, another attempt has the job", extra={"ctx": {"job": job["id"], "attempt": job["attempts"]}})
        return held

    def _run(self, job):
        fn = self.handlers.get(job["kind"])
        try:
            if fn is None:
                raise Permanent(f"no handler for {job['kind']}")
            result = fn(job["payload"], job)
            if not self._finish(job, "done", result=json.dumps(result), last_error=None, finished_at=self.s.clock()):
                return {"id": job["id"], "status": "superseded"}
            log.info("job done", extra={"ctx": {"job": job["id"], "kind": job["kind"], "attempt": job["attempts"]}})
            return {"id": job["id"], "status": "done"}
        except Exception as e:  # noqa: BLE001 - every failure is recorded on the job
            permanent = isinstance(e, Permanent) or job["attempts"] >= job["max_attempts"]
            status = "dead" if permanent else "retry"
            delay = self.base_delay * (2 ** (job["attempts"] - 1))
            if not self._finish(job, status, last_error=f"{type(e).__name__}: {e}", run_after=self.s.clock() + delay):
                return {"id": job["id"], "status": "superseded"}
            log.warning("job failed", extra={"ctx": {"job": job["id"], "kind": job["kind"], "attempt": job["attempts"], "status": status, "error": str(e)}})
            if status == "dead" and self.audit:
                self.audit.record("system", "job.dead", f"job:{job['id']}", {"kind": job["kind"], "error": str(e)})
            if not isinstance(e, (Permanent, ConnectionError, TimeoutError, RuntimeError, ValueError, KeyError)):
                log.debug(traceback.format_exc())
            return {"id": job["id"], "status": status, "error": str(e)}

    def retry(self, job_id, actor="system"):
        """Put a parked job back in the queue. KeyError if there is no such parked job."""
        self._move(job_id, "queued", ("dead",), actor, "job.retry", run_after=self.s.clock(), attempts=0)

    def drop(self, job_id, actor="system"):
        self._move(job_id, "dropped", ("dead", "queued", "retry"), actor, "job.drop", finished_at=self.s.clock())

    def _move(self, job_id, status, allowed, actor, action, **cols):
        q = "UPDATE jobs SET status=?, " + ", ".join(f"{c}=?" for c in cols) + f" WHERE id=? AND status IN ({','.join('?' * len(allowed))})"
        if self.s.x(q, [status, *cols.values(), job_id, *allowed]).rowcount == 0:
            raise KeyError(job_id)
        if self.audit:
            self.audit.record(actor, action, f"job:{job_id}")


class Worker(threading.Thread):
    """Runs due jobs in the background until stopped. stop() lets the job in hand finish."""

    def __init__(self, jobs, poll=1.0):
        super().__init__(name="ferry-worker", daemon=True)
        self.jobs, self.poll, self._stopping = jobs, poll, threading.Event()

    def run(self):
        while not self._stopping.is_set():
            try:
                if self.jobs.run_due(limit=1):
                    continue
            except Exception:  # noqa: BLE001 - the loop must outlive a database hiccup
                log.exception("worker loop")
            self._stopping.wait(self.poll)

    def stop(self, timeout=30.0):
        self._stopping.set()
        self.join(timeout)
        return not self.is_alive()
