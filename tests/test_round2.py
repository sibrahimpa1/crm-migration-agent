"""Round 2: migrations, keys, rate limits, settings, restart safety, cleanup, the cutover watch,
signed webhooks both ways, exports, paging and the API."""
import csv
import io
import json

import pytest

from ferry import cleanup as CL
from ferry import fixes
from ferry import watch as W
from ferry.data import EXPORT
from ferry.evals import cleanup_eval
from ferry.platform import webhooks as WH
from ferry.platform.auth import Forbidden
from ferry.platform.ratelimit import RateLimiter
from ferry.platform.store import SCHEMA_VERSION, Store
from ferry.service import CLEAN_RULES, DEMO_SOURCE_SECRET, Service, check_setting, demo_run


@pytest.fixture(scope="module")
def svc():
    return demo_run()


def ready(path=":memory:", clock=None):
    """A service with the mapping fixed, owners approved, matches decided and signed off."""
    s = Service(Store(path, clock=clock) if clock else Store(path), source_secret="whsec_t")
    for label, _ in fixes.ALL:
        s.edit_mapping("nina", label)
    s.approve_owner("omar", "z4", "104")
    s.approve_owner("omar", "z5", "105")
    for zid, action in (("A030", "separate"), ("C031", "merge"), ("C051", "separate")):
        s.decide_match("nina", zid, action)
    s.sign_off("omar")
    return s


# ---------------------------------------------------------------- platform
def test_migrations_run_once_and_are_recorded(tmp_path):
    p = str(tmp_path / "f.db")
    s = Store(p)
    assert s.schema_version() == SCHEMA_VERSION == 5
    assert Store(p).migrate() == []
    assert [r[0] for r in s.x("SELECT version FROM schema_migrations ORDER BY version")] == [1, 2, 3, 4, 5]


def test_keys_are_hashed_revocable_and_need_admin(svc):
    k = svc.issue_key("lin", "omar", "test")
    assert k["token"].startswith("fry_") and svc.keys.resolve(k["token"])["user"] == "omar"
    assert k["token"] not in json.dumps([dict(r) for r in svc.s.x("SELECT * FROM api_keys")])
    svc.revoke_key("lin", k["id"])
    assert svc.keys.resolve(k["token"]) is None
    with pytest.raises(Forbidden):
        svc.issue_key("nina", "nina")


def test_rate_limit_token_bucket():
    t = [0.0]
    rl = RateLimiter(3, lambda: t[0])
    assert [rl.take("k")[0] for _ in range(4)] == [True, True, True, False]
    assert rl.take("k")[1] == 20
    t[0] += 20
    assert rl.take("k")[0]


@pytest.mark.parametrize("key,value", [("batch_size", 0), ("batch_size", 101), ("batch_size", True), ("max_attempts", 11),
                                       ("webhook_url", "http://x.example"), ("slack_channel", "crm"), ("freeze_at", "tomorrow"),
                                       ("source", "dynamics"), ("write_back", "yes"), ("rate_limit_per_minute", 4)])
def test_settings_out_of_range_are_refused(key, value):
    with pytest.raises(ValueError):
        check_setting(key, value)


def test_setting_refusal_is_audited(svc):
    assert any(a["action"] == "setting.refused" and a["detail"]["value"] == 500 for a in svc.audit.entries(limit=1000))


def test_decisions_survive_a_restart(tmp_path):
    p = str(tmp_path / "f.db")
    a = ready(p)
    b = Service(Store(p))
    assert b.mig.approval == a.mig.approval and b.decisions == a.decisions
    assert b.mig.m == a.mig.m


# ---------------------------------------------------------------- cleanup
def test_cleanup_eval_planted_values():
    assert cleanup_eval()["ok"]


def test_cleanup_fixes_the_export_and_the_rehearsal_shows_it():
    p = CL.preview(EXPORT)
    by = {(c["id"], c["field"]): c for c in p["changes"]}
    assert by[("C023", "Email")]["after"] == "elif.costa@bluewatercontractors11.example"
    assert by[("A009", "Description")]["after"] == "Key account."
    assert by[("C041", "Last_Name")]["kind"] == "suggested"
    assert len(by[("C037", "Title")]["after"]) < 255
    s = ready()
    pv = s.cleanup_preview("nina")
    assert pv["effect"]["contacts"]["before"]["error"] == 1 and pv["effect"]["contacts"]["after"]["error"] == 0
    assert pv["effect"]["contacts"]["after"]["warn"] < pv["effect"]["contacts"]["before"]["warn"]


def test_cleanup_needs_the_exact_preview_and_withdraws_the_sign_off():
    s = ready()
    stale = s.cleanup_preview("nina")["token"]
    with pytest.raises(ValueError, match="Preview again"):
        s.cleanup_apply("nina", stale, CLEAN_RULES)
    with pytest.raises(Forbidden):
        s.cleanup_apply("omar", s.cleanup_preview("omar", CLEAN_RULES)["token"], CLEAN_RULES)
    r = s.cleanup_apply("nina", s.cleanup_preview("nina", CLEAN_RULES)["token"], CLEAN_RULES)
    assert r["sign_off_withdrawn"] and s.mig.approval is None
    assert next(x for x in s.export()["Contacts"] if x["id"] == "C023")["Email"].count("@") == 1
    assert s.cleanup_preview("nina", CLEAN_RULES)["changes"] == []          # nothing left for these rules


def test_cleanup_undo_restores_and_is_ordered():
    s = ready()
    s.cleanup_apply("nina", s.cleanup_preview("nina", ["phone_e164"])["token"], ["phone_e164"])
    s.cleanup_apply("nina", s.cleanup_preview("nina", ["repeated_text"])["token"], ["repeated_text"])
    with pytest.raises(ValueError, match="v2 first"):
        s.cleanup_undo("nina", 1)
    s.cleanup_undo("nina", 2)
    s.cleanup_undo("nina", 1)
    assert s.export() == EXPORT
    with pytest.raises(ValueError, match="already undone"):
        s.cleanup_undo("nina", 1)


def test_cleanup_survives_a_restart_and_is_refused_after_the_load(tmp_path, svc):
    p = str(tmp_path / "f.db")
    a = ready(p)
    a.cleanup_apply("nina", a.cleanup_preview("nina", ["email_double_at"])["token"], ["email_double_at"])
    b = Service(Store(p))
    assert b.export() == a.export() and b.mig.approval is None
    with pytest.raises(ValueError, match="load has started"):
        svc.cleanup_apply("nina", svc.cleanup_preview("nina", ["last_name_from_email"])["token"], ["last_name_from_email"])


def test_demo_cleanup_story(svc):
    v = {c["n"]: c for c in svc.snapshot()["cleanup"]["versions"]}
    assert v[1]["_status"] == "applied" and v[2]["_status"] == "undone"
    assert svc.hub.objects["companies"]["A009"]["description"] == "Key account."
    assert svc.hub.objects["companies"]["A001"]["phone"].startswith("+31") and " " not in svc.hub.objects["companies"]["A001"]["phone"]
    assert any(a["action"] == "cleanup.refused" for a in svc.audit.entries(limit=1000))


# ---------------------------------------------------------------- webhooks
def test_source_webhook_signed_once_and_synced(svc):
    inbound = svc.snapshot()["inbound"]
    assert [e["event_id"] for e in inbound] == ["zoho-ntf-70411", "zoho-ntf-70418"]
    acts = [a["action"] for a in svc.audit.entries(limit=1000)]
    assert acts.count("webhook.duplicate") == 1 and acts.count("webhook.refused") == 1
    assert svc.hub.objects["contacts"]["C020"]["jobtitle"] == "Head of Purchasing"
    assert svc.hub.objects["deals"]["D014"]["dealstage"] == "contractsent"


def test_source_webhook_refuses_old_and_bad_payloads():
    t = [1_800_000_000.0]
    s = Service(Store(clock=lambda: t[0]), source_secret="whsec_t")
    body = json.dumps(W.EVENTS[0]).encode()
    with pytest.raises(WH.BadSignature, match="window"):
        s.source_webhook(body, WH.sign("whsec_t", t[0] - 301, body))
    bad = json.dumps({"event_id": "x", "obj": "tickets", "id": "1", "changes": {"a": 1}}).encode()
    with pytest.raises(ValueError, match="obj"):
        s.source_webhook(bad, WH.sign("whsec_t", t[0], bad))
    off = Service(Store(clock=lambda: t[0]))
    with pytest.raises(Exception, match="FERRY_SOURCE_WEBHOOK_SECRET"):
        off.source_webhook(body, WH.sign("whsec_t", t[0], body))


def test_outbound_deliveries_are_signed_and_verifiable(svc):
    d = svc.snapshot()["deliveries"]
    hooks = [x for x in d if x["to"].startswith("https://")]
    assert {x["event"] for x in hooks} == {"cleanup.applied", "load.completed", "conflict.opened", "drift.detected"}
    for x in hooks:
        ts = int(x["signature"].split(",")[0][2:])
        assert WH.verify(x["signature"], x["body"].encode(), svc.out_secret, ts) == ts
    assert [x["event"] for x in d if x["to"] == "slack"] == ["conflict.opened", "drift.detected", "drift.detected"]


# ---------------------------------------------------------------- the watch
def test_watch_finds_missed_changes_and_deletions_once(svc):
    w = svc.snapshot()["watch"]
    assert [r["_status"] for r in w["runs"]] == ["baseline", "done", "done"]
    assert [r["new"] for r in w["runs"]] == [0, 2, 0]
    drift = {d["key"]: d for d in w["drift"]}
    assert set(drift) == {"companies:A012:phone", "deals:D033"}
    assert drift["companies:A012:phone"]["decided"] == "sync" and svc.hub.objects["companies"]["A012"]["phone"] == "+31104440199"
    assert drift["deals:D033"]["decided"] == "archive" and "D033" not in svc.hub.objects["deals"]
    assert sum(1 for j in svc.jobs.list() if j["kind"] == "watch.parity") == 3        # asked four times, one slot twice


def test_watch_baseline_holds_known_differences(svc):
    assert svc.snapshot()["watch"]["baseline"] > 0
    left = W.drift(svc.mig.m, svc._source_now(), svc.hub.objects, set(svc.s.setting("watch_baseline")))
    assert {d["key"] for d in left} == set()                                         # both drifts decided


def test_drift_decisions_need_the_operator(svc):
    assert any(a["action"] == "denied" and a["target"] == "companies:A012:phone" for a in svc.audit.entries(limit=1000))
    with pytest.raises(ValueError, match="already decided"):
        svc.decide_drift("nina", "deals:D033", "archive")


# ---------------------------------------------------------------- exports and paging
def test_exports(svc):
    skip = list(csv.reader(io.StringIO(svc.export_csv("nina", "skip"))))
    assert skip[0] == ["object", "record", "status", "problem"] and [r[1] for r in skip[1:]] == ["C041"]
    rec = list(csv.DictReader(io.StringIO(svc.export_csv("omar", "reconcile"))))
    assert next(r for r in rec if r["object"] == "contacts")["missing"] == "C037"
    aud = list(csv.DictReader(io.StringIO(svc.export_csv("lin", "audit"))))
    assert int(aud[0]["seq"]) < int(aud[-1]["seq"])
    cln = list(csv.DictReader(io.StringIO(svc.export_csv("nina", "cleanup"))))
    assert {r["status"] for r in cln} == {"applied", "undone"}
    with pytest.raises(Forbidden):
        svc.export_csv("sara", "audit")


def test_paging(svc):
    a = svc.audit_page(0, 10)
    b = svc.audit_page(a["next"], 10)
    assert len(a["items"]) == 10 and a["items"][-1]["seq"] > b["items"][0]["seq"]
    assert all(x["action"].startswith("drift") for x in svc.audit_page(action="drift")["items"])
    assert svc.jobs_page("dropped")["total"] == 1


# ---------------------------------------------------------------- the API
@pytest.fixture()
def api(monkeypatch):
    fastapi = pytest.importorskip("fastapi")  # noqa: F841
    from fastapi.testclient import TestClient

    from ferry.api import make_app
    t = [1_800_000_000.0]
    s = ready(clock=lambda: t[0])
    s.source_secret = DEMO_SOURCE_SECRET
    keys = {u: s.keys.issue(u, "t")["token"] for u in ("nina", "omar", "lin", "sara")}
    monkeypatch.delenv("FERRY_TRUST_X_USER", raising=False)
    return TestClient(make_app(s)), s, keys, t


def H(token):
    return {"Authorization": f"Bearer {token}"}


def test_api_needs_a_key(api):
    c, s, keys, _ = api
    assert c.get("/api/state").status_code == 401
    assert c.get("/api/state", headers={"X-User": "nina"}).status_code == 401
    assert c.get("/api/state", headers=H("fry_unknown_key_1234567")).status_code == 401
    assert c.get("/api/state", headers=H(keys["sara"])).status_code == 200
    assert c.get("/api/health").json()["schema_version"] == 5


def test_api_roles_and_rate_limit(api):
    c, s, keys, _ = api
    assert c.post("/api/watch/run", headers=H(keys["sara"])).status_code == 403
    assert c.put("/api/settings/batch_size", json={"value": 500}, headers=H(keys["lin"])).status_code == 409
    assert c.put("/api/settings/rate_limit_per_minute", json={"value": 5}, headers=H(keys["lin"])).status_code == 200
    codes = [c.get("/api/settings", headers=H(keys["omar"])).status_code for _ in range(6)]
    assert codes[:5] == [200] * 5 and codes[5] == 429
    r = c.get("/api/settings", headers=H(keys["omar"]))
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


def test_api_cleanup_flow(api):
    c, s, keys, _ = api
    pv = c.get("/api/cleanup/preview?rules=phone_e164", headers=H(keys["nina"])).json()
    assert pv["rules"][0]["rule"] == "phone_e164"
    assert c.post("/api/cleanup/apply", json={"token": "cln_wrong", "rules": ["phone_e164"]}, headers=H(keys["nina"])).status_code == 409
    r = c.post("/api/cleanup/apply", json={"token": pv["token"], "rules": ["phone_e164"]}, headers=H(keys["nina"]))
    assert r.status_code == 200 and r.json()["version"] == 1
    assert c.post("/api/cleanup/1/undo", headers=H(keys["nina"])).status_code == 200
    csv_text = c.get("/api/exports/cleanup.csv", headers=H(keys["omar"])).text
    assert csv_text.startswith("version,rule") and "undone" in csv_text


def test_api_source_webhook(api):
    c, s, keys, t = api
    body = json.dumps(W.EVENTS[0]).encode()
    sig = WH.sign(DEMO_SOURCE_SECRET, t[0], body)
    assert c.post("/api/webhooks/source", content=body, headers={"X-Ferry-Signature": "t=1,v1=00"}).status_code == 401
    first = c.post("/api/webhooks/source", content=body, headers={"X-Ferry-Signature": sig})
    again = c.post("/api/webhooks/source", content=body, headers={"X-Ferry-Signature": sig})
    assert first.status_code == 202 and again.json() == {"id": first.json()["id"], "duplicate": True}
    junk = b'{"event_id": "x"}'
    assert c.post("/api/webhooks/source", content=junk, headers={"X-Ferry-Signature": WH.sign(DEMO_SOURCE_SECRET, t[0], junk)}).status_code == 400


def test_api_keys_and_paging(api):
    c, s, keys, _ = api
    r = c.post("/api/keys", json={"user": "sara", "label": "BI"}, headers=H(keys["lin"]))
    assert r.status_code == 201 and r.json()["token"].startswith("fry_")
    assert c.get("/api/state", headers=H(r.json()["token"])).status_code == 200
    assert c.delete(f"/api/keys/{r.json()['id']}", headers=H(keys["lin"])).status_code == 200
    assert c.get("/api/state", headers=H(r.json()["token"])).status_code == 401
    assert c.get("/api/keys", headers=H(keys["nina"])).status_code == 403
    page = c.get("/api/audit?limit=5", headers=H(keys["omar"])).json()
    assert len(page["items"]) == 5 and page["next"] == 5 and page["verify"]["ok"]
