"""Going back. Every write to HubSpot is in the journal with the value before it, so the state at any
point can be worked out, for one record or all of them, and a chosen part can be put back to it.

Putting back is itself a preview first: which records are archived, restored or created again, which
values stay because a person changed them in HubSpot afterwards, and which links would break. The
preview has a token over exactly those changes and the journal's last entry, so what was reviewed is
what runs, and any write in between makes it stale. It only ever adds to the journal, so it can be
undone the same way. web/move.js holds the same code for the page."""
from __future__ import annotations

import hashlib
import json

from . import mapping as M
from .rehearse import ORDER

PERSON = "hubspot"                  # the cause of a write somebody made in HubSpot itself
LINK = "company_zoho_id"


def state(events, until=None):
    """{obj: {id: properties}} after the entry with this number (all of them without one). A record
    HubSpot had before the migration exists from the start, with what it held then."""
    out = {o: {} for o in ORDER}
    for e in events:
        obj, zid = out[e["obj"]], e["record"]
        if until is not None and e["seq"] > until:
            if e["op"] == "match" and zid not in obj:
                obj[zid] = {p: v for p, (_, v) in e["changes"].items()}
            continue
        if e["op"] == "delete":
            obj.pop(zid, None)
            continue
        cur = dict(obj.get(zid) or {})
        for p, (_, v) in e["changes"].items():
            if v is None:
                cur.pop(p, None)
            else:
                cur[p] = v
        obj[zid] = cur
    return out


def _in_scope(scope, obj, zid, props):
    if scope.get("objects") and obj not in scope["objects"]:
        return False
    if scope.get("records") and zid not in scope["records"]:
        return False
    return not scope.get("owner") or props.get("hubspot_owner_id") == scope["owner"]


def plan(events, to, scope=None, people="keep", linked=False):
    """What it takes to put the records in scope back to how they were after entry `to`.
    scope: {objects, records, owner, props}, each optional. people: "keep" or "undo" what people
    changed in HubSpot since. linked: also take back the records that link to an archived company."""
    scope = scope or {}
    now, then = state(events), state(events, to)
    since = {}
    for e in events:
        if e["seq"] > to and e["op"] != "match":
            since.setdefault((e["obj"], e["record"]), []).append(e)
    actions, kept = {}, []

    def person(obj, zid, prop=None):
        """The last write since `to`, if somebody in HubSpot made it (to this property, or to any)."""
        es = [e for e in since.get((obj, zid), []) if prop is None or prop in e["changes"]]
        es = [e for e in es if e["cause"] == PERSON] if prop is None else es[-1:]
        return es[-1] if es and es[-1]["cause"] == PERSON else None

    def consider(obj, zid):
        a, b = now[obj].get(zid), then[obj].get(zid)
        if a == b:
            return
        if b is None:
            e = person(obj, zid) if people == "keep" else None
            if e:
                p = sorted(e["changes"])[0]
                kept.append({"obj": obj, "id": zid, "prop": p, "value": e["changes"][p][1], "by": e["actor"], "at": e["at"], "whole": True})
            else:
                actions[(obj, zid)] = {"obj": obj, "id": zid, "do": "archive", "changes": {p: [v, None] for p, v in a.items()}}
            return
        if a is None:
            actions[(obj, zid)] = {"obj": obj, "id": zid, "do": "create", "changes": {p: [None, v] for p, v in b.items()}}
            return
        changes = {}
        for p in sorted(set(a) | set(b)):
            if a.get(p) == b.get(p) or (scope.get("props") and p not in scope["props"]):
                continue
            e = person(obj, zid, p) if people == "keep" else None
            if e:
                kept.append({"obj": obj, "id": zid, "prop": p, "value": a.get(p), "by": e["actor"], "at": e["at"], "whole": False})
            else:
                changes[p] = [a.get(p), b.get(p)]
        if changes:
            actions[(obj, zid)] = {"obj": obj, "id": zid, "do": "restore", "changes": changes}

    for obj in ORDER:
        for zid in sorted(set(now[obj]) | set(then[obj])):
            if _in_scope(scope, obj, zid, now[obj].get(zid) or then[obj].get(zid)):
                consider(obj, zid)
    if linked:
        gone = {zid for (obj, zid), a in actions.items() if obj == "companies" and a["do"] == "archive"}
        for obj in ORDER[1:]:
            for zid, p in sorted(now[obj].items()):
                if p.get(LINK) in gone and (obj, zid) not in actions:
                    consider(obj, zid)
    after = {o: dict(now[o]) for o in ORDER}
    for (obj, zid), a in actions.items():
        if a["do"] == "archive":
            after[obj].pop(zid)
        else:
            after[obj][zid] = {p: v for p, v in dict(after[obj].get(zid) or {}, **{p: c[1] for p, c in a["changes"].items()}).items() if v is not None}
    broken = [{"obj": obj, "id": zid, "company": p[LINK]} for obj in ORDER[1:] for zid, p in sorted(after[obj].items())
              if p.get(LINK) and p[LINK] not in after["companies"] and (p[LINK] in now["companies"] or (obj, zid) in actions)]
    order = sorted(actions, key=lambda k: (ORDER.index(k[0]) * (-1 if actions[k]["do"] == "archive" else 1), k[1]))
    out = {"to": to, "last": events[-1]["seq"] if events else 0, "actions": [actions[k] for k in order], "kept": kept, "broken": broken}
    out["token"] = token(out)
    return out


def _plain(v):
    """5.0 and 5 are the same amount; Python and the browser must hash them the same."""
    if isinstance(v, float) and v == int(v):
        return int(v)
    if isinstance(v, dict):
        return {k: _plain(x) for k, x in v.items()}
    return [_plain(x) for x in v] if isinstance(v, list) else v


def token(p):
    raw = json.dumps(_plain([p["last"], p["to"], p["actions"], p["kept"]]), sort_keys=True)
    return "bck_" + hashlib.sha1(raw.encode()).hexdigest()[:16]


def lineage(m, raw, cleanups, rows, events, obj, zid):
    """Where every value of one HubSpot record came from: the source field as exported, the cleanup
    that changed it, the transform, the merged record that won, and every write since."""
    key = M.OBJECTS[obj]
    row = next((r for r in rows if r["id"] == zid), None)
    mine = [e for e in events if e["obj"] == obj and e["record"] == zid]
    now = state(events)[obj].get(zid)
    current = now if now is not None else {}
    out = []
    for p in M.HUBSPOT[obj]:
        why = (row or {}).get("golden", {}).get(p)
        writes = [{"seq": e["seq"], "at": e["at"], "by": e["actor"], "cause": e["cause"], "ref": e["ref"], "was": e["changes"][p][0], "value": e["changes"][p][1]}
                  for e in mine if p in e["changes"]]
        r = next((x for x in m["fields"][obj] if x["to"] == p), None)
        if p not in current and not writes and not r:
            continue
        origin, rec = [], next((x for x in raw[key] if x["id"] == (why["from"] if why else zid)), None)
        for f in M.reads(r) if r and rec else []:
            steps = [{"version": v["n"], "rule": c["rule"], "value": c["after"]} for v in cleanups for c in v["changes"]
                     if c["obj"] == key and c["id"] == rec["id"] and c["field"] == f]
            origin.append({"record": rec["id"], "field": f, "raw": rec.get(f, ""), "cleaned": steps})
        out.append({"prop": p, "value": current.get(p), "expected": (row or {}).get("props", {}).get(p), "origin": origin,
                    "transform": (r.get("formula") if r.get("transform") == "formula" else r.get("transform", "none")) if r else None,
                    "merged": why, "writes": writes})
    return {"obj": obj, "id": zid, "exists": now is not None, "props": out,
            "writes": [{k: e[k] for k in ("seq", "at", "actor", "cause", "ref", "op")} for e in mine]}
