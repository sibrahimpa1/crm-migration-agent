"""The same person entered twice. HubSpot keeps one contact per email, so records that share one are
always merged; records that only look alike are offered for a decision. Whatever is merged, every
property is chosen by a rule (the newest value that isn't empty, unless told otherwise) and any single
value can be picked by hand, so nothing the other records held is lost without somebody seeing it.

The rules and decisions live in the mapping under "dedupe", so they are signed off with it:
    {"rules": {"jobtitle": "longest"}, "merge": [["C003", "C004"]], "separate": [["C063", "C064"]],
     "pick": {"C005": {"phone": "C076"}}}
web/engine.js holds the same code for the page."""
from __future__ import annotations

import re
import unicodedata

from .data import HUBSPOT
from .matching import fold

RULES = {"newest": "Newest", "oldest": "Oldest", "longest": "Longest", "main": "From the main record"}
DEFAULT_RULE = "newest"
KEYS = ("zoho_id",)                 # never merged: the main record keeps its own
LIKELY = 60


def _name(v):
    return "".join(c for c in fold(v) if c == " " or unicodedata.category(c)[0] in "LM").strip()


def _near(a, b):
    """One letter changed, added, left out."""
    if a == b or abs(len(a) - len(b)) > 1 or min(len(a), len(b)) < 4:
        return a == b
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:] == b[i + 1:]


def _mobile(p):
    """The person's own number. One that is also their phone may be the office line, which colleagues share."""
    m, office = (re.sub(r"[^0-9]", "", p.get(k) or "") for k in ("mobilephone", "phone"))
    return "" if m == office else m


def evidence(a, b):
    """(score, why, why not) for two converted contacts."""
    score, pro, con = 0, [], []
    fa, fb, la, lb = _name(a.get("firstname")), _name(b.get("firstname")), _name(a.get("lastname")), _name(b.get("lastname"))
    ea, eb, ma, mb = a.get("email"), b.get("email"), _mobile(a), _mobile(b)
    if ea and ea == eb:
        return 100, ["Same email"], []
    if la and la == lb and fa and fa == fb:
        score, pro = 50, ["Same name"]
    elif la and la == lb and fa and fb and fa[0] == fb[0] and 1 in (len(fa), len(fb)):
        score, pro = 35, ["Same last name and initial"]
    elif la and lb and _near(la, lb) and fa and fa == fb:
        score, pro = 35, ["Last names one letter apart"]
    if ma and ma == mb:
        score += 60
        pro.append("Same mobile")
    if a.get("company_zoho_id") and a.get("company_zoho_id") == b.get("company_zoho_id"):
        score += 30
        pro.append("Same company")
    if ea and eb:
        score -= 5
        con.append("Different emails")
    if ma and mb and ma != mb:
        score -= 15
        con.append("Different mobiles")
    return score, pro, con


def _pairs(rows, chosen=()):
    """Every pair worth comparing: the two share an email, a mobile or a company, or a person decided on them."""
    seen, out, where = {}, [], {r["id"]: i for i, r in enumerate(rows)}
    for r in rows:
        p = r["props"]
        for k in (("e", p.get("email")), ("m", _mobile(p)), ("c", p.get("company_zoho_id"))):
            if k[1]:
                seen.setdefault(k, []).append(r["id"])
    done = set()
    chosen = [sorted(p, key=where.get) for p in chosen if all(i in where for i in p)]
    for ids in [*seen.values(), *chosen]:
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                if (a, b) not in done:
                    done.add((a, b))
                    out.append((a, b))
    return sorted(out, key=lambda x: (where[x[0]], where[x[1]]))


class _Sets:
    def __init__(self, ids):
        self.up = {i: i for i in ids}
        self.order = {i: n for n, i in enumerate(ids)}

    def find(self, i):
        while self.up[i] != i:
            i = self.up[i]
        return i

    def join(self, a, b):
        a, b = sorted((self.find(a), self.find(b)), key=self.order.get)
        self.up[b] = a                                         # the earliest record in the export stays the main one


def has_pair(pairs, a, b):
    return any(set(p) == {a, b} for p in pairs)


def find(rows, dd):
    """Groups of records that are, or may be, one person:
    [{main, members, state, merged, pairs: [{a, b, score, why, but, state}]}] in the order of the export."""
    by = {r["id"]: r for r in rows}
    sets, near = _Sets(list(by)), _Sets(list(by))
    pairs = []
    for a, b in _pairs(rows, [*dd.get("merge", []), *dd.get("separate", [])]):
        score, why, but = evidence(by[a]["props"], by[b]["props"])
        chosen, apart = has_pair(dd.get("merge", []), a, b), has_pair(dd.get("separate", []), a, b)
        if score < LIKELY and not chosen and not apart:
            continue
        state = "same email" if why == ["Same email"] else "merge" if chosen else "separate" if apart else "open"
        pairs.append({"a": a, "b": b, "score": score, "why": why, "but": but, "state": state})
        near.join(a, b)
        if state in ("same email", "merge"):
            sets.join(a, b)
    groups = {}
    for p in pairs:
        groups.setdefault(near.find(p["a"]), []).append(p)
    out = []
    for main in sorted(groups, key=near.order.get):
        members = [i for i in by if near.find(i) == main]
        clusters = {}
        for i in members:
            clusters.setdefault(sets.find(i), []).append(i)
        states = {p["state"] for p in groups[main]}
        for p in groups[main]:                                 # joined through a third record: nothing left to decide
            if p["state"] == "open" and sets.find(p["a"]) == sets.find(p["b"]):
                p["state"] = "merge"
        open_ = any(p["state"] == "open" for p in groups[main])
        out.append({"main": main, "members": members, "merged": [c for c in clusters.values() if len(c) > 1], "pairs": groups[main],
                    "state": "open" if open_ else "same email" if states == {"same email"} else "decided"})
    return out


def problems(groups):
    """A pair kept apart that ends up in one contact through other records."""
    out = []
    for g in groups:
        for p in g["pairs"]:
            if p["state"] == "separate" and any(p["a"] in c and p["b"] in c for c in g["merged"]):
                out.append(f"{p['a']} and {p['b']} are kept separate, but both are merged with another record.")
    return out


def golden(ids, by, modified, dd):
    """(properties, {property: {from, rule, options}}) of the one contact these records become.
    Only properties where the records differ are explained."""
    main, props, notes = ids[0], dict(by[ids[0]]["props"]), {}
    pos = {i: n for n, i in enumerate(ids)}
    for p in HUBSPOT["contacts"]:
        if p in KEYS:
            continue
        have = [i for i in ids if by[i]["props"].get(p) not in (None, "")]
        if not have:
            continue
        rule = dd.get("rules", {}).get(p, DEFAULT_RULE)
        pick = dd.get("pick", {}).get(main, {}).get(p)
        if pick in have:
            win, rule = pick, "picked"
        elif rule == "newest":
            win = max(have, key=lambda i: (modified.get(i, ""), -pos[i]))
        elif rule == "oldest":
            win = min(have, key=lambda i: (modified.get(i, ""), pos[i]))
        elif rule == "longest":
            win = max(have, key=lambda i: (len(str(by[i]["props"][p])), -pos[i]))
        else:
            win = have[0]
        props[p] = by[win]["props"][p]
        if len({str(by[i]["props"].get(p) or "") for i in ids}) > 1:
            notes[p] = {"from": win, "rule": rule, "options": [{"id": i, "value": by[i]["props"].get(p)} for i in ids]}
    return props, notes


def merge(rows, m, records):
    """Fold the merged records into their main one, in place. Returns the groups."""
    dd = m.get("dedupe") or {}
    by = {r["id"]: r for r in rows}
    modified = {r["id"]: r.get("Modified") or "" for r in records}
    groups = find(rows, dd)
    for g in groups:
        for ids in g["merged"]:
            main = by[ids[0]]
            main["props"], main["golden"] = golden(ids, by, modified, dd)
            taken = {}
            for p, n in main["golden"].items():
                if n["from"] != ids[0]:
                    taken.setdefault(n["from"], []).append(p)
            main["problems"] = [x for x in main["problems"] if not (x["level"] == "error" and x["text"].startswith("HubSpot requires")
                                                                    and main["props"].get(x["field"]) not in (None, ""))]
            main["problems"].append({"level": "info", "field": "merge", "text": f"One contact from {', '.join(map(str, ids))}." + "".join(
                f" {i} gives {', '.join(ps)}." for i, ps in sorted(taken.items()))})
            for i in ids[1:]:
                by[i]["merged_into"] = ids[0]
                by[i]["problems"] = [dict(p, level="warn") if p["level"] == "error" else p for p in by[i]["problems"]]      # it isn't sent on its own
                same = by[i]["props"].get("email") and by[i]["props"].get("email") == by[ids[0]]["props"].get("email")
                by[i]["problems"].append({"level": "warn", "field": "Email" if same else "merge", "text":
                                          f"Same email as {ids[0]}; HubSpot keeps one contact, so the two are merged." if same else f"Merged into {ids[0]}."})
    return groups
