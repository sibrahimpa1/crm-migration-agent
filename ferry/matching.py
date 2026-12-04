"""Records that are already in HubSpot. Most portals are not empty on migration day: marketing has
contacts from forms, someone imported a trade-show list. Loading blindly would double them.

Before the load, every company and contact the rehearsal will send is matched against what HubSpot
already holds:
- a company by its domain (lower-cased, "www." dropped), a contact by its email (lower-cased): an
  exact match means the load updates that HubSpot record instead of creating a new one;
- a company with the same name (digits and legal suffixes ignored) in the same city, or a contact
  with the same name at the same company domain or with no email at all, is a likely match a
  person must decide: merge into the HubSpot record, or keep them separate.

A match is applied by stamping the source id on the HubSpot record before the load, so the upsert
keyed on that id updates it. Survivorship: fields the source has win; fields only HubSpot has
(lifecycle stage, lead status, marketing data) are kept.
"""
from __future__ import annotations

import re

EXISTING = {
    "companies": [
        {"hs_id": "9101", "props": {"name": "Fairway Supply 03", "domain": "fairwaysupply03.example", "city": "Milan", "description": "Trade-show list, 2025"}},
        {"hs_id": "9102", "props": {"name": "Bluewater Contractors 11", "domain": "WWW.BlueWaterContractors11.example", "city": "Milan"}},
        {"hs_id": "9103", "props": {"name": "Summit Works", "domain": "summit-works.example", "city": "Hamburg"}},
        {"hs_id": "9104", "props": {"name": "Granite Hardware GmbH", "domain": "granitehardware.example", "city": "Graz"}},
    ],
    "contacts": [
        {"hs_id": "5201", "props": {"email": "ZOE.SILVA@fairwaysupply03.example", "firstname": "Zoe", "lastname": "Silva", "lifecyclestage": "marketingqualifiedlead"}},
        {"hs_id": "5202", "props": {"email": "elif.weber@fairwaycontractors10.example", "firstname": "Elif", "lastname": "Weber", "hs_lead_status": "OPEN"}},
        {"hs_id": "5203", "props": {"email": "zoe.rossi@mail.example", "firstname": "Zoe", "lastname": "Rossi", "lifecyclestage": "lead"}},
        {"hs_id": "5204", "props": {"email": "l.moreau@oakridgeindustrial26.example", "firstname": "Liam", "lastname": "Moreau", "lifecyclestage": "subscriber"}},
        {"hs_id": "5205", "props": {"email": "info@harbor-tools.example", "firstname": "", "lastname": "Info", "lifecyclestage": "subscriber"}},
    ],
}
SUFFIX = {"gmbh", "ltd", "bv", "inc", "llc", "sa", "srl", "ag", "nv"}
RULES = [("Fields the source has", "the source wins"), ("Fields only HubSpot has (lifecycle stage, lead status, marketing data)", "kept"),
         ("Email and domain", "compared lower-case; www. ignored")]


def domain(v):
    return re.sub(r"^www\.", "", (v or "").strip().lower())


def name_key(v):
    return frozenset(t for t in re.findall(r"[a-z]+", (v or "").lower()) if t not in SUFFIX)


def _dom_of(email):
    return email.split("@")[-1].lower() if email and "@" in email else ""


def match(reh, export, existing=EXISTING, decisions=None):
    """{obj: [{id, action, hs_id, reason, ...}]} for every record that meets something in HubSpot.
    action: update (exact), review (a person decides), merge / separate (decided)."""
    decisions = decisions or {}
    cities = {a["id"]: a["Billing_City"] for a in export["Accounts"]}
    names = {c["id"]: (c["First_Name"], c["Last_Name"]) for c in export["Contacts"]}
    out = {"companies": [], "contacts": []}
    taken = set()
    for row in reh["objects"]["companies"]:
        if row["status"] == "error":
            continue
        p = row["props"]
        for e in existing["companies"]:
            ep = e["props"]
            if p.get("domain") and domain(ep.get("domain")) == domain(p["domain"]):
                out["companies"].append({"id": row["id"], "action": "update", "hs_id": e["hs_id"], "name": p["name"], "hs_name": ep["name"],
                                         "reason": f"Same domain ({domain(p['domain'])})."})
                taken.add(e["hs_id"])
                break
            if name_key(ep["name"]) == name_key(p["name"]) and ep.get("city") == cities.get(row["id"]):
                out["companies"].append({"id": row["id"], "action": decisions.get(row["id"], "review"), "hs_id": e["hs_id"], "name": p["name"], "hs_name": ep["name"],
                                         "reason": f"Same name and city ({ep['city']}), different domain ({domain(ep.get('domain'))} vs {domain(p.get('domain'))})."})
                taken.add(e["hs_id"])
                break
    for row in reh["objects"]["contacts"]:
        if row["status"] == "error" or row.get("merged_into"):
            continue
        p = row["props"]
        first, last = names[row["id"]]
        for e in existing["contacts"]:
            ep = e["props"]
            label = f"{first} {last}".strip()
            if p.get("email") and ep["email"].lower() == p["email"]:
                out["contacts"].append({"id": row["id"], "action": "update", "hs_id": e["hs_id"], "name": label, "hs_name": ep["email"],
                                        "reason": "Same email" + (" (different case)" if ep["email"] != p["email"] else "") + "."})
                taken.add(e["hs_id"])
                break
            same_name = (ep["firstname"], ep["lastname"]) == (first, last) and last
            if same_name and (not p.get("email") or _dom_of(ep["email"]) == _dom_of(p.get("email"))):
                why = "Same name; the source record has no email, HubSpot has " + ep["email"] + "." if not p.get("email") else \
                    f"Same name at the same company domain, different address ({ep['email']} vs {p['email']})."
                out["contacts"].append({"id": row["id"], "action": decisions.get(row["id"], "review"), "hs_id": e["hs_id"], "name": label, "hs_name": ep["email"], "reason": why})
                taken.add(e["hs_id"])
                break
    untouched = {o: [e["hs_id"] for e in existing[o] if e["hs_id"] not in taken] for o in existing}
    return {"matches": out, "untouched": untouched}


def open_reviews(plan):
    return [m for o in plan["matches"].values() for m in o if m["action"] == "review"]


def stamps(plan):
    """(obj, source id, hs_id) for every record the load must update instead of create."""
    return [(o, m["id"], m["hs_id"]) for o, lst in plan["matches"].items() for m in lst if m["action"] in ("update", "merge")]
