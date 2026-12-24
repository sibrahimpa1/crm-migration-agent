"""Builds site/index.html. The export, schema, recorded mapping and evals come from the
same Python the tests run; web/engine.js re-checks and re-rehearses edits in the page and
tests/test_parity.py keeps it identical to the Python."""
import base64
import hashlib
import json
import re
from pathlib import Path

from . import cleanup as CL
from . import cutover as CU
from . import evals, fixes
from . import matching as MT
from . import watch as W
from .data import COMPANY, EXPORT, HUBSPOT, HUBSPOT_OWNERS, PEOPLE, PIPELINE, ZOHO_FIELDS, ZOHO_OWNERS, ZOHO_STAGES

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def move_data():
    """What happens around the load in the demo, for web/move.js."""
    return {"existing": MT.EXISTING, "suffix": sorted(MT.SUFFIX), "required": CU.REQUIRED, "changes": CU.CHANGES, "created": CU.NEW,
            "hub_edits": CU.HUB_EDITS, "hub_created": CU.HUB_CREATED, "events": W.EVENTS, "silent": W.SILENT, "reject": ["C037"]}


def payload():
    return {"move": move_data(), "company": COMPANY, "people": PEOPLE, "export": EXPORT, "hubspot": HUBSPOT, "pipeline": PIPELINE, "hubOwners": HUBSPOT_OWNERS,
            "zohoFields": ZOHO_FIELDS, "zohoOwners": ZOHO_OWNERS, "zohoStages": ZOHO_STAGES, "recorded": evals.RECORDED,
            "fixes": [label for label, _ in fixes.ALL], "evals": evals.run(), "svc": svc_payload(),
            "cleanup": {"rules": CL.RULES, "order": CL.ORDER, "changes": CL.scan(EXPORT), "default": list(CLEAN_RULES)}}


HOW = {"zoho": "v2 records API. Amounts come in the user's locale (some had German), dates day-first, owners by user id.",
       "salesforce": "SOQL over Account, Contact and Opportunity. 18-character ids, ISO dates, numbers as numbers, custom fields end in __c.",
       "pipedrive": "/organizations, /persons and /deals. Emails and phones are lists, custom fields are hashed keys with option ids, won and lost are a status."}


from .service import CLEAN_RULES  # noqa: E402


def svc_payload():
    from . import sources as SRC
    from .platform.logs import RECENT
    from .service import demo_run
    RECENT.clear()
    svc = demo_run()
    sn = svc.snapshot()
    src = {"list": list(SRC.SOURCES), "fields": SRC.FIELDS}
    for k in SRC.SOURCES:
        src[k] = {"name": SRC.NAMES[k], "objects": SRC.OBJECT_NAMES[k], "how": HOW[k], "losses": SRC.LOSSES[k], "sample": SRC.sample(k, 4)}
    who = {}
    for a in reversed(sn["audit"]):
        if a["action"] in ("match.merge", "match.separate"):
            who[a["target"].split(":")[1]] = a["actor"]
    first = next(j for j in reversed(sn["jobs"]) if j["kind"] == "source.extract")
    sn.update({"sources": src, "match_who": who, "rules": MT.RULES, "c005": svc.hub.objects["contacts"]["C005"],
               "extract_error": "Zoho 429: API credit limit reached, retry later" if first["attempts"] > 1 else "",
               "logs": [{k: v for k, v in r.items() if k != "ts"} for r in RECENT],
               "audit": svc.audit.entries(limit=1000), "events": W.EVENTS,
               "silent": W.SILENT})
    return sn


def build(out=ROOT / "site" / "index.html"):
    html = (WEB / "index.html").read_text()
    data = json.dumps(payload(), separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    for key, val in (("/*CSS*/", (WEB / "style.css").read_text()), ("/*DATA*/", "window.FERRY = " + data + ";"),
                     ("/*ENGINE*/", "\n".join((WEB / f).read_text() for f in ("formula.js", "engine.js", "move.js"))), ("/*APP*/", (WEB / "app.js").read_text()), ("/*OPS*/", (WEB / "ops.js").read_text())):
        html = html.replace(key, val)
    # only the scripts built in here may run; the page loads nothing and sends nothing
    hashes = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(s.encode()).digest()).decode()}'" for s in re.findall(r"<script>(.*?)</script>", html, re.S))
    html = html.replace("/*CSP*/", f"default-src 'none'; script-src {hashes}; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'", 1)
    assert not re.search(r"<script[^>]+src=|<link[^>]+href=\"http", html), "the demo page must be self-contained"
    Path(out).parent.mkdir(exist_ok=True)
    Path(out).write_text(html)
    return str(Path(out).relative_to(ROOT))
