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
- Cleanup fixes dirty values in the export before the rehearsal, from a preview with a token, and
  can be undone. The cutover watch applies signed change notifications from the source once each,
  and a parity job finds drift (missed changes, deletions) and alerts once per drift.
- Every decision is written to an operations log and replayed on start, so a restart forgets nothing.
"""
from __future__ import annotations

import copy
import csv
import io
import json
import logging

from . import cleanup as CL
from . import cutover as CU
from . import watch as W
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
from .platform.keys import ApiKeys
from .platform.ratelimit import RateLimiter
from .platform import webhooks as WH
from .platform.store import Store
from .rehearse import ORDER, convert, rehearse

log = logging.getLogger("ferry")

USERS = {"nina": {"name": "Nina Petrov", "role": "Operator"}, "omar": {"name": "Omar Haddad", "role": "Approver"},
         "lin": {"name": "Lin Park", "role": "Admin"}, "sara": {"name": "Sara Ali", "role": "Viewer"}}
PERMISSIONS = {
    "mapping.edit": ["Operator"], "migration.run": ["Operator"], "cutover.run": ["Operator"], "conflicts.decide": ["Operator"],
    "matches.decide": ["Operator", "Approver"], "batch.rollback": ["Operator", "Approver"],
    "mapping.signoff": ["Approver"], "owners.approve": ["Approver"],
    "errors.manage": ["Admin"], "settings.edit": ["Admin"], "keys.manage": ["Admin"],
    "cleanup.apply": ["Operator"], "watch.run": ["Operator"], "drift.decide": ["Operator"],
    "export": ["Operator", "Approver", "Admin"],
    "read": ["Operator", "Approver", "Admin", "Viewer"],
}
DEFAULT_SETTINGS = {"source": "zoho", "batch_size": 20, "freeze_at": CU.SNAPSHOT_AT, "write_back": True, "max_attempts": 4,
                    "rate_limit_per_minute": 120, "watch_every_minutes": 60, "webhook_url": "https://hooks.brightwater.example/ferry",
                    "slack_channel": "#crm-migration"}
# What each setting accepts. HubSpot's batch endpoints take at most 100 records.
SETTINGS_SPEC = {
    "source": {"type": "choice", "choices": ["zoho", "salesforce", "pipedrive"]},
    "batch_size": {"type": "int", "min": 1, "max": 100},
    "max_attempts": {"type": "int", "min": 1, "max": 10},
    "rate_limit_per_minute": {"type": "int", "min": 5, "max": 600},
    "watch_every_minutes": {"type": "int", "min": 15, "max": 1440},
    "write_back": {"type": "bool"},
    "freeze_at": {"type": "datetime"},
    "webhook_url": {"type": "url"},
    "slack_channel": {"type": "channel"},
}
WEBHOOK_EVENTS = ["cleanup.applied", "load.completed", "conflict.opened", "drift.detected"]
ENV = {"Zoho CRM": ["ZOHO_CLIENT_ID", "ZOHO_CLIENT_SECRET", "ZOHO_REFRESH_TOKEN"], "Salesforce": ["SALESFORCE_INSTANCE_URL", "SALESFORCE_CLIENT_ID", "SALESFORCE_CLIENT_SECRET"],
       "Pipedrive": ["PIPEDRIVE_API_TOKEN"], "HubSpot": ["HUBSPOT_PRIVATE_APP_TOKEN"], "Claude": ["ANTHROPIC_API_KEY"],
       "Slack": ["SLACK_BOT_TOKEN"], "Outbound webhooks": ["FERRY_WEBHOOK_SECRET"]}


def check_setting(key, value):
    """The value as stored, or ValueError saying what is allowed."""
    spec = SETTINGS_SPEC.get(key)
    if spec is None:
        raise KeyError(key)
    t = spec["type"]
    if t == "choice" and value not in spec["choices"]:
        raise ValueError(f"{key} must be one of {', '.join(spec['choices'])}.")
    if t == "int":
        if isinstance(value, bool) or not isinstance(value, int) or not spec["min"] <= value <= spec["max"]:
            raise ValueError(f"{key} must be a whole number from {spec['min']} to {spec['max']}.")
    if t == "bool" and not isinstance(value, bool):
        raise ValueError(f"{key} must be true or false.")
    if t == "datetime" and not (isinstance(value, str) and len(value) == 16 and value[4] == "-" and value[10] == "T"):
        raise ValueError(f"{key} must look like 2026-12-01T09:00.")
    if t == "url" and not (isinstance(value, str) and (value == "" or value.startswith("https://"))):
        raise ValueError(f"{key} must start with https:// (or be empty to switch webhooks off).")
    if t == "channel" and not (isinstance(value, str) and value.startswith("#") and 1 < len(value) <= 80):
        raise ValueError(f"{key} must be a Slack channel like #crm-migration.")
    return value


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
    def __init__(self, store=None, source_secret=None, out_secret="whsec_out_demo", key_token=None):
        self.s = store or Store()
        self.audit = Audit(self.s)
        self.jobs = Jobs(self.s, self.audit, base_delay=60)
        self.roles = Roles(USERS, PERMISSIONS)
        self.keys = ApiKeys(self.s, self.audit, token=key_token)
        self.limiter = RateLimiter(lambda: self.s.setting("rate_limit_per_minute"), self.s.clock)
        self.source_secret, self.out_secret = source_secret, out_secret
        self.hub = Hub()
        self.mig = Migration(RECORDED, hub=self.hub)
        self.adapters = {"Zoho CRM": Mock("Zoho CRM"), "Salesforce": Mock("Salesforce"), "Pipedrive": Mock("Pipedrive"),
                         "HubSpot": Mock("HubSpot"), "Claude": Mock("Claude (recorded mapping)"), "Slack": Mock("Slack"),
                         "Outbound webhooks": Mock("Outbound webhooks")}
        self.decisions, self.conflicts = {}, {}
        self._export = None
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
        self.jobs.handler("source.change")(lambda p, j: self._source_change(p))
        self.jobs.handler("watch.parity")(lambda p, j: self._watch())
        self.jobs.handler("webhook.deliver")(lambda p, j: self._deliver(p))
        self._replay()

    # ---------------------------------------------------------------- restart safety
    def _replay(self):
        """Rebuild the decisions from the operations log, in order, without auditing them again."""
        ops = self.s.ops()
        for o in ops:
            p = o["payload"]
            if o["kind"] == "mapping.edit":
                self.mig.edit("nina", dict(fixes.ALL)[p["label"]], p["label"])
            elif o["kind"] == "owner.approve":
                self.mig.approve_owner("omar", p["zoho"], p["hubspot"])
            elif o["kind"] == "sign_off":
                self.mig.sign_off("omar")
            elif o["kind"] == "sign_off.withdrawn":
                self.mig.approval = None
            elif o["kind"] == "match.decide":
                self.decisions[p["record"]] = p["action"]
            elif o["kind"] == "conflict.decide":
                self.conflicts[p["key"]] = p["keep"]
        if ops:
            log.info("replayed", extra={"ctx": {"ops": len(ops)}})
        return len(ops)

    # ---------------------------------------------------------------- the export, after cleanup
    def export(self):
        if self._export is None:
            ex = EXPORT
            for v in sorted(self.s.list("cleanup", status="applied"), key=lambda c: c["n"]):
                ex = CL.apply(ex, v["changes"])
            self._export = ex
        return self._export

    def _rehearsal(self):
        return rehearse(self.mig.m, self.export())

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
        self.s.op(who, "mapping.edit", {"label": label})
        self._do(who, "mapping.edit", f"mapping:{version(self.mig.m)}", {"fix": label, "sign_off_withdrawn": had})

    def approve_owner(self, who, zoho_owner, hub_owner):
        self._need(who, "owners.approve", f"owner:{zoho_owner}")
        self.mig.approve_owner("omar", zoho_owner, hub_owner)
        self.s.op(who, "owner.approve", {"zoho": zoho_owner, "hubspot": hub_owner})
        self._do(who, "owner.approved", f"owner:{zoho_owner}", {"to": hub_owner})

    def rehearse(self, who):
        self._need(who, "migration.run", "rehearsal")
        return self._queue("migration.rehearse", {}, f"rehearse:{version(self.mig.m)}", who)

    def _rehearse(self):
        r = self._rehearsal()
        self.s.put("runs", "rehearsal", {"version": version(self.mig.m), "totals": r["totals"]}, status="done")
        return r["totals"]

    def match(self, who):
        self._need(who, "migration.run", "matches")
        return self._queue("match.run", {}, f"match:{version(self.mig.m)}", who)

    def _plan(self):
        return MT.match(self._rehearsal(), self.export(), decisions=self.decisions)

    def _match(self):
        p = self._plan()
        self.s.put("runs", "matches", p, status="open" if MT.open_reviews(p) else "done")
        return {"matched": sum(len(x) for x in p["matches"].values()), "reviews": len(MT.open_reviews(p))}

    def decide_match(self, who, zid, action):
        self._need(who, "matches.decide", f"record:{zid}")
        if action not in ("merge", "separate"):
            raise ValueError("Decide merge or separate.")
        self.decisions[zid] = action
        self.s.op(who, "match.decide", {"record": zid, "action": action})
        self._do(who, f"match.{action}", f"record:{zid}")
        self._match()

    def sign_off(self, who):
        self._need(who, "mapping.signoff", "mapping")
        a = self.mig.sign_off("omar")
        self.s.op(who, "sign_off", {"version": a["version"]})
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
        r = self._rehearsal()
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
        r = self._rehearsal()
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
            rec = self.reconcile()
            self.s.put("runs", "reconcile", rec, status="done")
            self.s.put("runs", "load", dict(self.s.get("runs", "load"), finished=True), status="done")
            self._event("load.completed", f"load:{c['version']}", {"version": c["version"], "batches": c["of"],
                        "missing": sum(len(v["missing"]) for v in rec.values())})
        return {"written": b["ok"], "rejected": [f["id"] for f in b["failed"]]}

    def reconcile(self):
        r = self._rehearsal()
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
                self._event("conflict.opened", key, {"record": i["id"], "property": i["prop"], "source": i["source"], "hubspot": i["hubspot"]}, slack=True)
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
        self.s.op(who, "conflict.decide", {"key": key, "keep": keep})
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

    # ---------------------------------------------------------------- cleanup
    def cleanup_preview(self, who, rules=None):
        self._need(who, "read", "cleanup")
        return self._preview(rules)

    def _preview(self, rules=None):
        rules = [r for r in (rules or CL.ORDER) if r in CL.RULES]
        p = CL.preview(self.export(), rules)
        before = self._rehearsal()["totals"]
        after = rehearse(self.mig.m, CL.apply(self.export(), p["changes"]))["totals"]
        p["effect"] = {o: {"before": before[o], "after": after[o]} for o in before}
        return p

    def cleanup_apply(self, who, token, rules=None):
        self._need(who, "cleanup.apply", "cleanup")
        if self.s.get("runs", "load"):
            raise ValueError("The load has started; clean the data in HubSpot now, not in the export.")
        p = self._preview(rules)
        if not p["changes"]:
            raise ValueError("Nothing to clean with these rules.")
        if token != p["token"]:
            self.audit.record(who, "cleanup.refused", "cleanup", {"why": "stale preview", "token": token}, role=USERS[who]["role"])
            raise ValueError("The data or the rules changed since this preview. Preview again and apply that.")
        n = len(self.s.list("cleanup")) + 1
        v = {"n": n, "token": token, "rules": p["selected"], "changes": p["changes"], "by": who, "at": self.s.clock(), "effect": p["effect"]}
        self.s.put("cleanup", f"v{n}", v, status="applied")
        self._export = None
        withdrawn = bool(self.mig.approval)
        if withdrawn:
            self.mig.approval = None
            self.s.op(who, "sign_off.withdrawn", {"why": f"cleanup v{n}"})
        self._do(who, "cleanup.applied", f"cleanup:v{n}", {"changes": len(p["changes"]), "rules": p["selected"], "sign_off_withdrawn": withdrawn})
        self._event("cleanup.applied", f"cleanup:v{n}", {"version": n, "changes": len(p["changes"]), "rules": p["selected"]})
        return {"version": n, "changes": len(p["changes"]), "sign_off_withdrawn": withdrawn}

    def cleanup_undo(self, who, n):
        self._need(who, "cleanup.apply", f"cleanup:v{n}")
        v = self.s.get("cleanup", f"v{n}")
        if not v:
            raise KeyError(n)
        if v["_status"] != "applied":
            raise ValueError(f"Cleanup v{n} is already undone.")
        if self.s.get("runs", "load"):
            raise ValueError("The load has started; this cleanup is already in HubSpot.")
        later = [c for c in self.s.list("cleanup", status="applied") if c["n"] > n]
        if later:
            raise ValueError(f"Undo cleanup v{later[-1]['n']} first: it was applied on top of this one.")
        self.s.put("cleanup", f"v{n}", {k: x for k, x in v.items() if not k.startswith("_")}, status="undone")
        self._export = None
        if self.mig.approval:
            self.mig.approval = None
            self.s.op(who, "sign_off.withdrawn", {"why": f"cleanup v{n} undone"})
        self._do(who, "cleanup.undone", f"cleanup:v{n}", {"changes": len(v["changes"])})

    # ---------------------------------------------------------------- cutover watch
    def source_webhook(self, body, signature):
        """A signed change notification from the source. Returns the job, or the first job for a redelivery."""
        if not self.source_secret:
            raise Permanent("Source webhooks are off: set FERRY_SOURCE_WEBHOOK_SECRET.")
        try:
            WH.verify(signature, body, self.source_secret, self.s.clock())
        except WH.BadSignature as e:
            self.audit.record("source", "webhook.refused", "webhook:source", {"why": str(e)})
            raise
        try:
            evt = json.loads(body)
            eid, obj, zid, changes = evt["event_id"], evt["obj"], evt["id"], evt["changes"]
            if obj not in ORDER or not isinstance(changes, dict) or not changes:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise ValueError("The notification needs event_id, obj (companies, contacts or deals), id and changes.")
        src = evt.get("source", self.s.setting("source"))
        seen = self.s.x("SELECT job_id FROM webhook_events WHERE source=? AND event_id=?", (src, eid)).fetchone()
        if seen:
            self.audit.record("source", "webhook.duplicate", f"event:{eid}", {"job": seen[0]})
            return {"id": seen[0], "duplicate": True}
        r = self.jobs.enqueue("source.change", {"event_id": eid, "obj": obj, "id": zid, "changes": changes, "at": evt.get("at"), "by": evt.get("by")},
                              key=f"change:{src}:{eid}", max_attempts=self.s.setting("max_attempts"))
        self.s.x("INSERT INTO webhook_events VALUES (?,?,?,?)", (src, eid, self.s.clock(), r["id"]))
        self.audit.record("source", "webhook.received", f"event:{eid}", {"record": f"{obj}:{zid}", "fields": sorted(changes), "job": r["id"]})
        return r

    def _source_now(self):
        edits = [{"obj": c["obj"], "id": c["id"], "changes": {c["field"]: c["value"]}} for c in CU.CHANGES]
        edits += [{"obj": e["obj"], "id": e["id"], "changes": e["changes"]} for e in sorted(self.s.list("source_edits"), key=lambda e: e["seq"])]
        deleted = {}
        for d in self.s.list("source_deletes"):
            deleted.setdefault(d["obj"], set()).add(d["id"])
        return W.source_now(self.export(), edits, deleted, created=[{"obj": n["obj"], "record": n["record"]} for n in CU.NEW])

    def _source_change(self, p):
        seq = len(self.s.list("source_edits")) + 1
        self.s.put("source_edits", p["event_id"], {"seq": seq, "obj": p["obj"], "id": p["id"], "changes": p["changes"], "at": p.get("at"),
                                                   "by": p.get("by"), "via": "webhook"}, status="received")
        if p["id"] not in self.hub.objects[p["obj"]]:
            return {"synced": False, "why": "not in HubSpot yet; the load or the delta carries it"}
        rec = next(r for r in self._source_now()[SRC.KEY[p["obj"]]] if r["id"] == p["id"])
        props, _ = convert(p["obj"], rec, self.mig.m)
        targets = {r["from"]: r["to"] for r in self.mig.m["fields"][p["obj"]]}
        changed = {targets[f]: props.get(targets[f]) for f in p["changes"] if f in targets}
        self.adapters["HubSpot"].call("batch_upsert", object=p["obj"], n=1)
        cur = self.hub.objects[p["obj"]][p["id"]]
        self.hub.objects[p["obj"]][p["id"]] = dict(cur, **changed)
        self.s.put("source_edits", p["event_id"], dict(self.s.get("source_edits", p["event_id"]), synced=changed), status="synced")
        return {"synced": True, "properties": sorted(changed)}

    def source_silent(self, item):
        """The demo's way of changing the source without a notification (as a lost notification would)."""
        if item["kind"] == "delete":
            self.s.put("source_deletes", f"{item['obj']}:{item['id']}", item, status="deleted")
        else:
            seq = len(self.s.list("source_edits")) + 1
            self.s.put("source_edits", f"silent:{item['obj']}:{item['id']}:{item['field']}",
                       {"seq": seq, "obj": item["obj"], "id": item["id"], "changes": {item["field"]: item["value"]}, "at": item["at"],
                        "by": item["by"], "via": "no notification"}, status="received")

    def run_watch(self, who):
        self._need(who, "watch.run", "watch")
        slot = int(self.s.clock() // (60 * self.s.setting("watch_every_minutes")))
        return self._queue("watch.parity", {}, f"watch:{slot}", who)

    def _watch(self):
        found = W.drift(self.mig.m, self._source_now(), self.hub.objects, set(self.s.setting("watch_baseline") or []))
        runs = self.s.list("watch_runs")
        if self.s.setting("watch_baseline") is None:
            keys = sorted(W.diff(self.mig.m, self._source_now(), self.hub.objects))
            self.s.set_setting("watch_baseline", keys)
            self.s.put("watch_runs", str(len(runs) + 1), {"n": len(runs) + 1, "at": self.s.clock(), "baseline": len(keys), "drift": 0, "new": 0}, status="baseline")
            return {"baseline": len(keys)}
        new = 0
        for d in found:
            have = self.s.get("drift", d["key"])
            if have and have["_status"] != "resolved":
                continue
            new += 1
            self.s.put("drift", d["key"], dict(d, found_at=self.s.clock()), status="open")
            self._event("drift.detected", d["key"], {"record": f"{d['obj']}:{d['id']}", "kind": d["kind"], "property": d.get("prop"),
                                                     "why": d["why"]}, slack=True)
        self.s.put("watch_runs", str(len(runs) + 1), {"n": len(runs) + 1, "at": self.s.clock(), "drift": len(found), "new": new}, status="done")
        return {"drift": len(found), "new": new}

    def decide_drift(self, who, key, action):
        self._need(who, "drift.decide", key)
        d = self.s.get("drift", key)
        if not d:
            raise KeyError(key)
        if d["_status"] != "open":
            raise ValueError("This drift is already decided.")
        if action not in d["actions"]:
            raise ValueError(f"Choose {' or '.join(d['actions'])}.")
        if action == "sync" and d["kind"] == "changed":
            self.hub.objects[d["obj"]][d["id"]][d["prop"]] = d["source"]
        elif action == "sync":
            rec = next(r for r in self._source_now()[SRC.KEY[d["obj"]]] if r["id"] == d["id"])
            props, _ = convert(d["obj"], rec, self.mig.m)
            self.hub.upsert(d["obj"], [{"props": props}])
        elif action == "archive":
            self.hub.delete(d["obj"], d["id"])
        else:
            self.s.set_setting("watch_baseline", sorted(set(self.s.setting("watch_baseline") or []) | {key}))
        self.adapters["HubSpot"].call("drift." + action, object=d["obj"], id=d["id"])
        self.s.put("drift", key, dict({k: v for k, v in d.items() if not k.startswith("_")}, decided=action, by=who), status="resolved")
        self._do(who, "drift." + action, key)

    # ---------------------------------------------------------------- notifications
    def _event(self, name, ref, data, slack=False):
        if slack:
            self.jobs.enqueue("webhook.deliver", {"to": "slack", "event": name, "ref": ref, "data": data}, key=f"slack:{name}:{ref}",
                              max_attempts=self.s.setting("max_attempts"))
        if self.s.setting("webhook_url"):
            self.jobs.enqueue("webhook.deliver", {"to": "webhook", "event": name, "ref": ref, "data": data}, key=f"hook:{name}:{ref}",
                              max_attempts=self.s.setting("max_attempts"))

    def _deliver(self, p):
        at = self.s.clock()
        if p["to"] == "slack":
            text = {"drift.detected": "Drift on {record}: {why}", "conflict.opened": "Conflict on {record} {property}: source says {source}, HubSpot says {hubspot}. Decide in Ferry."}
            msg = text.get(p["event"], p["event"]).format(**{k: v for k, v in p["data"].items()})
            self.adapters["Slack"].call("chat.postMessage", channel=self.s.setting("slack_channel"), text=msg)
            out = {"to": "slack", "channel": self.s.setting("slack_channel"), "text": msg}
        else:
            body = WH.envelope(p["event"], dict(p["data"], ref=p["ref"]), at)
            sig = WH.sign(self.out_secret, at, body)
            self.adapters["Outbound webhooks"].call("post", url=self.s.setting("webhook_url"), event=p["event"])
            out = {"to": self.s.setting("webhook_url"), "signature": sig, "body": body.decode()}
        n = len(self.s.list("deliveries")) + 1
        self.s.put("deliveries", str(n), dict(out, n=n, event=p["event"], ref=p["ref"], at=at), status="delivered")
        return {"delivered": p["to"]}

    # ---------------------------------------------------------------- keys, exports, pages
    def issue_key(self, who, user, label=""):
        self._need(who, "keys.manage", f"user:{user}")
        if user not in USERS:
            raise ValueError("Unknown user.")
        return self.keys.issue(user, label, actor=who)

    def revoke_key(self, who, key_id):
        self._need(who, "keys.manage", key_id)
        self.keys.revoke(key_id, who)

    def export_csv(self, who, what):
        self._need(who, "export", f"export:{what}")
        buf = io.StringIO()
        w = csv.writer(buf)
        if what == "skip":
            w.writerow(["object", "record", "status", "problem"])
            for obj, rows in self._rehearsal()["objects"].items():
                for x in rows:
                    if x["status"] == "error":
                        for p in x["problems"]:
                            if p["level"] == "error":
                                w.writerow([obj, x["id"], "would fail", p["text"]])
        elif what == "reconcile":
            w.writerow(["object", "expected", "in_hubspot", "missing", "differ"])
            for obj, r in self.reconcile().items():
                w.writerow([obj, r["expected"], r["in_hubspot"], " ".join(r["missing"]), " ".join(r["differ"])])
        elif what == "audit":
            w.writerow(["seq", "at", "actor", "role", "action", "target", "detail"])
            for a in reversed(self.audit.entries(limit=100000)):
                w.writerow([a["seq"], a["at"], a["actor"], a["role"] or "", a["action"], a["target"] or "", json.dumps(a["detail"], sort_keys=True)])
        elif what == "cleanup":
            w.writerow(["version", "rule", "object", "record", "field", "before", "after", "status"])
            for v in self.s.list("cleanup"):
                for c in v["changes"]:
                    w.writerow([v["n"], c["rule"], c["obj"], c["id"], c["field"], c["before"], c["after"], v["_status"]])
        else:
            raise KeyError(what)
        self._do(who, "export", f"export:{what}")
        return buf.getvalue()

    def audit_page(self, offset=0, limit=50, action=None):
        rows = self.audit.entries(limit=100000)
        if action:
            rows = [r for r in rows if r["action"].startswith(action)]
        offset, limit = max(0, int(offset)), max(1, min(int(limit), 200))
        return {"items": rows[offset:offset + limit], "total": len(rows), "offset": offset, "limit": limit,
                "next": offset + limit if offset + limit < len(rows) else None}

    def jobs_page(self, status=None, offset=0, limit=50):
        rows = self.jobs.list(status, limit=100000)
        offset, limit = max(0, int(offset)), max(1, min(int(limit), 200))
        return {"items": rows[offset:offset + limit], "total": len(rows), "offset": offset, "limit": limit,
                "next": offset + limit if offset + limit < len(rows) else None}

    # ---------------------------------------------------------------- admin
    def error_action(self, who, job_id, what):
        self._need(who, "errors.manage", f"job:{job_id}")
        (self.jobs.retry if what == "retry" else self.jobs.drop)(job_id, actor=who)

    def update_setting(self, who, key, value):
        self._need(who, "settings.edit", f"setting:{key}")
        try:
            check_setting(key, value)
        except ValueError as e:
            self.audit.record(who, "setting.refused", f"setting:{key}", {"value": value, "why": str(e)}, role=USERS[who]["role"])
            raise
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
                "approval": self.mig.approval, "version": version(self.mig.m), "blocking": len(blocking(self.mig.issues())),
                "settings_spec": SETTINGS_SPEC, "schema_version": self.s.schema_version(), "webhook_events": WEBHOOK_EVENTS,
                "cleanup": {"versions": [clean(c) for c in self.s.list("cleanup")]},
                "watch": {"runs": [clean(r) for r in self.s.list("watch_runs")], "drift": [clean(d) for d in self.s.list("drift")],
                          "baseline": len(self.s.setting("watch_baseline") or []), "edits": [clean(e) for e in self.s.list("source_edits")],
                          "deleted": [clean(d) for d in self.s.list("source_deletes")]},
                "deliveries": [clean(d) for d in self.s.list("deliveries")], "keys": self.keys.list(),
                "inbound": [dict(r) for r in self.s.x("SELECT * FROM webhook_events ORDER BY received_at")]}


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
    import random
    rnd = random.Random(1218)
    svc = Service(Store(path, clock=lambda: clock[0]), source_secret=DEMO_SOURCE_SECRET,
                  key_token=lambda: "".join(rnd.choice("abcdefghijkmnpqrstuvwxyz23456789") for _ in range(32)))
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
    for user, label in (("nina", "RevOps scripts"), ("omar", "Approval inbox"), ("sara", "Sales ops dashboard"), ("nina", "Old laptop")):
        svc.issue_key("lin", user, label)
    attempt(svc.issue_key, "nina", "nina", "self-service")
    svc.revoke_key("lin", svc.keys.list()[-1]["id"])
    stale = svc.cleanup_preview("nina")["token"]                     # every rule, including the suggestion
    attempt(svc.cleanup_apply, "nina", stale, CLEAN_RULES)            # the token is for another change set
    svc.cleanup_apply("nina", svc.cleanup_preview("nina", CLEAN_RULES)["token"], CLEAN_RULES)
    svc.cleanup_apply("nina", svc.cleanup_preview("nina", ["last_name_from_email"])["token"], ["last_name_from_email"])
    svc.cleanup_undo("nina", 2)                                       # sales can't confirm the last name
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
    attempt(svc.update_setting, "lin", "batch_size", 500)            # HubSpot batches take at most 100
    svc.update_setting("lin", "batch_size", 50)
    attempt(svc.cleanup_apply, "nina", svc.cleanup_preview("nina", ["last_name_from_email"])["token"], ["last_name_from_email"])
    # the parallel run: the watch takes its baseline, then the source keeps changing
    svc.run_watch("nina")
    drain()
    send = lambda evt, secret=DEMO_SOURCE_SECRET: attempt(svc.source_webhook, json.dumps(evt).encode(),  # noqa: E731
                                                       WH.sign(secret, clock[0], json.dumps(evt).encode()))
    send(W.EVENTS[0])
    send(W.EVENTS[0])                                               # redelivered: the same job
    send(dict(W.EVENTS[1], changes={"Amount": "1,00"}, event_id="zoho-ntf-99999"), secret="whsec_guess")
    send(W.EVENTS[1])
    drain()
    for item in W.SILENT:
        svc.source_silent(item)
    tick(3600)
    svc.run_watch("nina")
    svc.run_watch("nina")                                           # the same hour: queued once
    drain()
    tick(3600)
    svc.run_watch("nina")                                           # nothing new: no second alert
    drain()
    attempt(svc.decide_drift, "omar", "companies:A012:phone", "sync")
    svc.decide_drift("nina", "companies:A012:phone", "sync")
    svc.decide_drift("nina", "deals:D033", "archive")
    return svc


DEMO_SOURCE_SECRET = "whsec_source_demo"
CLEAN_RULES = ["email_double_at", "email_case", "phone_e164", "repeated_text"]
