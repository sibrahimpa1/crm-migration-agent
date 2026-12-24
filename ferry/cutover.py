"""Cutover: the weeks between the load and switching the old CRM off. People keep working, in the
old CRM until the freeze and in HubSpot after the load, so both sides change.

- A delta run takes every record the source changed after the snapshot, converts it through the same
  signed-off mapping and upserts it on the same key. New source records are created.
- If HubSpot changed the same field of the same record after the load, that is a conflict: nothing
  is overwritten until the operator picks the value to keep. A field only HubSpot changed is kept.
- Records created in HubSpot during the parallel run are written back to the source (the mapping
  run backwards), so a rollback of the whole cutover loses nothing. A record the source would
  refuse (a required field missing) is not sent and goes to the error queue.
"""
from __future__ import annotations

from .data import EXPORT, HUBSPOT, ZOHO_OWNERS
from .mapping import OBJECTS, reads
from .rehearse import convert

SNAPSHOT_AT = "2026-12-01T09:00"
CHANGES = [
    {"obj": "contacts", "id": "C010", "field": "Title", "value": "Operations Director", "at": "2026-12-02T10:12", "by": "jordan.wells"},
    {"obj": "deals", "id": "D007", "field": "Stage", "value": "Closed Won", "at": "2026-12-02T15:40", "by": "ben.osei"},
    {"obj": "companies", "id": "A030", "field": "Phone", "value": "+31 10 555 0101", "at": "2026-12-03T08:05", "by": "carla.diaz"},
]
NEW = [{"obj": "contacts", "at": "2026-12-03T11:30", "by": "anna.kowalski",
        "record": {"id": "C300", "Email": "mara.lind@fairwaysupply03.example", "First_Name": "Mara", "Last_Name": "Lind", "Phone": "+31 10 412 7781",
                   "Mobile": "", "Title": "Buyer", "Lead_Source": "Referral", "Owner": "z1", "Account_ID": "A003"}}]
HUB_EDITS = [
    {"obj": "contacts", "id": "C010", "prop": "jobtitle", "value": "Head of Operations", "at": "2026-12-02T16:20", "by": "anna.kowalski"},
    {"obj": "deals", "id": "D021", "prop": "amount", "value": 31000.0, "at": "2026-12-03T09:10", "by": "ben.osei"},
]
HUB_CREATED = [
    {"obj": "contacts", "hs_id": "5301", "at": "2026-12-02T13:02", "via": "website form",
     "props": {"email": "pieter.novak@harborsupply.example", "firstname": "Pieter", "lastname": "Novak", "lead_source": "Website", "hubspot_owner_id": "101"}},
    {"obj": "contacts", "hs_id": "5302", "at": "2026-12-03T17:45", "via": "chat bot",
     "props": {"email": "visitor@unknown.example", "lead_source": "Website"}},
]
REQUIRED = {"Accounts": ["Account_Name"], "Contacts": ["Last_Name"], "Deals": ["Deal_Name", "Stage"]}


def targets(m, obj, field):
    """Every HubSpot property that reads this source field."""
    return [r["to"] for r in m["fields"][obj] if field in reads(r) and r["to"] in HUBSPOT[obj]]


def unwritable(m, obj, to, rec, value):
    """Why a change in the source can't be carried into this property, or None. A value that can't be read,
    has no option or is required must not empty what HubSpot holds; one the source really cleared may."""
    probs, blank = convert(obj, rec, m)[1], value in (None, "")
    for r in (r for r in m["fields"][obj] if r["to"] == to):
        raw, mine = rec.get(r["from"], ""), [p for p in probs if p["field"] == r["from"] and p["level"] != "info"]
        if any(p["level"] == "error" for p in mine) or (blank and mine):       # a default for blanks isn't what was typed
            return mine[0]["text"]
        if blank and raw and r.get("transform") != "formula":
            return f"“{raw[:60]}” can't go into {to}."
    return f"HubSpot requires {to}." if blank and HUBSPOT[obj][to].get("required") else None


def plan(m, changes=CHANGES, new=NEW, hub_edits=HUB_EDITS, hub_created=HUB_CREATED, decisions=None, export=None):
    """What the delta run will do: updates, creates, conflicts (with any decision), HubSpot-only edits
    kept, and records to write back to the source."""
    decisions = decisions or {}
    edited = {(e["obj"], e["id"], e["prop"]): e for e in hub_edits}
    items, touched = [], set()
    now = {(o, r["id"]): dict(r) for o, k in OBJECTS.items() for r in (export or EXPORT)[k]}
    for c in changes:
        now[(c["obj"], c["id"])][c["field"]] = c["value"]
        props, probs = convert(c["obj"], now[(c["obj"], c["id"])], m)
        for t in targets(m, c["obj"], c["field"]):
            e = edited.get((c["obj"], c["id"], t))
            key = f"{c['obj']}:{c['id']}:{t}"
            if e and e["value"] != props.get(t):
                touched.add((c["obj"], c["id"], t))
                items.append({"kind": "conflict", "key": key, "obj": c["obj"], "id": c["id"], "prop": t, "source": props.get(t), "hubspot": e["value"],
                              "source_by": c["by"], "source_at": c["at"], "hub_by": e["by"], "hub_at": e["at"], "keep": decisions.get(key)})
            else:      # only the changed property is written: the rest of the record may have been edited in HubSpot
                items.append({"kind": "update", "key": key, "obj": c["obj"], "id": c["id"], "prop": t, "value": props.get(t), "by": c["by"], "at": c["at"],
                              "values": {t: props.get(t)}})
    for n in new:
        props, probs = convert(n["obj"], n["record"], m)
        items.append({"kind": "create", "key": f"{n['obj']}:{n['record']['id']}", "obj": n["obj"], "id": n["record"]["id"], "by": n["by"], "at": n["at"],
                      "props": props, "problems": [p["text"] for p in probs if p["level"] != "info"]})
    for (o, i, p), e in edited.items():
        if (o, i, p) not in touched:
            items.append({"kind": "kept", "key": f"{o}:{i}:{p}", "obj": o, "id": i, "prop": p, "value": e["value"], "by": e["by"], "at": e["at"]})
    for h in hub_created:
        rec, problems = to_source(h["obj"], h["props"], m)
        items.append({"kind": "backsync", "key": f"back:{h['hs_id']}", "obj": h["obj"], "id": h["hs_id"], "via": h["via"], "at": h["at"], "record": rec, "problems": problems})
    return items


def to_source(obj, props, m):
    """A HubSpot record -> the source's record, through the signed-off mapping run backwards."""
    rec, problems = {}, []
    for r in m["fields"][obj]:
        t, tf = r["to"], r.get("transform", "none")
        if t not in props or t not in HUBSPOT[obj] or tf == "formula":     # a formula has no way back
            continue
        v = props[t]
        if tf == "picklist":
            options = [k for k, x in r.get("values", {}).items() if x == v]
            if len(options) > 1:
                problems.append(f"{t} “{v}” comes from {len(options)} source values; wrote {options[0]}.")
            v = options[0] if options else None
        elif tf == "domain_from_url":
            v = "https://www." + v
        elif tf == "money":
            v = f"{v:.2f}"
        elif tf == "date_dmy":
            y, mo, d = v.split("-")
            v = f"{d}/{mo}/{y}"
        elif tf == "owner":
            from .data import HUBSPOT_OWNERS
            email = HUBSPOT_OWNERS.get(v)
            v = next((z for z, e in ZOHO_OWNERS.items() if e == email), None)
        elif tf == "stage":
            v = next((k for k, x in m["stages"].items() if x == v), None)
        if v not in (None, ""):
            rec.setdefault(r["from"], v)
    for f in REQUIRED[OBJECTS[obj]]:
        if not rec.get(f):
            problems.append(f"Zoho requires {f}, and this HubSpot record has none: it can't be written back.")
    return rec, problems


def refused(item):
    return any("can't be written back" in p for p in item.get("problems", []))
