"""Ferry's API (FastAPI). Start it with FERRY_SERVICE=1 uvicorn ferry.api:app

    POST /api/extract, /api/rehearse, /api/matches/run        background jobs
    POST /api/mapping/fixes/{label}, /api/owners/{zoho}/approve, /api/mapping/sign-off
    POST /api/matches/{record}/{merge|separate}, /api/load, /api/batches/{n}/rollback
    POST /api/cutover/delta, /api/cutover/conflicts/{key}/{source|hubspot}
    GET  /api/state, /api/reconcile, /api/audit, /api/logs, /api/health
    GET  /api/errors, POST /api/errors/{job}/{retry|drop}, PUT /api/settings/{key}
    GET  /api/cleanup/preview, POST /api/cleanup/apply, /api/cleanup/{n}/undo
    POST /api/webhooks/source (signed), /api/watch/run, /api/watch/drift/{key}/{sync|archive|accept}
    GET  /api/watch, /api/exports/{skip|reconcile|audit|cleanup}.csv, /api/jobs, /api/settings, /api/keys
Callers authenticate with an API key (Authorization: Bearer fry_...), rate-limited per key. The
X-User header is accepted only with FERRY_TRUST_X_USER=1, behind your own SSO proxy.
"""
import os

try:
    from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
    from fastapi.responses import JSONResponse, PlainTextResponse
except ImportError:
    FastAPI = None

from .migration import MigrationError
from .platform.auth import Forbidden
from .platform.jobs import Permanent
from .platform.webhooks import BadSignature
from .service import Service


def make_app(svc=None):
    from .platform.logs import RECENT

    svc = svc or Service()
    app = FastAPI(title="Ferry API", version="2.0")

    class TooMany(Exception):
        def __init__(self, after):
            self.after = after

    @app.exception_handler(TooMany)
    def too_many(request, e):
        return JSONResponse({"detail": "Rate limit reached for this key."}, status_code=429, headers={"Retry-After": str(e.after)})

    def actor(authorization: str = Header(default=""), x_user: str = Header(default="")):
        if authorization.startswith("Bearer "):
            k = svc.keys.resolve(authorization[7:].strip())
            if not k:
                raise HTTPException(401, "Unknown or revoked API key.")
            ok, after = svc.limiter.take(k["key_id"])
            if not ok:
                raise TooMany(after)
            return k["user"]
        if x_user and os.environ.get("FERRY_TRUST_X_USER") == "1":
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

    @app.get("/api/health")
    def health():
        return {"ok": True, "jobs": svc.jobs.counts(), "audit": svc.audit.verify(), "source": svc.s.setting("source"),
                "schema_version": svc.s.schema_version(), "integrations": svc.integrations()}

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

    @app.post("/api/owners/{zoho_owner}/approve")
    def owner(zoho_owner: str, body: dict = Body(...), who: str = Depends(actor)):
        guard(svc.approve_owner, who, zoho_owner, body["hubspot_owner"])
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
        return guard(svc.start_load, who, bool(body.get("acknowledge_errors")))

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
        return svc.snapshot()

    @app.get("/api/reconcile")
    def reconcile(who: str = Depends(actor)):
        read(who)
        return svc.reconcile()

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
        return PlainTextResponse(guard(svc.export_csv, who, what), media_type="text/csv")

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
    def worker(who: str = Depends(actor)):
        guard(svc.roles.require, who, "errors.manage")
        return svc.jobs.run_due()

    return app


def _service():
    from .platform.logs import setup
    from .platform.store import Store
    setup()
    os.makedirs("var", exist_ok=True)
    svc = Service(Store(os.environ.get("FERRY_DB", "var/ferry.db")), source_secret=os.environ.get("FERRY_SOURCE_WEBHOOK_SECRET") or None,
                  out_secret=os.environ.get("FERRY_WEBHOOK_SECRET", "whsec_out_demo"))
    boot = os.environ.get("FERRY_BOOTSTRAP_ADMIN_KEY")
    if boot:
        svc.keys.issue("lin", "bootstrap", actor="system", token=boot)
    return make_app(svc)


app = _service() if FastAPI and os.environ.get("FERRY_SERVICE") == "1" else None
