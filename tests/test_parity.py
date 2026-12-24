"""The page checks, rehearses, loads and rolls back with its own copy of the code. Same input, same answers."""
import copy
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from ferry import cutover as CU
from ferry import edits as ED
from ferry import evals, fixes, mapping as M
from ferry import matching as MT
from ferry import watch as W
from ferry.data import EXPORT, HUBSPOT, HUBSPOT_OWNERS, PIPELINE, ZOHO_FIELDS, ZOHO_OWNERS, ZOHO_STAGES
from ferry.migration import version
from ferry.platform import webhooks as WH
from ferry.platform.store import Store
from ferry.rehearse import rehearse
from ferry.service import Service
from ferry.sitebuild import move_data

HERE = Path(__file__).parent


def browser_data():
    return {"export": EXPORT, "hubspot": HUBSPOT, "pipeline": PIPELINE, "hubOwners": HUBSPOT_OWNERS, "zohoFields": ZOHO_FIELDS,
            "zohoOwners": ZOHO_OWNERS, "zohoStages": ZOHO_STAGES, "sample": evals.SAMPLE, "move": move_data()}


def browser(**cases):
    if not shutil.which("node"):
        pytest.skip("needs node")
    with tempfile.TemporaryDirectory() as tmp:
        cin, cout = Path(tmp) / "in.json", Path(tmp) / "out.json"
        cin.write_text(json.dumps(dict(cases, D=browser_data())))
        run = subprocess.run(["node", str(HERE / "parity.js"), str(cin), str(cout)], capture_output=True, text=True)
        assert run.returncode == 0, run.stderr
        return json.loads(cout.read_text())


def plain(x):
    return json.loads(json.dumps(x))


def mappings():
    out = [copy.deepcopy(evals.SAMPLE)]
    m = copy.deepcopy(evals.SAMPLE)
    for _, fn in fixes.ALL:
        fn(m)
        out.append(copy.deepcopy(m))
    m["owners"].update({"z4": "104", "z5": "105"})
    m["approved_owners"] = {"z4": "104", "z5": "105"}
    out.append(copy.deepcopy(m))
    odd = copy.deepcopy(m)
    odd["fields"]["deals"][1]["transform"] = "none"
    odd["fields"]["deals"][2]["transform"] = "none"
    odd["fields"]["companies"][0]["to"] = "nickname"
    odd["stages"]["Qualification"] = "contractsent"
    odd["owners"]["z1"] = "102"
    odd["fields"]["contacts"][4]["to"] = "phone"
    odd["fields"]["contacts"][4]["merge"] = "first_non_empty"
    out.append(odd)
    for changes in FORMULAS:
        x = copy.deepcopy(m)
        for obj, to, src in changes:
            ED.apply(x, {"do": "field", "obj": obj, "from": M.OBJECTS[obj][:-1] + "_Name" if obj != "contacts" else "Mobile", "to": to, "transform": "formula", "formula": src})
        out.append(x)
    for dd in DEDUPE:
        out.append(dict(copy.deepcopy(m), dedupe=dd))
    return out


FORMULAS = [
    [("contacts", "mobilephone", 'E164(Mobile)'), ("contacts", "lead_source", 'IF(Lead_Source = "Chat", "Website", Lead_Source)'), ("deals", "amount", 'NUMBER(Amount, "de")')],
    [("contacts", "email", "LOWER(Email)"), ("contacts", "jobtitle", 'Title & " at " & Account_ID'), ("deals", "dealname", 'UPPER(Deal_Name)')],
    [("contacts", "jobtitle", "Tittle"), ("contacts", "mobilephone", "Mobile &"), ("companies", "name", 'Account_Name & " (" & Billing_City & ")"')],
]
DEDUPE = [
    {"merge": [["C003", "C004"], ["C012", "C013"]], "separate": [["C063", "C064"]]},
    {"rules": {"jobtitle": "longest", "phone": "oldest", "lead_source": "main"}, "pick": {"C005": {"phone": "C005", "jobtitle": "C099"}, "C020": {"jobtitle": "C021"}}},
    {"merge": [["C003", "C041"], ["C020", "C022"]], "separate": [["C020", "C021"]]},
    {"merge": [["C037", "C010"]]},
]


def test_browser_engine_matches_python():
    ms = mappings()
    for m, js in zip(ms, browser(mappings=ms)["mappings"]):
        assert js["issues"] == plain(M.check_mapping(m))
        assert js["version"] == version(m)
        r = rehearse(m)
        py = plain(r)
        assert js["rehearsal"]["totals"] == py["totals"]
        assert js["rehearsal"]["duplicates"] == py["duplicates"]
        for o in py["objects"]:
            for a, b in zip(py["objects"][o], js["rehearsal"]["objects"][o]):
                assert a == b, (o, a, b)
        assert js["matches"] == plain(MT.match(r, EXPORT))


EDITS = [
    [{"do": "field", "obj": "contacts", "from": "Mobile", "to": "mobilephone", "was": "phone"}, {"do": "field", "obj": "contacts", "from": "Lead_Source", "to": "lead_source"},
     {"do": "value", "obj": "contacts", "to": "lead_source", "value": "Web Download", "option": "Website"}, {"do": "value", "obj": "contacts", "to": "lead_source", "value": "Chat", "option": "Nope"}],
    [{"do": "constant", "obj": "deals", "to": "pipeline", "value": "default"}, {"do": "fill", "obj": "deals", "to": "closedate", "value": "2026-12-31"},
     {"do": "fill", "obj": "deals", "to": "closedate", "value": "2026-02-31"}, {"do": "stage", "stage": "Closed Lost to Competition", "to": "closedlost"}, {"do": "stage", "stage": "x", "to": "closedlost"}],
    [{"do": "owner", "owner": "z1", "to": "102"}, {"do": "owner", "owner": "z1", "to": ""}, {"do": "owner", "owner": "z9", "to": "101"}],
    [{"do": "pair", "a": "C004", "b": "C003", "as": "merge"}, {"do": "pair", "a": "C063", "b": "C064", "as": "separate"}, {"do": "pair", "a": "C003", "b": "C004", "as": "separate"},
     {"do": "pair", "a": "C003", "b": "C003", "as": "merge"}, {"do": "rule", "to": "phone", "rule": "longest"}, {"do": "rule", "to": "phone", "rule": "best"},
     {"do": "pick", "main": "C005", "to": "phone", "from": "C076"}, {"do": "pick", "main": "C005", "to": "phone"}],
    [{"do": "field", "obj": "contacts", "from": "Mobile", "to": "mobilephone", "transform": "formula", "formula": "IF(EMPTY(Mobile), Phone, Mobile)", "was": "phone"}],
    [{"do": "remove", "obj": "deals", "to": "amount"}, {"do": "remove", "obj": "deals", "to": "amount"}, {"do": "field", "obj": "contacts", "from": "Title", "to": "jobtitle", "transform": "formula", "formula": "TRIM(Title)"},
     {"do": "field", "obj": "contacts", "from": "Title", "to": "jobtitle", "transform": "formula"}, {"do": "jump"}, {"do": "field", "obj": "contacts", "from": "Title", "to": "__proto__"}],
]


def test_browser_edits_match_python():
    for changes, js in zip(EDITS, browser(edits=EDITS)["edits"]):
        m, refused = copy.deepcopy(evals.SAMPLE), []
        for c in changes:
            try:
                ED.apply(m, c)
                refused.append(None)
            except ED.BadEdit as e:
                refused.append(str(e))
        assert js["refused"] == refused
        assert js["m"] == plain(m) and js["version"] == version(m)


NOW = 1_800_000_000.0
EVENTS = [dict(W.EVENTS[0], id="C021", changes={"Phone": "+31 10 000 0000"}, event_id="n1"), W.EVENTS[1],
          dict(W.EVENTS[0], id="C010", changes={"Title": "COO"}, event_id="n2", at="2026-12-04T08:00"), dict(W.EVENTS[0], id="C010", changes={"Title": "Older"}, event_id="n3", at="2026-12-01T08:00")]
STEPS = [
    ["load", "nina"], ["reconcile"], ["lineage", "contacts", "C005"], ["rollback", "nina", 1], ["rollback", "nina", 9], ["hubspotChanged", CU.HUB_EDITS], ["runDelta"],
    ["decideConflict", "contacts:C010:jobtitle", "source"], ["decideConflict", "contacts:C010:jobtitle", "source"], ["watch"],
    ["notify", EVENTS[0]], ["notify", EVENTS[1]], ["notify", EVENTS[2]], ["notify", EVENTS[3]],
    ["silent", W.SILENT[0]], ["silent", W.SILENT[1]], ["watch"], ["decideDrift", "nina", "companies:A012:phone", "sync"], ["decideDrift", "nina", "deals:D033", "sync"],
    ["decideDrift", "nina", "deals:D033", "archive"], ["lineage", "contacts", "C010"], ["lineage", "deals", "D033"],
    ["plan", 40, {"objects": ["companies"]}, "keep", False], ["plan", 40, {"objects": ["companies"]}, "undo", True], ["plan", 120, {"props": ["jobtitle", "phone"]}, "undo", False],
    ["plan", 100, {"owner": "102"}, "keep", True],
    ["restore", "omar", 170, {"records": ["C010", "D033", "D007", "A012"]}, "keep", False], ["watch"], ["restore", "omar", 10, {"objects": ["companies"]}, "keep", False],
    ["restore", "omar", 0, {}, "undo", True], ["load", "nina"], ["runDelta"], ["lineage", "contacts", "C300"],
]


def test_browser_load_cutover_and_rollback_match_the_service():
    """One migration, step by step, in both: every journal entry, plan and token must be the same."""
    m = mappings()[7]
    decisions = {"A030": "separate", "C031": "merge", "C051": "separate"}
    s = Service(Store(":memory:", clock=lambda: NOW), source_secret="whsec_t")
    s.mig.m = copy.deepcopy(m)
    s.sign_off("omar")
    for rec, a in decisions.items():
        s.decide_match("nina", rec, a)
    clock = [NOW]
    s.s.clock = s.jobs.s.clock = lambda: clock[0]

    def drain():
        for _ in range(20):
            clock[0] += 1000
            s.jobs.run_due()

    def step(what, *a):
        if what == "load":
            s.start_load(a[0], True)
        elif what == "reconcile":
            return {o: {k: v for k, v in r.items() if k != "kept_hubspot_fields"} for o, r in s.reconcile().items()}
        elif what == "lineage":
            return s.lineage("nina", *a)
        elif what == "rollback":
            s.rollback(*a)
        elif what == "hubspotChanged":
            s.hubspot_changed(*a)
        elif what == "runDelta":
            s.run_delta("nina")
        elif what == "decideConflict":
            s.decide_conflict("nina", *a)
        elif what == "watch":
            s._watch()
        elif what == "notify":
            body = json.dumps(a[0]).encode()
            s.source_webhook(body, WH.sign("whsec_t", clock[0], body))
        elif what == "silent":
            s.source_silent(a[0])
        elif what == "decideDrift":
            s.decide_drift(*a)
        elif what == "plan":
            return s.restore_preview("nina", *a)
        elif what == "restore":
            p = s.restore_preview(*a)
            s.restore(a[0], p["token"], *a[1:])
            return p

    outs = []
    for st in STEPS:
        try:
            outs.append(step(*st))
        except ValueError:
            outs.append("refused")
        drain()
    js = browser(scenario={"mapping": m, "decisions": decisions, "size": 20, "clock": NOW, "steps": STEPS})["scenario"]

    def core(e):
        e = {k: v for k, v in e.items() if k not in ("at", "found_at")}
        if e.get("cause") == "drift":
            e["ref"] = e["ref"].rsplit(":", 1)[0]
        return e

    py_events = s.s.events()
    assert len(js["events"]) == len(py_events)
    for a, b in zip(plain(py_events), js["events"]):
        assert core(a) == core(b)
    assert js["hub"] == plain(s.hub.objects)

    def scrub(x):
        if isinstance(x, dict):
            return {k: scrub(v) for k, v in core(x).items()}
        return [scrub(i) for i in x] if isinstance(x, list) else x

    for st, a, b in zip(STEPS, outs, js["out"]):
        if st[0] in ("plan", "restore", "lineage", "reconcile") or a == "refused" or b == "refused":
            assert scrub(plain(a)) == scrub(b), st
    assert {d["key"]: d["status"] for d in js["delta"]} == {d["key"]: d["_status"] for d in s.s.list("delta")}
    assert s._load_state() == js["state"] == "done"
