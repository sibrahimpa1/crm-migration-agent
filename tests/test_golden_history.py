"""Duplicates folded into one record with every value accounted for, any mapping change through one
door, where a value came from, and putting part of HubSpot back to an earlier moment."""
import copy

import pytest

from ferry import cutover as CU
from ferry import dedupe as DD
from ferry import history as HI
from ferry import matching as MT
from ferry import sources as SRC
from ferry.data import EXPORT
from ferry.migration import version
from ferry.platform.auth import Forbidden
from ferry.rehearse import rehearse
from ferry.service import Service
from ferry.platform.store import Store
from tests.test_ferry import fixed
from tests.test_reliability import Clock, loaded, notify, run
from tests.test_round2 import H, api, ready  # noqa: F401 - api is a fixture


def rows(m, export=None):
    return {r["id"]: r for r in rehearse(m, export)["objects"]["contacts"]}


# ---------------------------------------------------------------- duplicates
def test_a_merge_keeps_what_only_the_second_record_had():
    r = rows(fixed())
    assert EXPORT["Contacts"][17]["Mobile"] == "" and r["C018"]["props"]["mobilephone"] == "+31 6 55120934"      # only C077 had one
    assert r["C005"]["props"]["jobtitle"] == "Head of Purchasing" and r["C005"]["golden"]["jobtitle"]["from"] == "C076"       # newer
    assert r["C077"]["merged_into"] == "C018" and r["C005"]["props"]["zoho_id"] == "C005"


def test_rules_and_picks_choose_the_value():
    m = fixed()
    m["dedupe"] = {"rules": {"jobtitle": "oldest"}, "pick": {"C005": {"phone": "C005"}}}
    g = rows(m)["C005"]["golden"]
    assert (g["jobtitle"]["from"], g["jobtitle"]["rule"]) == ("C005", "oldest")
    assert (g["phone"]["from"], g["phone"]["rule"]) == ("C005", "picked")
    m["dedupe"] = {"pick": {"C018": {"mobilephone": "C018"}}}                       # an empty value can't win
    assert rows(m)["C018"]["golden"]["mobilephone"]["from"] == "C077"


def test_look_alikes_wait_for_a_person():
    groups = {g["main"]: g for g in rehearse(fixed())["duplicates"]}
    assert {k for k, g in groups.items() if g["state"] == "open"} == {"C003", "C012", "C063"}
    assert "merged_into" not in rows(fixed())["C064"]
    m = fixed()
    m["dedupe"] = {"merge": [["C003", "C004"]], "separate": [["C063", "C064"]]}
    groups = {g["main"]: g["state"] for g in rehearse(m)["duplicates"]}
    assert groups["C003"] == groups["C063"] == "decided" and rows(m)["C004"]["merged_into"] == "C003"


def test_colleagues_on_one_switchboard_number_are_not_look_alikes():
    m = fixed()
    before = [g["members"] for g in rehearse(m)["duplicates"]]
    row = next(r for r in m["fields"]["contacts"] if r["to"] == "mobilephone")
    row.update(transform="formula", formula="IF(EMPTY(Mobile), Phone, Mobile)")       # the office line, where there is no mobile
    assert [g["members"] for g in rehearse(m)["duplicates"]] == before
    a = {"firstname": "Ann", "lastname": "Lee", "mobilephone": "+31 1", "company_zoho_id": "A1"}
    b = dict(a, firstname="Bo", lastname="Kim")
    assert DD.evidence(a, b)[0] >= DD.LIKELY and DD.evidence(dict(a, phone="+31 1"), dict(b, phone="+31 1"))[0] < DD.LIKELY


def test_a_pair_kept_apart_but_joined_through_a_third_stops_the_sign_off():
    s = ready()
    s.change_mapping("nina", {"do": "pair", "a": "C020", "b": "C022", "as": "merge"})
    s.change_mapping("nina", {"do": "pair", "a": "C021", "b": "C022", "as": "separate"})
    assert DD.problems(s.duplicates("nina")["groups"])
    with pytest.raises(ValueError, match="kept separate"):
        s.sign_off("omar")


def test_a_failing_duplicate_does_not_fail_twice():
    m = fixed()
    m["dedupe"] = {"merge": [["C037", "C041"]]}
    r = rows(m)
    assert r["C041"]["merged_into"] == "C037" and r["C041"]["status"] != "error"


@pytest.mark.parametrize("source", ["salesforce", "pipedrive"])
def test_every_source_gives_the_same_golden_records(source):
    ids = {str(v): k for k, v in SRC.ids(source).items()}
    a, b = rows(fixed()), rows(fixed(), SRC.normalize(source, SRC.render(source)))
    mine = {k: {p: n["from"] for p, n in r["golden"].items()} for k, r in a.items() if r.get("golden")}
    assert mine and mine == {ids[str(k)]: {p: ids[str(n["from"])] for p, n in r["golden"].items()} for k, r in b.items() if r.get("golden")}


# ---------------------------------------------------------------- changing the mapping
def test_a_change_is_checked_audited_and_survives_a_restart(tmp_path):
    db = str(tmp_path / "f.db")
    s = ready(db)
    s.sign_off("omar")
    r = s.change_mapping("nina", {"do": "field", "obj": "contacts", "from": "Mobile", "to": "mobilephone", "transform": "formula", "formula": 'E164(Mobile)'})
    assert r["sign_off_withdrawn"] and s.mig.approval is None
    assert s.audit.entries(limit=1)[0]["action"] == "mapping.edit"
    again = Service(Store(db))
    assert version(again.mig.m) == r["version"] == version(s.mig.m)


def test_two_people_cannot_overwrite_each_other():
    s = ready()
    seen = version(s.mig.m)
    s.change_mapping("nina", {"do": "fill", "obj": "deals", "to": "closedate", "value": "2027-01-31"}, seen)
    with pytest.raises(ValueError, match="changed since you opened it"):
        s.change_mapping("nina", {"do": "remove", "obj": "deals", "to": "amount"}, seen)


@pytest.mark.parametrize("change", [None, [], {}, {"do": "field"}, {"do": "field", "obj": ["contacts"], "from": "Mobile", "to": "phone"},
                                    {"do": "field", "obj": "contacts", "from": "Mobile", "to": "zoho_id"}, {"do": "pick", "main": "C999", "to": "phone"},
                                    {"do": "field", "obj": "contacts", "from": "Mobile", "to": "phone", "transform": "formula", "formula": 5}])
def test_a_change_that_names_nothing_real_is_refused(change):
    s = ready()
    before = copy.deepcopy(s.mig.m)
    with pytest.raises(ValueError):
        s.change_mapping("nina", change)
    assert s.mig.m == before
    with pytest.raises(Forbidden):
        s.change_mapping("sara", change)


def test_a_formula_reaches_hubspot_and_the_delta_follows_the_fields_it_reads():
    c = Clock()
    s = ready(clock=c)
    s.change_mapping("nina", {"do": "field", "obj": "contacts", "from": "Title", "to": "jobtitle", "transform": "formula", "formula": 'UPPER(Title) & " / " & Lead_Source'})
    s.sign_off("omar")
    s.start_load("nina", True)
    run(s, c)
    assert s.hub.objects["contacts"]["C010"]["jobtitle"].isupper() is False and " / " in s.hub.objects["contacts"]["C010"]["jobtitle"]
    assert CU.targets(s.mig.m, "contacts", "Lead_Source") == ["jobtitle", "lead_source"]
    notify(s, c, id="C022", changes={"Lead_Source": "Referral"})
    run(s, c)
    now = s.hub.objects["contacts"]["C022"]
    assert now["jobtitle"].endswith(" / Referral") and now["lead_source"] == "Referral"


def test_a_change_to_a_merged_record_reaches_the_record_it_became():
    s, c = loaded()
    notify(s, c, id="C021", changes={"Title": "Chief Buyer"}, at="2026-12-05T09:00")
    run(s, c)
    assert s.hub.objects["contacts"]["C020"]["jobtitle"] == "Chief Buyer" and "C021" not in s.hub.objects["contacts"]


# ---------------------------------------------------------------- lineage
def test_lineage_names_the_field_the_cleanup_the_merge_and_every_write():
    c = Clock()
    s = ready(clock=c)
    s.cleanup_apply("nina", s.cleanup_preview("nina", ["phone_e164"])["token"], ["phone_e164"])
    s.sign_off("omar")
    s.start_load("nina", True)
    run(s, c)
    s.hubspot_changed([{"obj": "contacts", "id": "C005", "prop": "phone", "value": "+31 1", "at": "2026-12-02T10:00", "by": "ben.osei"}])
    p = {x["prop"]: x for x in s.lineage("sara", "contacts", "C005")["props"]}
    assert p["phone"]["origin"] == [{"record": "C076", "field": "Phone", "raw": "+31 10 115 9660", "cleaned": [{"version": 1, "rule": "phone_e164", "value": "+31101159660"}]}]
    assert [w["cause"] for w in p["phone"]["writes"]] == ["load", "hubspot"] and p["phone"]["value"] == "+31 1" and p["phone"]["expected"] == "+31101159660"
    assert p["lifecyclestage"]["origin"] == [] and p["lifecyclestage"]["writes"][0]["cause"] == "match"          # HubSpot had it before
    with pytest.raises(KeyError):
        s.lineage("nina", "contacts", "C999")


# ---------------------------------------------------------------- going back
def test_state_at_any_moment_equals_what_hubspot_held():
    s, c = loaded()
    held = copy.deepcopy(s.hub.objects)
    at = s.s.events()[-1]["seq"]
    s.hubspot_changed(CU.HUB_EDITS)
    s.run_delta("nina")
    run(s, c)
    assert HI.state(s.s.events(), at) == held and HI.state(s.s.events()) == s.hub.objects


def cut_over():
    s, c = loaded()
    at = s.s.events()[-1]["seq"]
    s.hubspot_changed(CU.HUB_EDITS)
    s.run_delta("nina")
    run(s, c)
    return s, c, at


def test_part_of_hubspot_goes_back_and_peoples_edits_stay():
    s, c, at = cut_over()
    before = copy.deepcopy(s.hub.objects)
    p = s.restore_preview("omar", at, {"objects": ["deals"]})
    assert {(a["id"], a["do"]) for a in p["actions"]} == {("D007", "restore")}
    assert [(k["id"], k["prop"], k["by"]) for k in p["kept"]] == [("D021", "amount", "ben.osei")]
    s.restore("omar", p["token"], at, {"objects": ["deals"]})
    assert s.hub.objects["deals"]["D021"]["amount"] == 31000.0 and s.hub.objects["deals"]["D007"] != before["deals"]["D007"]
    assert s.hub.objects["contacts"] == before["contacts"] and s.hub.objects["companies"] == before["companies"]
    back = s.restore_preview("omar", p["last"], {"objects": ["deals"]})                # and the undo is the same tool
    s.restore("omar", back["token"], p["last"], {"objects": ["deals"]})
    assert s.hub.objects == before


def test_a_stale_preview_is_refused():
    s, c, at = cut_over()
    p = s.restore_preview("omar", at)
    s.hubspot_changed([{"obj": "deals", "id": "D001", "prop": "amount", "value": 1.0, "at": "2026-12-05T10:00", "by": "ben.osei"}])
    before = copy.deepcopy(s.hub.objects)
    with pytest.raises(ValueError, match="changed since this preview"):
        s.restore("omar", p["token"], at)
    assert s.hub.objects == before and s.audit.entries(limit=1)[0]["action"] == "restore.refused"
    with pytest.raises(Forbidden):
        s.restore("sara", p["token"], at)


def test_links_are_never_left_pointing_at_nothing():
    s, c = loaded()
    p = s.restore_preview("omar", 0, {"objects": ["companies"]})
    assert p["broken"]
    with pytest.raises(ValueError, match="archived company"):
        s.restore("omar", p["token"], 0, {"objects": ["companies"]})
    p = s.restore_preview("omar", 0, {"objects": ["companies"]}, linked=True)
    assert not p["broken"]
    s.restore("omar", p["token"], 0, {"objects": ["companies"]}, linked=True)
    left = {x["company_zoho_id"] for o in ("contacts", "deals") for x in s.hub.objects[o].values() if x.get("company_zoho_id")}
    assert left <= set(s.hub.objects["companies"])


def test_records_hubspot_had_before_come_back_as_they_were_and_are_never_archived():
    s, c = loaded()
    p = s.restore_preview("omar", 0)
    s.restore("omar", p["token"], 0)
    had = {x["hs_id"]: x["props"] for o in MT.EXISTING.values() for x in o}
    for obj, ids in s.hub.stamped.items():
        for zid, hs in ids.items():
            assert s.hub.objects[obj][zid] == dict(had[hs], zoho_id=zid)
    assert sum(len(o) for o in s.hub.objects.values()) == sum(len(x) for x in s.hub.stamped.values())


def test_after_taking_everything_back_a_new_load_and_delta_start_clean(tmp_path):
    db = str(tmp_path / "f.db")
    c = Clock()
    s = ready(db, clock=c)
    s.start_load("nina", True)
    run(s, c)
    s.hubspot_changed(CU.HUB_EDITS)
    s.run_delta("nina")
    run(s, c)
    s.decide_conflict("nina", "contacts:C010:jobtitle", "source")
    run(s, c)
    p = s.restore_preview("omar", 0, people="undo")
    s.restore("omar", p["token"], 0, people="undo")
    s.start_load("nina", True)
    run(s, c)
    s.run_delta("nina")
    run(s, c)
    assert "C300" in s.hub.objects["contacts"]                                         # the new source contact is carried again
    assert s.s.get("delta", "contacts:C010:jobtitle")["_status"] == "needs a decision"
    s.decide_conflict("nina", "contacts:C010:jobtitle", "hubspot")
    run(s, c)
    assert Service(Store(db)).hub.objects == s.hub.objects                             # and the journal holds all of it


def test_what_was_taken_back_on_purpose_is_not_drift():
    s, c, at = cut_over()
    s.run_watch("nina")
    run(s, c)
    p = s.restore_preview("omar", at, {"records": ["D007"]})
    s.restore("omar", p["token"], at, {"records": ["D007"]})
    s._watch()
    assert not s.s.list("drift", status="open")


@pytest.mark.parametrize("to,scope,people", [("1", None, "keep"), (-1, None, "keep"), (1, {"objects": ["x"]}, "keep"), (1, {"objects": "deals"}, "keep"), (1, {"owner": "9"}, "keep"),
                                             (1, {"where": 1}, "keep"), (1, None, "maybe"), (True, None, "keep")])
def test_a_scope_that_means_nothing_is_refused(to, scope, people):
    with pytest.raises(ValueError):
        ready().restore_preview("omar", to, scope, people)


# ---------------------------------------------------------------- API
def test_api_formula_change_duplicates_lineage_history(api):  # noqa: F811
    c, svc, keys, _ = api
    try_ = c.post("/api/formulas/try", json={"obj": "contacts", "to": "jobtitle", "formula": "UPPER(Title)"}, headers=H(keys["sara"]))
    assert try_.status_code == 200 and try_.json()["totals"]["ok"] > 70
    bad = c.post("/api/formulas/try", json={"obj": "contacts", "to": "jobtitle", "formula": "UPPER(Tittle)"}, headers=H(keys["sara"])).json()
    assert bad["error"].endswith("Did you mean Title?") and bad["at"] == 6
    assert c.post("/api/formulas/try", json={"obj": [], "to": {}, "formula": 1}, headers=H(keys["nina"])).status_code in (400, 409, 422)
    v = c.get("/api/mapping", headers=H(keys["sara"])).json()["version"]
    ch = {"version": v, "change": {"do": "pair", "a": "C003", "b": "C004", "as": "merge"}}
    assert c.patch("/api/mapping", json=ch, headers=H(keys["sara"])).status_code == 403
    assert c.patch("/api/mapping", json=ch, headers=H(keys["nina"])).status_code == 200
    assert c.patch("/api/mapping", json=ch, headers=H(keys["nina"])).status_code == 409          # that version is gone
    assert next(g for g in c.get("/api/duplicates", headers=H(keys["sara"])).json()["groups"] if g["main"] == "C003")["merged"] == [["C003", "C004"]]
    assert c.get("/api/records/contacts/C005", headers=H(keys["sara"])).json()["exists"] is False
    assert c.get("/api/records/contacts/C999", headers=H(keys["sara"])).status_code == 404
    p = c.post("/api/history/preview", json={"to": 0}, headers=H(keys["sara"])).json()
    assert p["actions"] == [] and c.get("/api/history", headers=H(keys["sara"])).json() == []
    assert c.post("/api/history/restore", json={"to": 0, "token": p["token"]}, headers=H(keys["sara"])).status_code == 403
