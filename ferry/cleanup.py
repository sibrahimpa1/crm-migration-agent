"""Data cleanup before the move. Rules in code read the export and propose changes, each with the
record, field, value before and after, and why. Nothing changes until a person applies a preview:
the preview has a token (a hash of exactly these changes), and applying a stale token is refused,
so what was reviewed is what is written. An applied cleanup can be undone as a whole.

The cleaned export is what the rehearsal and the load read, so a fix here removes the warning or
error there. Rules only touch values they can fix with certainty; a guess (a last name read from the
email address) is marked "suggested" and can be left out of the apply."""
from __future__ import annotations

import copy
import hashlib
import json
import re

from .data import EXPORT

RULES = {
    "email_double_at": {"label": "Email with a doubled @", "kind": "fix", "fields": {"Contacts": ["Email"]},
                        "why": "An old import doubled the @; the address is otherwise valid, so one is removed."},
    "email_case": {"label": "Email with capitals or spaces", "kind": "fix", "fields": {"Contacts": ["Email"]},
                   "why": "HubSpot deduplicates on the exact email, so it is trimmed and lower-cased."},
    "phone_e164": {"label": "Phone not in international format", "kind": "format",
                   "fields": {"Accounts": ["Phone"], "Contacts": ["Phone", "Mobile"]},
                   "why": "HubSpot calling and the WhatsApp integration need E.164: a plus and digits only."},
    "repeated_text": {"label": "Text repeated by an old import", "kind": "fix",
                      "fields": {"Accounts": ["Description"], "Contacts": ["Title"]},
                      "why": "The same sentence repeated two or more times is kept once."},
    "last_name_from_email": {"label": "Last name missing, readable from the email", "kind": "suggested", "fields": {"Contacts": ["Last_Name"]},
                             "why": "The email is first.last@ and the first part matches the first name, so the second part is offered as the last name."},
}
ORDER = list(RULES)


def e164(v):
    """'+31 10 620 4111' -> '+31106204111'. Only numbers that already carry a country code are changed."""
    s = (v or "").strip()
    if not s.startswith("+"):
        return None                      # no country code: a person has to say which country
    digits = re.sub(r"[\s\-().]", "", s[1:].replace("(0)", ""))   # "(0)" is the trunk zero, dropped in E.164
    if not re.fullmatch(r"[1-9][0-9]{7,14}", digits):
        return None
    out = "+" + digits
    return out if out != s else None


def collapse_repeats(v):
    """A text made of the same run of sentences or clauses repeated is kept once."""
    s = (v or "").strip()
    parts = [p for p in re.split(r"(?<=[.,;])\s+", s) if p]
    norm = [p.rstrip(".,; ") for p in parts]
    n = len(parts)
    for size in range(1, n // 2 + 1):
        if n % size == 0 and norm == norm[:size] * (n // size):
            out = " ".join(parts[:size]).rstrip(",; ")
            return out if out != s else None
    return None


def _fix(rule, field, rec):
    v = rec.get(field, "")
    if rule == "email_double_at":
        t = v.replace("@@", "@")
        return t if t != v and t.count("@") == 1 else None
    if rule == "email_case":
        t = v.strip().lower()
        return t if v and t != v and "@@" not in v else None
    if rule == "phone_e164":
        return e164(v)
    if rule == "repeated_text":
        return collapse_repeats(v)
    if rule == "last_name_from_email":
        email = rec.get("Email", "").replace("@@", "@")
        local = email.split("@")[0] if "@" in email else ""
        bits = local.split(".")
        if v or len(bits) != 2 or bits[0] != rec.get("First_Name", "").lower() or not bits[1].isalpha():
            return None
        return bits[1].capitalize()
    return None


def scan(export=None, rules=None):
    """Every change the rules would make, in a stable order."""
    export = export or EXPORT
    out = []
    for rule in rules or ORDER:
        for obj, fields in RULES[rule]["fields"].items():
            for rec in export[obj]:
                for f in fields:
                    after = _fix(rule, f, rec)
                    if after is not None:
                        out.append({"rule": rule, "kind": RULES[rule]["kind"], "obj": obj, "id": rec["id"], "field": f,
                                    "before": rec.get(f, ""), "after": after})
    return out


def token(changes):
    raw = json.dumps([[c["rule"], c["obj"], c["id"], c["field"], c["before"], c["after"]] for c in changes], ensure_ascii=False)
    return "cln_" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def preview(export=None, rules=None):
    changes = scan(export, rules)
    by_rule = {}
    for c in changes:
        by_rule.setdefault(c["rule"], {"rule": c["rule"], "label": RULES[c["rule"]]["label"], "kind": RULES[c["rule"]]["kind"],
                                       "why": RULES[c["rule"]]["why"], "count": 0})["count"] += 1
    return {"token": token(changes), "changes": changes, "rules": [by_rule[r] for r in ORDER if r in by_rule], "selected": list(rules or ORDER)}


def apply(export, changes):
    """A copy of the export with the changes written in. Every change must still match its 'before'."""
    out = copy.deepcopy(export)
    index = {(o, r["id"]): r for o in out for r in out[o]}
    for c in changes:
        rec = index[(c["obj"], c["id"])]
        if rec.get(c["field"], "") != c["before"]:
            raise ValueError(f"{c['obj']} {c['id']} {c['field']} changed since the preview.")
        rec[c["field"]] = c["after"]
    return out


def undo(export, changes):
    out = copy.deepcopy(export)
    index = {(o, r["id"]): r for o in out for r in out[o]}
    for c in reversed(changes):
        index[(c["obj"], c["id"])][c["field"]] = c["before"]
    return out
