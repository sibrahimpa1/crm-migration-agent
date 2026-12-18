"""python -m ferry demo | eval | site"""
import json
import sys

from . import evals, fixes, mapping as M
from .migration import Migration
from .rehearse import rehearse


def demo():
    mig = Migration(evals.RECORDED)
    print("Claude's mapping, checked:")
    for where, lst in mig.issues().items():
        for i in lst:
            print(f"  {where:<9} {i['level']:<5} {i['field']:<26} {i['text']}")
    print("\nNina applies fixes; Omar decides who takes over departed owners' records:")
    for label, fn in fixes.ALL:
        mig.edit("nina", fn, label)
        print("  ", label)
    mig.approve_owner("omar", "z4", "104")
    mig.approve_owner("omar", "z5", "105")
    print("Sign-off:", mig.sign_off("omar"))
    r = rehearse(mig.m)
    print("\nRehearsal:", {o: t for o, t in r["totals"].items()})
    for b in mig.load("nina", skip_errors=True):
        print(f"  batch {b['n']} {b['obj']:<9} {b['ok']} written" + (f", {len(b['failed'])} rejected" if b["failed"] else "") + (", retried after 429" if b["retries"] else ""))
    print("Reconcile:", json.dumps(mig.reconcile()))
    last = mig.batches[-1]["n"]
    mig.rollback("nina", last)
    print(f"Rolled back batch {last}; deals in HubSpot now: {len(mig.hub.objects['deals'])}")
    from .service import demo_run
    sn = demo_run().snapshot()
    v1 = sn["cleanup"]["versions"][0]
    print(f"\nService run: cleanup v1 changed {len(v1['changes'])} values; contacts with warnings "
          f"{v1['effect']['contacts']['before']['warn']} -> {v1['effect']['contacts']['after']['warn']}")
    print("Cutover watch:", ", ".join(f"{d['key']} ({d['kind']}, {d['decided']})" for d in sn["watch"]["drift"]))
    print("Deliveries:", ", ".join(f"{d['event']} -> {d['to']}" for d in sn["deliveries"]))
    e = evals.run()
    print(f"\nEvals: planted mistakes {'all caught' if all(p['caught'] for p in e['planted']) else 'MISSED'}; "
          f"false alarms {'none' if not e['false_alarms'] else e['false_alarms']}; guardrails {'hold' if all(e['guards'].values()) else 'FAIL'}; "
          f"cleanup cases {'all right' if e['cleanup']['ok'] else 'WRONG'}")
    return 0 if e["ok"] else 1


def main(argv):
    cmd = argv[0] if argv else "demo"
    if cmd == "demo":
        return demo()
    if cmd == "eval":
        r = evals.run()
        print(json.dumps(r, indent=1))
        return 0 if r["ok"] else 1
    if cmd == "site":
        from . import sitebuild
        print("wrote", sitebuild.build())
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
