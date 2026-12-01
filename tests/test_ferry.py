import copy
import json
from pathlib import Path

import pytest

from ferry import evals, fixes, mapping as M
from ferry.migration import Migration, MigrationError, MockHubSpot, version
from ferry.rehearse import convert, rehearse

REC = evals.RECORDED


def fixed():
    m = copy.deepcopy(REC)
    for _, fn in fixes.ALL:
        fn(m)
    m["owners"].update({"z4": "104", "z5": "105"})
    m["approved_owners"] = {"z4": "104", "z5": "105"}
    return m


@pytest.mark.parametrize("raw,want", [("€1.234.567,50", 1234567.5), ("12000.00", 12000.0), ("€45.000,00", 45000.0), ("9,5", 9.5), ("abc", None), ("", None)])
def test_money(raw, want):
    assert M.money(raw) == want


def test_dates_and_domains():
    assert M.date_dmy("31/01/2026") == "2026-01-31"
    assert M.date_dmy("31/13/2026") is None and M.date_dmy("2026-01-31") is None
    assert M.domain_from_url("https://www.harbor-supply.example/contact") == "harbor-supply.example"


def test_fixed_mapping_has_no_blocks():
    assert M.blocking(M.check_mapping(fixed())) == []


def test_type_and_target_checks():
    m = copy.deepcopy(fixed())
    m["fields"]["deals"][1]["transform"] = "none"
    m["fields"]["companies"][0]["to"] = "nickname"
    iss = M.check_mapping(m)
    assert any("needs the money transform" in i["text"] for i in iss["deals"])
    assert any("no company property called nickname" in i["text"] for i in iss["companies"])


def test_owner_rules():
    assert M.check_owners({"z1": "101", "z2": "102", "z3": "103", "z4": "104", "z5": "105"}, {"z4": "104", "z5": "105"})[0]["level"] == "info"
    bad = M.check_owners({"z1": "102", "z2": "102", "z3": "103"})
    assert any("exists in HubSpot as user 101" in i["text"] for i in bad)
    assert any("no one is chosen" in i["text"] for i in bad)


def test_rehearsal_finds_record_problems():
    r = rehearse(fixed())
    contacts = {x["id"]: x for x in r["objects"]["contacts"]}
    assert contacts["C041"]["status"] == "error"                                 # no last name
    assert any("isn't a valid email" in p["text"] for p in contacts["C023"]["problems"])
    assert r["totals"]["contacts"]["merged"] == 5 or r["totals"]["contacts"]["merged"] == 6
    deals = {x["id"]: x for x in r["objects"]["deals"]}
    assert deals["D013"]["props"]["closedate"] == "2026-12-31"                   # filled with the operator's default
    assert "company_zoho_id" not in deals["D019"]["props"]                       # linked account missing from the export


def test_convert_one_record():
    m = fixed()
    rec = {"id": "D900", "Deal_Name": "X", "Amount": "€12.500,00", "Closing_Date": "05/03/2026", "Stage": "Closed Lost to Competition", "Owner": "z5", "Account_ID": "A001"}
    props, probs = convert("deals", rec, m)
    assert props["amount"] == 12500.0 and props["closedate"] == "2026-03-05" and props["dealstage"] == "closedlost"
    assert props["hubspot_owner_id"] == "105" and props["pipeline"] == "default"


def test_sign_off_is_tied_to_the_mapping_version():
    mig = Migration(fixed())
    a = mig.sign_off("omar")
    assert a["version"] == version(mig.m)
    with pytest.raises(MigrationError):
        mig.sign_off("nina")
    mig.edit("nina", lambda m: m["stages"].update({"Qualification": "qualifiedtobuy"}), "moved a stage")
    assert mig.approval is None
    with pytest.raises(MigrationError):
        mig.load("nina", skip_errors=True)


def test_load_reconcile_rollback():
    mig = Migration(fixed(), MockHubSpot(limit_on_call=None, reject=()))
    mig.sign_off("omar")
    b = mig.load("nina", skip_errors=True)
    rec = mig.reconcile()
    assert all(not v["missing"] and not v["differ"] for v in rec.values())
    deals_batches = [x for x in b if x["obj"] == "deals"]
    for x in reversed(deals_batches):
        mig.rollback("nina", x["n"])
    assert mig.hub.objects["deals"] == {}
    with pytest.raises(MigrationError):
        mig.rollback("nina", deals_batches[0]["n"])


def test_schema_matches_recorded():
    schema = json.loads((Path(__file__).parent.parent / "ferry" / "schema.json").read_text())
    assert set(schema["required"]) <= set(REC)


def test_evals_pass():
    r = evals.run()
    assert r["ok"], json.dumps(r)
