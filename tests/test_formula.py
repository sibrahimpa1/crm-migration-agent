"""The formula language: what it computes, what it refuses before any record is read, and that nothing
a person types can make it run away."""
import json
import time

import pytest

from ferry import formula as F
from ferry.data import EXPORT, HUBSPOT, ZOHO_FIELDS
from tests.test_parity import browser

TEXT, NUMBER, DATE = {"type": "string"}, {"type": "number"}, {"type": "date"}
FIELDS = {"First": "text", "Last": "text", "Mobile": "phone", "Phone": "phone", "Amount": "currency", "Day": "date", "Site": "url", "Source": "picklist"}
REC = {"id": "X1", "First": "  anna  maria ", "Last": "de vries", "Mobile": "06 1234 5678", "Phone": "", "Amount": "€1.234,50", "Day": "31/12/2026",
       "Site": "https://www.Alder.example/about", "Source": "Chat"}

GOOD = [
    ('PROPER(TRIM(First)) & " " & PROPER(Last)', TEXT, "Anna Maria De Vries"),
    ('IF(EMPTY(Phone), E164(Mobile, "31"), Phone)', TEXT, "+31612345678"),
    ('COALESCE(Phone, Mobile)', TEXT, "06 1234 5678"),
    ('ROUND(NUMBER(Amount, "de") * 1.21, 2)', NUMBER, 1493.75),
    ('NUMBER(Amount) - 0.5', NUMBER, 1234.0),
    ('-NUMBER("12") + 2 * (3 + 4)', NUMBER, 2.0),
    ('ROUND(-2.5)', NUMBER, -3.0),
    ('DATE(Day, "DD/MM/YYYY")', DATE, "2026-12-31"),
    ('DOMAIN(Site)', TEXT, "alder.example"),
    ('MAP(Source, "Chat", "Website", "Partner", "Partner", "Other")', TEXT, "Website"),
    ('MAP(Source, "Partner", "Partner")', TEXT, None),
    ('JOIN(", ", Phone, Last, Source)', TEXT, "de vries, Chat"),
    ('SPLIT(Last, " ", -1)', TEXT, "vries"), ('SPLIT(Last, " ", 9)', TEXT, None),
    ('UPPER(LEFT(Last, 2)) & RIGHT(Last, 2)', TEXT, "DEes"),
    ('REPLACE(Mobile, " ", "")', TEXT, "0612345678"),
    ('IF(AND(CONTAINS(Site, "ALDER"), NOT(EMPTY(Last))), "yes", "no")', TEXT, "yes"),
    ('IF(OR(Source = "x", LEN(Last) >= 8), "long", "short")', TEXT, "long"),
    ('"say ""hi""" & 12', TEXT, 'say "hi"12'), ('"n" & NUMBER("0.1") * 3', TEXT, "n0.3"),
    ('IF(NUMBER(Phone) > 1, "a", "b")', TEXT, "b"), ('NUMBER(Phone) + 1', NUMBER, None),
    ('IF(Phone = "", "none", "some")', TEXT, "none"), ('IF("a" < "b", "1", "2")', TEXT, "1"),
    ('LEFT("😀é漢", 2)', TEXT, "😀é"),
]
BAD = [  # formula, target, words in the message, where it points
    ("", TEXT, "Write a formula", 0), ("First &", TEXT, "ends too early", 7), ("Frist", TEXT, "Did you mean First?", 0),
    ("TRMI(First)", TEXT, "Did you mean TRIM?", 0), ("First + 1", NUMBER, "Wrap it in NUMBER()", 0), ("LEFT(First)", TEXT, "Write it as LEFT(text, count)", 0),
    ('"open', TEXT, "no closing quote", 0), ("First; DROP", TEXT, "isn't part of a formula", 5), ("(First", TEXT, "closing bracket", 6),
    ('IF(First, "a", "b")', TEXT, "needs yes or no", 3), ('IF(EMPTY(First), "a", 1)', TEXT, "in one case", 22), ("First = 1", TEXT, "compares text with a number", 6),
    ("EMPTY(First)", TEXT, "gives yes or no", 0), ("First", NUMBER, "needs a number, and this gives text", 0), ('NUMBER(Amount, "fr")', NUMBER, '"de"', 15),
    ('DATE(Day, "YY")', DATE, "YYYY", 10), ('E164(Mobile, First)', TEXT, "country code", 13), ("First Last", TEXT, "can't stand here", 6),
    ("First", {"type": "owner"}, "can't set an owner", 0), ("(" * 40 + "1" + ")" * 40, NUMBER, "Too many levels", 25), ("constructor", TEXT, "no field called constructor", 0),
    ("TOSTRING(First)", TEXT, "no function", 0), ("1 2", NUMBER, "“2” can't stand here", 2),
]
FAILS = [("1 / 0", NUMBER, "divides by zero"), ("NUMBER(First)", NUMBER, "Can't read"), ('E164(Mobile)', TEXT, "without a country code"),
         ('DATE(First, "DD/MM/YYYY")', DATE, "Can't read"), ('DATE("31/02/2026", "DD/MM/YYYY")', DATE, "Can't read"), ("999999999999 * 999999999999", NUMBER, "too large"),
         ('NUMBER("1.5", "de")', NUMBER, "Can't read")]


@pytest.mark.parametrize("src,spec,want", GOOD)
def test_what_a_formula_gives(src, spec, want):
    row = F.trial(src, FIELDS, spec, [REC])["rows"][0]
    assert row["value"] == want and row["state"] == ("empty" if want is None else "ok")


@pytest.mark.parametrize("src,spec,words,at", BAD)
def test_what_is_refused_before_any_record_is_read(src, spec, words, at):
    with pytest.raises(F.FormulaError) as e:
        F.check(src, FIELDS, spec)
    assert words in e.value.text and e.value.at == at


@pytest.mark.parametrize("src,spec,words", FAILS)
def test_a_record_a_formula_cannot_read_is_reported_not_guessed(src, spec, words):
    row = F.trial(src, FIELDS, spec, [REC])["rows"][0]
    assert row["state"] == "failed" and words in row["note"] and row["value"] is None


def test_values_the_property_refuses():
    enum = {"type": "enum", "options": ["Website"]}
    assert F.trial("Source", FIELDS, enum, [REC])["rows"][0]["note"] == "not an option"
    assert F.trial("Last", FIELDS, {"type": "email"}, [REC])["totals"]["refused"] == 1
    assert F.trial("Last", FIELDS, {"type": "string", "max": 3}, [REC])["rows"][0]["note"] == "longer than 3"


def test_a_formula_always_finishes():
    t = time.time()
    big = "x" * 60000
    for src in ('REPLACE(REPLACE(REPLACE(First, "x", "xxxxxxxxxx"), "x", "xxxxxxxxxx"), "x", "xxxxxxxxxx")', "First & First", "&".join(["First"] * 140),
                'TRIM(First)', 'DOMAIN(First)', 'E164(First, "31")', 'NUMBER(First, "de")', "IF(" * 20):
        try:
            F.trial(src, FIELDS, TEXT, [{"id": "1", "First": big}])
        except F.FormulaError:
            pass
    assert time.time() - t < 2
    with pytest.raises(F.FormulaError, match="1000 characters"):
        F.check("1" * 1001, FIELDS, NUMBER)


def test_the_page_runs_the_same_language():
    cases = [{"src": s, "fields": FIELDS, "spec": spec, "records": [REC]} for s, spec, *_ in GOOD + BAD + FAILS]
    con = HUBSPOT["contacts"]
    cases += [{"src": s, "fields": ZOHO_FIELDS["Contacts"], "spec": con[t], "records": EXPORT["Contacts"]} for s, t in [
        ("Email", "email"), ("LOWER(TRIM(Email))", "email"), ('E164(Mobile)', "mobilephone"), ("Title", "jobtitle"), ("Lead_Source", "lead_source"),
        ('First_Name & " " & Last_Name', "lastname"), ('SPLIT(Email, "@", 2)', "jobtitle")]]
    cases += [{"src": s, "fields": ZOHO_FIELDS["Deals"], "spec": HUBSPOT["deals"][t], "records": EXPORT["Deals"]} for s, t in [
        ("NUMBER(Amount)", "amount"), ('NUMBER(Amount, "de")', "amount"), ('ROUND(NUMBER(Amount) / 1.21, 2)', "amount"), ('DATE(Closing_Date, "DD/MM/YYYY")', "closedate"),
        ('"EUR " & NUMBER(Amount) / 3', "dealname")]]

    def python(c):
        try:
            return F.trial(c["src"], c["fields"], c["spec"], c["records"])
        except F.FormulaError as e:
            return {"error": e.text, "at": e.at}
    for c, js in zip(cases, browser(formulas=cases)["formulas"]):
        assert js == json.loads(json.dumps(python(c))), c["src"]
