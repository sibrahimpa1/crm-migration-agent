"""Checks the mapping the model proposed before a single record moves, and the transforms
that turn Zoho values into HubSpot values. Everything here is deterministic: the model
suggests the mapping; code decides whether it is safe."""
import re

from . import formula as F
from .data import EXPORT, HUBSPOT, HUBSPOT_OWNERS, PIPELINE, ZOHO_FIELDS, ZOHO_OWNERS, ZOHO_STAGES

OBJECTS = {"companies": "Accounts", "contacts": "Contacts", "deals": "Deals"}
ONE = {"companies": "company", "contacts": "contact", "deals": "deal"}
COMPATIBLE = {  # Zoho field type -> HubSpot types it may go into, and the transform it needs
    "text": {"string": None, "text": None}, "textarea": {"text": None, "string": None}, "url": {"string": "domain_from_url"},
    "email": {"email": "lower"}, "phone": {"phone": None}, "currency": {"number": "money"}, "date": {"date": "date_dmy"},
    "picklist": {"enum": "picklist", "stage": "stage", "string": None}, "owner": {"owner": "owner"}, "lookup": {"association": "association"},
}
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)


# ---------------------------------------------------------------- transforms
GROUPED_DE = re.compile(r"[0-9]{1,3}(\.[0-9]{3})+(,[0-9]{1,2})?|[0-9]+,[0-9]{1,2}")   # 1.234.567,50 or 9,5
GROUPED_EN = re.compile(r"[0-9]{1,3}(,[0-9]{3})+(\.[0-9]{1,2})?")                 # 1,234,567.50
PLAIN = re.compile(r"[0-9]+(\.[0-9]+)?|\.[0-9]+")
MONTH_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def money(v):
    """'€12.000,00' (German locale), '1,234.50' or '12000.00' -> a number; None if it can't be read.
    A minus sign in front or behind and accounting brackets all mean a negative amount."""
    s = re.sub(r"[€\s]", "", str(v or ""))
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    elif s.startswith("-") or s.endswith("-"):
        neg, s = True, s[1:] if s.startswith("-") else s[:-1]
    if GROUPED_DE.fullmatch(s):
        s = s.replace(".", "").replace(",", ".")
    elif GROUPED_EN.fullmatch(s):
        s = s.replace(",", "")
    elif not PLAIN.fullmatch(s):
        return None
    n = round(float(s), 2)
    return -n if neg and n else n


def real_date(y, mo, d):
    leap = y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)
    return y >= 1 and 1 <= mo <= 12 and 1 <= d <= (28 if mo == 2 and not leap else MONTH_DAYS[mo - 1])


def date_dmy(v):
    m = re.fullmatch(r"([0-9]{1,2})/([0-9]{1,2})/([0-9]{4})", (v or "").strip())
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return f"{y:04d}-{mo:02d}-{d:02d}" if real_date(y, mo, d) else None


def domain_from_url(v):
    m = re.match(r"^(?:https?://)?(?:www\.)?([^/\s]+)", (v or "").strip().lower())
    return m.group(1) if m else None


# ---------------------------------------------------------------- the mapping check
def used_values(obj, field, export):
    from collections import Counter
    return Counter(r.get(field, "") for r in export[OBJECTS[obj]] if r.get(field, "") != "")


def check_mapping(m, export=None):
    """Returns {obj: [issue]}, plus 'stages' and 'owners'. Issue: {level, field, text, fix?}."""
    out, export = {o: [] for o in OBJECTS}, export or EXPORT
    for obj, rows in m["fields"].items():
        tgt, seen = HUBSPOT[obj], {}
        for r in rows:
            out[obj] += [dict(i, to=r["to"]) for i in _check_row(obj, r, m, export, seen)]
        mapped = {r["to"] for r in rows} | set(m.get("constants", {}).get(obj, {}))
        for t, spec in tgt.items():
            if spec.get("required") and t not in mapped:
                fix = {"constant": {t: PIPELINE["id"]}} if spec["type"] == "pipeline" else None
                out[obj].append({"level": "block", "field": t, "to": t, "text": f"Every HubSpot {ONE[obj]} needs {t}, and nothing maps to it.", "fix": fix})
    out["stages"] = check_stages(m["stages"])
    out["owners"] = check_owners(m["owners"], m.get("approved_owners", {}))
    return out


def _check_row(obj, r, m, export, seen):
    """What is wrong with one line of the mapping. `seen` holds the properties earlier lines write to."""
    out, src_types, tgt = [], ZOHO_FIELDS[OBJECTS[obj]], HUBSPOT[obj]
    f, t, tf = r["from"], r["to"], r.get("transform", "none")
    if tf == "formula" and t in tgt:
        out = _check_formula(obj, r, seen, export)
        seen.setdefault(t, f)
        return out
    if f not in src_types:
        out.append({"level": "block", "field": f, "text": f"{f} isn't in the Zoho export."})
        return out
    if t not in tgt:
        out.append({"level": "block", "field": f, "text": f"HubSpot has no {ONE[obj]} property called {t}."})
        return out
    ok = COMPATIBLE.get(src_types[f], {})
    if tgt[t]["type"] not in ok:
        out.append({"level": "block", "field": f, "text": f"A Zoho {src_types[f]} can't go into a HubSpot {tgt[t]['type']} property ({t})."})
        return out
    need = ok[tgt[t]["type"]]
    if need and tf != need:
        out.append({"level": "block", "field": f, "text": f"{f} needs the {need} transform to fit {t}.", "fix": {"transform": need}})
    if t in seen and not r.get("merge"):
        out.append({"level": "block", "field": f, "text": f"{f} and {seen[t]} both go into {t}; one would overwrite the other.",
                         "fix": {"suggest": _free_target(obj, t, m)}})
    seen.setdefault(t, f)
    if tf == "picklist":
        vals = used_values(obj, f, export)
        opts = tgt[t].get("options", [])
        bad = {k: n for k, n in vals.items() if r.get("values", {}).get(k) not in opts}
        if bad:
            out.append({"level": "block", "field": f, "text": f"{len(bad)} {f} value{'s' if len(bad) != 1 else ''} with no valid {t} option: " +
                             ", ".join(f"{k} ({n} records)" for k, n in sorted(bad.items())) + "."})
        if t == "hs_lead_status" and f == "Lead_Source":
            out.append({"level": "block", "field": f, "text": "Lead source is where a lead came from; hs_lead_status is how far sales got. They mean different things.",
                             "fix": {"to": "lead_source"}})
    mx = tgt[t].get("max")
    if mx:
        long = sum(1 for rec in export[OBJECTS[obj]] if len(rec.get(f, "")) > mx)
        if long:
            out.append({"level": "warn", "field": f, "text": f"{long} record{'s' if long != 1 else ''} longer than {mx} characters would be cut in {t}."})
    return out


def _check_formula(obj, r, seen, export):
    """A formula has to fit the property for every record, not only in its types."""
    f, t, spec = r["from"], r["to"], HUBSPOT[obj][r["to"]]

    def issue(level, text):
        return {"level": level, "field": f, "to": t, "text": text}

    try:
        got = F.trial(r.get("formula") or "", ZOHO_FIELDS[OBJECTS[obj]], spec, export[OBJECTS[obj]])
    except F.FormulaError as e:
        return [issue("block", f"{t}: {e.text}")]
    out, bad = [], {}
    if t in seen:
        out.append(issue("block", f"{f} and {seen[t]} both go into {t}; one would overwrite the other."))
    for row in got["rows"]:
        if row["state"] == "refused" and spec["type"] == "enum":
            bad[row["value"]] = bad.get(row["value"], 0) + 1
    if bad:
        out.append(issue("block", f"{len(bad)} value{'s' if len(bad) != 1 else ''} with no {t} option: " +
                         ", ".join(f"{k} ({n} records)" for k, n in sorted(bad.items())[:6]) + "."))
    elif got["totals"]["refused"]:
        out.append(issue("warn", f"{got['totals']['refused']} records give a value {t} can't keep as it is."))
    if got["totals"]["failed"]:
        out.append(issue("warn", f"The formula can't read {got['totals']['failed']} records."))
    return out


def reads(row):
    """The source fields a mapping row reads."""
    if row.get("transform") == "formula":
        try:
            return F.fields_of(F.parse(row.get("formula") or ""))
        except F.FormulaError:
            return []
    return [row["from"]]


def _free_target(obj, t, m):
    used = {r["to"] for r in m["fields"][obj]}
    for cand, spec in HUBSPOT[obj].items():
        if cand not in used and spec["type"] == HUBSPOT[obj][t]["type"]:
            return cand
    return None


def check_stages(stages):
    out = []
    for z, p in ZOHO_STAGES.items():
        h = stages.get(z)
        if h not in PIPELINE["stages"]:
            out.append({"level": "block", "field": z, "text": f"Zoho stage {z} has no HubSpot stage."})
            continue
        hp = PIPELINE["stages"][h]["p"]
        if (p == 100) != (hp == 1.0) or (p == 0) != (hp == 0.0):
            out.append({"level": "block", "field": z, "text": f"{z} ({p}%) would become {PIPELINE['stages'][h]['label']} ({int(hp * 100)}%): won and lost must stay won and lost.",
                        "fix": {"stage": "closedwon" if p == 100 else "closedlost" if p == 0 else None}})
    opens = sorted((p, PIPELINE["stages"][stages[z]]["p"]) for z, p in ZOHO_STAGES.items() if 0 < p < 100 and stages.get(z) in PIPELINE["stages"])
    if any(b[1] < a[1] for a, b in zip(opens, opens[1:])):
        out.append({"level": "warn", "field": "order", "text": "Open stages don't keep their order: a later Zoho stage lands on an earlier HubSpot stage."})
    return out


def check_owners(owners, approved=None):
    approved = approved or {}
    out = []
    by_email = {e: i for i, e in HUBSPOT_OWNERS.items()}
    for z, email in ZOHO_OWNERS.items():
        exact = by_email.get(email)
        h = owners.get(z)
        if exact:
            if h != exact:
                out.append({"level": "block", "field": z, "text": f"{email} exists in HubSpot as user {exact}, but the mapping sends their records to {HUBSPOT_OWNERS.get(h, h)}.", "fix": {"owner": exact}})
            continue
        if h and h in HUBSPOT_OWNERS and approved.get(z) == h:
            out.append({"level": "info", "field": z, "text": f"{email} has no HubSpot user; their records go to {HUBSPOT_OWNERS[h]}, approved."})
        elif h and h in HUBSPOT_OWNERS:
            out.append({"level": "block", "field": z, "text": f"{email} has no HubSpot user. Sending their records to {HUBSPOT_OWNERS[h]} is a guess; someone must approve it.",
                        "fix": {"approve_owner": h}})
        elif not h:
            out.append({"level": "block", "field": z, "text": f"{email} has no HubSpot user and no one is chosen for their records."})
    return out


def blocking(issues):
    return [dict(i, where=k) for k, lst in issues.items() for i in lst if i["level"] == "block"]
