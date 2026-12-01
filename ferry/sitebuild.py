"""Builds site/index.html. The export, schema, recorded mapping and evals come from the
same Python the tests run; web/engine.js re-checks and re-rehearses edits in the page and
tests/test_parity.py keeps it identical to the Python."""
import json
import re
from pathlib import Path

from . import evals, fixes
from .data import COMPANY, EXPORT, HUBSPOT, HUBSPOT_OWNERS, PEOPLE, PIPELINE, ZOHO_FIELDS, ZOHO_OWNERS, ZOHO_STAGES

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def payload():
    return {"company": COMPANY, "people": PEOPLE, "export": EXPORT, "hubspot": HUBSPOT, "pipeline": PIPELINE, "hubOwners": HUBSPOT_OWNERS,
            "zohoFields": ZOHO_FIELDS, "zohoOwners": ZOHO_OWNERS, "zohoStages": ZOHO_STAGES, "recorded": evals.RECORDED,
            "fixes": [label for label, _ in fixes.ALL], "evals": evals.run()}


def build(out=ROOT / "site" / "index.html"):
    html = (WEB / "index.html").read_text()
    data = json.dumps(payload(), separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    for key, val in (("/*CSS*/", (WEB / "style.css").read_text()), ("/*DATA*/", "window.FERRY = " + data + ";"),
                     ("/*ENGINE*/", (WEB / "engine.js").read_text()), ("/*APP*/", (WEB / "app.js").read_text())):
        html = html.replace(key, val)
    assert not re.search(r"<script[^>]+src=|<link[^>]+href=\"http", html), "the demo page must be self-contained"
    Path(out).parent.mkdir(exist_ok=True)
    Path(out).write_text(html)
    return str(Path(out).relative_to(ROOT))
