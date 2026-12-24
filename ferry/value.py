"""Where every euro went. The first question after a CRM move is why the pipeline has another total than before.
This answers it deal by deal: what a deal was worth in the source and on which side it stood (open, won or
lost), the same in HubSpot, and the reason for every difference.

The two totals are added up on their own, from the export and from HubSpot (from the rehearsal before the load).
The reasons are added up separately, so what they don't explain shows as "unexplained" instead of being spread
over the rest. Amounts are counted in cents. web/value.js holds the same code for the page."""
from __future__ import annotations

import math

from . import mapping as M
from .data import PIPELINE, ZOHO_STAGES
from .rehearse import rehearse

SIDES = ("open", "won", "lost")
KINDS = {"failed": "Would fail", "refused": "Refused by HubSpot", "waiting": "Not loaded yet", "stage": "Another stage meaning", "amount": "Amount read differently",
         "source": "Changed in the source since", "person": "Edited in HubSpot", "back": "Rolled back or put back", "added": "Only in HubSpot"}
CAUSE = {"hubspot": "person", "restore": "back", "rollback": "back", "delta": "source", "notification": "source", "conflict": "source", "drift": "source"}


def cents(v):
    return math.floor((v or 0) * 100 + 0.5)


def side_from(stage):
    p = ZOHO_STAGES.get(stage)
    return "won" if p == 100 else "lost" if p == 0 else "open"


def side_to(stage):
    p = PIPELINE["stages"].get(stage, {}).get("p")
    return "won" if p == 1 else "lost" if p == 0 else "open"


def _to(props):
    return {"cents": cents(props.get("amount")), "stage": props.get("dealstage") or "", "side": side_to(props.get("dealstage")), "owner": props.get("hubspot_owner_id") or ""}


def ledger(m, export, hub=None, events=(), refused=None):
    """One line per deal: {id, name, unread, from, to, why: [{kind, side, cents, note}]}. `why` lists what the deal
    adds to or takes from each side. Without `hub` the target is what the rehearsal would send."""
    out, seen, last = [], set(), {}
    for e in events:
        if e["obj"] == "deals":
            last[e["record"]] = e
            for p in e["changes"]:
                last[(e["record"], p)] = e
    rows = {r["id"]: r for r in rehearse(m, export)["objects"]["deals"]}
    for rec in export["Deals"]:
        zid, row = rec["id"], rows[rec["id"]]
        seen.add(zid)
        amount = M.money(rec["Amount"])
        a = {"cents": cents(amount), "stage": rec["Stage"], "side": side_from(rec["Stage"]), "owner": rec["Owner"]}
        planned = None if row["status"] == "error" else _to(row["props"])
        final = planned if hub is None else _to(hub[zid]) if zid in hub else None
        why = []

        def move(x, y, kind, note):
            """The difference between two states of the deal, side by side."""
            if x["side"] == y["side"]:
                if x["cents"] != y["cents"]:
                    why.append({"kind": kind, "side": x["side"], "cents": y["cents"] - x["cents"], "note": note})
                return
            for s, c in ((x["side"], -x["cents"]), (y["side"], y["cents"])):
                if c:
                    why.append({"kind": kind, "side": s, "cents": c, "note": note})

        gone = {"cents": 0, "side": a["side"]}
        if final is None:
            e = last.get(zid)
            if (refused or {}).get(zid):
                move(a, gone, "refused", refused[zid])
            elif planned is None:
                move(a, gone, "failed", next(p["text"] for p in row["problems"] if p["level"] == "error"))
            elif e:
                move(a, gone, CAUSE.get(e["cause"], "back"), "Not in HubSpot any more")
            else:
                move(a, gone, "waiting", "")
        else:
            start = planned or a
            mid = {"cents": a["cents"], "side": start["side"]}
            move(a, mid, "stage", f"{a['stage']} became {_label(start['stage'])}")
            move(mid, start, "amount", f"“{rec['Amount']}”")
            here = start
            for prop, step in (("dealstage", {"cents": start["cents"], "side": final["side"]}), ("amount", final)):
                e = last.get((zid, prop))
                if e and e["cause"] in CAUSE:                  # anything else stays unexplained
                    move(here, step, CAUSE[e["cause"]], "")
                here = step
        out.append({"id": zid, "name": rec["Deal_Name"], "unread": amount is None and bool(rec["Amount"].strip()), "from": a, "to": final, "why": why})
    for zid in sorted(set(hub or {}) - seen):
        t = _to(hub[zid])
        out.append({"id": zid, "name": hub[zid].get("dealname") or "", "unread": False, "from": None, "to": t,
                    "why": [{"kind": "added", "side": t["side"], "cents": t["cents"], "note": ""}] if t["cents"] else []})
    return out


def _label(stage):
    return PIPELINE["stages"].get(stage, {}).get("label", "no stage")


def _euros(c):
    return c / 100


def bridge(lines, side="all"):
    """From the total in the source to the total in HubSpot, step by step, for all deals or one side."""
    on = lambda s: side in ("all", s)  # noqa: E731
    start = sum(x["from"]["cents"] for x in lines if x["from"] and on(x["from"]["side"]))
    end = sum(x["to"]["cents"] for x in lines if x["to"] and on(x["to"]["side"]))
    steps, told = [], 0
    for kind in KINDS:
        deals, all_ = [], 0
        for x in lines:
            mine = [w for w in x["why"] if w["kind"] == kind and on(w["side"])]
            c = sum(w["cents"] for w in mine)
            if c:
                deals.append({"id": x["id"], "name": x["name"], "amount": _euros(c), "note": mine[0]["note"]})
                all_ += c
        if deals:
            steps.append({"kind": kind, "amount": _euros(all_), "deals": deals})
            told += all_
    return {"side": side, "source": _euros(start), "hubspot": _euros(end), "steps": steps, "unexplained": _euros(end - start - told),
            "unread": [x["id"] for x in lines if x["unread"]]}


def totals(lines):
    return {s: {k: b[k] for k in ("source", "hubspot", "unexplained")} for s, b in ((s, bridge(lines, s)) for s in ("all", *SIDES))}


def owners(lines):
    """Per owner in the source: what they held, and who holds it in HubSpot."""
    out = {}
    for x in lines:
        if not x["from"]:
            continue
        o = out.setdefault(x["from"]["owner"], {"owner": x["from"]["owner"], "deals": 0, "source": 0, "to": {}})
        o["deals"] += 1
        o["source"] += x["from"]["cents"]
        if x["to"]:
            o["to"][x["to"]["owner"]] = o["to"].get(x["to"]["owner"], 0) + x["to"]["cents"]
    return [{"owner": o["owner"], "deals": o["deals"], "source": _euros(o["source"]), "to": {k: _euros(c) for k, c in sorted(o["to"].items())}}
            for _, o in sorted(out.items())]
