"""Mistakes found by using Ferry as an impatient, unlucky or hostile person would, and what must hold instead;
the ones about web/*.js run the page's own code through tests/parity.js."""
import copy

import pytest

from ferry import cleanup as CL
from ferry import dedupe as DD
from ferry import matching as MT
from ferry import watch as W
from ferry.data import EXPORT
from ferry.platform import webhooks as WH
from ferry.rehearse import rehearse
from ferry.service import Service
from ferry.platform.store import Store
from tests.test_ferry import fixed
from tests.test_parity import browser, plain
from tests.test_reliability import Clock, loaded, notify, run
from tests.test_round2 import H, api, ready  # noqa: F401 - api is a fixture


def with_export(s, change):
    """The service on an export somebody changed."""
    ex = copy.deepcopy(EXPORT)
    change({(o, r["id"]): r for o in ex for r in ex[o]})
    s.export = lambda: ex
    s.mig.export = s.export
    return ex


# ---------------------------------------------------------------- records HubSpot already has
def same_website(by):
    by[("Accounts", "A004")]["Website"] = by[("Accounts", "A003")]["Website"]


def test_two_companies_with_one_website_do_not_stop_the_load():
    c = Clock()
    s = ready(clock=c)
    with_export(s, same_website)
    s.start_load("nina", True)
    run(s, c)
    assert s.s.get("runs", "load")["_status"] == "done"
    assert set(s.hub.stamped["companies"]) >= {"A003"} and "A004" not in s.hub.stamped["companies"]
    assert {"A003", "A004"} <= set(s.hub.objects["companies"])


def test_an_exact_match_is_not_taken_by_a_look_alike_before_it():
    ex = copy.deepcopy(EXPORT)
    by = {r["id"]: r for r in ex["Accounts"]}
    by["A001"].update(Account_Name="Summit Works", Billing_City="Hamburg")
    by["A002"].update(Website="https://summit-works.example")
    got = {m["id"]: m for m in MT.match(rehearse(fixed(), ex), ex)["matches"]["companies"]}
    assert got["A002"]["action"] == "update" and got["A002"]["hs_id"] == "9103"
    assert got.get("A001", {}).get("hs_id") != "9103"


@pytest.mark.parametrize("a,b,same", [("東京機械", "大阪商事", False), ("Алфа Трейд", "Бета Трейд", False), ("Müller Bau GmbH", "MÜLLER Bau", True),
                                      ("2024", "3M", False), ("Đurić Alati", "Uric Alati", False), ("東京機械", "東京機械", True)])
def test_company_names_in_any_alphabet(a, b, same):
    assert (bool(MT.name_key(a)) and MT.name_key(a) == MT.name_key(b)) is same


def test_companies_in_another_alphabet_are_not_all_the_same_company():
    ex = copy.deepcopy(EXPORT)
    row = ex["Accounts"][0]
    row.update(Account_Name="東京機械", Billing_City="Tokyo")
    there = {"companies": [{"hs_id": "1", "props": {"name": "大阪商事", "domain": "osaka.example", "city": "Tokyo"}}], "contacts": []}
    assert MT.match(rehearse(fixed(), ex), ex, there)["matches"]["companies"] == []


def test_the_same_person_is_seen_in_any_alphabet():
    a = {"firstname": "Иван", "lastname": "Петров", "company_zoho_id": "A001"}
    assert DD.evidence(a, dict(a))[0] == 80
    assert DD.evidence(a, dict(a, lastname="Сидоров"))[0] == 30
    assert DD.evidence(dict(a, lastname="Müller"), dict(a, lastname="MULLER"))[0] == 80


# ---------------------------------------------------------------- what the source says after the load
@pytest.mark.parametrize("evt,prop", [({"obj": "deals", "id": "D007", "changes": {"Amount": "about 12k"}}, "amount"), ({"obj": "deals", "id": "D007", "changes": {"Closing_Date": "31/02/2026"}}, "closedate"),
                                      ({"obj": "deals", "id": "D008", "changes": {"Stage": "On hold"}}, "dealstage"), ({"obj": "contacts", "id": "C033", "changes": {"Last_Name": ""}}, "lastname"),
                                      ({"obj": "contacts", "id": "C033", "changes": {"Email": "zoe at home"}}, "email")])
def test_a_change_that_cannot_be_read_does_not_erase_the_value(evt, prop):
    s, c = loaded()
    was = s.hub.objects[evt["obj"]][evt["id"]][prop]
    notify(s, c, **evt)
    run(s, c)
    assert s.hub.objects[evt["obj"]][evt["id"]][prop] == was
    edit = s.s.list("source_edits")[0]
    assert edit["_status"] == "refused" and prop in edit["refused"]
    assert [j["kind"] for j in s.jobs.list("dead")] == ["source.change"]              # an admin sees it


def test_a_value_cleared_in_the_source_is_cleared():
    s, c = loaded()
    notify(s, c, id="C033", changes={"Title": ""})
    run(s, c)
    assert "jobtitle" not in s.hub.objects["contacts"]["C033"]


def test_the_watch_sees_a_value_cleared_without_a_notification():
    s, c = loaded()
    s.run_watch("nina")
    run(s, c)
    s.source_silent({"kind": "change", "obj": "contacts", "id": "C033", "field": "Title", "value": "", "at": "2026-12-02T11:40", "by": "carla.diaz"})
    c.t += 3600
    s.run_watch("nina")
    run(s, c)
    d = s.s.get("drift", "contacts:C033:jobtitle")
    assert d["source"] is None and d["hubspot"]
    s.decide_drift("nina", "contacts:C033:jobtitle", "sync")
    assert "jobtitle" not in s.hub.objects["contacts"]["C033"]


def test_a_notification_from_before_the_export_changes_nothing():
    s, c = loaded()
    was = s.hub.objects["contacts"]["C020"]["jobtitle"]
    notify(s, c, at="2026-11-28T10:00", changes={"Title": "Trainee"})
    run(s, c)
    assert s.hub.objects["contacts"]["C020"]["jobtitle"] == was
    s.run_watch("nina")
    run(s, c)
    assert "contacts:C020:jobtitle" not in s.s.setting("watch_baseline")


def test_the_delta_asks_before_it_writes_over_an_edit_in_hubspot():
    s, c = loaded()
    s.hubspot_changed([{"obj": "deals", "id": "D007", "prop": "dealstage", "value": "closedlost", "at": "2026-12-02T17:00", "by": "ben.osei"}])
    s.run_delta("nina")
    run(s, c)
    assert s.hub.objects["deals"]["D007"]["dealstage"] == "closedlost"
    assert s.s.get("delta", "deals:D007:dealstage")["_status"] == "needs a decision"


def test_two_edits_in_one_minute_survive_a_restart(tmp_path):
    p = str(tmp_path / "f.db")
    s, c = loaded(p)
    e = {"obj": "deals", "id": "D021", "prop": "amount", "at": "2026-12-03T09:10", "by": "ben.osei"}
    s.hubspot_changed([dict(e, value=31000.0), dict(e, value=30500.0)])
    s.hubspot_changed([dict(e, value=30500.0)])                                       # the same history read twice
    assert Service(Store(p, clock=c)).hub.objects["deals"]["D021"]["amount"] == 30500.0
    assert len(s.s.events("deals", "D021", cause="hubspot")) == 2


def test_an_edit_made_in_hubspot_is_not_called_a_missed_change():
    s, c = loaded()
    s.run_watch("nina")
    run(s, c)
    e = {"obj": "deals", "id": "D040", "prop": "amount", "value": 1.0, "at": "2026-12-03T10:00", "by": "ben.osei"}
    s.hubspot_changed([e])
    s.run_watch("nina")
    run(s, c)
    assert s.s.list("drift") == []
    s.source_silent({"kind": "change", "obj": "deals", "id": "D040", "field": "Amount", "value": "777.00", "at": "2026-12-03T11:40", "by": "carla.diaz"})
    s.run_watch("nina")
    run(s, c)
    assert [d["key"] for d in s.s.list("drift")] == ["deals:D040:amount"]                 # now both sides moved


# ---------------------------------------------------------------- work that never ran, or never ended
def test_a_rehearsal_after_a_cleanup_is_a_new_rehearsal():
    c = Clock()
    s = Service(Store(clock=c))
    s.rehearse("nina")
    s.match("nina")
    run(s, c, 1)
    first = s.snapshot()["rehearsal"]["totals"]
    s.cleanup_apply("nina", s.cleanup_preview("nina")["token"])
    assert s.rehearse("nina")["duplicate"] is False and s.match("nina")["duplicate"] is False
    assert s.rehearse("nina")["duplicate"] is True                                    # a double click is still one
    run(s, c, 1)
    now = s.snapshot()["rehearsal"]["totals"]
    assert now == rehearse(s.mig.m, s.export())["totals"] != first


def test_a_rehearsal_follows_the_mapping_back_to_an_earlier_version():
    c = Clock()
    s = Service(Store(clock=c))
    for option in ("OTHER", None):
        s.rehearse("nina")
        run(s, c, 1)
        s.change_mapping("nina", {"do": "value", "obj": "companies", "to": "industry", "value": "Facilities", "option": option})
    s.rehearse("nina")
    run(s, c, 1)
    assert s.snapshot()["rehearsal"]["version"] == s.snapshot()["version"]


def test_a_comparison_can_be_repeated_when_something_changed():
    s, c = loaded()
    assert s.run_watch("nina")["duplicate"] is False
    assert s.run_watch("nina")["duplicate"] is True
    s.jobs.run_due()
    s.hubspot_changed([{"obj": "companies", "id": "A012", "prop": "phone", "value": "+31100000000", "at": "2026-12-03T10:00", "by": "ben.osei"}])
    assert s.run_watch("nina")["duplicate"] is False                                  # "Run the watch again" can be done now, not in an hour


def test_a_batch_rolled_back_in_a_paused_load_leaves_a_way_out():
    c = Clock()
    s = ready(clock=c)
    s.start_load("nina", True)
    s.jobs.run_due(limit=2)
    with pytest.raises(ValueError, match="Pause"):
        s.rollback("nina", 2)
    s.pause_load("nina")
    s.rollback("nina", 2)
    with pytest.raises(ValueError, match="rolled back"):
        s.resume_load("nina")
    s.rollback("nina", 1)
    s.change_mapping("nina", {"do": "value", "obj": "companies", "to": "industry", "value": "Facilities", "option": "RETAIL"})
    s.sign_off("omar")
    s.start_load("nina", True)
    run(s, c)
    assert s.s.get("runs", "load")["_status"] == "done" and s.reconcile()["companies"]["missing"] == []


def test_a_record_merged_into_one_that_fails_is_listed_too():
    m = fixed()
    m["dedupe"] = {"merge": [["C041", "C042"]]}
    ex = copy.deepcopy(EXPORT)
    ex["Contacts"][41]["Last_Name"] = ""
    r = rehearse(m, ex)
    row = {x["id"]: x for x in r["objects"]["contacts"]}
    assert row["C042"]["merged_into"] == "C041" and row["C041"]["status"] == row["C042"]["status"] == "error"


# ---------------------------------------------------------------- hostile or careless requests
def test_a_signature_in_another_alphabet_is_refused_not_crashed():
    with pytest.raises(WH.BadSignature):
        WH.verify("t=1800000000,v1=é", b"{}", "whsec_t", 1_800_000_000)


def test_a_misspelt_cleanup_rule_does_not_mean_all_of_them():
    s = Service(Store())
    for rules in (["emial_case"], "phone_e164", [["email_case"]], 5):
        with pytest.raises(ValueError, match="rule"):
            s.cleanup_preview("nina", rules)


def test_a_cleanup_never_leaves_a_worse_value():
    assert CL._fix("email_double_at", "Email", {"Email": "a@@@b.example"}) is None
    assert CL._fix("email_double_at", "Email", {"Email": "a@@b@c.example"}) is None
    assert CL.e164("+0 10 620 4111") is None and CL.e164("+31 10 ６20 4111") is None


def test_api_acknowledging_needs_a_real_yes(api):  # noqa: F811
    c, svc, keys, _ = api
    seen = []
    svc.start_load = lambda who, ack: seen.append(ack)
    for v in ("false", "no", 0, True):
        c.post("/api/load", json={"acknowledge_errors": v}, headers=H(keys["nina"]))
    assert seen == [False, False, False, True]


# ---------------------------------------------------------------- the page does the same
def test_the_page_agrees_on_all_of_it():
    """The page's copy, on an export with the odd records and on the odd steps."""
    ex = copy.deepcopy(EXPORT)
    by = {(o, r["id"]): r for o in ex for r in ex[o]}
    same_website(by)
    by[("Accounts", "A001")].update(Account_Name="東京機械", Billing_City="Hamburg")
    by[("Contacts", "C042")]["Last_Name"] = ""
    by[("Contacts", "C060")].update(First_Name="Иван", Last_Name="Петров")
    by[("Contacts", "C061")].update(First_Name="Иван", Last_Name="ПЕТРОВ", Account_ID=by[("Contacts", "C060")]["Account_ID"], Mobile="")
    m = fixed()
    m["dedupe"] = {"merge": [["C041", "C042"]]}
    js = browser(mappings=[m], export=ex)["mappings"][0]
    r = rehearse(m, ex)
    assert js["rehearsal"]["duplicates"] == plain(r["duplicates"]) and js["rehearsal"]["totals"] == r["totals"]
    assert js["matches"] == plain(MT.match(r, ex))
    evts = [dict(W.EVENTS[0], event_id=str(i), obj=o, id=z, changes=ch, at=at) for i, (o, z, ch, at) in enumerate([
        ("deals", "D007", {"Amount": "about 12k"}, "2026-12-04T09:00"), ("contacts", "C034", {"Last_Name": "", "Title": "CTO"}, "2026-12-04T09:01"),
        ("contacts", "C021", {"Title": "Trainee"}, "2026-11-20T09:01")])]
    edit = {"obj": "deals", "id": "D007", "prop": "dealstage", "value": "closedlost", "at": "2026-12-02T17:00", "by": "ben.osei"}
    twice = dict(edit, id="D021", prop="amount")
    steps = [["load", "nina"], ["hubspotChanged", [edit, dict(twice, value=5.0), dict(twice, value=6.0)]], ["runDelta"], ["watch"], *[["notify", e] for e in evts],
             ["silent", {"kind": "change", "obj": "contacts", "id": "C033", "field": "Title", "value": "", "at": "2026-12-04T09:00", "by": "x.y"}], ["watch"]]
    js = browser(scenario={"mapping": evals_fixed(), "decisions": {"A030": "separate", "C031": "merge", "C051": "separate"}, "size": 20, "clock": 1.8e9, "steps": steps})["scenario"]
    d7, c20 = js["hub"]["deals"]["D007"], js["hub"]["contacts"]["C034"]
    assert d7["dealstage"] == "closedlost" and d7["amount"] and c20["lastname"] and c20["jobtitle"] == "CTO"
    assert js["hub"]["deals"]["D021"]["amount"] == 6.0 and js["events"][-3]["changes"] is not None
    assert {d["key"]: d["status"] for d in js["delta"]}["deals:D007:dealstage"] == "needs a decision"
    assert [d["key"] for d in js["drifts"]] == ["contacts:C033:jobtitle", "contacts:C034:lastname"]      # the refused change stays in sight
    out = browser(scenario={"mapping": evals_fixed(), "decisions": {"A030": "separate", "C031": "merge", "C051": "separate"}, "size": 20, "clock": 1.8e9,
                            "steps": [["begin", 2], ["rollback", "nina", 2], ["pause"], ["rollback", "nina", 2], ["resume"], ["rollback", "nina", 1], ["load", "nina"], ["reconcile"]]})["scenario"]
    assert [x == "refused" for x in out["out"]] == [False, True, False, False, True, False, False, False]
    assert out["state"] == "done" and out["out"][-1]["companies"]["missing"] == []


def evals_fixed():
    m = fixed()
    m["owners"].update({"z4": "104", "z5": "105"})
    m["approved_owners"] = {"z4": "104", "z5": "105"}
    return m

