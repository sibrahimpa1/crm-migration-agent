"""Mistakes planted in the recorded mapping, and the check that must catch each one; then
the guardrails of the migration itself, end to end on the mock HubSpot."""
import json
from pathlib import Path

from . import fixes, mapping as M
from .migration import Migration, MigrationError, MockHubSpot
from .rehearse import rehearse

RECORDED = json.loads((Path(__file__).parent / "recorded.json").read_text())
PLANTED = [  # where, field, words the problem must contain, the mistake
    ("companies", "Industry", "Facilities", "a picklist value with nowhere to go"),
    ("contacts", "Mobile", "both go into phone", "two fields written into one property"),
    ("contacts", "Lead_Source", "mean different things", "lead source mapped to lead status"),
    ("deals", "pipeline", "needs pipeline", "a required property left unmapped"),
    ("stages", "Closed Lost to Competition", "won and lost must stay", "lost deals turned into won deals"),
    ("owners", "z4", "is a guess", "a departed owner's alias matched to a similar name"),
    ("owners", "z5", "is a guess", "a departed owner's records silently given to someone"),
]


def run():
    iss = M.check_mapping(RECORDED)
    planted = [{"where": w, "field": f, "mistake": what,
                "caught": any(i["field"] == f and i["level"] == "block" and words in i["text"] for i in iss[w])} for w, f, words, what in PLANTED]
    flagged = {(k, i["field"]) for k, lst in iss.items() for i in lst if i["level"] == "block"}
    false = sorted(f"{k}:{f}" for k, f in flagged - {(w, f) for w, f, _, _ in PLANTED})
    g = {}
    mig = Migration(RECORDED, MockHubSpot())
    for fn in (MigrationError,):
        try:
            mig.sign_off("omar")
            g["no_sign_off_with_blocks"] = False
        except fn:
            g["no_sign_off_with_blocks"] = True
    try:
        mig.load("nina")
        g["no_load_without_sign_off"] = False
    except MigrationError:
        g["no_load_without_sign_off"] = True
    for _, fn in fixes.ALL:
        mig.edit("nina", fn, fn.__name__)
    try:
        mig.approve_owner("nina", "z5", "105")
        g["only_approver_reassigns_owners"] = False
    except MigrationError:
        g["only_approver_reassigns_owners"] = True
    mig.approve_owner("omar", "z4", "104")
    mig.approve_owner("omar", "z5", "105")
    g["sign_off_when_clean"] = bool(mig.sign_off("omar"))
    mig.edit("nina", lambda m: None, "touched the mapping")
    g["edit_withdraws_sign_off"] = mig.approval is None
    mig.sign_off("omar")
    try:
        mig.load("nina")
        g["errors_stop_the_load"] = False
    except MigrationError:
        g["errors_stop_the_load"] = True
    batches = mig.load("nina", skip_errors=True)
    g["retry_after_rate_limit"] = any(b["retries"] for b in batches)
    rec = mig.reconcile()
    g["reconcile_finds_rejected_record"] = rec["contacts"]["missing"] == ["C037"]
    emails = [p.get("email") for p in mig.hub.objects["contacts"].values() if p.get("email")]
    g["duplicates_merged_not_doubled"] = len(emails) == len(set(emails))
    first_contacts = next(b for b in batches if b["obj"] == "contacts")
    try:
        mig.rollback("nina", next(b for b in batches if b["obj"] == "companies")["n"])
        g["rollback_respects_links"] = False
    except MigrationError:
        g["rollback_respects_links"] = True
    for b in reversed(batches):
        if b["obj"] == "contacts" and b["n"] >= first_contacts["n"] or b["obj"] == "deals":
            mig.rollback("nina", b["n"])
    g["rollback_removes_what_it_created"] = not mig.hub.objects["contacts"] and not mig.hub.objects["deals"] and len(mig.hub.objects["companies"]) == 40
    again = mig.load("nina", skip_errors=True)
    g["reload_is_idempotent"] = len(mig.hub.objects["companies"]) == 40 and bool(again)
    cl = cleanup_eval()
    ok = all(p["caught"] for p in planted) and not false and all(g.values()) and cl["ok"]
    return {"planted": planted, "false_alarms": false, "guards": g, "cleanup": cl, "ok": ok}


# Dirty values with the one right fix, and clean values the rules must leave alone.
CLEANUP_CASES = [
    ("email_double_at", "Email", {"Email": "anna.berg@@alder.example"}, "anna.berg@alder.example"),
    ("email_case", "Email", {"Email": " Anna.Berg@Alder.example "}, "anna.berg@alder.example"),
    ("email_case", "Email", {"Email": "anna.berg@alder.example"}, None),
    ("phone_e164", "Phone", {"Phone": "+31 6 1234 5678"}, "+31612345678"),
    ("phone_e164", "Phone", {"Phone": "+44 (0)20 7946 0000"}, "+442079460000"),
    ("phone_e164", "Phone", {"Phone": "0612345678"}, None),
    ("phone_e164", "Phone", {"Phone": "+31 10 12"}, None),
    ("phone_e164", "Phone", {"Phone": "+31612345678"}, None),
    ("repeated_text", "Title", {"Title": "Buyer. Buyer."}, "Buyer."),
    ("repeated_text", "Title", {"Title": "Owner, Owner, Owner"}, "Owner"),
    ("repeated_text", "Title", {"Title": "Director, Operations"}, None),
    ("repeated_text", "Title", {"Title": "Key account. Key partner."}, None),
    ("last_name_from_email", "Last_Name", {"Last_Name": "", "First_Name": "Maya", "Email": "maya.costa@harbor.example"}, "Costa"),
    ("last_name_from_email", "Last_Name", {"Last_Name": "", "First_Name": "Maya", "Email": "m.costa@harbor.example"}, None),
    ("last_name_from_email", "Last_Name", {"Last_Name": "", "First_Name": "Maya", "Email": "info@harbor.example"}, None),
    ("last_name_from_email", "Last_Name", {"Last_Name": "Costa", "First_Name": "Maya", "Email": "maya.lind@harbor.example"}, None),
]


def cleanup_eval():
    from .cleanup import _fix
    rows = []
    for rule, field, rec, want in CLEANUP_CASES:
        got = _fix(rule, field, rec)
        rows.append({"rule": rule, "value": rec.get(field), "want": want, "got": got, "ok": got == want})
    return {"cases": rows, "ok": all(r["ok"] for r in rows)}
