import copy

import pytest

from ferry import cutover as CU
from ferry import matching as MT
from ferry import sources as SRC
from ferry.data import EXPORT
from ferry.platform.auth import Forbidden
from ferry.rehearse import convert, rehearse
from ferry.service import Service, demo_run
from tests.test_ferry import fixed


@pytest.fixture(scope="module")
def svc():
    return demo_run()


@pytest.mark.parametrize("source", SRC.SOURCES)
def test_every_source_lands_the_same_hubspot_records(source):
    m = fixed()
    can = SRC.normalize(source, SRC.render(source))
    back = {str(v): k for k, v in SRC.ids(source).items()}
    differ = []
    for obj, key in SRC.KEY.items():
        for a, b in zip(EXPORT[key], can[key]):
            pa, _ = convert(obj, a, m)
            pb, _ = convert(obj, b, m)
            pb["zoho_id"] = back[str(pb["zoho_id"])]
            if "company_zoho_id" in pb:
                pb["company_zoho_id"] = back[str(pb["company_zoho_id"])]
            if pa != pb:
                differ.append((a["id"], sorted(k for k in set(pa) | set(pb) if pa.get(k) != pb.get(k))))
    if source == "salesforce":   # Salesforce caps Title at 128 characters before Ferry sees it (SRC.LOSSES)
        assert differ == [("C037", ["jobtitle"]), ("C074", ["jobtitle"])]
    else:
        assert differ == []


def test_pipedrive_won_lost_and_options_round_trip():
    nat = SRC.render("pipedrive")
    d = next(x for x in nat["deals"] if x["lost_reason"])
    assert d["status"] == "lost"
    can = SRC.normalize("pipedrive", nat)
    assert any(x["Stage"] == "Closed Lost to Competition" for x in can["Deals"])
    assert {x["Industry"] for x in can["Accounts"]} <= set(SRC.PD_OPTIONS["Industry"])


def test_matching_exact_and_likely():
    p = MT.match(rehearse(fixed()), EXPORT)
    by = {m["id"]: m for o in p["matches"].values() for m in o}
    assert by["A003"]["action"] == "update" and by["A011"]["action"] == "update"       # domain, www. and case ignored
    assert by["C005"]["action"] == "update"                                            # email, case ignored
    assert by["A030"]["action"] == "review" and by["C031"]["action"] == "review" and by["C051"]["action"] == "review"
    assert p["untouched"] == {"companies": ["9104"], "contacts": ["5205"]}


def test_load_needs_sign_off_and_decided_matches():
    s = Service()
    with pytest.raises(ValueError, match="sign-off"):
        s.start_load("nina", True)
    with pytest.raises(Forbidden):
        s.start_load("omar", True)


def test_demo_run_end_to_end(svc):
    sn = svc.snapshot()
    rc = sn["reconcile"]
    assert rc["contacts"]["missing"] == ["C037"]                    # rejected by HubSpot after a clean rehearsal
    assert rc["companies"]["updated_existing"] == 2 and rc["contacts"]["updated_existing"] == 3
    assert rc["contacts"]["kept_hubspot_fields"] == 3                # lifecycle stage, lead status, an email kept
    assert sum(1 for b in sn["batches"]) == 9
    jobs = {j["id"]: j for j in sn["jobs"]}
    assert any(j["kind"] == "load.batch" and j["attempts"] == 2 for j in jobs.values())     # rate limit, same key
    assert any(j["kind"] == "source.extract" and j["attempts"] == 2 for j in jobs.values())
    assert sum(1 for j in jobs.values() if j["kind"] == "source.extract") == 1            # asked twice, queued once
    assert sn["audit_ok"]["ok"]


def test_existing_hubspot_fields_survive_the_merge(svc):
    c005 = svc.hub.objects["contacts"]["C005"]
    assert c005["lifecyclestage"] == "marketingqualifiedlead" and c005["email"] == "zoe.silva@fairwaysupply03.example"
    assert svc.hub.objects["contacts"]["C031"]["email"] == "zoe.rossi@mail.example"      # the source had none
    assert "9103" in svc.hub.existing["companies"]                                          # decided: separate


def test_rollback_refused_while_later_batches_link(svc):
    actions = [(a["actor"], a["action"]) for a in svc.audit.entries(limit=300)]
    assert ("nina", "rollback.refused") in actions and ("sara", "denied") in actions


def test_cutover(svc):
    d = {x["key"]: x for x in svc.snapshot()["delta"]}
    assert d["contacts:C010:jobtitle"]["_status"] == "kept hubspot"
    assert svc.hub.objects["contacts"]["C010"]["jobtitle"] == "Head of Operations"
    assert d["deals:D021:amount"]["_status"] == "kept" and svc.hub.objects["deals"]["D021"]["amount"] == 31000.0
    assert svc.hub.objects["deals"]["D007"]["dealstage"] == "closedwon"
    assert "C300" in svc.hub.objects["contacts"]
    assert d["back:5301"]["_status"] == "written back" and d["back:5302"]["_status"] == "refused"
    assert any(j["kind"] == "writeback.record" and j["status"] == "dropped" for j in svc.jobs.list())


def test_write_back_runs_the_mapping_backwards():
    rec, problems = CU.to_source("contacts", {"email": "a@b.example", "firstname": "A", "lastname": "B", "lead_source": "Referral", "hubspot_owner_id": "102"}, fixed())
    assert rec == {"Email": "a@b.example", "First_Name": "A", "Last_Name": "B", "Lead_Source": "Referral", "Owner": "z2"} and problems == []


def test_roles_and_settings(svc):
    with pytest.raises(Forbidden):
        svc.update_setting("omar", "source", "salesforce")
    with pytest.raises(ValueError):
        svc.update_setting("lin", "source", "dynamics")
    assert svc.s.setting("batch_size") == 50


def test_demo_run_is_deterministic():
    a, b = demo_run().snapshot(), demo_run().snapshot()
    strip = lambda s: {k: v for k, v in s.items() if k not in ("integrations",)}  # noqa: E731
    assert strip(a) == strip(b)
