"""What must hold when things go wrong: a crash in the middle of a batch, a restart, two people at
once, a forged or hostile request."""
import json
import socket
import threading

import pytest

from ferry import cutover as CU
from ferry import mapping as M
from ferry import watch as W
from ferry.data import EXPORT
from ferry.platform import csvsafe, outbound
from ferry.platform import webhooks as WH
from ferry.platform.jobs import Jobs, Permanent, Worker
from ferry.platform.ratelimit import RateLimiter
from ferry.platform.store import Store
from ferry.service import Service, check_setting
from tests.test_ferry import fixed
from tests.test_round2 import H, api, ready  # noqa: F401 - api is a fixture


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def run(s, clock, rounds=20):
    for _ in range(rounds):
        s.jobs.run_due()
        clock.t += 200


def loaded(path=":memory:"):
    c = Clock()
    s = ready(path, clock=c)
    s.start_load("nina", True)
    run(s, c)
    assert s.s.get("runs", "load")["_status"] == "done"
    return s, c


def notify(s, c, **evt):
    body = json.dumps(dict({"event_id": "e1", "obj": "contacts", "id": "C020", "changes": {"Title": "CTO"}, "at": "2026-12-02T11:05"}, **evt)).encode()
    return s.source_webhook(body, WH.sign("whsec_t", c(), body))


# ---------------------------------------------------------------- values
@pytest.mark.parametrize("raw,want", [("-1.000,00", -1000.0), ("-€12.500,50", -12500.5), ("(1.234,00)", -1234.0), ("1,234,567.50", 1234567.5), ("500-", -500.0),
                                      ("nan", None), ("inf", None), ("1e5", None), ("1_000", None), ("1,2,3", None), ("-", None), ("12.5", 12.5), ("0", 0.0)])
def test_amounts_are_read_right_or_not_at_all(raw, want):
    assert M.money(raw) == want


@pytest.mark.parametrize("raw,want", [("31/02/2026", None), ("29/02/2024", "2024-02-29"), ("29/02/2026", None), ("31/04/2026", None), ("01/01/0000", None)])
def test_dates_that_do_not_exist(raw, want):
    assert M.date_dmy(raw) == want


# ---------------------------------------------------------------- jobs
def test_a_job_left_behind_by_a_crash_is_taken_again():
    c = Clock()
    s = Store(clock=c)
    j, n = Jobs(s, lease=60), []

    @j.handler("work")
    def work(p, job):
        n.append(job["attempts"])
        if len(n) == 1:
            raise SystemExit          # the process dies: nothing is recorded
        return "ok"

    j.enqueue("work", {}, max_attempts=3)
    with pytest.raises(SystemExit):
        j.run_due()
    assert j.list()[0]["status"] == "running" and j.run_due() == []          # still leased
    c.t += 61
    assert j.run_due()[0]["status"] == "done" and n == [1, 2]


def test_a_job_that_keeps_killing_the_worker_is_parked():
    c = Clock()
    j = Jobs(Store(clock=c), lease=60)
    j.handler("boom")(lambda p, job: (_ for _ in ()).throw(SystemExit()))
    j.enqueue("boom", {}, max_attempts=2)
    for _ in range(2):
        with pytest.raises(SystemExit):
            j.run_due()
        c.t += 61
    assert j.run_due() == [] and j.list()[0]["status"] == "dead"


def test_a_slow_worker_cannot_overwrite_its_replacement():
    c = Clock()
    j = Jobs(Store(clock=c), lease=60)

    @j.handler("slow")
    def slow(p, job):
        if job["attempts"] == 1:
            c.t += 61                 # the lease runs out while this attempt is still working
            assert j.run_due()[0]["status"] == "done"
            return "first"
        return "second"

    j.enqueue("slow", {})
    assert j.run_due()[0]["status"] == "superseded" and j.list()[0]["result"] == "second"


def test_two_workers_never_take_the_same_job(tmp_path):
    p, seen = str(tmp_path / "q.db"), []
    pools = [Jobs(Store(p)) for _ in range(3)]
    for j in pools:
        j.handler("one")(lambda payload, job: seen.append(payload["n"]))
    for n in range(40):
        pools[0].enqueue("one", {"n": n})
    ts = [threading.Thread(target=j.run_due) for j in pools]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(seen) == list(range(40))


def test_the_background_worker_runs_jobs_and_stops():
    j, done = Jobs(Store()), threading.Event()
    j.handler("x")(lambda p, job: done.set())
    w = Worker(j, poll=0.01)
    w.start()
    j.enqueue("x", {})
    assert done.wait(5) and w.stop(5)


def test_retrying_a_job_that_is_not_parked_is_refused_and_not_audited():
    s = Service()
    with pytest.raises(KeyError):
        s.error_action("lin", 999, "retry")
    assert not [a for a in s.audit.entries() if a["action"] == "job.retry"]


# ---------------------------------------------------------------- the load
def test_crash_between_the_write_and_the_journal_keeps_rollback_exact(tmp_path):
    c = Clock()
    s = ready(str(tmp_path / "f.db"), clock=c)
    s.start_load("nina", True)
    journal, s.s.journal = s.s.journal, lambda *a, **k: (_ for _ in ()).throw(SystemExit())
    with pytest.raises(SystemExit):
        s.jobs.run_due(limit=1)
    assert s.hub.objects["companies"] and not s.s.events(cause="load")       # written, not journaled
    s.s.journal = journal
    c.t += 200
    run(s, c)
    created = [e for e in s.s.events(cause="load", ref="1:1") if e["op"] == "create"]
    assert len(created) == 18                                                # 20 less the two HubSpot already had
    for b in sorted(s.s.list("batches"), key=lambda b: -b["n"]):
        s.rollback("nina", b["n"])
    assert set(s.hub.objects["companies"]) == set(s.hub.stamped["companies"])   # only what was there before the load
    assert s.hub.objects["companies"]["A003"]["description"] == "Trade-show list, 2025"


def test_rollback_works_after_a_restart(tmp_path):
    p = str(tmp_path / "f.db")
    a, c = loaded(p)
    b = Service(Store(p, clock=c))
    assert b.hub.objects == a.hub.objects and b.reconcile() == a.reconcile()
    last = max(x["n"] for x in b.s.list("batches"))
    b.rollback("nina", last)
    assert len(b.hub.objects["deals"]) == 40
    assert Service(Store(p, clock=c)).hub.objects == b.hub.objects


def test_a_second_load_is_refused_until_everything_is_rolled_back():
    s, c = loaded()
    with pytest.raises(ValueError, match="is loaded"):
        s.start_load("nina", True)
    s.edit_mapping("nina", "Map Facilities to OTHER")
    s.sign_off("omar")
    with pytest.raises(ValueError, match="is loaded"):
        s.start_load("nina", True)
    for b in sorted(s.s.list("batches"), key=lambda b: -b["n"]):
        s.rollback("omar", b["n"])
    s.start_load("nina", True)
    run(s, c)
    rec = s.reconcile()
    assert rec["companies"]["missing"] == [] and rec["companies"]["in_hubspot"] == 40
    assert [b["n"] for b in sorted(s.s.list("batches", status="written"), key=lambda b: b["n"])] == list(range(10, 19))


def test_the_mapping_cannot_change_under_a_running_load():
    c = Clock()
    s = ready(clock=c)
    s.start_load("nina", True)
    s.jobs.run_due(limit=1)
    for fn in (lambda: s.edit_mapping("nina", "Map Facilities to OTHER"), lambda: s.approve_owner("omar", "z5", "101"), lambda: s.start_load("nina", True)):
        with pytest.raises(ValueError, match="running"):
            fn()


def test_pause_keeps_what_is_written_and_resume_goes_on_from_there():
    c = Clock()
    s = ready(clock=c)
    s.start_load("nina", True)
    s.jobs.run_due(limit=2)
    s.pause_load("nina")
    run(s, c, 5)
    assert len(s.s.list("batches")) == 2 and s.s.get("runs", "load")["_status"] == "paused"
    s.resume_load("nina")
    run(s, c)
    assert s.s.get("runs", "load")["_status"] == "done" and len(s.s.list("batches", status="written")) == 9
    assert s.reconcile()["contacts"]["missing"] == ["C037"]


def test_an_unexpected_error_leaves_no_half_decision(monkeypatch):
    s = ready()
    before = s.mig.approval
    monkeypatch.setattr(s, "_do", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")))
    with pytest.raises(RuntimeError):
        s.edit_mapping("nina", "Map Facilities to OTHER")
    assert s.mig.approval == before and len(s.s.ops()) == 12


def test_unknown_owners_and_records_are_refused():
    s = ready()
    with pytest.raises(ValueError, match="Unknown"):
        s.approve_owner("omar", "z5", "999")
    with pytest.raises(ValueError, match="no likely match"):
        s.decide_match("nina", "C001", "merge")
    with pytest.raises(ValueError, match="No such conflict"):
        s.decide_conflict("nina", "contacts:C001:jobtitle", "source")


# ---------------------------------------------------------------- edits people made in HubSpot
def test_the_delta_writes_only_what_the_source_changed():
    s, c = loaded()
    s.hubspot_changed([{"obj": "deals", "id": "D007", "prop": "amount", "value": 99.0, "at": "2026-12-02T10:00", "by": "ben.osei"}])
    s.run_delta("nina")
    run(s, c)
    assert s.hub.objects["deals"]["D007"]["dealstage"] == "closedwon"        # the source moved the stage
    assert s.hub.objects["deals"]["D007"]["amount"] == 99.0                  # the amount somebody corrected in HubSpot stays


def test_a_notification_over_a_hubspot_edit_waits_for_a_decision():
    s, c = loaded()
    s.hubspot_changed([{"obj": "contacts", "id": "C020", "prop": "jobtitle", "value": "VP", "at": "2026-12-02T10:00", "by": "anna.kowalski"}])
    notify(s, c)
    run(s, c)
    assert s.hub.objects["contacts"]["C020"]["jobtitle"] == "VP"
    k = next(d["key"] for d in s.s.list("delta", status="needs a decision"))
    s.decide_conflict("nina", k, "source")
    run(s, c)
    assert s.hub.objects["contacts"]["C020"]["jobtitle"] == "CTO"
    with pytest.raises(ValueError, match="already decided"):
        s.decide_conflict("nina", k, "hubspot")


def test_an_older_notification_arriving_late_changes_nothing():
    s, c = loaded()
    notify(s, c, event_id="new", at="2026-12-02T12:00", changes={"Title": "CEO"})
    notify(s, c, event_id="old", at="2026-12-02T11:00", changes={"Title": "Intern"})
    run(s, c)
    assert s.hub.objects["contacts"]["C020"]["jobtitle"] == "CEO"


def test_a_change_notified_before_the_load_reaches_hubspot_with_the_delta():
    c = Clock()
    s = ready(clock=c)
    notify(s, c)
    s.jobs.run_due()
    s.start_load("nina", True)
    run(s, c)
    assert s.hub.objects["contacts"]["C020"]["jobtitle"] != "CTO"
    s.run_delta("nina")
    run(s, c)
    assert s.hub.objects["contacts"]["C020"]["jobtitle"] == "CTO"


def test_drift_is_not_synced_over_a_newer_hubspot_value():
    s, c = loaded()
    s.run_watch("nina")
    run(s, c)
    s.source_silent(W.SILENT[0])
    c.t += 3600
    s.run_watch("nina")
    run(s, c)
    s.hubspot_changed([{"obj": "companies", "id": "A012", "prop": "phone", "value": "+31100000000", "at": "2026-12-03T10:00", "by": "ben.osei"}])
    with pytest.raises(ValueError, match="changed since"):
        s.decide_drift("nina", "companies:A012:phone", "sync")


# ---------------------------------------------------------------- hostile input
@pytest.mark.parametrize("evt", [{"changes": {"id": "C001"}}, {"changes": {"Title": {"a": 1}}}, {"changes": {"Title": "x" * 70000}}, {"id": 7}, {"at": "yesterday"},
                                 {"event_id": ""}, {"source": "dynamics"}, {"changes": {"__proto__": "x"}}])
def test_a_signed_notification_is_still_checked(evt):
    c = Clock()
    s = ready(clock=c)
    with pytest.raises(ValueError):
        notify(s, c, **evt)
    assert s.jobs.list() == []


@pytest.mark.parametrize("url", ["http://a.example/x", "https://127.0.0.1/", "https://[::1]/", "https://[::ffff:10.0.0.1]/", "https://169.254.169.254/latest", "https://localhost/",
                                 "https://db.internal/", "https://10.0.0.5/", "https://2130706433/", "https://0x7f.1/", "https://user:pw@hooks.example/", "https://hooks.example:8443/",
                                 "https://hooks.example/\r\nX: 1", "https://intranet/"])
def test_webhook_url_must_be_public(url):
    with pytest.raises(ValueError):
        check_setting("webhook_url", url)


def test_webhook_post_checks_every_address_and_connects_to_the_one_it_checked():
    def dns(*ips):
        return lambda host, port, type=None: [(socket.AF_INET, type, 6, "", (ip, port)) for ip in ips]

    with pytest.raises(Permanent, match="isn't public"):
        outbound.post("https://hooks.example/x", b"{}", {}, lookup=dns("93.184.216.34", "10.0.0.8"))
    seen = {}

    class Conn:
        status = 302

        def __init__(self, host, ip, timeout):
            seen.update(host=host, ip=ip, timeout=timeout)

        def request(self, method, path, body, headers):
            seen.update(path=path)

        def getresponse(self):
            return self

        def close(self):
            seen["closed"] = True

    with pytest.raises(Permanent, match="redirects"):
        outbound.post("https://hooks.example/x?y=1", b"{}", {}, lookup=dns("93.184.216.34"), connect=Conn)
    assert seen == {"host": "hooks.example", "ip": "93.184.216.34", "timeout": 10.0, "path": "/x?y=1", "closed": True}
    Conn.status = 503
    with pytest.raises(ConnectionError):
        outbound.post("https://hooks.example/", b"{}", {}, lookup=dns("93.184.216.34"), connect=Conn)


def test_no_webhook_is_signed_without_a_secret():
    s = Service(out_secret=None)
    s._event("load.completed", "x", {})
    assert s.jobs.list() == []


def test_exports_cannot_run_in_a_spreadsheet():
    out = csvsafe.dump(["a"], [["=HYPERLINK(\"http://x\")"], ["+31612345678"], ["-12.50"], ["@SUM(1)"], ["-1+cmd|' /C calc'!A0"], [5]])
    assert out.splitlines()[1:] == ["\"'=HYPERLINK(\"\"http://x\"\")\"", "+31612345678", "-12.50", "'@SUM(1)", "'-1+cmd|' /C calc'!A0", "5"]


def test_slack_text_cannot_ping_a_channel():
    s, c = loaded()
    s._event("conflict.opened", "k", {"record": "C1", "property": "jobtitle", "source": "<!channel> <https://x.example|open>", "hubspot": "b"}, slack=True)
    run(s, c, 3)
    text = next(d["text"] for d in s.s.list("deliveries") if d["to"] == "slack")
    assert "<" not in text and "&lt;!channel&gt;" in text


def test_the_limiter_forgets_quiet_callers():
    r = RateLimiter(2, lambda: 0.0, max_callers=50)
    for n in range(500):
        r.take(f"ip{n}")
    assert len(r.buckets) == 50


# ---------------------------------------------------------------- the API's edge
def test_api_edge(api):  # noqa: F811
    c, s, keys, _ = api
    r = c.get("/api/live")
    assert r.json() == {"ok": True} and r.headers["x-content-type-options"] == "nosniff" and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.get("/api/ready").status_code == 200
    assert "integrations" not in c.get("/api/health").json()
    assert c.post("/api/webhooks/source", content=b"x" * 300_000).status_code == 413
    assert c.post("/api/webhooks/source", content=iter([b"x" * 200_000, b"x" * 200_000])).status_code == 413     # no length given
    assert c.get("/openapi.json").status_code == 404


def test_api_hides_keys_from_people_who_cannot_manage_them(api):  # noqa: F811
    c, s, keys, _ = api
    assert "keys" not in c.get("/api/state", headers=H(keys["sara"])).json()
    assert "keys" in c.get("/api/state", headers=H(keys["lin"])).json()


def test_api_limits_key_guessing(api):  # noqa: F811
    c, s, keys, _ = api
    codes = [c.get("/api/state", headers=H(f"fry_guess_{n:020d}")).status_code for n in range(130)]
    assert codes[0] == 401 and codes[-1] == 429
    assert c.get("/api/state", headers=H(keys["sara"])).status_code == 200          # real callers aren't held up


def test_api_bad_bodies_are_refused_not_crashed(api):  # noqa: F811
    c, s, keys, _ = api
    assert c.post("/api/owners/z5/approve", json={}, headers=H(keys["omar"])).status_code == 409
    assert c.post("/api/keys", json={"user": ["x"]}, headers=H(keys["lin"])).status_code in (409, 422)
    assert c.post("/api/errors/12345/retry", headers=H(keys["lin"])).status_code == 404


def test_api_errors_do_not_leak(api, monkeypatch):  # noqa: F811
    from fastapi.testclient import TestClient
    c, s, keys, _ = api
    monkeypatch.setattr(s, "reconcile", lambda: 1 / 0)
    r = TestClient(c.app, raise_server_exceptions=False).get("/api/reconcile", headers=H(keys["sara"]))
    assert r.status_code == 500 and r.json() == {"detail": "Something went wrong on our side."}


def test_api_pause(api):  # noqa: F811
    c, s, keys, _ = api
    assert c.post("/api/load", json={"acknowledge_errors": True}, headers=H(keys["nina"])).status_code == 200
    assert c.post("/api/load/pause", headers=H(keys["omar"])).status_code == 403
    assert c.post("/api/load/pause", headers=H(keys["nina"])).status_code == 200
    assert c.post("/api/load/resume", headers=H(keys["nina"])).status_code == 200


def test_the_export_is_never_changed_in_place():
    raw = json.dumps(EXPORT, sort_keys=True)
    CU.plan(fixed())
    loaded()
    assert json.dumps(EXPORT, sort_keys=True) == raw
