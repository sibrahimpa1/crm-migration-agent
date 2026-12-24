"""Builds site/index.html. The export, schema, sample mapping and evals come from the
same Python the tests run; web/engine.js re-checks and re-rehearses edits in the page and
tests/test_parity.py keeps it identical to the Python."""
import base64
import hashlib
import json
import re
from pathlib import Path

from . import cleanup as CL
from . import cutover as CU
from . import evals
from . import matching as MT
from . import value as VALUE
from . import watch as W
from .data import COMPANY, EXPORT, HUBSPOT, HUBSPOT_OWNERS, PIPELINE, ZOHO_FIELDS, ZOHO_OWNERS, ZOHO_STAGES

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
UI = ("icons.js", "core.js", "overview.js", "value.js", "map.js", "rehearse.js", "move.js", "watch.js", "settings.js", "main.js")
# the mapping corrected, in the words of edits.py, for links that open the demo at a later point
FIXED = [
    {"do": "value", "obj": "companies", "to": "industry", "value": "Facilities", "option": "OTHER"},
    {"do": "field", "obj": "contacts", "from": "Mobile", "to": "mobilephone", "was": "phone"},
    {"do": "field", "obj": "contacts", "from": "Lead_Source", "to": "lead_source", "was": "hs_lead_status"},
    {"do": "value", "obj": "contacts", "to": "lead_source", "value": "Web Download", "option": "Website"},
    {"do": "value", "obj": "contacts", "to": "lead_source", "value": "Chat", "option": "Website"},
    {"do": "constant", "obj": "deals", "to": "pipeline", "value": "default"},
    {"do": "stage", "stage": "Closed Lost to Competition", "to": "closedlost"},
    {"do": "fill", "obj": "deals", "to": "closedate", "value": "2026-12-31"},
]


def move_data():
    """What happens around the load in the demo, for web/move.js."""
    return {"existing": MT.EXISTING, "suffix": sorted(MT.SUFFIX), "required": CU.REQUIRED, "changes": CU.CHANGES, "created": CU.NEW,
            "hub_edits": CU.HUB_EDITS, "hub_created": CU.HUB_CREATED, "events": W.EVENTS, "silent": W.SILENT, "reject": ["C037"],
            "snapshot_at": CU.SNAPSHOT_AT}


def payload():
    return {"move": move_data(), "company": COMPANY, "export": EXPORT, "hubspot": HUBSPOT, "pipeline": PIPELINE, "hubOwners": HUBSPOT_OWNERS,
            "zohoFields": ZOHO_FIELDS, "zohoOwners": ZOHO_OWNERS, "zohoStages": ZOHO_STAGES, "sample": evals.SAMPLE,
            "valueKinds": VALUE.KINDS, "fixed": FIXED, "perms": PERMISSIONS, "evals": evals.run(), "svc": svc_payload(),
            "cleanup": {"rules": CL.RULES, "order": CL.ORDER, "changes": CL.scan(EXPORT), "default": list(CLEAN_RULES)}}


from .service import CLEAN_RULES, PERMISSIONS  # noqa: E402


def svc_payload():
    """The tables under Settings, from one run of the service."""
    from . import sources as SRC
    from .service import demo_run
    svc = demo_run()
    sn = svc.snapshot()
    src = {"list": list(SRC.SOURCES)}
    for k in SRC.SOURCES:
        src[k] = {"name": SRC.NAMES[k], "objects": SRC.OBJECT_NAMES[k], "losses": SRC.LOSSES[k], "sample": {"contacts": SRC.sample(k, 4)["contacts"]}}
    out = {k: sn[k] for k in ("audit_ok", "integrations", "roles", "users", "settings", "settings_spec", "deliveries", "keys")}
    out["jobs"] = [{k: j[k] for k in ("kind", "status", "attempts", "finished_at", "last_error")} for j in sn["jobs"]]
    out["audit"] = [{k: a[k] for k in ("at", "actor", "action", "target", "hash")} for a in svc.audit.entries(limit=1000)]
    return dict(out, sources=src)


def build(out=ROOT / "site" / "index.html"):
    html = (WEB / "index.html").read_text()
    font = "data:font/woff2;base64," + base64.b64encode((WEB / "vendor" / "manrope.woff2").read_bytes()).decode()
    data = json.dumps(payload(), separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    for key, val in (("/*CSS*/", (WEB / "style.css").read_text().replace("/*FONT*/", font)), ("/*DATA*/", "window.FERRY = " + data + ";"),
                     ("/*ENGINE*/", "\n".join((WEB / f).read_text() for f in ("formula.js", "engine.js", "move.js", "value.js"))), ("/*APP*/", "\n".join((WEB / "ui" / f).read_text() for f in UI))):
        html = html.replace(key, val)
    # only the scripts built in here may run; the page loads nothing and sends nothing
    hashes = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'" for s in re.findall(r"<script>(.*?)</script>", html, re.S))
    html = html.replace("/*CSP*/", f"default-src 'none'; script-src {hashes}; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'", 1)
    assert not re.search(r"<script[^>]+src=|<link[^>]+href=\"(?!data:)", html), "the demo page must be self-contained"
    Path(out).parent.mkdir(exist_ok=True)
    Path(out).write_text(html)
    return str(Path(out).relative_to(ROOT))
