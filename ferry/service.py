"""The service around the migration: extract, rehearse, match, load, reconcile and cut over as
background jobs, with roles and a hash-chained audit log.

- Extract pulls the export from the source (Zoho, Salesforce or Pipedrive) through its adapter; a
  rate limit is retried with backoff.
- Match finds records HubSpot already has; likely matches wait for a person.
- The load is a chain of batch jobs, companies first, each keyed by mapping version and batch, so a
  retried or repeated batch writes nothing twice. It starts only with a sign-off on this exact
  mapping, no open match reviews, and failing records acknowledged.
- Cutover runs the delta, holds conflicts for a decision, keeps HubSpot-only edits and writes
  records created in HubSpot back to the source; one the source would refuse goes to the error queue.
"""
from __future__ import annotations

import copy
import logging

from . import cutover as CU
from . import fixes
from . import matching as MT
from . import sources as SRC
from .data import EXPORT
from .evals import RECORDED
from .mapping import blocking
from .migration import Migration, MigrationError, MockHubSpot, RateLimited, version
from .platform.adapters import Mock
from .platform.audit import Audit
from .platform.auth import Forbidden, Roles
from .platform.jobs import Jobs, Permanent
from .platform.store import Store
from .rehearse import ORDER, rehearse

log = logging.getLogger("ferry")

USERS = {"nina": {"name": "Nina Petrov", "role": "Operator"}, "omar": {"name": "Omar Haddad", "role": "Approver"},
         "lin": {"name": "Lin Park", "role": "Admin"}, "sara": {"name": "Sara Ali", "role": "Viewer"}}
PERMISSIONS = {
    "mapping.edit": ["Operator"], "migration.run": ["Operator"], "cutover.run": ["Operator"], "conflicts.decide": ["Operator"],
    "matches.decide": ["Operator", "Approver"], "batch.rollback": ["Operator", "Approver"],
    "mapping.signoff": ["Approver"], "owners.approve": ["Approver"],
    "errors.manage": ["Admin"], "settings.edit": ["Admin"],
    "read": ["Operator", "Approver", "Admin", "Viewer"],
}
DEFAULT_SETTINGS = {"source": "zoho", "batch_size": 20, "freeze_at": CU.SNAPSHOT_AT, "write_back": True, "max_attempts": 4}
ENV = {"Zoho CRM": ["ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN"], "Salesforce": ["SALESFORCE_INSTANCE_URL", "SALESFORCE_CLIENT_ID", "SALESFORCE_CLIENT_SECRET"],
       "Pipedrive": ["PIPEDRIVE_API_TOKEN"], "HubSpot": ["HUBSPOT_PRIVATE_APP_TOKEN"], "Claude": ["ANTHROPIC_API_KEY"]}


class Hub(MockHubSpot):
    """The mock HubSpot with records already in it. A match stamps the source id on an existing
    record; the upsert then merges: fields the source has win, HubSpot-only fields stay."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.existing = {o: {e["hs_id"]: dict(e["props"]) for e in MT.EXISTING.get(o, [])} for o in ORDER}
        self.stamped = {o: {} for o in ORDER}

    def stamp(self, obj, zid, hs_id):
        self.objects[obj][zid] = dict(self.existing[obj].pop(hs_id), zoho_id=zid)
        self.stamped[obj][zid] = hs_id

    def upsert(self, obj, records):
        before = {r["props"]["zoho_id"]: copy.deepcopy(self.objects[obj].get(r["props"]["zoho_id"])) for r in records}
        res = super().upsert(obj, records)
        for x in res:
            if x["ok"] and before.get(x["id"]):
                self.objects[obj][x["id"]] = dict(before[x["id"]], **self.objects[obj][x["id"]])
                x["before"], x["created"] = before[x["id"]], False
        return res


class Service:
    def __init__(self, store=None):
        self.s = store or Store()
        self.audit = Audit(self.s)
        self.jobs = Jobs(self.s, self.audit, base_delay=60)
        self.roles = Roles(USERS, PERMISSIONS)
        self.hub = Hub()
        self.mig = Migration(RECORDED, hub=self.hub)
        self.adapters = {"Zoho CRM": Mock("Zoho CRM"), "Salesforce": Mock("Salesforce"), "Pipedrive": Mock("Pipedrive"),
                         "HubSpot": Mock("HubSpot"), "Claude": Mock("Claude (recorded mapping)")}
        self.decisions, self.conflicts = {}, {}
        for k, v in DEFAULT_SETTINGS.items():
            if self.s.setting(k) is None:
                self.s.set_setting(k, v)
        self.jobs.handler("source.extract")(lambda p, j: self._extract(p["source"]))
        self.jobs.handler("migration.rehearse")(lambda p, j: self._rehearse())
        self.jobs.handler("match.run")(lambda p, j: self._match())
        self.jobs.handler("load.batch")(lambda p, j: self._batch(p))
        self.jobs.handler("delta.run")(lambda p, j: self._delta())
        self.jobs.handler("delta.apply")(lambda p, j: self._apply(p["key"]))
        self.jobs.handler("writeback.record")(lambda p, j: self._writeback(p["key"]))

    # ---------------------------------------------------------------- helpers
    def _need(self, who, perm, target):
        try:
            self.roles.require(who, perm)
        except Forbidden as e:
            self.audit.record(who, "denied", target, {"action": perm, "why": str(e)}, role=USERS.get(who, {}).get("role"))
            log.warning("denied", extra={"ctx": {"who": who, "action": perm, "target": target}})
            raise

    def _do(self, who, action, target, detail=None):
        self.audit.record(who, action, target, detail, role=USERS[who]["role"])
        log.info(action, extra={"ctx": {"who": who, "target": target}})

    def _queue(self, kind, payload, key, who):
        r = self.jobs.enqueue(kind, payload, key=key, max_attempts=self.s.setting("max_attempts"))
        if not r["duplicate"]:
            log.info("queued", extra={"ctx": {"kind": kind, "key": key, "by": who}})
        return r

    # ---------------------------------------------------------------- extract, rehearse, match
    def extract(self, who):
        self._need(who, "migration.run", "source")
        src = self.s.setting("source")
        r = self._queue("source.extract", {"source": src}, f"extract:{src}:{self.s.setting('freeze_at')}", who)
        self._do(who, "extract.requested", f"source:{src}", {"duplicate": r["duplicate"]})
        return r

    def _extract(self, src):
        self.adapters[SRC.NAMES[src]].call("export", objects=list(SRC.OBJECT_NAMES[src].values()))
        native = SRC.render(src)
        can = SRC.normalize(src, native)
        counts = {SRC.OBJECT_NAMES[src][o]: len(can[k]) for o, k in SRC.KEY.items()}
        self.s.put("runs", "extract", {"source": src, "counts": counts, "losses": SRC.LOSSES[src]}, status="done")
        return counts

    def edit_mapping(self, who, label):
        self._need(who, "mapping.edit", "mapping")
        fn = dict(fixes.ALL)[label]
        had = bool(self.mig.approval)
        self.mig.edit("nina", fn, label)
        self._do(who, "mapping.edit", f"mapping:{version(self.mig.m)}", {"fix": label, "sign_off_withdrawn": had})

    def approve_owner(self, who, zoho_owner, hub_owner):
        self._need(who, "owners.approve", f"owner:{zoho_owner}")
        self.mig.approve_owner("omar", zoho_owner, hub_owner)
        self._do(who, "owner.approved", f"owner:{zoho_owner}", {"to": hub_owner})

    def rehearse(self, who):
        self._need(who, "migration.run", "rehearsal")
        return self._queue("migration.rehearse", {}, f"rehearse:{version(self.mig.m)}", who)

    def _rehearse(self):
        r = rehearse(self.mig.m)
        self.s.put("runs", "rehearsal", {"version": version(self.mig.m), "totals": r["totals"]}, status="done")
        return r["totals"]

    def match(self, who):
        self._need(who, "migration.run", "matches")
        return self._queue("match.run", {}, f"match:{version(self.mig.m)}", who)

    def _plan(self):
        return MT.match(rehearse(self.mig.m), EXPORT, decisions=self.decisions)

    def _match(self):
        p = self._plan()
        self.s.put("runs", "matches", p, status="open" if MT.open_reviews(p) else "done")
        return {"matched": sum(len(x) for x in p["matches"].values()), "reviews": len(MT.open_reviews(p))}

    def decide_match(self, who, zid, action):
        self._need(who, "matches.decide", f"record:{zid}")
        if action not in ("merge", "separate"):
            raise ValueError("Decide merge or separate.")
        self.decisions[zid] = action
        self._do(who, f"match.{action}", f"record:{zid}")
        self._match()

    def sign_off(self, who):
        self._need(who, "mapping.signoff", "mapping")
        a = self.mig.sign_off("omar")
        self._do(who, "mapping.signed_off", f"mapping:{a['version']}")
        return a

    # ---------------------------------------------------------------- load
    def start_load(self, who, acknowledge_errors=False):
        self._need(who, "migration.run", "load")
        try:
            return self._start_load(who, acknowledge_errors)
        except ValueError as e:
            self.audit.record(who, "load.refused", f"mapping:{version(self.mig.m)}", {"why": str(e)}, role=USERS[who]["role"])
            raise

    def _start_load(self, who, acknowledge_errors):
        v = version(self.mig.m)
        if not self.mig.approval or self.mig.approval["version"] != v:
            raise ValueError("The load needs a sign-off on this exact mapping.")
        plan = self._plan()
        if MT.open_reviews(plan):
            raise ValueError(f"{len(MT.open_reviews(plan))} likely matches with HubSpot records still need a decision.")
        r = rehearse(self.mig.m)
        errors = sum(t["error"] for t in r["totals"].values())
        if errors and not acknowledge_errors:
            raise ValueError(f"{errors} record(s) would fail. Acknowledge them to load the rest and keep the list.")
        for obj, zid, hs in MT.stamps(plan):
            self.hub.stamp(obj, zid, hs)
        size = self.s.setting("batch_size")
        chunks = []
        for obj in ORDER:
            ids = [x["id"] for x in r["objects"][obj] if x["status"] != "error" and not x.get("merged_into")]
            chunks += [{"obj": obj, "ids": ids[k:k + size]} for k in range(0, len(ids), size)]
        for n, c in enumerate(chunks, 1):
            c["n"], c["version"], c["of"] = n, v, len(chunks)
        self.s.put("runs", "load", {"version": v, "chunks": chunks, "stamped": len(MT.stamps(plan)), "acknowledged_errors": errors}, status="running")
        self._do(who, "load.started", f"mapping:{v}", {"batches": len(chunks), "stamped": len(MT.stamps(plan)), "acknowledged_errors": errors})
        return self._queue("load.batch", chunks[0], f"load:{v}:1", who)

    def _batch(self, c):
        r = rehearse(self.mig.m)
        rows = {x["id"]: x for x in r["objects"][c["obj"]]}
        chunk = [rows[i] for i in c["ids"]]
        try:
            self.adapters["HubSpot"].call("batch_upsert", object=c["obj"], n=len(chunk))
            res = self.hub.upsert(c["obj"], chunk)
        except RateLimited as e:
            raise ConnectionError(f"HubSpot {e}: retrying batch {c['n']} with the same idempotency keys")
        b = {"n": c["n"], "obj": c["obj"], "ids": c["ids"], "results": res, "retries": [], "rolled_back": False,
             "ok": sum(1 for x in res if x["ok"]), "failed": [x for x in res if not x["ok"]]}
        self.mig.batches.append(b)
        self.s.put("batches", str(c["n"]), {k: v for k, v in b.items() if k != "results"}, status="written")
        if c["n"] < c["of"]:
            nxt = self.s.get("runs", "load")["chunks"][c["n"]]
            self.jobs.enqueue("load.batch", nxt, key=f"load:{c['version']}:{c['n'] + 1}", max_attempts=self.s.setting("max_attempts"))
        else:
            self.s.put("runs", "reconcile", self.reconcile(), status="done")
        return {"written": b["ok"], "rejected": [f["id"] for f in b["failed"]]}

    def reconcile(self):
        r = rehearse(self.mig.m)
        out = {}
        for obj in ORDER:
            exp = {x["id"]: x["props"] for x in r["objects"][obj] if x["status"] != "error" and not x.get("merged_into")}
            got = self.hub.objects[obj]
            missing = sorted(set(exp) - set(got))
            differ = sorted(z for z in set(exp) & set(got) if any(got[z].get(k) != v for k, v in exp[z].items()))
            kept = sum(1 for z in set(exp) & set(got) if set(got[z]) - set(exp[z]))
            out[obj] = {"expected": len(exp), "in_hubspot": len(got), "missing": missing, "differ": differ, "kept_hubspot_fields": kept,
                        "updated_existing": len(self.hub.stamped[obj])}
        return out

    def rollback(self, who, n):
        self._need(who, "batch.rollback", f"batch:{n}")
        try:
            self.mig.rollback("nina", n)
        except MigrationError as e:
            self.audit.record(who, "rollback.refused", f"batch:{n}", {"why": str(e)}, role=USERS[who]["role"])
            raise ValueError(str(e))
        self.s.put("batches", str(n), dict(self.s.get("batches", str(n)), rolled_back=True), status="rolled back")
        self._do(who, "batch.rolled_back", f"batch:{n}")

    # ---------------------------------------------------------------- cutover
    def run_delta(self, who):
        self._need(who, "cutover.run", "delta")
        self._do(who, "delta.requested", "cutover")
        return self._queue("delta.run", {}, f"delta:{self.s.setting('freeze_at')}", who)

    def _items(self):
        return {i["key"]: i for i in CU.plan(self.mig.m, decisions=self.conflicts)}

    def _delta(self):
        out = {"update": 0, "create": 0, "conflict": 0, "kept": 0, "writeback": 0}
        for key, i in self._items().items():
            if i["kind"] in ("update", "create"):
                self._upsert(i["obj"], i["props"])
                self.s.put("delta", key, i, status="applied")
            elif i["kind"] == "conflict":
                self.s.put("delta", key, i, status="needs a decision")
            elif i["kind"] == "kept":
                self.s.put("delta", key, i, status="kept")
            elif i["kind"] == "backsync":
                if not self.s.setting("write_back"):
                    continue
                self.s.put("delta", key, i, status="queued")
                self.jobs.enqueue("writeback.record", {"key": key}, key=f"writeback:{key}", max_attempts=self.s.setting("max_attempts"))
                out["writeback"] += 1
                continue
            out[i["kind"]] += 1
        return out

    def _upsert(self, obj, props):
        cur = self.hub.objects[obj].get(props["zoho_id"], {})
        self.hub.upsert(obj, [{"props": dict(cur, **props)}])

    def decide_conflict(self, who, key, keep):
        self._need(who, "conflicts.decide", key)
        if keep not in ("source", "hubspot"):
            raise ValueError("Keep source or hubspot.")
        self.conflicts[key] = keep
        self._do(who, "conflict.decided", key, {"keep": keep})
        return self._queue("delta.apply", {"key": key}, f"apply:{key}:{keep}", who)

    def _apply(self, key):
        i = self._items()[key]
        if i["keep"] == "source":
            cur = self.hub.objects[i["obj"]][i["id"]]
            self.hub.objects[i["obj"]][i["id"]] = dict(cur, **{i["prop"]: i["source"]})
        self.s.put("delta", key, i, status="kept " + i["keep"])
        return {"kept": i["keep"]}

    def _writeback(self, key):
        i = self._items()[key]
        if CU.refused(i):
            self.s.put("delta", key, i, status="refused")
            raise Permanent(next(p for p in i["problems"] if "can't be written back" in p))
        src = self.s.setting("source")
        self.adapters[SRC.NAMES[src]].call("create", object=SRC.OBJECT_NAMES[src][i["obj"]], record=i["record"])
        self.s.put("delta", key, i, status="written back")
        return {"written_to": SRC.NAMES[src]}

    # ---------------------------------------------------------------- admin
    def error_action(self, who, job_id, what):
        self._need(who, "errors.manage", f"job:{job_id}")
        (self.jobs.retry if what == "retry" else self.jobs.drop)(job_id, actor=who)

    def update_setting(self, who, key, value):
        self._need(who, "settings.edit", f"setting:{key}")
        if key not in DEFAULT_SETTINGS:
            raise KeyError(key)
        if key == "source" and value not in SRC.SOURCES:
            raise ValueError("Source must be zoho, salesforce or pipedrive.")
        self.s.set_setting(key, value)
        self._do(who, "setting.changed", f"setting:{key}", {"value": value})

    def integrations(self):
        return [dict(a.status(), env=ENV[k]) for k, a in self.adapters.items()]

    def snapshot(self):
        clean = lambda r: {k: v for k, v in r.items() if k != "_version"}  # noqa: E731
        return {"extract": clean(self.s.get("runs", "extract") or {}), "rehearsal": clean(self.s.get("runs", "rehearsal") or {}),
                "matches": clean(self.s.get("runs", "matches") or {}), "load": clean(self.s.get("runs", "load") or {}),
                "reconcile": clean(self.s.get("runs", "reconcile") or {}), "batches": [clean(b) for b in self.s.list("batches")],
                "delta": [clean(d) for d in self.s.list("delta")], "jobs": self.jobs.list(limit=300), "job_counts": self.jobs.counts(),
                "audit": self.audit.entries(limit=300), "audit_ok": self.audit.verify(), "integrations": self.integrations(),
                "roles": self.roles.matrix(), "users": USERS, "settings": {k: self.s.setting(k) for k in DEFAULT_SETTINGS},
                "approval": self.mig.approval, "version": version(self.mig.m), "blocking": len(blocking(self.mig.issues()))}


def demo_run(path=":memory:"):
    """Migration week through the service: the Zoho export (rate-limited once), the mapping fixed and
    signed off, records HubSpot already had matched and decided, a load whose third batch hits a
    rate limit and retries with the same keys, the record HubSpot rejects found by reconciliation, a
    rollback refused because later batches link to it, then cutover: the delta, a conflict decided,
    a HubSpot-only edit kept, and write-backs to Zoho, one refused and parked in the error queue."""
    import calendar

    from .platform import logs
    logs.setup()
    clock = [float(calendar.timegm((2026, 12, 1, 9, 0, 0)))]
    svc = Service(Store(path, clock=lambda: clock[0]))
    tick = lambda s: clock.__setitem__(0, clock[0] + s)  # noqa: E731

    def attempt(fn, *a):
        try:
            return fn(*a)
        except (Forbidden, ValueError) as e:
            log.info("refused", extra={"ctx": {"action": fn.__name__, "why": str(e)}})

    def drain():
        for _ in range(8):
            svc.jobs.run_due()
            tick(120)

    svc.adapters["Zoho CRM"].fail_next(1, ConnectionError("Zoho 429: API credit limit reached, retry later"))
    svc.extract("nina")
    svc.extract("nina")                                     # the same request again: queued once
    drain()
    svc.rehearse("nina")
    drain()
    attempt(svc.edit_mapping, "sara", fixes.ALL[0][0])
    for label, _ in fixes.ALL:
        svc.edit_mapping("nina", label)
    attempt(svc.approve_owner, "nina", "z5", "105")
    svc.approve_owner("omar", "z4", "104")
    svc.approve_owner("omar", "z5", "105")
    svc.rehearse("nina")
    svc.match("nina")
    drain()
    attempt(svc.start_load, "nina", True)                    # not signed off yet
    svc.sign_off("omar")
    attempt(svc.start_load, "nina", True)                    # likely matches still open
    svc.decide_match("nina", "A030", "separate")
    svc.decide_match("omar", "C031", "merge")
    svc.decide_match("nina", "C051", "separate")
    attempt(svc.start_load, "nina")                          # failing records not acknowledged
    svc.start_load("nina", True)
    drain()
    drain()
    attempt(svc.rollback, "sara", 1)
    attempt(svc.rollback, "nina", 1)                         # contacts and deals link to it
    tick(86400)
    CU.apply_hub_edits(svc.hub)
    svc.run_delta("nina")
    drain()
    attempt(svc.decide_conflict, "omar", "contacts:C010:jobtitle", "hubspot")
    svc.decide_conflict("nina", "contacts:C010:jobtitle", "hubspot")
    drain()
    for j in svc.jobs.list("dead"):
        attempt(svc.error_action, "nina", j["id"], "drop")
        svc.error_action("lin", j["id"], "drop")
    attempt(svc.update_setting, "omar", "batch_size", 50)
    svc.update_setting("lin", "batch_size", 50)
    return svc
