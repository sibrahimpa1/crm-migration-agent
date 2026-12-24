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
- Every decision is written to an operations log and replayed on start, and every write to HubSpot
  is in a journal with the value before it, so a restart forgets nothing and a batch loaded last
  week can still be rolled back.

One lock guards the decisions held in memory: run one process per migration.
"""
from __future__ import annotations

import copy
import datetime
import functools
import json
import logging
import re
import threading

from . import cleanup as CL
from . import cutover as CU
from . import watch as W
from . import dedupe as DD
from . import edits as ED
from . import fixes
from . import formula as F
from . import history as HI
from . import matching as MT
from . import sources as SRC
from . import value as V
from .data import EXPORT, HUBSPOT, HUBSPOT_OWNERS, ZOHO_FIELDS, ZOHO_OWNERS
from .evals import SAMPLE
from .mapping import OBJECTS, blocking
from .migration import Migration, MigrationError, MockHubSpot, RateLimited, version
from .platform.adapters import Mock
from .platform.audit import Audit
from .platform.auth import Forbidden, Roles
from .platform.jobs import Jobs, Permanent
from .platform.keys import ApiKeys
from .platform.ratelimit import RateLimiter
from .platform import csvsafe, outbound
from .platform import webhooks as WH
from .platform.store import Store
from .rehearse import ORDER, rehearse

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
    if t == "datetime":
        try:
            ok = isinstance(value, str) and datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M").strftime("%Y-%m-%dT%H:%M") == value
        except ValueError:
            ok = False
        if not ok:
            raise ValueError(f"{key} must look like 2026-12-01T09:00.")
    if t == "url" and value != "":
        outbound.check_url(value)
    if t == "channel" and not (isinstance(value, str) and re.fullmatch(r"#[a-z0-9_-]{1,79}", value)):
        raise ValueError(f"{key} must be a Slack channel like #crm-migration.")
    return value


class Hub(MockHubSpot):
    """The mock HubSpot with records already in it. A match stamps the source id on an existing
    record; the upsert then merges: fields the source has win, HubSpot-only fields stay."""
    def __init__(self, **kw):
        super().__init__(**kw)
        self.reset()

    def reset(self):
        self.objects = {o: {} for o in ORDER}
        self.existing = {o: {e["hs_id"]: dict(e["props"]) for e in MT.EXISTING.get(o, [])} for o in ORDER}
        self.stamped = {o: {} for o in ORDER}

    def stamp(self, obj, zid, hs_id):
        self.objects[obj][zid] = dict(self.existing[obj].pop(hs_id), zoho_id=zid)
        self.stamped[obj][zid] = hs_id

    def replay(self, e):
        """One journal entry, applied again."""
        obj, zid = e["obj"], e["record"]
        if e["op"] == "match":
            return self.stamp(obj, zid, e["ref"])
        if e["op"] == "delete":
            return self.delete(obj, zid)
        cur = dict(self.objects[obj].get(zid) or {})
        for p, (_, new) in e["changes"].items():
            if new is None:
                cur.pop(p, None)
            else:
                cur[p] = new
        self.objects[obj][zid] = cur

    def upsert(self, obj, records):
        before = {r["props"]["zoho_id"]: copy.deepcopy(self.objects[obj].get(r["props"]["zoho_id"])) for r in records}
        res = super().upsert(obj, records)
        for x in res:
            if x["ok"] and before.get(x["id"]):
                self.objects[obj][x["id"]] = dict(before[x["id"]], **self.objects[obj][x["id"]])
                x["before"], x["created"] = before[x["id"]], False
        return res


def decision(fn):
    """A person's action: one at a time, and stored completely or not at all. A refusal is kept, because
    it is audited. If anything else goes wrong, memory is rebuilt from what the store holds."""
    @functools.wraps(fn)
    def run(self, *a, **k):
        with self.lock:
            try:
                with self.s.tx():
                    try:
                        return fn(self, *a, **k)
                    except (Forbidden, ValueError, MigrationError) as e:
                        refused = e
            except Exception:
                self._restore()
                raise
            raise refused
    return run


def reading(fn):
    @functools.wraps(fn)
    def run(self, *a, **k):
        with self.lock:
            return fn(self, *a, **k)
    return run


MAX_NOTIFICATION = 256 * 1024      # bytes; a record change is a few hundred


class Service:
    def __init__(self, store=None, source_secret=None, out_secret="whsec_out_demo", key_token=None, post=None):
        self.s = store or Store()
        self.lock = threading.RLock()
        self.audit = Audit(self.s)
        self.jobs = Jobs(self.s, self.audit, base_delay=60)
        self.roles = Roles(USERS, PERMISSIONS)
        self.keys = ApiKeys(self.s, self.audit, token=key_token)
        self.limiter = RateLimiter(lambda: self.s.setting("rate_limit_per_minute"), self.s.clock)
        self.source_secret, self.out_secret, self.post = source_secret, out_secret, post
        self.hub = Hub()
        self.adapters = {"Zoho CRM": Mock("Zoho CRM"), "Salesforce": Mock("Salesforce"), "Pipedrive": Mock("Pipedrive"),
                         "HubSpot": Mock("HubSpot"), "Claude": Mock("Claude (not called, sample mapping)"), "Slack": Mock("Slack"),
                         "Outbound webhooks": Mock("Outbound webhooks")}
        for k, v in DEFAULT_SETTINGS.items():
            if self.s.setting(k) is None:
                self.s.set_setting(k, v)
        for kind, fn in {
            "source.extract": lambda p, j: self._extract(p["source"]), "migration.rehearse": lambda p, j: self._rehearse(),
            "match.run": lambda p, j: self._match(), "load.batch": lambda p, j: self._batch(p), "delta.run": lambda p, j: self._delta(),
            "delta.apply": lambda p, j: self._apply(p["key"]), "writeback.record": lambda p, j: self._writeback(p["key"]),
            "source.change": lambda p, j: self._source_change(p), "watch.parity": lambda p, j: self._watch(),
            "webhook.deliver": lambda p, j: self._deliver(p, j),
        }.items():
            self.jobs.handler(kind)(self._locked(fn))
        self._restore()

    def _locked(self, fn):
        def run(payload, job):
            with self.lock:
                return fn(payload, job)
        return run

    # ---------------------------------------------------------------- restart safety
    def _restore(self):
        """Everything held in memory, rebuilt from the store: the decisions from the operations log, in
        order and without auditing them again, and the mock HubSpot from the journal."""
        self.mig = Migration(SAMPLE, hub=self.hub)
        self.mig.export = self.export
        self.decisions, self.conflicts, self._export = {}, {}, None
        self.hub.reset()
        for e in self.s.events():
            self.hub.replay(e)
        ops = self.s.ops()
        for o in ops:
            p = o["payload"]
            if o["kind"] == "mapping.edit":
                self.mig.edit("nina", dict(fixes.ALL)[p["label"]], p["label"])
            elif o["kind"] == "mapping.change":
                self.mig.edit("nina", lambda m, c=p["change"]: ED.apply(m, c), "change")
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
            elif o["kind"] == "load.taken_back":
                self.conflicts = {}
        if ops:
            log.info("replayed", extra={"ctx": {"ops": len(ops)}})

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

    def _queue_for(self, kind, state, who):
        """A job that answers a question about this state. Asked twice about the same state it runs once;
        when anything it reads has changed since, or changed back, it runs again."""
        n, last = 0, None
        for r in self.s.x("SELECT id, status, payload FROM jobs WHERE kind=? ORDER BY id", (kind,)):
            n, last = n + 1, r
        if last and last["status"] not in ("dead", "dropped") and json.loads(last["payload"]).get("state") == state:
            return {"id": last["id"], "status": last["status"], "duplicate": True}
        return self._queue(kind, {"state": state}, f"{kind}:{state}:{n + 1}", who)

    def _rehearsed_state(self):
        return version(self.mig.m) + "".join(f"+{c['n']}" for c in self.s.list("cleanup", status="applied"))

    def _loaded(self):
        """The mapping the load was signed off with. Everything after the load goes through it, so a
        later edit of the mapping can't change what the delta or a notification writes."""
        run = self.s.get("runs", "load")
        return run["mapping"] if run else self.mig.m

    def _write(self, actor, cause, ref, obj, zid, props, adapter=True):
        """Set these properties on one HubSpot record (None archives it) and journal what changed."""
        cur = self.hub.objects[obj].get(zid)
        if adapter:
            self.adapters["HubSpot"].call("batch_upsert" if props is not None else "archive", object=obj, n=1)
        with self.s.tx():
            if props is None:
                if cur is not None:
                    self.s.journal(actor, cause, ref, obj, zid, "delete", {p: [v, None] for p, v in cur.items()})
                    self.hub.delete(obj, zid)
                return
            changes = {p: [(cur or {}).get(p), v] for p, v in props.items() if (cur or {}).get(p) != v}
            if changes:
                self.s.journal(actor, cause, ref, obj, zid, "update" if cur is not None else "create", changes)
                self.hub.objects[obj][zid] = {k: v for k, v in dict(cur or {}, **props).items() if v is not None}

    @decision
    def hubspot_changed(self, edits):
        """Edits people made in HubSpot, from its property history. They are journaled as theirs, so
        nothing Ferry does later writes over them without a decision."""
        for e in edits:
            if e["id"] not in self.hub.objects[e["obj"]]:
                continue
            ref = self._ref(f"{e['at']}:{e['prop']}")
            same = [x for x in self.s.events(e["obj"], e["id"], cause="hubspot") if x["ref"].split("#")[0] == ref]
            if any(x["changes"][e["prop"]][1] == e["value"] for x in same):
                continue                                       # the history was read before
            self._write(e["by"], "hubspot", ref + (f"#{len(same) + 1}" if same else ""), e["obj"], e["id"], {e["prop"]: e["value"]}, adapter=False)

    def _hub_edits(self):
        """What people changed in HubSpot, as the portal's history gives it and as the journal has it since."""
        out = {(e["obj"], e["id"], e["prop"]): e for e in CU.HUB_EDITS}
        last = {(e["obj"], e["record"], p): e for e in self.s.events() for p in e["changes"]}
        for (obj, zid, p), e in last.items():
            if e["cause"] == "hubspot" and zid in self.hub.objects[obj]:
                out[(obj, zid, p)] = {"obj": obj, "id": zid, "prop": p, "value": e["changes"][p][1], "at": e["ref"].rsplit(":", 1)[0], "by": e["actor"]}
        return list(out.values())

    def _only_in_hubspot(self, d):
        """A difference somebody made in HubSpot while the source stayed as it was: theirs to keep, not drift."""
        if d["kind"] != "changed":
            return False
        before = None
        for e in reversed([e for e in self.s.events(d["obj"], d["id"]) if d["prop"] in e["changes"]]):
            if e["cause"] != "hubspot":
                break
            before = e
        return bool(before) and before["changes"][d["prop"]][0] == d["source"]

    def _edited_by_person(self, obj, zid, prop):
        """The journal entry of the last write to this property, if a person in HubSpot made it."""
        last = next((e for e in reversed(self.s.events(obj, zid)) if prop in e["changes"]), None)
        return last if last and last["cause"] == "hubspot" else None

    # ---------------------------------------------------------------- extract, rehearse, match
    @decision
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

    @decision
    def edit_mapping(self, who, label):
        self._need(who, "mapping.edit", "mapping")
        self._not_while_loading()
        fn = dict(fixes.ALL)[label]
        had = bool(self.mig.approval)
        self.mig.edit("nina", fn, label)
        self.s.op(who, "mapping.edit", {"label": label})
        self._do(who, "mapping.edit", f"mapping:{version(self.mig.m)}", {"fix": label, "sign_off_withdrawn": had})

    @decision
    def change_mapping(self, who, change, expect=None):
        """Any one change to the mapping (see edits.py). `expect` is the version the caller was looking
        at: if somebody changed the mapping in between, nothing is written over."""
        self._need(who, "mapping.edit", "mapping")
        self._not_while_loading()
        now = version(self.mig.m)
        if expect is not None and expect != now:
            raise ValueError(f"The mapping changed since you opened it (it is {now} now). Look at it again.")
        if not isinstance(change, dict):
            raise ValueError("Send one change.")
        trial = copy.deepcopy(self.mig.m)
        ED.apply(trial, change)
        had = bool(self.mig.approval)
        if version(trial) == now:
            return {"version": now, "sign_off_withdrawn": False}
        self.mig.edit("nina", lambda m: ED.apply(m, change), "change")
        self.s.op(who, "mapping.change", {"change": change})
        self._do(who, "mapping.edit", f"mapping:{version(self.mig.m)}", {"change": change, "sign_off_withdrawn": had})
        return {"version": version(self.mig.m), "sign_off_withdrawn": had}

    @reading
    def try_formula(self, who, obj, to, src):
        """A formula on every record of the export, without saving it."""
        self._need(who, "read", "formula")
        if not all(isinstance(x, str) for x in (obj, to, src)) or obj not in OBJECTS or to not in HUBSPOT[obj]:
            raise ValueError("Name the object, the property and the formula.")
        try:
            return F.trial(src, ZOHO_FIELDS[OBJECTS[obj]], HUBSPOT[obj][to], self.export()[OBJECTS[obj]])
        except F.FormulaError as e:
            return {"error": e.text, "at": e.at}

    @reading
    def duplicates(self, who):
        self._need(who, "read", "duplicates")
        r = self._rehearsal()
        gold = {x["id"]: x["golden"] for x in r["objects"]["contacts"] if x.get("golden")}
        return {"groups": [dict(g, golden={c[0]: gold.get(c[0], {}) for c in g["merged"]}) for g in r["duplicates"]], "rules": DD.RULES,
                "default": DD.DEFAULT_RULE}

    def _value_lines(self):
        """Every deal in the source against HubSpot: what it holds once a load stands, what it would get before."""
        if not self._load_state():
            return V.ledger(self.mig.m, self.export())
        run = self.s.get("runs", "load")
        refused = {f["id"]: "Refused by HubSpot: " + f["error"] for b in self.s.list("batches", status="written") if b["n"] >= run["first"] and b["obj"] == "deals" for f in b["failed"]}
        return V.ledger(run["mapping"], self.export(), self.hub.objects["deals"], self.s.events("deals"), refused)

    @reading
    def value(self, who, side="all"):
        """From the source's deal total to HubSpot's, with the deals behind every step."""
        self._need(who, "read", "value")
        if side not in ("all", *V.SIDES):
            raise ValueError(f"Choose all, {', '.join(V.SIDES)}.")
        lines = self._value_lines()
        return dict(V.bridge(lines, side), version=version(self._loaded() if self._load_state() else self.mig.m), loaded=bool(self._load_state()), kinds=V.KINDS,
                    totals=V.totals(lines), owners=V.owners(lines))

    @decision
    def approve_owner(self, who, zoho_owner, hub_owner):
        self._need(who, "owners.approve", f"owner:{zoho_owner}")
        if zoho_owner not in ZOHO_OWNERS or hub_owner not in HUBSPOT_OWNERS:
            raise ValueError("Unknown source owner or HubSpot user.")
        self._not_while_loading()
        self.mig.approve_owner("omar", zoho_owner, hub_owner)
        self.s.op(who, "owner.approve", {"zoho": zoho_owner, "hubspot": hub_owner})
        self._do(who, "owner.approved", f"owner:{zoho_owner}", {"to": hub_owner})

    def _not_while_loading(self):
        if self._load_state() in ("running", "paused"):
            raise ValueError("A load is running with the signed-off mapping. Wait for it to finish.")

    @decision
    def rehearse(self, who):
        self._need(who, "migration.run", "rehearsal")
        return self._queue_for("migration.rehearse", self._rehearsed_state(), who)

    def _rehearse(self):
        r = self._rehearsal()
        self.s.put("runs", "rehearsal", {"version": version(self.mig.m), "totals": r["totals"]}, status="done")
        return r["totals"]

    @decision
    def match(self, who):
        self._need(who, "migration.run", "matches")
        return self._queue_for("match.run", self._rehearsed_state(), who)

    def _plan(self):
        return MT.match(self._rehearsal(), self.export(), decisions=self.decisions)

    def _match(self):
        p = self._plan()
        self.s.put("runs", "matches", p, status="open" if MT.open_reviews(p) else "done")
        return {"matched": sum(len(x) for x in p["matches"].values()), "reviews": len(MT.open_reviews(p))}

    @decision
    def decide_match(self, who, zid, action):
        self._need(who, "matches.decide", f"record:{zid}")
        if action not in ("merge", "separate"):
            raise ValueError("Decide merge or separate.")
        if self._load_state():
            raise ValueError("The load has started; this match is already applied.")
        if zid not in {m["id"] for lst in self._plan()["matches"].values() for m in lst if m["action"] != "update"}:
            raise ValueError(f"{zid} has no likely match to decide.")
        self.decisions[zid] = action
        self.s.op(who, "match.decide", {"record": zid, "action": action})
        self._do(who, f"match.{action}", f"record:{zid}")
        self._match()

    @decision
    def sign_off(self, who):
        self._need(who, "mapping.signoff", "mapping")
        self._not_while_loading()
        clash = DD.problems(self._rehearsal()["duplicates"])
        if clash:
            raise ValueError(clash[0])
        a = self.mig.sign_off("omar")
        self.s.op(who, "sign_off", {"version": a["version"]})
        self._do(who, "mapping.signed_off", f"mapping:{a['version']}", {"value": V.totals(self._value_lines())})      # what the approver agreed to
        return a

    # ---------------------------------------------------------------- load
    @decision
    def start_load(self, who, acknowledge_errors=False):
        self._need(who, "migration.run", "load")
        try:
            return self._start_load(who, acknowledge_errors)
        except ValueError as e:
            self.audit.record(who, "load.refused", f"mapping:{version(self.mig.m)}", {"why": str(e)}, role=USERS[who]["role"])
            raise

    def _start_load(self, who, acknowledge_errors):
        v, old = version(self.mig.m), self.s.get("runs", "load")
        if self._load_state():
            raise ValueError("The load is already running." if old["_status"] in ("running", "paused") else
                             "This migration is loaded. Later changes go through the delta run; to load again, roll every batch back first.")
        if not self.mig.approval or self.mig.approval["version"] != v:
            raise ValueError("The load needs a sign-off on this exact mapping.")
        plan = self._plan()
        if MT.open_reviews(plan):
            raise ValueError(f"{len(MT.open_reviews(plan))} likely matches with HubSpot records still need a decision.")
        r = self._rehearsal()
        errors = sum(t["error"] for t in r["totals"].values())
        if errors and not acknowledge_errors:
            raise ValueError(f"{errors} record(s) would fail. Acknowledge them to load the rest and keep the list.")
        size = self.s.setting("batch_size")
        chunks = []
        for obj in ORDER:
            ids = [x["id"] for x in r["objects"][obj] if x["status"] != "error" and not x.get("merged_into")]
            chunks += [{"obj": obj, "ids": ids[k:k + size]} for k in range(0, len(ids), size)]
        if not chunks:
            raise ValueError("No record passes the rehearsal, so there is nothing to load.")
        stamps = [x for x in MT.stamps(plan) if x[2] in self.hub.existing[x[0]]]      # a second load finds them stamped
        for obj, zid, hs in stamps:
            self.hub.stamp(obj, zid, hs)
            self.s.journal(who, "match", hs, obj, zid, "match", {p: [None, x] for p, x in self.hub.objects[obj][zid].items()})
        run, done = (old["run"] + 1 if old else 1), len(self.s.list("batches"))
        for n, c in enumerate(chunks, done + 1):
            c["n"], c["version"], c["of"], c["run"] = n, v, done + len(chunks), run
        self.s.put("runs", "load", {"version": v, "run": run, "first": done + 1, "chunks": chunks, "stamped": len(stamps), "acknowledged_errors": errors,
                                    "mapping": copy.deepcopy(self.mig.m)}, status="running")
        self._do(who, "load.started", f"mapping:{v}", {"batches": len(chunks), "stamped": len(stamps), "acknowledged_errors": errors})
        return self._queue_batch(chunks[0], who)

    def _load_state(self):
        """'running', 'paused' or 'done' while a load stands; None before one and after a full rollback."""
        run = self.s.get("runs", "load")
        if not run:
            return None
        rolled = [b for b in self.s.list("batches") if b["n"] >= run["first"]]
        if run["_status"] != "running" and rolled and all(b.get("rolled_back") for b in rolled):
            return None
        return run["_status"]

    def _queue_batch(self, c, who="system", again=""):
        return self._queue("load.batch", c, f"load:{c['version']}:{c['run']}:{c['n']}{again}", who)

    @decision
    def pause_load(self, who):
        """Stop after the batch in hand. Everything written stays, and resume goes on from there."""
        self._need(who, "migration.run", "load")
        run = self.s.get("runs", "load")
        if not run or run["_status"] != "running":
            raise ValueError("No load is running.")
        self.s.put("runs", "load", self._plain(run), status="paused")
        self._do(who, "load.paused", f"mapping:{run['version']}")

    @decision
    def resume_load(self, who):
        self._need(who, "migration.run", "load")
        run = self.s.get("runs", "load")
        if not run or run["_status"] != "paused":
            raise ValueError("The load isn't paused.")
        gone = sorted(b["n"] for b in self.s.list("batches", status="rolled back") if b["n"] >= run["first"])
        if gone:                                               # later batches link to it
            raise ValueError(f"Batch {gone[0]} was rolled back. Roll back the others too and start the load again.")
        run = dict(self._plain(run), resumed=run.get("resumed", 0) + 1)
        self.s.put("runs", "load", run, status="running")
        written = {b["n"] for b in self.s.list("batches", status="written")}
        nxt = next(c for c in run["chunks"] if c["n"] not in written)
        self._do(who, "load.resumed", f"mapping:{run['version']}", {"next_batch": nxt["n"]})
        return self._queue_batch(nxt, who, f":resumed{run['resumed']}")

    @staticmethod
    def _plain(d):
        return {k: v for k, v in d.items() if not k.startswith("_")}

    def _batch(self, c):
        """One batch. What HubSpot held before is stored first, so if the process dies between the
        write and the journal, the repeated batch still knows which records it created."""
        run, key = self.s.get("runs", "load"), str(c["n"])
        if run["_status"] == "paused" or run["run"] != c["run"]:       # a job of a load that was taken back
            return {"held": True}
        b = self.s.get("batches", key)
        if b and b["_status"] != "writing":
            return {"written": b["ok"], "rejected": [f["id"] for f in b["failed"]], "repeated": True}
        rows = {x["id"]: x for x in rehearse(run["mapping"], self.export())["objects"][c["obj"]]}
        chunk, held = [rows[i] for i in c["ids"]], self.hub.objects[c["obj"]]
        if not b:
            b = {"n": c["n"], "run": c["run"], "obj": c["obj"], "ids": c["ids"], "before": {i: copy.deepcopy(held.get(i)) for i in c["ids"]}}
            self.s.put("batches", key, b, status="writing")
        before = b["before"]
        try:
            self.adapters["HubSpot"].call("batch_upsert", object=c["obj"], n=len(chunk))
            res = self.hub.upsert(c["obj"], chunk)
        except RateLimited as e:
            raise ConnectionError(f"HubSpot {e}: retrying batch {c['n']} with the same idempotency keys")
        out = {"n": c["n"], "run": c["run"], "obj": c["obj"], "ids": c["ids"], "retries": [], "rolled_back": False,
               "ok": sum(1 for x in res if x["ok"]), "failed": [x for x in res if not x["ok"]]}
        with self.s.tx():
            for x in res:
                if x["ok"]:
                    was = before[x["id"]] or {}
                    changes = {p: [was.get(p), v] for p, v in held[x["id"]].items() if was.get(p) != v}
                    if changes:
                        self.s.journal("system", "load", f"{c['run']}:{c['n']}", c["obj"], x["id"], "update" if before[x["id"]] else "create", changes)
            self.s.put("batches", key, out, status="written")
            left = [x for x in run["chunks"] if x["n"] > c["n"]]
            if left:
                self._queue_batch(left[0])
            else:
                rec = self.reconcile()
                self.s.put("runs", "reconcile", rec, status="done")
                self.s.put("runs", "load", dict(self._plain(run), finished=True), status="done")
                self._event("load.completed", f"load:{c['version']}:{c['run']}", {"version": c["version"], "batches": len(run["chunks"]),
                            "missing": sum(len(v["missing"]) for v in rec.values())})
        return {"written": out["ok"], "rejected": [f["id"] for f in out["failed"]]}

    @reading
    def reconcile(self):
        r = rehearse(self._loaded(), self.export())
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

    @decision
    def rollback(self, who, n):
        self._need(who, "batch.rollback", f"batch:{n}")
        try:
            undo = self._rollback_plan(n)
        except ValueError as e:
            self.audit.record(who, "rollback.refused", f"batch:{n}", {"why": str(e)}, role=USERS[who]["role"])
            raise
        b = self.s.get("batches", str(n))
        for e in undo:
            back = None if e["op"] == "create" else {p: old for p, (old, _) in e["changes"].items()}
            self._write(who, "rollback", e["ref"], b["obj"], e["record"], back)
        self.s.put("batches", str(n), dict(self._plain(b), rolled_back=True), status="rolled back")
        self._do(who, "batch.rolled_back", f"batch:{n}", {"records": len(undo)})

    def _rollback_plan(self, n):
        """The journal entries of one batch, newest first, if it can still be taken back cleanly."""
        b = self.s.get("batches", str(n))
        if not b or b["_status"] != "written":
            raise ValueError("No such batch, or it's already rolled back.")
        if self._load_state() == "running":
            raise ValueError("Pause the load first: the next batches link to this one.")
        later = [x for x in self.s.list("batches", status="written") if x["n"] > n and ORDER.index(x["obj"]) > ORDER.index(b["obj"])]
        if later:
            raise ValueError(f"Roll back batch {max(x['n'] for x in later)} first: its records link to this one.")
        mine = self.s.events(cause="load", ref=f"{b['run']}:{n}")
        seq = {e["record"]: e["seq"] for e in mine}
        touched = sorted({e["record"] for e in self.s.events(obj=b["obj"]) if e["seq"] > seq.get(e["record"], e["seq"])})
        if touched:
            raise ValueError(f"{', '.join(touched[:5])}{' and others' if len(touched) > 5 else ''} changed after this batch was written; rolling it back would lose those changes.")
        return mine[::-1]

    # ---------------------------------------------------------------- history: where a value came from, and going back
    @reading
    def lineage(self, who, obj, zid):
        self._need(who, "read", f"record:{zid}")
        if obj not in OBJECTS:
            raise KeyError(obj)
        rows = rehearse(self._loaded(), self.export())["objects"][obj]
        out = HI.lineage(self._loaded(), EXPORT, sorted(self.s.list("cleanup", status="applied"), key=lambda c: c["n"]), rows, self.s.events(), obj, zid)
        if not out["exists"] and not out["writes"] and zid not in {r["id"] for r in rows}:
            raise KeyError(zid)
        return out

    def _restore_plan(self, to, scope, people, linked):
        scope = scope or {}
        names = lambda v, allowed: v is None or (isinstance(v, list) and all(isinstance(x, str) and (allowed is None or x in allowed) for x in v))  # noqa: E731
        props = {p for o in HUBSPOT.values() for p in o}
        if not isinstance(to, int) or isinstance(to, bool) or to < 0 or people not in ("keep", "undo") or not isinstance(scope, dict) \
                or set(scope) - {"objects", "records", "owner", "props"} or not names(scope.get("objects"), OBJECTS) \
                or not names(scope.get("records"), None) or not names(scope.get("props"), props) or scope.get("owner") not in (None, *HUBSPOT_OWNERS):
            raise ValueError("Give a journal entry to go back to and a scope of objects, records, props or one owner.")
        return HI.plan(self.s.events(), to, scope, people, bool(linked))

    @reading
    def restore_preview(self, who, to, scope=None, people="keep", linked=False):
        self._need(who, "read", "history")
        return self._restore_plan(to, scope, people, linked)

    @decision
    def restore(self, who, token, to, scope=None, people="keep", linked=False):
        """Put the records in scope back to how they were, exactly as previewed."""
        self._need(who, "batch.rollback", f"journal:{to}")
        if self._load_state() in ("running", "paused"):
            raise ValueError("Wait for the load to finish, or for its last batch.")
        p = self._restore_plan(to, scope, people, linked)
        if p["token"] != token:
            self.audit.record(who, "restore.refused", f"journal:{to}", {"why": "stale preview"}, role=USERS[who]["role"])
            raise ValueError("HubSpot changed since this preview. Look at it again and run that.")
        if p["broken"]:
            raise ValueError(f"{len(p['broken'])} records would keep a link to an archived company. Include the linked records.")
        if not p["actions"]:
            raise ValueError("Nothing in this scope changed since then.")
        ref = f"to-{to}-from-{p['last']}"
        for a in p["actions"]:
            self._write(who, "restore", ref, a["obj"], a["id"], None if a["do"] == "archive" else {k: v[1] for k, v in a["changes"].items()})
        for b in self.s.list("batches", status="written"):
            if all(self._taken_back(e) for e in self.s.events(cause="load", ref=f"{b['run']}:{b['n']}")):
                self.s.put("batches", str(b["n"]), dict(self._plain(b), rolled_back=True), status="rolled back")
        if self.s.setting("watch_baseline") is not None:       # taken back on purpose: not drift
            touched = {(a["obj"], a["id"]) for a in p["actions"]}
            diff = W.diff(self._loaded(), self._source_now(), self.hub.objects)
            self.s.set_setting("watch_baseline", sorted(set(self.s.setting("watch_baseline")) | {k for k, d in diff.items() if (d["obj"], d["id"]) in touched}))
        if self._load_state() is None:                         # the whole load is gone: a new one starts clean
            self._forget_cutover()
            self.s.op(who, "load.taken_back", {})
        n = {k: sum(1 for a in p["actions"] if a["do"] == k) for k in ("archive", "restore", "create")}
        self._do(who, "restored", f"journal:{to}", dict(n, kept=len(p["kept"])))
        return dict(n, kept=len(p["kept"]))

    def _ref(self, key):
        """The journal keeps one entry per cause, ref and record, so what follows a second load gets its own refs."""
        run = self.s.get("runs", "load")["run"]
        return key if run == 1 else f"{key}@{run}"

    def _taken_back(self, e):
        now = self.hub.objects[e["obj"]].get(e["record"])
        return now is None if e["op"] == "create" else now is not None and all(now.get(p) == old for p, (old, _) in e["changes"].items())

    def _forget_cutover(self):
        """What the delta and the watch did belongs to the load that was taken back."""
        self.conflicts = {}
        for i in self.s.list("delta"):
            if i["kind"] != "backsync":                        # the source has those records now; a second write-back would double them
                self.s.put("delta", i["key"], self._plain(i), status="taken back")
        for e in self.s.list("source_edits"):
            self.s.put("source_edits", e["key"], self._plain(e), status="received")
        self.s.set_setting("watch_baseline", None)

    # ---------------------------------------------------------------- cutover
    @decision
    def run_delta(self, who):
        self._need(who, "cutover.run", "delta")
        self._after_load()
        self._do(who, "delta.requested", "cutover")
        return self._queue("delta.run", {}, f"delta:{self.s.setting('freeze_at')}:{self.s.get('runs', 'load')['run']}", who)

    def _after_load(self):
        if self._load_state() != "done":
            raise ValueError("Nothing is loaded yet.")

    def _items(self):
        return {i["key"]: i for i in CU.plan(self._loaded(), hub_edits=self._hub_edits(), decisions=self.conflicts, export=self.export())}

    def _delta(self):
        out = {"update": 0, "create": 0, "conflict": 0, "kept": 0, "writeback": 0}
        for key, i in self._items().items():
            if (self.s.get("delta", key) or {"_status": "taken back"})["_status"] != "taken back":
                continue                              # a repeated run leaves what is done or decided alone
            if i["kind"] == "update" and i["id"] not in self.hub.objects[i["obj"]]:
                self.s.put("delta", key, i, status="not in HubSpot")
                continue
            if i["kind"] in ("update", "create"):
                self._write(i["by"], "delta", self._ref(key), i["obj"], i["id"], i["props"] if i["kind"] == "create" else i["values"])
                self.s.put("delta", key, i, status="applied")
            elif i["kind"] == "conflict":
                self._open_conflict(i)
            elif i["kind"] == "kept":
                self.s.put("delta", key, i, status="kept")
            elif i["kind"] == "backsync":
                if not self.s.setting("write_back"):
                    continue
                with self.s.tx():
                    self.s.put("delta", key, i, status="queued")
                    self.jobs.enqueue("writeback.record", {"key": key}, key=f"writeback:{key}", max_attempts=self.s.setting("max_attempts"))
                out["writeback"] += 1
                continue
            out[i["kind"]] += 1
        for e in self.s.list("source_edits", status="received"):       # notifications that came before the record was loaded
            if e["via"] == "webhook":
                self._sync_change(e)
        return out

    def _open_conflict(self, i):
        with self.s.tx():
            self.s.put("delta", i["key"], i, status="needs a decision")
            self._event("conflict.opened", i["key"], {"record": i["id"], "property": i["prop"], "source": i["source"], "hubspot": i["hubspot"]}, slack=True)

    @decision
    def decide_conflict(self, who, key, keep):
        self._need(who, "conflicts.decide", key)
        if keep not in ("source", "hubspot"):
            raise ValueError("Keep source or hubspot.")
        i = self.s.get("delta", key)
        if not i or i["kind"] != "conflict":
            raise ValueError("No such conflict.")
        if i["_status"] != "needs a decision" or key in self.conflicts:
            raise ValueError("This conflict is already decided.")
        self.conflicts[key] = keep
        self.s.op(who, "conflict.decide", {"key": key, "keep": keep})
        self._do(who, "conflict.decided", key, {"keep": keep})
        return self._queue("delta.apply", {"key": key}, f"apply:{key}:{keep}:{self.s.get('runs', 'load')['run']}", who)

    def _apply(self, key):
        i = dict(self._plain(self.s.get("delta", key)), keep=self.conflicts[key])
        if i["keep"] == "source" and i["id"] in self.hub.objects[i["obj"]]:
            self._write("system", "conflict", self._ref(key), i["obj"], i["id"], {i["prop"]: i["source"]})
        self.s.put("delta", key, i, status="kept " + i["keep"])
        return {"kept": i["keep"]}

    def _writeback(self, key):
        i = self._plain(self.s.get("delta", key))
        if CU.refused(i):
            self.s.put("delta", key, i, status="refused")
            raise Permanent(next(p for p in i["problems"] if "can't be written back" in p))
        src = self.s.setting("source")
        self.adapters[SRC.NAMES[src]].call("create", object=SRC.OBJECT_NAMES[src][i["obj"]], record=i["record"])
        self.s.put("delta", key, i, status="written back")
        return {"written_to": SRC.NAMES[src]}

    # ---------------------------------------------------------------- cleanup
    @reading
    def cleanup_preview(self, who, rules=None):
        self._need(who, "read", "cleanup")
        return self._preview(rules)

    def _preview(self, rules=None):
        rules = CL.ORDER if rules is None else rules
        if not isinstance(rules, list) or not rules or not all(isinstance(r, str) and r in CL.RULES for r in rules):
            raise ValueError(f"Unknown cleanup rule. The rules are {', '.join(CL.ORDER)}.")
        p = CL.preview(self.export(), rules)
        before = self._rehearsal()["totals"]
        after = rehearse(self.mig.m, CL.apply(self.export(), p["changes"]))["totals"]
        p["effect"] = {o: {"before": before[o], "after": after[o]} for o in before}
        return p

    @decision
    def cleanup_apply(self, who, token, rules=None):
        self._need(who, "cleanup.apply", "cleanup")
        if self._load_state():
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

    @decision
    def cleanup_undo(self, who, n):
        self._need(who, "cleanup.apply", f"cleanup:v{n}")
        v = self.s.get("cleanup", f"v{n}")
        if not v:
            raise KeyError(n)
        if v["_status"] != "applied":
            raise ValueError(f"Cleanup v{n} is already undone.")
        if self._load_state():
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
    @decision
    def source_webhook(self, body, signature):
        """A signed change notification from the source. Returns the job, or the first job for a redelivery."""
        if len(body) > MAX_NOTIFICATION:
            raise ValueError("The notification is too large.")
        if not self.source_secret:
            raise Permanent("Source webhooks are off: set FERRY_SOURCE_WEBHOOK_SECRET.")
        try:
            WH.verify(signature, body, self.source_secret, self.s.clock())
        except WH.BadSignature as e:
            self.audit.record("source", "webhook.refused", "webhook:source", {"why": str(e)})
            raise
        evt = self._read_notification(body)
        eid, src = evt["event_id"], evt["source"]
        seen = self.s.x("SELECT job_id FROM webhook_events WHERE source=? AND event_id=?", (src, eid)).fetchone()
        if seen:
            self.audit.record("source", "webhook.duplicate", f"event:{eid}", {"job": seen[0]})
            return {"id": seen[0], "duplicate": True}
        r = self.jobs.enqueue("source.change", evt, key=f"change:{src}:{eid}", max_attempts=self.s.setting("max_attempts"))
        self.s.x("INSERT INTO webhook_events VALUES (?,?,?,?)", (src, eid, self.s.clock(), r["id"]))
        self.audit.record("source", "webhook.received", f"event:{eid}", {"record": f"{evt['obj']}:{evt['id']}", "fields": sorted(evt["changes"]), "job": r["id"]})
        return r

    def _read_notification(self, body):
        """The notification as a job payload. Only fields the source has, with plain values, get through."""
        short = lambda v, n: isinstance(v, str) and 0 < len(v) <= n  # noqa: E731
        try:
            evt = json.loads(body)
            eid, obj, zid, changes = evt["event_id"], evt["obj"], evt["id"], evt["changes"]
            src = evt.get("source", self.s.setting("source"))
            if obj not in ORDER or not isinstance(changes, dict) or not changes or not short(eid, 200) or not short(zid, 64) or src not in SRC.SOURCES:
                raise ValueError
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            raise ValueError("The notification needs event_id, obj (companies, contacts or deals), id and changes.")
        unknown = sorted(set(changes) - set(ZOHO_FIELDS[SRC.KEY[obj]]))
        if unknown:
            raise ValueError(f"The source has no {', '.join(u[:40] for u in unknown[:5])} on {obj}.")
        if not all(isinstance(v, str) and len(v) <= 65536 for v in changes.values()):
            raise ValueError("Each change must be text, as the source exports it.")
        at, by = evt.get("at"), evt.get("by")
        if at is not None and not (isinstance(at, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?", at)):
            raise ValueError("at must look like 2026-12-02T11:05.")
        return {"event_id": eid, "source": src, "obj": obj, "id": zid, "changes": changes, "at": at, "by": by if short(by, 120) else None}

    def _source_now(self):
        edits = [{"obj": c["obj"], "id": c["id"], "changes": {c["field"]: c["value"]}, "at": c["at"]} for c in CU.CHANGES]
        edits += [{"obj": e["obj"], "id": e["id"], "changes": e["changes"], "at": e.get("at")} for e in sorted(self.s.list("source_edits"), key=lambda e: e["seq"])]
        deleted = {}
        for d in self.s.list("source_deletes"):
            deleted.setdefault(d["obj"], set()).add(d["id"])
        edits = [e for e in edits if not self._before_the_export(e["at"])]
        return W.source_now(self.export(), edits, deleted, created=[{"obj": n["obj"], "record": n["record"]} for n in CU.NEW])

    def _before_the_export(self, at):
        """A change made before the snapshot is in the export already, or was changed again before it."""
        return bool(at) and at < self.s.setting("freeze_at")

    def _source_change(self, p):
        key = p["event_id"] if p["source"] == "zoho" else f"{p['source']}:{p['event_id']}"
        if not self.s.get("source_edits", key):          # the job may run again after a crash
            seq = max((e["seq"] for e in self.s.list("source_edits")), default=0) + 1
            self.s.put("source_edits", key, {"key": key, "seq": seq, "obj": p["obj"], "id": p["id"], "changes": p["changes"], "at": p.get("at"),
                                             "by": p.get("by"), "via": "webhook"}, status="received")
        out = self._sync_change(self.s.get("source_edits", key))
        if out.get("refused"):                           # parked where an admin sees it; the rest of the change is written
            raise Permanent(f"{p['obj']} {p['id']}: " + " ".join(out["refused"].values()))
        return out

    def _sync_change(self, edit):
        """Carry one source change to HubSpot: the changed properties only, newest change last, and a
        property somebody edited in HubSpot becomes a conflict instead of being written over."""
        obj, zid, m = edit["obj"], edit["id"], self._loaded()
        if self._before_the_export(edit["at"]):
            self.s.put("source_edits", edit["key"], self._plain(edit), status="superseded")
            return {"synced": False, "why": "the export already has it"}
        now = self._source_now()
        if obj == "contacts" and zid not in self.hub.objects[obj]:       # merged into another record: that one carries the change
            row = next((r for r in rehearse(m, now)["objects"][obj] if r["id"] == zid), {})
            zid = row.get("merged_into", zid)
        if zid not in self.hub.objects[obj]:
            return {"synced": False, "why": "not in HubSpot yet; the load or the delta carries it"}
        fields = {}
        for f, v in edit["changes"].items():
            newer = [e for e in self.s.list("source_edits") if e["key"] != edit["key"] and (e["obj"], e["id"]) == (obj, edit["id"]) and f in e["changes"]
                     and e["_status"] in ("synced", "conflict") and (e["at"] or "") > (edit["at"] or "")]
            if not newer:
                fields[f] = v
        rec = next((r for r in now[SRC.KEY[obj]] if r["id"] == edit["id"]), None)
        if rec is None or not fields:
            self.s.put("source_edits", edit["key"], self._plain(edit), status="superseded")
            return {"synced": False, "why": "a newer change is already in HubSpot" if rec else "the record was deleted in the source"}
        props = next(r for r in rehearse(m, now)["objects"][obj] if r["id"] == zid)["props"]
        values = {t: props.get(t) for f in fields for t in CU.targets(m, obj, f)}
        refused = {t: why for t, why in ((t, CU.unwritable(m, obj, t, rec, v)) for t, v in values.items()) if why}
        values = {t: v for t, v in values.items() if t not in refused}
        clash = {t: e for t, e in ((t, self._edited_by_person(obj, zid, t)) for t in values) if e and values[t] != self.hub.objects[obj][zid].get(t)}
        for t, e in clash.items():
            self._open_conflict({"kind": "conflict", "key": f"{obj}:{zid}:{t}:{edit['key']}", "obj": obj, "id": zid, "prop": t, "source": values.pop(t),
                                 "hubspot": self.hub.objects[obj][zid].get(t), "source_by": edit["by"], "source_at": edit["at"],
                                 "hub_by": e["actor"], "hub_at": e["ref"].rsplit(":", 1)[0], "keep": None})
        if values:
            self._write(edit["by"] or "source", "notification", self._ref(edit["key"]), obj, zid, values)
        self.s.put("source_edits", edit["key"], dict(self._plain(edit), synced=values, **({"refused": refused} if refused else {})),
                   status="refused" if refused else "conflict" if clash else "synced")
        return {"synced": bool(values), "properties": sorted(values), **({"conflicts": sorted(clash)} if clash else {}), **({"refused": refused} if refused else {})}

    @decision
    def source_silent(self, item):
        """The demo's way of changing the source without a notification (as a lost notification would)."""
        if item["kind"] == "delete":
            self.s.put("source_deletes", f"{item['obj']}:{item['id']}", item, status="deleted")
        else:
            seq = max((e["seq"] for e in self.s.list("source_edits")), default=0) + 1
            key = f"silent:{item['obj']}:{item['id']}:{item['field']}"
            self.s.put("source_edits", key,
                       {"key": key, "seq": seq, "obj": item["obj"], "id": item["id"], "changes": {item["field"]: item["value"]}, "at": item["at"],
                        "by": item["by"], "via": "no notification"}, status="received")

    @decision
    def run_watch(self, who):
        self._need(who, "watch.run", "watch")
        self._after_load()
        slot = int(self.s.clock() // (60 * self.s.setting("watch_every_minutes")))
        last = self.s.x("SELECT COALESCE(MAX(seq), 0) FROM journal").fetchone()[0]
        return self._queue_for("watch.parity", f"{slot}:{last}:{len(self.s.list('source_edits'))}", who)

    def _watch(self):
        found = [d for d in W.drift(self._loaded(), self._source_now(), self.hub.objects, set(self.s.setting("watch_baseline") or [])) if not self._only_in_hubspot(d)]
        runs = self.s.list("watch_runs")
        if self.s.setting("watch_baseline") is None:
            keys = sorted(W.diff(self._loaded(), self._source_now(), self.hub.objects))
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

    @decision
    def decide_drift(self, who, key, action):
        self._need(who, "drift.decide", key)
        d = self.s.get("drift", key)
        if not d:
            raise KeyError(key)
        if d["_status"] != "open":
            raise ValueError("This drift is already decided.")
        if action not in d["actions"]:
            raise ValueError(f"Choose {' or '.join(d['actions'])}.")
        obj, zid = d["obj"], d["id"]
        ref = f"{key}:{d['found_at']:.0f}"
        if action != "accept" and d["kind"] == "changed" and self.hub.objects[obj].get(zid, {}).get(d["prop"]) != d["hubspot"]:
            raise ValueError("HubSpot changed since this check. Run the watch again.")
        if action == "sync" and d["kind"] == "changed" and d["source"] is None and HUBSPOT[obj][d["prop"]].get("required"):
            raise ValueError(f"HubSpot requires {d['prop']}. Fill it in the source, or accept the difference.")
        if action == "sync" and d["kind"] == "changed":
            self._write(who, "drift", ref, obj, zid, {d["prop"]: d["source"]})
        elif action == "sync":
            row = next((r for r in rehearse(self._loaded(), self._source_now())["objects"][obj] if r["id"] == zid), None)
            if row is None or row.get("merged_into"):
                raise ValueError("The source no longer has this record. Run the watch again.")
            if row["status"] == "error":
                raise ValueError("HubSpot would refuse this record: " + next(p["text"] for p in row["problems"] if p["level"] == "error"))
            self._write(who, "drift", ref, obj, zid, row["props"])
        elif action == "archive":
            self._write(who, "drift", ref, obj, zid, None)
        else:
            self.s.set_setting("watch_baseline", sorted(set(self.s.setting("watch_baseline") or []) | {key}))
        self.s.put("drift", key, dict({k: v for k, v in d.items() if not k.startswith("_")}, decided=action, by=who), status="resolved")
        self._do(who, "drift." + action, key)

    # ---------------------------------------------------------------- notifications
    def _event(self, name, ref, data, slack=False):
        if slack:
            self.jobs.enqueue("webhook.deliver", {"to": "slack", "event": name, "ref": ref, "data": data}, key=f"slack:{name}:{ref}",
                              max_attempts=self.s.setting("max_attempts"))
        if self.s.setting("webhook_url") and self.out_secret:
            self.jobs.enqueue("webhook.deliver", {"to": "webhook", "event": name, "ref": ref, "data": data}, key=f"hook:{name}:{ref}",
                              max_attempts=self.s.setting("max_attempts"))

    def _deliver(self, p, job):
        at = self.s.clock()
        if p["to"] == "slack":
            text = {"drift.detected": "Drift on {record}: {why}", "conflict.opened": "Conflict on {record} {property}: source says {source}, HubSpot says {hubspot}. Decide in Ferry."}
            # Slack reads <!channel> and <url|text> in a message, and the values come from CRM records
            safe = {k: str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") for k, v in p["data"].items()}
            msg = text.get(p["event"], p["event"]).format(**safe)
            self.adapters["Slack"].call("chat.postMessage", channel=self.s.setting("slack_channel"), text=msg)
            out = {"to": "slack", "channel": self.s.setting("slack_channel"), "text": msg}
        else:
            body = WH.envelope(p["event"], dict(p["data"], ref=p["ref"]), at)
            url = self.s.setting("webhook_url")
            if not url or not self.out_secret:
                raise Permanent("Outbound webhooks are off: set webhook_url and FERRY_WEBHOOK_SECRET.")
            sig = WH.sign(self.out_secret, at, body)
            self.adapters["Outbound webhooks"].call("post", url=url, event=p["event"])
            if self.post:
                self.post(url, body, {"X-Ferry-Signature": sig, "X-Ferry-Delivery": str(job["id"])})
            out = {"to": url, "signature": sig, "body": body.decode()}
        n = len(self.s.list("deliveries")) + 1
        self.s.put("deliveries", str(n), dict(out, n=n, event=p["event"], ref=p["ref"], at=at), status="delivered")
        return {"delivered": p["to"]}

    # ---------------------------------------------------------------- keys, exports, pages
    @decision
    def issue_key(self, who, user, label=""):
        self._need(who, "keys.manage", f"user:{user}")
        if not isinstance(user, str) or user not in USERS:
            raise ValueError("Unknown user.")
        if not isinstance(label, str) or len(label) > 80:
            raise ValueError("A label is text of up to 80 characters.")
        return self.keys.issue(user, label, actor=who)

    @decision
    def revoke_key(self, who, key_id):
        self._need(who, "keys.manage", key_id)
        self.keys.revoke(key_id, who)

    @decision
    def export_csv(self, who, what):
        self._need(who, "export", f"export:{what}")
        if what == "skip":
            head = ["object", "record", "status", "problem"]
            rows = [[obj, x["id"], "would fail", p["text"]] for obj, lst in self._rehearsal()["objects"].items() for x in lst if x["status"] == "error"
                    for p in x["problems"] if p["level"] == "error"]
        elif what == "reconcile":
            head = ["object", "expected", "in_hubspot", "missing", "differ"]
            rows = [[obj, r["expected"], r["in_hubspot"], " ".join(r["missing"]), " ".join(r["differ"])] for obj, r in self.reconcile().items()]
        elif what == "value":
            head = ["deal", "name", "source_stage", "source_amount", "hubspot_stage", "hubspot_amount", "difference", "why"]
            rows = []
            for x in self._value_lines():
                a, b = x["from"], x["to"]
                diff = (b["cents"] if b else 0) - (a["cents"] if a else 0)
                why = list(dict.fromkeys(V.KINDS[w["kind"]] + (f" ({w['note']})" if w["note"] else "") for w in x["why"]))
                rows.append([x["id"], x["name"], a["stage"] if a else "", a["cents"] / 100 if a else "", b["stage"] if b else "", b["cents"] / 100 if b else "", diff / 100, "; ".join(why)])
        elif what == "audit":
            head = ["seq", "at", "actor", "role", "action", "target", "detail"]
            rows = [[a["seq"], a["at"], a["actor"], a["role"] or "", a["action"], a["target"] or "", json.dumps(a["detail"], sort_keys=True)]
                    for a in reversed(self.audit.entries(limit=-1))]
        elif what == "cleanup":
            head = ["version", "rule", "object", "record", "field", "before", "after", "status"]
            rows = [[v["n"], c["rule"], c["obj"], c["id"], c["field"], c["before"], c["after"], v["_status"]] for v in self.s.list("cleanup") for c in v["changes"]]
        else:
            raise KeyError(what)
        self._do(who, "export", f"export:{what}")
        return csvsafe.dump(head, rows)

    def audit_page(self, offset=0, limit=50, action=None):
        rows = self.audit.entries(limit=-1)
        if action:
            rows = [r for r in rows if r["action"].startswith(action)]
        offset, limit = max(0, int(offset)), max(1, min(int(limit), 200))
        return {"items": rows[offset:offset + limit], "total": len(rows), "offset": offset, "limit": limit,
                "next": offset + limit if offset + limit < len(rows) else None}

    def jobs_page(self, status=None, offset=0, limit=50):
        rows = self.jobs.list(status, limit=-1)
        offset, limit = max(0, int(offset)), max(1, min(int(limit), 200))
        return {"items": rows[offset:offset + limit], "total": len(rows), "offset": offset, "limit": limit,
                "next": offset + limit if offset + limit < len(rows) else None}

    # ---------------------------------------------------------------- admin
    @decision
    def error_action(self, who, job_id, what):
        self._need(who, "errors.manage", f"job:{job_id}")
        (self.jobs.retry if what == "retry" else self.jobs.drop)(job_id, actor=who)

    @decision
    def update_setting(self, who, key, value):
        self._need(who, "settings.edit", f"setting:{key}")
        try:
            check_setting(key, value)
        except ValueError as e:
            self.audit.record(who, "setting.refused", f"setting:{key}", {"value": value, "why": str(e)}, role=USERS[who]["role"])
            raise
        if key in ("source", "freeze_at") and self._load_state():
            raise ValueError(f"The load has started; {key} can't change any more.")
        self.s.set_setting(key, value)
        self._do(who, "setting.changed", f"setting:{key}", {"value": value})

    def integrations(self):
        return [dict(a.status(), env=ENV[k]) for k, a in self.adapters.items()]

    @reading
    def snapshot(self):
        clean = lambda r: {k: v for k, v in r.items() if k not in ("_version", "mapping", "before")}  # noqa: E731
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
    svc.hubspot_changed(CU.HUB_EDITS)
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
