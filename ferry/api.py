"""Ferry's API (FastAPI). Start it with FERRY_SERVICE=1 uvicorn ferry.api:app

    POST /api/extract, /api/rehearse, /api/matches/run        background jobs
    POST /api/mapping/fixes/{label}, /api/owners/{zoho}/approve, /api/mapping/sign-off
    GET  /api/value?side={all|open|won|lost} (every euro from the source to HubSpot, and why the totals differ)
    GET, PATCH /api/mapping (one change, against the version you read), POST /api/formulas/try, GET /api/duplicates
    GET  /api/records/{obj}/{id} (where each value came from), /api/history, POST /api/history/{preview|restore}
    POST /api/matches/{record}/{merge|separate}, /api/load, /api/batches/{n}/rollback
    POST /api/cutover/delta, /api/cutover/conflicts/{key}/{source|hubspot}
    POST /api/load/{pause|resume}
    GET  /api/state, /api/reconcile, /api/audit, /api/logs
    GET  /api/live (the process answers), /api/ready (the store answers and the worker runs), /api/health
    GET  /api/errors, POST /api/errors/{job}/{retry|drop}, PUT /api/settings/{key}
    GET  /api/cleanup/preview, POST /api/cleanup/apply, /api/cleanup/{n}/undo
    POST /api/webhooks/source (signed), /api/watch/run, /api/watch/drift/{key}/{sync|archive|accept}
    GET  /api/watch, /api/exports/{skip|reconcile|value|audit|cleanup}.csv, /api/jobs, /api/settings, /api/keys
Callers authenticate with an API key (Authorization: Bearer fry_...), rate-limited per key. The
X-User header is accepted only with FERRY_TRUST_X_USER=1, behind your own SSO proxy. Queued jobs run
in a background worker inside the same process; on shutdown the job in hand finishes first.
"""
import contextlib
import logging
import os

try:
    from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
    from fastapi.responses import JSONResponse, PlainTextResponse
except ImportError:
    FastAPI = None

from .migration import MigrationError, version
from .platform.auth import Forbidden
from .platform.jobs import Permanent, Worker
from .platform.store import SCHEMA_VERSION
from .platform.webhooks import BadSignature
from .service import MAX_NOTIFICATION, Service

log = logging.getLogger("api")
MAX_BODY = MAX_NOTIFICATION
SECURITY_HEADERS = [(b"x-content-type-options", b"nosniff"), (b"cache-control", b"no-store"), (b"referrer-policy", b"no-referrer"),
                    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"), (b"x-frame-options", b"DENY")]


class Edge:
    """Outermost layer: refuses a body over the limit before it is read into memory (also one that
    lies about its length or sends none), and puts the security headers on every answer."""

    def __init__(self, app, max_body=MAX_BODY):
        self.app, self.max_body = app, max_body

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def out(message):
            if message["type"] == "http.response.start":
                message = dict(message, headers=list(message.get("headers", [])) + SECURITY_HEADERS)
            await send(message)

        body, more = b"", True
        length = dict(scope["headers"]).get(b"content-length", b"0")
        too_big = not length.isdigit() or int(length) > self.max_body
        while more and not too_big:
            m = await receive()
            if m["type"] == "http.disconnect":
                return
            body, more = body + m.get("body", b""), m.get("more_body", False)
            too_big = len(body) > self.max_body
        if too_big:
            return await JSONResponse({"detail": "The request body is too large."}, status_code=413)(scope, receive, out)
        sent = False

        async def replay():
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, out)


def make_app(svc=None, work=False):
    from .platform.logs import RECENT

    svc = svc or Service()
    worker = Worker(svc.jobs) if work else None

    @contextlib.asynccontextmanager
    async def lifespan(_):
        if worker:
            worker.start()
        yield
        if worker and not worker.stop():
            log.warning("the worker was still busy at shutdown; its job is taken again after the lease")

    app = FastAPI(title="Ferry API", version="3.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(Edge)

    class TooMany(Exception):
        def __init__(self, after):
            self.after = after

    @app.exception_handler(TooMany)
    def too_many(request, e):
        return JSONResponse({"detail": "Rate limit reached for this key."}, status_code=429, headers={"Retry-After": str(e.after)})

    @app.exception_handler(Exception)
    def broken(request, e):
        log.error("unhandled", extra={"ctx": {"path": request.url.path, "error": type(e).__name__}})
        return JSONResponse({"detail": "Something went wrong on our side."}, status_code=500)

    def spend(caller):
        ok, after = svc.limiter.take(caller)
        if not ok:
            raise TooMany(after)

    def actor(request: Request, authorization: str = Header(default=""), x_user: str = Header(default="")):
        if authorization.startswith("Bearer "):
            k = svc.keys.resolve(authorization[7:].strip())
            if not k:
                spend("unknown:" + (request.client.host if request.client else ""))    # guessing is limited too
                raise HTTPException(401, "Unknown or revoked API key.")
            spend(k["key_id"])
            return k["user"]
        if x_user and os.environ.get("FERRY_TRUST_X_USER") == "1":
            spend("user:" + x_user[:80])
            return x_user
        raise HTTPException(401, "Send Authorization: Bearer <API key>.")

    def guard(fn, *a):
        try:
            return fn(*a)
        except Forbidden as e:
            raise HTTPException(403, str(e))
        except KeyError:
            raise HTTPException(404, "Not found.")
        except (ValueError, MigrationError) as e:
            raise HTTPException(409, str(e))

    def read(who):
        guard(svc.roles.require, who, "read")

    @app.get("/api/live")
    def live():
        return {"ok": True}

    @app.get("/api/ready")
    def ready():
        ok = svc.s.schema_version() == SCHEMA_VERSION and (worker is None or worker.is_alive())
        return JSONResponse({"ok": ok}, status_code=200 if ok else 503)

    @app.get("/api/health")
    def health():
        return {"ok": True, "schema_version": svc.s.schema_version()}

    @app.get("/api/status")
    def status(who: str = Depends(actor)):
        read(who)
        return {"jobs": svc.jobs.counts(), "audit": svc.audit.verify(), "source": svc.s.setting("source"), "integrations": svc.integrations(),
                "worker": worker.is_alive() if worker else None}

    @app.post("/api/extract")
    def extract(who: str = Depends(actor)):
        return guard(svc.extract, who)

    @app.post("/api/rehearse")
    def rehearse(who: str = Depends(actor)):
        return guard(svc.rehearse, who)

    @app.post("/api/mapping/fixes/{label}")
    def fix(label: str, who: str = Depends(actor)):
        guard(svc.edit_mapping, who, label)
        return {"version": svc.snapshot()["version"]}

    @app.get("/api/mapping")
    def mapping(who: str = Depends(actor)):
        read(who)
        return {"version": version(svc.mig.m), "mapping": svc.mig.m, "issues": svc.mig.issues(), "approval": svc.mig.approval}

    @app.patch("/api/mapping")
    def change(body: dict = Body(...), who: str = Depends(actor)):
        return guard(svc.change_mapping, who, body.get("change"), body.get("version"))

    @app.post("/api/formulas/try")
    def try_formula(body: dict = Body(...), who: str = Depends(actor)):
        return guard(svc.try_formula, who, body.get("obj"), body.get("to"), body.get("formula"))

    @app.get("/api/duplicates")
    def duplicates(who: str = Depends(actor)):
        return guard(svc.duplicates, who)

    @app.get("/api/records/{obj}/{record}")
    def record(obj: str, record: str, who: str = Depends(actor)):
        return guard(svc.lineage, who, obj, record)

    @app.post("/api/history/preview")
    def restore_preview(body: dict = Body(...), who: str = Depends(actor)):
        return guard(svc.restore_preview, who, body.get("to"), body.get("scope"), body.get("people", "keep"), body.get("linked", False))

    @app.post("/api/history/restore")
    def restore(body: dict = Body(...), who: str = Depends(actor)):
        return guard(svc.restore, who, body.get("token"), body.get("to"), body.get("scope"), body.get("people", "keep"), body.get("linked", False))

    @app.get("/api/history")
    def history(after: int = 0, limit: int = 100, who: str = Depends(actor)):
        read(who)
        return [e for e in svc.s.events() if e["seq"] > after][:max(1, min(limit, 500))]

    @app.post("/api/owners/{zoho_owner}/approve")
    def owner(zoho_owner: str, body: dict = Body(...), who: str = Depends(actor)):
        guard(svc.approve_owner, who, zoho_owner, body.get("hubspot_owner"))
        return {"ok": True}

    @app.post("/api/mapping/sign-off")
    def sign_off(who: str = Depends(actor)):
        return guard(svc.sign_off, who)

    @app.post("/api/matches/run")
    def matches(who: str = Depends(actor)):
        return guard(svc.match, who)

    @app.post("/api/matches/{record}/{action}")
    def decide(record: str, action: str, who: str = Depends(actor)):
        guard(svc.decide_match, who, record, action)
        return {"ok": True}

    @app.post("/api/load")
    def load(body: dict = Body(default={}), who: str = Depends(actor)):
        return guard(svc.start_load, who, body.get("acknowledge_errors") is True)

    @app.post("/api/load/{what}")
    def hold(what: str, who: str = Depends(actor)):
        if what not in ("pause", "resume"):
            raise HTTPException(404, "Not found.")
        return guard(svc.pause_load if what == "pause" else svc.resume_load, who) or {"ok": True}

    @app.post("/api/batches/{n}/rollback")
    def rollback(n: int, who: str = Depends(actor)):
        guard(svc.rollback, who, n)
        return {"ok": True}

    @app.post("/api/cutover/delta")
    def delta(who: str = Depends(actor)):
        return guard(svc.run_delta, who)

    @app.post("/api/cutover/conflicts/{key}/{keep}")
    def conflict(key: str, keep: str, who: str = Depends(actor)):
        return guard(svc.decide_conflict, who, key, keep)

    @app.get("/api/state")
    def state(who: str = Depends(actor)):
        read(who)
        out = svc.snapshot()
        if not svc.roles.can(who, "keys.manage"):
            out.pop("keys")          # the same rule as GET /api/keys
        return out

    @app.get("/api/reconcile")
    def reconcile(who: str = Depends(actor)):
        read(who)
        return svc.reconcile()

    @app.get("/api/value")
    def value(side: str = "all", who: str = Depends(actor)):
        return guard(svc.value, who, side)

    @app.get("/api/errors")
    def errors(who: str = Depends(actor)):
        read(who)
        return svc.jobs.list("dead")

    @app.post("/api/errors/{job_id}/{what}")
    def error_action(job_id: int, what: str, who: str = Depends(actor)):
        if what not in ("retry", "drop"):
            raise HTTPException(404, "Not found.")
        guard(svc.error_action, who, job_id, what)
        return {"ok": True}

    @app.put("/api/settings/{key}")
    def setting(key: str, body: dict = Body(...), who: str = Depends(actor)):
        guard(svc.update_setting, who, key, body.get("value"))
        return {"ok": True}

    @app.get("/api/audit")
    def audit(action: str = "", offset: int = 0, limit: int = 50, who: str = Depends(actor)):
        read(who)
        return dict(svc.audit_page(offset, limit, action or None), verify=svc.audit.verify())

    @app.get("/api/logs")
    def logs(who: str = Depends(actor)):
        read(who)
        return list(RECENT)

    @app.get("/api/cleanup/preview")
    def cleanup_preview(rules: str = "", who: str = Depends(actor)):
        return guard(svc.cleanup_preview, who, [r for r in rules.split(",") if r] or None)

    @app.post("/api/cleanup/apply")
    def cleanup_apply(body: dict = Body(...), who: str = Depends(actor)):
        return guard(svc.cleanup_apply, who, body.get("token"), body.get("rules"))

    @app.post("/api/cleanup/{n}/undo")
    def cleanup_undo(n: int, who: str = Depends(actor)):
        guard(svc.cleanup_undo, who, n)
        return {"ok": True}

    @app.post("/api/webhooks/source", status_code=202)
    async def source_webhook(request: Request, x_ferry_signature: str = Header(default="")):
        body = await request.body()
        try:
            return svc.source_webhook(body, x_ferry_signature)
        except BadSignature as e:
            raise HTTPException(401, str(e))
        except Permanent as e:
            raise HTTPException(503, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/watch/run")
    def watch_run(who: str = Depends(actor)):
        return guard(svc.run_watch, who)

    @app.get("/api/watch")
    def watch(status: str = "", offset: int = 0, limit: int = 50, who: str = Depends(actor)):
        read(who)
        return {"drift": svc.s.page("drift", status or None, offset=offset, limit=limit), "runs": svc.s.list("watch_runs"),
                "baseline": len(svc.s.setting("watch_baseline") or [])}

    @app.post("/api/watch/drift/{key}/{action}")
    def drift(key: str, action: str, who: str = Depends(actor)):
        guard(svc.decide_drift, who, key, action)
        return {"ok": True}

    @app.get("/api/exports/{what}.csv")
    def export(what: str, who: str = Depends(actor)):
        name = {"skip": "skipped-records"}.get(what, what)
        return PlainTextResponse(guard(svc.export_csv, who, what), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{name}.csv"'} if name.isalnum() or name == "skipped-records" else {})

    @app.get("/api/jobs")
    def jobs(status: str = "", offset: int = 0, limit: int = 50, who: str = Depends(actor)):
        read(who)
        return svc.jobs_page(status or None, offset, limit)

    @app.get("/api/settings")
    def settings(who: str = Depends(actor)):
        read(who)
        from .service import DEFAULT_SETTINGS, SETTINGS_SPEC
        return {"values": {k: svc.s.setting(k) for k in DEFAULT_SETTINGS}, "spec": SETTINGS_SPEC}

    @app.get("/api/keys")
    def keys(who: str = Depends(actor)):
        guard(svc.roles.require, who, "keys.manage")
        return svc.keys.list()

    @app.post("/api/keys", status_code=201)
    def issue_key(body: dict = Body(...), who: str = Depends(actor)):
        return guard(svc.issue_key, who, body.get("user"), body.get("label", ""))

    @app.delete("/api/keys/{key_id}")
    def revoke_key(key_id: str, who: str = Depends(actor)):
        guard(svc.revoke_key, who, key_id)
        return {"ok": True}

    @app.post("/api/worker/run")
    def run_jobs(who: str = Depends(actor)):
        guard(svc.roles.require, who, "errors.manage")
        return svc.jobs.run_due()

    return app


def _service():
    from .platform import outbound
    from .platform.logs import setup
    from .platform.store import Store
    import sys
    setup(stream=sys.stderr)
    svc = Service(Store(os.environ.get("FERRY_DB", "var/ferry.db")), source_secret=os.environ.get("FERRY_SOURCE_WEBHOOK_SECRET") or None,
                  out_secret=os.environ.get("FERRY_WEBHOOK_SECRET") or None,
                  post=outbound.post if os.environ.get("FERRY_WEBHOOK_LIVE") == "1" else None)
    boot = os.environ.get("FERRY_BOOTSTRAP_ADMIN_KEY")
    if boot:
        svc.keys.issue("lin", "bootstrap", actor="system", token=boot)
    return make_app(svc, work=os.environ.get("FERRY_WORKER", "1") == "1")


app = _service() if FastAPI and os.environ.get("FERRY_SERVICE") == "1" else None
