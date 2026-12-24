"""Every euro between the two systems has a reason, in the service and in the page."""
import copy
import csv
import io
import random

from ferry import value as V
from ferry.data import EXPORT
from tests.test_ferry import fixed
from tests.test_parity import browser
from tests.test_reliability import Clock, loaded, notify, run
from tests.test_round2 import H, api, ready  # noqa: F401 - api is a fixture


def deal(ex, zid):
    return next(d for d in ex["Deals"] if d["id"] == zid)


def steps(b):
    return {s["kind"]: s["amount"] for s in b["steps"]}


def adds_up(lines):
    for side in ("all", *V.SIDES):
        b = V.bridge(lines, side)
        assert b["unexplained"] == 0
        assert round(b["source"] + sum(s["amount"] for s in b["steps"]), 2) == b["hubspot"]


def test_a_clean_mapping_moves_every_euro():
    lines = V.ledger(fixed(), EXPORT)
    b = V.bridge(lines)
    assert b["source"] == b["hubspot"] == 1254900
    assert b["steps"] == []
    adds_up(lines)


def test_a_won_stage_mapped_to_an_open_one_is_seen_though_the_total_is_the_same():
    m = copy.deepcopy(fixed())
    m["stages"]["Closed Won"] = "contractsent"
    lines = V.ledger(m, EXPORT)
    b, won, opened = V.bridge(lines), V.bridge(lines, "won"), V.bridge(lines, "open")
    assert b["source"] == b["hubspot"] and won["hubspot"] == 0 and won["source"] > 0
    assert steps(won) == {"stage": -won["source"]} and steps(opened) == {"stage": won["source"]}
    adds_up(lines)


def test_an_amount_that_cannot_be_read_is_named():
    ex = copy.deepcopy(EXPORT)
    deal(ex, "D001")["Amount"] = "about 12k"
    lines = V.ledger(fixed(), ex)
    assert V.bridge(lines)["unread"] == ["D001"]
    adds_up(lines)


def test_what_people_change_after_the_load_is_told_apart():
    s, c = loaded()
    before = s.value("nina")
    assert before["loaded"] and before["unexplained"] == 0
    s.hubspot_changed([{"obj": "deals", "id": "D040", "prop": "amount", "value": 1.0, "at": "2026-12-03T10:00", "by": "ben.osei"}])
    notify(s, c, id="D041", obj="deals", changes={"Amount": "99.50"})
    run(s, c)
    b = s.value("nina")
    assert {"person", "source"} <= set(steps(b)) and b["unexplained"] == 0
    assert "D040" in [d["id"] for x in b["steps"] if x["kind"] == "person" for d in x["deals"]]
    s.hub.objects["deals"]["D042"]["amount"] = 5.0                     # changed behind Ferry's back: not hidden in another reason
    assert s.value("nina")["unexplained"] != 0


def test_a_rolled_back_load_is_a_reason_too():
    s, c = loaded()
    last = max(b["n"] for b in s.s.list("batches", status="written") if b["obj"] == "deals")
    s.rollback("nina", last)
    b = s.value("nina")
    assert steps(b)["back"] < 0 and b["unexplained"] == 0


def test_the_sign_off_keeps_the_totals():
    s = ready(clock=Clock())
    e = next(a for a in s.audit.entries(limit=1000) if a["action"] == "mapping.signed_off")
    assert e["detail"]["value"]["all"]["source"] == V.bridge(V.ledger(s.mig.m, s.export()))["source"]


def test_the_file_has_every_deal_and_adds_up():
    s, _ = loaded()
    rows = list(csv.DictReader(io.StringIO(s.export_csv("nina", "value"))))
    assert len(rows) >= len(EXPORT["Deals"])
    b = s.value("nina")
    assert round(sum(float(r["difference"]) for r in rows), 2) == round(b["hubspot"] - b["source"], 2)


def test_api(api):  # noqa: F811
    c, _, keys, _ = api
    assert c.get("/api/value").status_code == 401
    r = c.get("/api/value?side=won", headers=H(keys["nina"]))
    assert r.status_code == 200 and r.json()["side"] == "won"
    assert c.get("/api/value?side=lots", headers=H(keys["nina"])).status_code in (400, 409, 422)


def cases():
    yield fixed(), EXPORT, None, [], {}
    s, c = loaded()
    s.hubspot_changed([{"obj": "deals", "id": "D040", "prop": "dealstage", "value": "closedwon", "at": "2026-12-03T10:00", "by": "ben.osei"}])
    s.rollback("nina", max(b["n"] for b in s.s.list("batches", status="written") if b["obj"] == "deals"))
    hub = dict(s.hub.objects["deals"], X1={"dealname": "New", "amount": 10.05, "dealstage": "closedwon"})
    yield fixed(), EXPORT, hub, [{k: e[k] for k in ("obj", "record", "cause", "changes")} for e in s.s.events("deals")], {"D001": "Refused"}
    rnd = random.Random(4)
    for _ in range(12):
        ex, m = copy.deepcopy(EXPORT), copy.deepcopy(fixed())
        for d in rnd.sample(ex["Deals"], 15):
            d["Amount"] = rnd.choice(["", "0.1", "0,2", "1.234,56", "about 5", "(12.30)", "-7", "€ 1,000.005", "19.99"])
        for k in rnd.sample(sorted(m["stages"]), 2):
            m["stages"][k] = rnd.choice(["closedwon", "closedlost", "contractsent"])
        yield m, ex, None, [], {}


def test_the_page_gives_the_same_answers():
    todo = list(cases())
    got = browser(values=[{"m": m, "ex": ex, "hub": hub, "events": ev, "refused": ref} for m, ex, hub, ev, ref in todo])["values"]
    for (m, ex, hub, ev, ref), js in zip(todo, got):
        lines = V.ledger(m, ex, hub, ev, ref)
        adds_up(lines)
        assert js["lines"] == lines
        assert js["bridges"] == [V.bridge(lines, s) for s in ("all", *V.SIDES)]
        assert js["owners"] == V.owners(lines)
