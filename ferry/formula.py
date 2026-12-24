"""Formulas for a field that needs more than a fixed transform:

    IF(EMPTY(Mobile), Phone, E164(Mobile, "31"))
    First_Name & " " & Last_Name
    ROUND(NUMBER(Amount, "de") * 1.21, 2)

A formula is parsed, its types are worked out, and only then is it run on records. There are no
loops, no regular expressions and no access to anything but the record's own fields, and length,
nesting and text size are capped, so a formula always finishes. web/formula.js is the same language
in the browser; tests/test_formula.py runs both on the same formulas."""
from __future__ import annotations

import difflib
import math
import re

MAX_CHARS, MAX_DEPTH, MAX_TEXT = 1000, 24, 65536
TOKEN = re.compile(r'\s*(?:([0-9]+(?:\.[0-9]+)?)|"((?:[^"]|"")*)"|([A-Za-z_][A-Za-z0-9_]*)|(<=|>=|<>|[=<>&+\-*/(),]))')
NAMES = {"text": "text", "number": "a number", "date": "a date", "bool": "yes or no", "empty": "nothing"}
# name: (argument types, fewest arguments, result, how to write it). "same": the arguments share a type and so does the result.
FUNCTIONS = {
    "IF": ("bool same same", 3, "same", "IF(test, then, else)"),
    "COALESCE": ("same*", 1, "same", "COALESCE(a, b, …)"),
    "EMPTY": ("any", 1, "bool", "EMPTY(value)"),
    "AND": ("bool*", 2, "bool", "AND(a, b, …)"),
    "OR": ("bool*", 2, "bool", "OR(a, b, …)"),
    "NOT": ("bool", 1, "bool", "NOT(test)"),
    "TRIM": ("text", 1, "text", "TRIM(text)"),
    "LOWER": ("text", 1, "text", "LOWER(text)"),
    "UPPER": ("text", 1, "text", "UPPER(text)"),
    "PROPER": ("text", 1, "text", "PROPER(text)"),
    "LEFT": ("text number", 2, "text", "LEFT(text, count)"),
    "RIGHT": ("text number", 2, "text", "RIGHT(text, count)"),
    "LEN": ("text", 1, "number", "LEN(text)"),
    "REPLACE": ("text text text", 3, "text", "REPLACE(text, find, with)"),
    "SPLIT": ("text text number", 3, "text", "SPLIT(text, separator, part)"),
    "CONTAINS": ("text text", 2, "bool", "CONTAINS(text, find)"),
    "JOIN": ("text*", 2, "text", "JOIN(separator, a, b, …)"),
    "MAP": ("text*", 3, "text", "MAP(value, from, to, …, otherwise)"),
    "NUMBER": ("text text", 1, "number", 'NUMBER(text, "de")'),
    "ROUND": ("number number", 1, "number", "ROUND(number, decimals)"),
    "DATE": ("text text", 2, "date", 'DATE(text, "DD/MM/YYYY")'),
    "DOMAIN": ("text", 1, "text", "DOMAIN(url)"),
    "E164": ("text text", 1, "text", 'E164(phone, "31")'),
}
FITS = {"text": ("string", "text", "phone", "email", "enum"), "number": ("number",), "date": ("date",)}
NEEDS = {"number": "a number", "date": "a date"}


class FormulaError(ValueError):
    def __init__(self, text, at=0):
        super().__init__(text)
        self.text, self.at = text, at


# ---------------------------------------------------------------- reading
def tokens(src):
    if len(src) > MAX_CHARS:
        raise FormulaError(f"A formula can have {MAX_CHARS} characters at most.", MAX_CHARS)
    out, i = [], 0
    while src[i:].strip():
        m = TOKEN.match(src, i)
        if not m:
            at = i + len(src[i:]) - len(src[i:].lstrip())
            raise FormulaError("This text has no closing quote." if src[at] == '"' else f"“{src[at]}” isn't part of a formula.", at)
        n, s, name, op = m.groups()
        at = m.start(1) if n is not None else m.start(2) - 1 if s is not None else m.start(3) if name else m.start(4)
        out.append(("num", float(n), at) if n is not None else ("text", s.replace('""', '"'), at) if s is not None else
                   ("name", name, at) if name else ("op", op, at))
        i = m.end()
    out.append(("end", "", len(src)))
    return out


def parse(src):
    toks, pos = tokens(src), [0]

    def peek(*ops):
        return toks[pos[0]][0] == "op" and toks[pos[0]][1] in ops

    def take():
        pos[0] += 1
        return toks[pos[0] - 1]

    def need(op, what):
        if not peek(op):
            raise FormulaError(what, toks[pos[0]][2])
        take()

    def binary(ops, below):
        def level(d):
            left = below(d)
            while peek(*ops):
                _, op, at = take()
                left = {"k": "op", "op": op, "a": left, "b": below(d), "at": at}
            return left
        return level

    def unary(d):
        if d > MAX_DEPTH:
            raise FormulaError("Too many levels of brackets.", toks[pos[0]][2])
        if peek("-"):
            at = take()[2]
            return {"k": "neg", "a": unary(d + 1), "at": at}
        kind, v, at = take()
        if kind in ("num", "text"):
            return {"k": kind, "v": v, "at": at}
        if kind == "op" and v == "(":
            e = expr(d + 1)
            need(")", "A closing bracket is missing.")
            return e
        if kind != "name":
            raise FormulaError("The formula ends too early." if kind == "end" else f"“{v}” can't stand here.", at)
        if not peek("("):
            return {"k": "field", "v": v, "at": at}
        take()
        args = []
        if not peek(")"):
            args.append(expr(d + 1))
            while peek(","):
                take()
                args.append(expr(d + 1))
        need(")", "A closing bracket is missing.")
        return {"k": "call", "v": v.upper(), "args": args, "at": at}

    expr = binary(("=", "<>", "<", ">", "<=", ">="), binary(("&",), binary(("+", "-"), binary(("*", "/"), unary))))
    if toks[0][0] == "end":
        raise FormulaError("Write a formula.", 0)
    tree = expr(0)
    if toks[pos[0]][0] != "end":
        raise FormulaError(f"“{text(toks[pos[0]][1])}” can't stand here.", toks[pos[0]][2])
    return tree


def fields_of(tree):
    """The source fields a formula reads, in the order it names them."""
    if tree["k"] == "field":
        return [tree["v"]]
    kids = tree.get("args") or [tree[x] for x in ("a", "b") if x in tree]
    return list(dict.fromkeys(f for k in kids for f in fields_of(k)))


# ---------------------------------------------------------------- types
def _closest(word, options):
    near = difflib.get_close_matches(word.lower(), [o.lower() for o in options], 1, 0.6)
    return next((o for o in options if near and o.lower() == near[0]), None)


def type_of(tree, fields):
    """'text', 'number', 'date', 'bool' or 'empty'. Raises FormulaError at the first thing that doesn't fit."""
    k, at = tree["k"], tree["at"]
    if k == "num":
        return "number"
    if k == "text":
        return "text"
    if k == "field":
        if tree["v"] not in fields:
            raise FormulaError(f"There is no field called {tree['v']}.", at)
        return "text"                                          # an export is text until a function reads it
    if k == "neg":
        _want(tree["a"], "number", fields, "-")
        return "number"
    if k == "op":
        op = tree["op"]
        if op == "&":
            for side in (tree["a"], tree["b"]):
                if type_of(side, fields) == "bool":
                    raise FormulaError("Yes or no can't be joined to text. Use IF to choose a text.", side["at"])
            return "text"
        if op in "+-*/":
            _want(tree["a"], "number", fields, op)
            _want(tree["b"], "number", fields, op)
            return "number"
        a, b = type_of(tree["a"], fields), type_of(tree["b"], fields)
        if a != b:
            raise FormulaError(f"This compares {NAMES[a]} with {NAMES[b]}.", at)
        if a == "bool":
            raise FormulaError("Compare values here, not yes or no.", at)
        return "bool"
    name, args = tree["v"], tree["args"]
    if name not in FUNCTIONS:
        raise FormulaError(f"There is no function called {name}.", at)
    spec, fewest, result, how = FUNCTIONS[name]
    spec = spec.split()
    many = spec[0].endswith("*")
    if len(args) < fewest or (not many and len(args) > len(spec)):
        raise FormulaError(f"Write it as {how}.", at)
    same = None
    for i, a in enumerate(args):
        want = spec[0][:-1] if many else spec[i]
        if want == "any":
            type_of(a, fields)
        elif want == "same":
            t = type_of(a, fields)
            if t == "bool":
                raise FormulaError(f"{name} needs a value here, not yes or no.", a["at"])
            if same and t != same:
                raise FormulaError(f"{name} gives {NAMES[same]} in one case and {NAMES[t]} in another.", a["at"])
            same = same or t
        else:
            _want(a, want, fields, name)
    _literals(name, args)
    return same if result == "same" else result


def _want(node, want, fields, name):
    t = type_of(node, fields)
    if t != want:
        raise FormulaError(f"{name} needs {NAMES[want]} here, and this is {NAMES[t]}." +
                           (" Wrap it in NUMBER()." if want == "number" and t == "text" else ""), node["at"])


def _literals(name, args):
    """Options that must be written in the formula itself, so they can be checked before any record is read."""
    if name == "NUMBER" and len(args) > 1 and (args[1]["k"] != "text" or args[1]["v"] not in ("de", "en")):
        raise FormulaError('Write "de" for 1.234,50 or "en" for 1,234.50.', args[1]["at"])
    if name == "DATE" and (args[1]["k"] != "text" or not date_format(args[1]["v"])):
        raise FormulaError('Write the format with DD, MM and YYYY, like "DD/MM/YYYY".', args[1]["at"])
    if name == "E164" and len(args) > 1 and (args[1]["k"] != "text" or not re.fullmatch("[1-9][0-9]{0,2}", args[1]["v"])):
        raise FormulaError('Write the country code in digits, like "31".', args[1]["at"])
    if name == "ROUND" and len(args) > 1 and (args[1]["k"] != "num" or args[1]["v"] not in range(7)):
        raise FormulaError("Decimals are a whole number from 0 to 6.", args[1]["at"])


def date_format(f):
    """'DD/MM/YYYY' -> the order of the parts and the separator, or None."""
    m = re.fullmatch(r"(DD|MM|YYYY)([/.\- ])(DD|MM|YYYY)\2(DD|MM|YYYY)", f)
    return ([m[1], m[3], m[4]], m[2]) if m and len({m[1], m[3], m[4]}) == 3 else None


# ---------------------------------------------------------------- running
def _cut(v):
    if len(v) > MAX_TEXT:
        raise FormulaError("The text gets too long.")
    return v


def _finite(n):
    if not math.isfinite(n) or abs(n) >= 1e15:
        raise FormulaError("The number is too large.")
    return n


def _round(n, d):
    x = math.floor(abs(n) * 10 ** d + 0.5) / 10 ** d
    return -x if n < 0 and x else x


def text(v):
    """A value as text: 12 and not 12.0."""
    if v is None:
        return ""
    if isinstance(v, float):
        v = _round(_finite(v), 6)
        return str(int(v)) if v == int(v) else f"{v:.6f}".rstrip("0")
    return v


def number(s, locale=None):
    from .mapping import money
    s = re.sub(r"\s", "", s)
    if not s:
        return None
    if locale:
        sign, body = ("-", s[1:]) if s.startswith("-") else ("", s)
        body = body.replace("€", "")
        dot, comma = (".", ",") if locale == "de" else (",", ".")
        if re.fullmatch(r"[0-9]{1,3}(\%s[0-9]{3})+(\%s[0-9]+)?|[0-9]+(\%s[0-9]+)?" % (dot, comma, comma), body):
            return _finite(float(sign + body.replace(dot, "").replace(comma, ".")))
    else:
        n = money(s)
        if n is not None:
            return _finite(n)
    raise FormulaError(f"Can't read “{s[:40]}” as a number.")


def date(s, fmt):
    from .mapping import real_date
    s = s.strip()
    if not s:
        return None
    order, sep = date_format(fmt)
    parts = s.split(sep)
    if len(parts) == 3 and all(re.fullmatch("[0-9]{4}" if o == "YYYY" else "[0-9]{1,2}", p) for o, p in zip(order, parts)):
        v = {o: int(p) for o, p in zip(order, parts)}
        if real_date(v["YYYY"], v["MM"], v["DD"]):
            return f"{v['YYYY']:04d}-{v['MM']:02d}-{v['DD']:02d}"
    raise FormulaError(f"Can't read “{s[:40]}” as {fmt}.")


def e164(s, country=None):
    """'06 1234 5678' with "31" -> '+31612345678'."""
    s = s.strip()
    if not s:
        return ""
    digits = re.sub(r"[\s\-().]", "", s.replace("(0)", ""))
    if digits.startswith("00"):
        digits = "+" + digits[2:]
    if not digits.startswith("+") and country:
        digits = "+" + country + (digits[1:] if digits.startswith("0") else digits)
    if not re.fullmatch(r"\+[1-9][0-9]{7,14}", digits):
        raise FormulaError(f"Can't read “{s[:40]}” as a phone number" + ("." if digits.startswith("+") else " without a country code."))
    return digits


def run(tree, rec):
    """The value of a checked formula for one record. An empty number or date is None, an empty text ''."""
    k = tree["k"]
    if k in ("num", "text"):
        return tree["v"]
    if k == "field":
        return str(rec.get(tree["v"]) or "")
    if k == "neg":
        a = run(tree["a"], rec)
        return None if a is None else -a if a else a
    if k == "op":
        return _op(tree["op"], run(tree["a"], rec), run(tree["b"], rec))
    name, args = tree["v"], tree["args"]
    if name == "IF":
        return run(args[1 if run(args[0], rec) else 2], rec)
    if name == "COALESCE":
        v = None
        for a in args:
            v = run(a, rec)
            if v not in (None, ""):
                break
        return v
    if name in ("AND", "OR"):
        return (all if name == "AND" else any)(run(a, rec) for a in args)
    return _call(name, [run(a, rec) for a in args])


def _op(op, a, b):
    if op == "&":
        return _cut(text(a) + text(b))
    if op in ("=", "<>"):
        return ((a or None) == (b or None) if "" in (a, b) or None in (a, b) else a == b) == (op == "=")
    if a in (None, "") or b in (None, ""):
        return None if op in "+-*/" else False
    if op in ("<", ">", "<=", ">="):
        return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
    if op == "/" and b == 0:
        raise FormulaError("This divides by zero.")
    return _finite(a + b if op == "+" else a - b if op == "-" else a * b if op == "*" else a / b)


def _count(n):
    return max(0, int(n)) if n is not None else 0


def _call(name, a):
    v = a[0]
    if name == "EMPTY":
        return v in (None, "")
    if name == "NOT":
        return not v
    if name == "TRIM":
        return re.sub(r"\s+", " ", v).strip()
    if name == "LOWER":
        return v.lower()
    if name == "UPPER":
        return v.upper()
    if name == "PROPER":
        return re.sub(r"[^\W\d_]+", lambda m: m[0][0].upper() + m[0][1:].lower(), v)
    if name == "LEFT":
        return v[:_count(a[1])]
    if name == "RIGHT":
        return v[-_count(a[1]):] if _count(a[1]) else ""
    if name == "LEN":
        return float(len(v))
    if name == "REPLACE":
        if a[1] and len(v) + v.count(a[1]) * (len(a[2]) - len(a[1])) > MAX_TEXT:
            raise FormulaError("The text gets too long.")
        return v.replace(a[1], a[2]) if a[1] else v
    if name == "SPLIT":
        parts, n = v.split(a[1]) if a[1] else [v], int(a[2] or 0)
        i = n - 1 if n > 0 else len(parts) + n
        return parts[i].strip() if n and 0 <= i < len(parts) else ""
    if name == "CONTAINS":
        return a[1].lower() in v.lower()
    if name == "JOIN":
        return _cut(v.join(x for x in a[1:] if x))
    if name == "MAP":
        pairs = a[1:]
        for i in range(0, len(pairs) - 1, 2):
            if pairs[i] == v:
                return pairs[i + 1]
        return pairs[-1] if len(pairs) % 2 else ""
    if name == "NUMBER":
        return number(v, *a[1:])
    if name == "ROUND":
        return None if v is None else _finite(_round(v, int(a[1]) if len(a) > 1 else 0))
    if name == "DATE":
        return date(v, a[1])
    if name == "DOMAIN":
        from .mapping import domain_from_url
        return domain_from_url(v) or ""
    return e164(v, *a[1:])


# ---------------------------------------------------------------- against a target
def check(src, fields, spec):
    """(tree, type) of a formula that may write a property with this spec, or FormulaError."""
    tree = parse(src)
    try:
        t = type_of(tree, fields)
    except FormulaError as e:
        word = re.fullmatch(r"There is no (field|function) called (\w+)\.", e.text)
        near = word and _closest(word[2], list(fields) if word[1] == "field" else list(FUNCTIONS))
        raise FormulaError(e.text + (f" Did you mean {near}?" if near else ""), e.at)
    if spec["type"] not in sum(FITS.values(), ()):
        raise FormulaError(f"A formula can't set {'an' if spec['type'][0] in 'aeiou' else 'a'} {spec['type']}.", 0)
    if spec["type"] not in FITS.get(t, ()):
        raise FormulaError(f"The property needs {NEEDS.get(spec['type'], 'text')}, and this gives {NAMES[t]}.", 0)
    return tree, t


def refusal(spec, v):
    """Why HubSpot wouldn't keep this value as it is, or None."""
    from .mapping import EMAIL
    if spec["type"] == "enum" and v not in spec["options"]:
        return "not an option"
    if spec["type"] == "email" and not EMAIL.match(v):
        return "not a valid email"
    if spec.get("max") and len(v) > spec["max"]:
        return f"longer than {spec['max']}"
    return None


def trial(src, fields, spec, records):
    """The formula on every record: what each gives, and how many are fine, empty, refused or can't be read."""
    tree, t = check(src, fields, spec)
    reads = fields_of(tree)
    rows, totals = [], {"ok": 0, "empty": 0, "refused": 0, "failed": 0}
    for rec in records:
        row = {"id": rec["id"], "reads": {f: rec.get(f, "") for f in reads}, "value": None, "note": None}
        try:
            v = run(tree, rec)
            row["value"] = None if v == "" else v
            row["note"] = None if v in (None, "") else refusal(spec, v)
            row["state"] = "empty" if v in (None, "") else "refused" if row["note"] else "ok"
        except FormulaError as e:
            row["state"], row["note"] = "failed", e.text
        totals[row["state"]] += 1
        rows.append(row)
    return {"type": t, "reads": reads, "totals": totals, "rows": rows}
