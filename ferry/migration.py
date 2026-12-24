"""The migration itself: sign-off on an exact mapping version, the load in batches with an
idempotent upsert keyed on the Zoho id, a journal of every write, reconciliation against
the rehearsal, and rollback of any batch."""
import copy
import hashlib
import json

from . import mapping as M
from .data import PEOPLE
from .rehearse import ORDER, rehearse

BATCH = 20


class MigrationError(Exception):
    pass


class RateLimited(Exception):
    pass


class MockHubSpot:
    """HubSpot's batch upsert, with what matters: a key to make retries safe, a rate limit, and rejects."""
    def __init__(self, limit_on_call=3, reject=("C037",)):
        self.objects = {o: {} for o in ORDER}
        self.calls, self.limit_on_call, self.reject = 0, limit_on_call, set(reject)

    def upsert(self, obj, records):
        self.calls += 1
        if self.calls == self.limit_on_call:
            self.limit_on_call = None
            raise RateLimited("429 Too Many Requests")
        results = []
        for r in records:
            zid = r["props"]["zoho_id"]
            if zid in self.reject:
                results.append({"id": zid, "ok": False, "error": "INVALID_PROPERTY_VALUE: jobtitle"})
                continue
            before = copy.deepcopy(self.objects[obj].get(zid))
            self.objects[obj][zid] = dict(r["props"])
            results.append({"id": zid, "ok": True, "created": before is None, "before": before})
        return results

    def delete(self, obj, zid):
        self.objects[obj].pop(zid, None)

    def restore(self, obj, zid, props):
        self.objects[obj][zid] = props


def version(m):
    return hashlib.sha1(json.dumps({k: m[k] for k in ("fields", "stages", "owners", "constants", "approved_owners", "fill_empty", "dedupe") if k in m}, sort_keys=True).encode()).hexdigest()[:8]


class Migration:
    def __init__(self, mapping, hub=None):
        self.m = copy.deepcopy(mapping)
        self.hub = hub or MockHubSpot()
        self.approval, self.batches, self.log = None, [], []
        self.export = None                       # a function giving the cleaned export; the raw one without it

    def issues(self):
        return M.check_mapping(self.m, self.export() if self.export else None)

    def edit(self, who, fn, what):
        if PEOPLE[who]["role"] != "operator":
            raise MigrationError("Only the operator edits the mapping.")
        fn(self.m)
        if self.approval:
            self.approval = None
            what += " (sign-off withdrawn: the mapping changed)"
        self.log.append({"who": who, "what": what})

    def approve_owner(self, who, zoho_owner, hub_owner):
        if PEOPLE[who]["role"] != "approver":
            raise MigrationError("The approver decides who takes over a departed owner's records.")
        self.m["owners"][zoho_owner] = hub_owner
        self.m.setdefault("approved_owners", {})[zoho_owner] = hub_owner
        self.approval = None
        self.log.append({"who": who, "what": f"approved {hub_owner} for {zoho_owner}'s records"})

    def sign_off(self, who):
        if PEOPLE[who]["role"] != "approver":
            raise MigrationError("The approver signs off the mapping.")
        b = M.blocking(self.issues())
        if b:
            raise MigrationError(f"The mapping still has blocking problems, e.g. {b[0]['text']}")
        self.approval = {"by": who, "version": version(self.m)}
        self.log.append({"who": who, "what": f"signed off mapping {self.approval['version']}"})
        return self.approval

    def load(self, who, skip_errors=False):
        if not self.approval or self.approval["version"] != version(self.m):
            raise MigrationError("Load needs a sign-off on this exact mapping.")
        r = rehearse(self.m)
        errors = sum(t["error"] for t in r["totals"].values())
        if errors and not skip_errors:
            raise MigrationError(f"{errors} record(s) would fail. Fix them, or load with skip_errors and keep the list.")
        for obj in ORDER:
            rows = [x for x in r["objects"][obj] if x["status"] != "error" and not x.get("merged_into")]
            for k in range(0, len(rows), BATCH):
                chunk = rows[k:k + BATCH]
                n = len(self.batches) + 1
                tries = []
                for _ in range(3):
                    try:
                        res = self.hub.upsert(obj, chunk)
                        break
                    except RateLimited as e:
                        tries.append(str(e))
                self.batches.append({"n": n, "obj": obj, "ids": [x["id"] for x in chunk], "results": res, "retries": tries, "rolled_back": False,
                                     "ok": sum(1 for x in res if x["ok"]), "failed": [x for x in res if not x["ok"]]})
        self.log.append({"who": who, "what": f"loaded {len(self.batches)} batches"})
        return self.batches

    def rollback(self, who, n):
        b = next((x for x in self.batches if x["n"] == n), None)
        if not b or b["rolled_back"]:
            raise MigrationError("No such batch, or it's already rolled back.")
        later = [x for x in self.batches if x["n"] > n and not x["rolled_back"] and ORDER.index(x["obj"]) > ORDER.index(b["obj"])]
        if later:
            raise MigrationError(f"Roll back batch {later[-1]['n']} first: its records link to this one.")
        for res in b["results"]:
            if not res["ok"]:
                continue
            if res["created"]:
                self.hub.delete(b["obj"], res["id"])
            else:
                self.hub.restore(b["obj"], res["id"], res["before"])
        b["rolled_back"] = True
        self.log.append({"who": who, "what": f"rolled back batch {n}"})

    def reconcile(self):
        r = rehearse(self.m)
        out = {}
        for obj in ORDER:
            expected = {x["id"]: x["props"] for x in r["objects"][obj] if x["status"] != "error" and not x.get("merged_into")}
            got = self.hub.objects[obj]
            missing = sorted(set(expected) - set(got))
            differ = sorted(z for z in set(expected) & set(got) if got[z] != expected[z])
            links = sum(1 for p in got.values() if p.get("company_zoho_id"))
            out[obj] = {"expected": len(expected), "in_hubspot": len(got), "missing": missing, "differ": differ, "links": links}
        return out
