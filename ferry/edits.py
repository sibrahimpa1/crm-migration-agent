"""Every way a mapping can be changed, as plain data, so a change made on the page, through the API or
replayed after a restart is the same change:

    {"do": "field", "obj": "contacts", "from": "Mobile", "to": "mobilephone", "transform": "none"}
    {"do": "field", "obj": "contacts", "from": "Mobile", "to": "mobilephone", "transform": "formula", "formula": "..."}
    {"do": "remove", "obj": "contacts", "to": "mobilephone"}
    {"do": "value", "obj": "companies", "to": "industry", "value": "Facilities", "option": "OTHER"}
    {"do": "constant" | "fill", "obj": "deals", "to": "closedate", "value": "2026-12-31"}
    {"do": "stage", "stage": "Closed Lost to Competition", "to": "closedlost"}
    {"do": "owner", "owner": "z1", "to": "101"}
    {"do": "pair", "a": "C003", "b": "C004", "as": "merge" | "separate" | null}
    {"do": "rule", "to": "jobtitle", "rule": "longest"}   {"do": "pick", "main": "C005", "to": "phone", "from": "C076"}

web/engine.js holds the same code for the page."""
from .data import EXPORT, HUBSPOT, HUBSPOT_OWNERS, PIPELINE, ZOHO_FIELDS, ZOHO_OWNERS, ZOHO_STAGES
from .dedupe import RULES
from .formula import MAX_CHARS
from .mapping import COMPATIBLE, OBJECTS

TRANSFORMS = ("none", "lower", "money", "date_dmy", "domain_from_url", "picklist", "stage", "owner", "association", "formula")


class BadEdit(ValueError):
    pass


def _one_of(v, options, what):
    if not isinstance(v, str) or v not in options:
        raise BadEdit(f"Unknown {what}: {str(v)[:60]}.")
    return v


def fitting(obj, field, to):
    """The fixed transform this field needs to fit this property."""
    return COMPATIBLE.get(ZOHO_FIELDS[OBJECTS[obj]][field], {}).get(HUBSPOT[obj][to]["type"]) or "none"


def apply(m, c):
    """Change the mapping in place. BadEdit if the change names something that doesn't exist."""
    do = c.get("do")
    if do in ("field", "remove", "value", "constant", "fill"):
        obj = _one_of(c.get("obj"), OBJECTS, "object")
        to = _one_of(c.get("to"), [t for t in HUBSPOT[obj] if t != "zoho_id"], "property")
        rows = m["fields"][obj]
        at = next((i for i, r in enumerate(rows) if r["to"] == to), None)
    if do == "field":
        f = _one_of(c.get("from"), ZOHO_FIELDS[OBJECTS[obj]], "source field")
        row = {"from": f, "to": to, "transform": _one_of(c.get("transform") or fitting(obj, f, to), TRANSFORMS, "transform")}
        if row["transform"] == "formula":
            if not isinstance(c.get("formula"), str) or len(c["formula"]) > MAX_CHARS:
                raise BadEdit(f"A formula is text of up to {MAX_CHARS} characters.")
            row["formula"] = c["formula"]
        old = rows[at] if at is not None else None
        if row["transform"] == "picklist":
            row["values"] = dict(old["values"]) if old and old["from"] == f and old.get("values") else same_values(obj, f, to)
        if c.get("was"):                                       # the line is dragged from one property to another
            src = next((i for i, r in enumerate(rows) if r["to"] == c["was"] and r["from"] == f), None)
            if src is not None and src != at:
                rows[src] = row
                return
        if at is None:
            rows.append(row)
        else:
            rows[at] = row
    elif do == "remove":
        if at is None:
            raise BadEdit(f"Nothing goes into {to}.")
        del rows[at]
    elif do == "value":
        if at is None or rows[at].get("transform") != "picklist":
            raise BadEdit(f"{to} has no value list.")
        values = dict(rows[at].get("values") or {})
        if c.get("option"):
            values[str(c.get("value"))] = _one_of(c["option"], HUBSPOT[obj][to].get("options", []), "option")
        else:
            values.pop(str(c.get("value")), None)
        rows[at]["values"] = values
    elif do in ("constant", "fill"):
        kept = m.setdefault("constants" if do == "constant" else "fill_empty", {}).setdefault(obj, {})
        if c.get("value") in (None, ""):
            kept.pop(to, None)
        elif not isinstance(c["value"], str) or len(c["value"]) > 255 or not _keeps(HUBSPOT[obj][to], c["value"]):
            raise BadEdit(f"{to} can't hold {str(c['value'])[:60]}.")
        else:
            kept[to] = c["value"]
    elif do == "stage":
        m["stages"][_one_of(c.get("stage"), ZOHO_STAGES, "stage")] = _one_of(c.get("to"), PIPELINE["stages"], "HubSpot stage")
    elif do == "owner":
        z = _one_of(c.get("owner"), ZOHO_OWNERS, "owner")
        m["owners"][z] = _one_of(c.get("to"), HUBSPOT_OWNERS, "HubSpot user") if c.get("to") else ""
        m.get("approved_owners", {}).pop(z, None)
    elif do == "pair":
        ids = [r["id"] for r in EXPORT["Contacts"]]
        a, b = _one_of(c.get("a"), ids, "contact"), _one_of(c.get("b"), ids, "contact")
        if a == b or c.get("as") not in ("merge", "separate", None):
            raise BadEdit("Merge two contacts or keep them separate.")
        dd = m.setdefault("dedupe", {})
        for k in ("merge", "separate"):
            dd[k] = [p for p in dd.get(k, []) if set(p) != {a, b}]
        if c.get("as"):
            dd[c["as"]].append(sorted((a, b), key=ids.index))
    elif do == "rule":
        to = _one_of(c.get("to"), [t for t in HUBSPOT["contacts"] if t != "zoho_id"], "property")
        m.setdefault("dedupe", {}).setdefault("rules", {})[to] = _one_of(c.get("rule"), RULES, "rule")
    elif do == "pick":
        ids = [r["id"] for r in EXPORT["Contacts"]]
        main, to = _one_of(c.get("main"), ids, "contact"), _one_of(c.get("to"), [t for t in HUBSPOT["contacts"] if t != "zoho_id"], "property")
        picks = m.setdefault("dedupe", {}).setdefault("pick", {}).setdefault(main, {})
        if c.get("from"):
            picks[to] = _one_of(c["from"], ids, "contact")
        else:
            picks.pop(to, None)
    else:
        raise BadEdit("Unknown change.")


def _keeps(spec, v):
    from .mapping import real_date
    if spec["type"] == "date":
        p = v.split("-")
        return len(p) == 3 and [len(x) for x in p] == [4, 2, 2] and all(x.isdigit() and x.isascii() for x in p) and real_date(*map(int, p))
    if spec["type"] == "enum":
        return v in spec["options"]
    if spec["type"] == "stage":
        return v in PIPELINE["stages"]
    if spec["type"] == "pipeline":
        return v == PIPELINE["id"]
    if spec["type"] == "owner":
        return v in HUBSPOT_OWNERS
    return spec["type"] in ("string", "text", "phone")


def same_values(obj, field, to):
    """Source values that are an option already, whatever their case."""
    options = {o.lower(): o for o in HUBSPOT[obj][to].get("options", [])}
    used = {r.get(field, "") for r in EXPORT[OBJECTS[obj]]}
    return {v: options[v.lower()] for v in sorted(used) if v and v.lower() in options}
