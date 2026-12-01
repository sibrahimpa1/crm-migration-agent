"""The demo re-checks and re-rehearses in the browser after every mapping edit. Same mapping, same answers."""
import copy
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from ferry import evals, fixes, mapping as M
from ferry.data import EXPORT, HUBSPOT, HUBSPOT_OWNERS, PIPELINE, ZOHO_FIELDS, ZOHO_OWNERS, ZOHO_STAGES
from ferry.rehearse import rehearse

HERE = Path(__file__).parent


def browser_data():
    return {"export": EXPORT, "hubspot": HUBSPOT, "pipeline": PIPELINE, "hubOwners": HUBSPOT_OWNERS, "zohoFields": ZOHO_FIELDS,
            "zohoOwners": ZOHO_OWNERS, "zohoStages": ZOHO_STAGES}


def mappings():
    out = [copy.deepcopy(evals.RECORDED)]
    m = copy.deepcopy(evals.RECORDED)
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
    return out


def test_browser_engine_matches_python():
    if not shutil.which("node"):
        pytest.skip("needs node")
    ms = mappings()
    with tempfile.TemporaryDirectory() as tmp:
        cin, cout = Path(tmp) / "in.json", Path(tmp) / "out.json"
        cin.write_text(json.dumps({"D": browser_data(), "mappings": ms}))
        run = subprocess.run(["node", str(HERE / "parity.js"), str(cin), str(cout)], capture_output=True, text=True)
        assert run.returncode == 0, run.stderr
        got = json.loads(cout.read_text())
    for m, js in zip(ms, got):
        assert js["issues"] == json.loads(json.dumps(M.check_mapping(m)))
        py = json.loads(json.dumps(rehearse(m)))
        assert js["rehearsal"]["totals"] == py["totals"]
        for o in py["objects"]:
            for a, b in zip(py["objects"][o], js["rehearsal"]["objects"][o]):
                assert a == b, (o, a, b)
