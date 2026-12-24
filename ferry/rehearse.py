"""The dry run: every record goes through the mapping exactly as the load would send it,
and every record that would fail, lose data or merge is listed before anything is written."""
import functools

from . import dedupe
from . import formula as F
from . import mapping as M
from .data import EXPORT, HUBSPOT, ZOHO_FIELDS, ZOHO_OWNERS

ORDER = ["companies", "contacts", "deals"]


def convert(obj, rec, m):
    """One Zoho record -> (HubSpot properties, problems). Problem: {level, field, text}."""
    props, probs = {"zoho_id": rec["id"]}, []
    tgt = HUBSPOT[obj]
    for r in m["fields"][obj]:
        f, t, tf = r["from"], r["to"], r.get("transform", "none")
        if tf == "formula":
            if t in tgt:
                _formula(obj, r, rec, props, probs)
            continue
        raw = rec.get(f, "")
        if raw in ("", None) or t not in tgt:   # an unknown target is already blocked by the mapping check
            continue
        v = raw
        if tf == "money":
            v = M.money(raw)
            if v is None:
                probs.append({"level": "error", "field": f, "text": f"Can't read the amount “{raw}”."})
                continue
        elif tf == "date_dmy":
            v = M.date_dmy(raw)
            if v is None:
                probs.append({"level": "error", "field": f, "text": f"Can't read the date “{raw}”."})
                continue
        elif tf == "domain_from_url":
            v = M.domain_from_url(raw)
        elif tf == "lower":
            v = raw.strip().lower()
        elif tf == "picklist":
            v = r.get("values", {}).get(raw)
            if v is None or v not in tgt[t].get("options", []):
                probs.append({"level": "warn", "field": f, "text": f"“{raw}” has no {t} option; the field is left empty."})
                continue
        elif tf == "stage":
            v = m["stages"].get(raw)
        elif tf == "owner":
            v = m["owners"].get(raw)
            if raw in m["owners"] and ZOHO_OWNERS[raw] and m.get("approved_owners", {}).get(raw) == v and v:
                probs.append({"level": "info", "field": f, "text": "Owner has left; records go to the approved replacement."})
        elif tf == "association":
            v = raw
        if t in props and t != "zoho_id":
            if r.get("merge") == "first_non_empty":
                continue
            probs.append({"level": "warn", "field": f, "text": f"Overwrites the {t} value from another field."})
        mx = tgt[t].get("max")
        if mx and isinstance(v, str) and len(v) > mx:
            probs.append({"level": "warn", "field": f, "text": f"Cut from {len(v)} to {mx} characters."})
            v = v[:mx]
        if tgt[t]["type"] == "email" and not M.EMAIL.match(v):
            probs.append({"level": "warn", "field": f, "text": f"“{raw}” isn't a valid email; the contact is imported without one and can't be deduplicated."})
            continue
        props[t] = v
    for t, c in m.get("constants", {}).get(obj, {}).items():
        props.setdefault(t, c)
    for t, c in m.get("fill_empty", {}).get(obj, {}).items():   # a default the operator chose for blanks
        if props.get(t) in (None, ""):
            props[t] = c
            probs.append({"level": "warn", "field": t, "text": f"{t} was empty; filled with {c}, the default the operator chose."})
    for t, spec in tgt.items():
        if spec.get("required") and props.get(t) in (None, ""):
            probs.append({"level": "error", "field": t, "text": f"HubSpot requires {t}, and this record has none."})
    return props, probs


@functools.lru_cache(maxsize=256)
def _compiled(src, obj, t):
    return F.check(src, ZOHO_FIELDS[M.OBJECTS[obj]], HUBSPOT[obj][t])[0]


def _formula(obj, r, rec, props, probs):
    f, t, spec = r["from"], r["to"], HUBSPOT[obj][r["to"]]
    try:
        v = F.run(_compiled(r.get("formula") or "", obj, t), rec)
    except F.FormulaError as e:
        probs.append({"level": "error", "field": f, "text": f"{t}: {e.text}"})
        return
    if v in (None, ""):
        return
    why = F.refusal(spec, v)
    if why and spec["type"] in ("enum", "email"):
        probs.append({"level": "warn", "field": f, "text": f"“{v[:80]}” is {why} for {t}; the field is left empty."})
        return
    if t in props:
        probs.append({"level": "warn", "field": f, "text": f"Overwrites the {t} value from another field."})
    if why:
        probs.append({"level": "warn", "field": f, "text": f"Cut from {len(v)} to {spec['max']} characters."})
        v = v[:spec["max"]]
    props[t] = v


def rehearse(m, export=None):
    """The export defaults to the raw one; the service passes the cleaned export.
    {obj: [{id, props, problems, status, merged_into?}]} plus totals. Companies first, so links can be checked."""
    out, totals = {}, {}
    ids = {}
    for obj in ORDER:
        rows, records = [], (export or EXPORT)[M.OBJECTS[obj]]
        for rec in records:
            props, probs = convert(obj, rec, m)
            link = props.get("company_zoho_id")
            if link and link not in ids.get("companies", set()):
                probs.append({"level": "warn", "field": "Account_ID", "text": f"Linked account {link} isn't in the export; imported without a company."})
                props.pop("company_zoho_id")
            rows.append({"id": rec["id"], "props": props, "problems": probs})
        if obj == "contacts":
            groups = dedupe.merge(rows, m, records)
        for row in rows:
            probs = row["problems"]
            row["status"] = "error" if any(p["level"] == "error" for p in probs) else "warn" if any(p["level"] == "warn" for p in probs) else "ok"
        lost = {r["id"] for r in rows if r["status"] == "error"}
        for row in rows:                                       # what is merged into a record that fails doesn't arrive either
            if row.get("merged_into") in lost:
                row["problems"].append({"level": "error", "field": "merge", "text": f"Merged into {row['merged_into']}, which would fail."})
                row["status"] = "error"
        ids[obj] = {r["id"] for r in rows if r["status"] != "error"}
        out[obj] = rows
        totals[obj] = {s: sum(1 for r in rows if r["status"] == s) for s in ("ok", "warn", "error")}
        totals[obj]["merged"] = sum(1 for r in rows if r.get("merged_into"))
    return {"objects": out, "totals": totals, "duplicates": groups}
