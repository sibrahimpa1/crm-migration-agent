"""The cutover watch: from the load until the old CRM is switched off, HubSpot has to keep up with
the source.

- Live changes: the source posts each change as a signed webhook (see platform/webhooks.py). Each
  event is applied once, as a job, through the same signed-off mapping.
- Parity watch: notifications get lost, and a deletion in the source sends none at all. The watch
  converts every source record through the mapping and compares it with what HubSpot holds. Known
  differences (records the load skipped, merged duplicates, HubSpot-only edits kept on purpose)
  are a baseline taken when the cutover is done; anything outside it is drift. Each drift is
  alerted once and waits for a person: sync it, archive the HubSpot record, or accept it.
"""
from __future__ import annotations

import copy

from .data import HUBSPOT
from .mapping import OBJECTS, reads
from .rehearse import ORDER, rehearse

# Changes made in the source whose notifications never arrived, and a deletion (no notification at all).
SILENT = [
    {"kind": "change", "obj": "companies", "id": "A012", "field": "Phone", "value": "+31104440199", "at": "2026-12-02T11:40", "by": "carla.diaz"},
    {"kind": "delete", "obj": "deals", "id": "D033", "at": "2026-12-02T11:52", "by": "ben.osei"},
]
# Notifications the source sends during the parallel run (relayed in one shape for every source).
EVENTS = [
    {"event_id": "zoho-ntf-70411", "source": "zoho", "obj": "contacts", "id": "C020", "changes": {"Title": "Head of Purchasing"},
     "at": "2026-12-02T11:05", "by": "anna.kowalski"},
    {"event_id": "zoho-ntf-70418", "source": "zoho", "obj": "deals", "id": "D014", "changes": {"Stage": "Negotiation/Review"},
     "at": "2026-12-02T11:06", "by": "ben.osei"},
]


def source_now(export, edits, deleted, created=()):
    """The source as it is now: the (cleaned) export with every change and new record since, without deleted ones."""
    out = copy.deepcopy(export)
    for c in created:
        out[OBJECTS[c["obj"]]].append(copy.deepcopy(c["record"]))
    for e in sorted(edits, key=lambda e: e.get("at") or ""):      # the newest change wins, whenever it arrived
        key = OBJECTS[e["obj"]]
        rec = next((r for r in out[key] if r["id"] == e["id"]), None)
        if rec is not None:
            rec.update(e["changes"])
            if e.get("at") and "Modified" in rec:
                rec["Modified"] = e["at"]
    for obj, ids in deleted.items():
        out[OBJECTS[obj]] = [r for r in out[OBJECTS[obj]] if r["id"] not in ids]
    return out


def diff(m, source, hub_objects):
    """{key: item} for every difference between the source (through the mapping) and HubSpot."""
    out, expected = {}, rehearse(m, source)["objects"]
    for obj in ORDER:
        recs = {r["id"]: r for r in source[OBJECTS[obj]]}
        got = hub_objects[obj]
        for row in expected[obj]:
            zid, props = row["id"], row["props"]
            if row.get("merged_into"):
                continue
            if zid not in got:
                out[f"{obj}:{zid}"] = {"key": f"{obj}:{zid}", "obj": obj, "id": zid, "kind": "missing", "source": None, "hubspot": None}
                continue
            for p, v in props.items():
                if p in ("zoho_id", "company_zoho_id") or got[zid].get(p) == v:
                    continue
                out[f"{obj}:{zid}:{p}"] = {"key": f"{obj}:{zid}:{p}", "obj": obj, "id": zid, "prop": p, "kind": "changed",
                                           "source": v, "hubspot": got[zid].get(p)}
            for r in m["fields"][obj]:                         # cleared in the source: HubSpot still has it, and nothing to compare it with
                p = r["to"]
                if p in HUBSPOT[obj] and p != "company_zoho_id" and props.get(p) in (None, "") and got[zid].get(p) not in (None, "") \
                        and reads(r) and not any(recs[zid].get(f) for f in reads(r)):
                    out[f"{obj}:{zid}:{p}"] = {"key": f"{obj}:{zid}:{p}", "obj": obj, "id": zid, "prop": p, "kind": "changed", "source": None, "hubspot": got[zid][p]}
        for zid in sorted(set(got) - set(recs)):
            if str(zid).startswith(("A", "C", "D")):   # records created in HubSpot carry no source id
                out[f"{obj}:{zid}"] = {"key": f"{obj}:{zid}", "obj": obj, "id": zid, "kind": "deleted in source", "source": None, "hubspot": got[zid].get("dealname") or got[zid].get("name") or got[zid].get("email")}
    return out


def drift(m, source, hub_objects, baseline):
    """Differences that are not in the baseline, with why they matter."""
    out = []
    for key, d in sorted(diff(m, source, hub_objects).items()):
        if key in baseline:
            continue
        if d["kind"] == "changed":
            d["why"] = f"The source changed {d['prop']} and HubSpot never got it (no notification arrived)."
            d["actions"] = ["sync", "accept"]
        elif d["kind"] == "deleted in source":
            d["why"] = "The record was deleted in the source after the load; HubSpot still has it."
            d["actions"] = ["archive", "accept"]
        else:
            d["why"] = "The source has this record and HubSpot doesn't."
            d["actions"] = ["sync", "accept"]
        out.append(d)
    return out
