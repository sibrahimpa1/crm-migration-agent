"""Ferry's API (FastAPI). Start it with FERRY_SERVICE=1 uvicorn ferry.api:app

    POST /api/extract, /api/rehearse, /api/matches/run        background jobs
    POST /api/mapping/fixes/{label}, /api/owners/{zoho}/approve, /api/mapping/sign-off
    POST /api/matches/{record}/{merge|separate}, /api/load, /api/batches/{n}/rollback
    POST /api/cutover/delta, /api/cutover/conflicts/{key}/{source|hubspot}
    GET  /api/state, /api/reconcile, /api/audit, /api/logs, /api/health
    GET  /api/errors, POST /api/errors/{job}/{retry|drop}, PUT /api/settings/{key}
The caller is named in the X-User header; put your SSO in front of it in production.
"""
import os

try:
    from fastapi import Body, FastAPI, Header, HTTPException
except ImportError:
    FastAPI = None

from .migration import MigrationError
from .platform.auth import Forbidden
from .service import Service


def make_app(svc=None):
    from .platform.logs import RECENT

    svc = svc or Service()
    app = FastAPI(title="Ferry API", version="2.0")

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
        return {"ok": True, "jobs": svc.jobs.counts(), "audit": svc.audit.verify(), "source": svc.s.setting("source"), "integrations": svc.integrations()}

    @app.post("/api/extract")
    def extract(x_user: str = Header(...)):
        return guard(svc.extract, x_user)

    @app.post("/api/rehearse")
    def rehearse(x_user: str = Header(...)):
        return guard(svc.rehearse, x_user)

    @app.post("/api/mapping/fixes/{label}")
    def fix(label: str, x_user: str = Header(...)):
        guard(svc.edit_mapping, x_user, label)
        return {"version": svc.snapshot()["version"]}

    @app.post("/api/owners/{zoho_owner}/approve")
    def owner(zoho_owner: str, body: dict = Body(...), x_user: str = Header(...)):
        guard(svc.approve_owner, x_user, zoho_owner, body["hubspot_owner"])
        return {"ok": True}

    @app.post("/api/mapping/sign-off")
    def sign_off(x_user: str = Header(...)):
        return guard(svc.sign_off, x_user)

    @app.post("/api/matches/run")
    def matches(x_user: str = Header(...)):
        return guard(svc.match, x_user)

    @app.post("/api/matches/{record}/{action}")
    def decide(record: str, action: str, x_user: str = Header(...)):
        guard(svc.decide_match, x_user, record, action)
        return {"ok": True}

    @app.post("/api/load")
    def load(body: dict = Body(default={}), x_user: str = Header(...)):
        return guard(svc.start_load, x_user, bool(body.get("acknowledge_errors")))

    @app.post("/api/batches/{n}/rollback")
    def rollback(n: int, x_user: str = Header(...)):
        guard(svc.rollback, x_user, n)
        return {"ok": True}

    @app.post("/api/cutover/delta")
    def delta(x_user: str = Header(...)):
        return guard(svc.run_delta, x_user)

    @app.post("/api/cutover/conflicts/{key}/{keep}")
    def conflict(key: str, keep: str, x_user: str = Header(...)):
        return guard(svc.decide_conflict, x_user, key, keep)

    @app.get("/api/state")
    def state(x_user: str = Header(...)):
        read(x_user)
        return svc.snapshot()

    @app.get("/api/reconcile")
    def reconcile(x_user: str = Header(...)):
        read(x_user)
        return svc.reconcile()

    @app.get("/api/errors")
    def errors(x_user: str = Header(...)):
        read(x_user)
        return svc.jobs.list("dead")

    @app.post("/api/errors/{job_id}/{what}")
    def error_action(job_id: int, what: str, x_user: str = Header(...)):
        if what not in ("retry", "drop"):
            raise HTTPException(404, "Not found.")
        guard(svc.error_action, x_user, job_id, what)
        return {"ok": True}

    @app.put("/api/settings/{key}")
    def setting(key: str, body: dict = Body(...), x_user: str = Header(...)):
        guard(svc.update_setting, x_user, key, body.get("value"))
        return {"ok": True}

    @app.get("/api/audit")
    def audit(x_user: str = Header(...)):
        read(x_user)
        return {"entries": svc.audit.entries(), "verify": svc.audit.verify()}

    @app.get("/api/logs")
    def logs(x_user: str = Header(...)):
        read(x_user)
        return list(RECENT)

    @app.post("/api/worker/run")
    def worker(x_user: str = Header(...)):
        guard(svc.roles.require, x_user, "errors.manage")
        return svc.jobs.run_due()

    return app


def _service():
    from .platform.logs import setup
    from .platform.store import Store
    setup()
    os.makedirs("var", exist_ok=True)
    return make_app(Service(Store(os.environ.get("FERRY_DB", "var/ferry.db"))))


app = _service() if FastAPI and os.environ.get("FERRY_SERVICE") == "1" else None
