"""Where the data comes from: Zoho CRM, Salesforce or Pipedrive, each exported in its own shape and
turned into one record shape (Zoho's field names, kept as the canonical layer) that the mapping,
the rehearsal and the load read. The same company moved from any of the three ends up with the
same HubSpot records, apart from what the source itself lost before Ferry saw it (listed in LOSSES).

- Zoho: the v2 records API; amounts in the user's locale, dates day-first.
- Salesforce: SOQL over Account, Contact and Opportunity; 18-character ids, ISO dates, numbers as
  numbers; Title is capped at 128 characters and Email is validated when it is typed in.
- Pipedrive: /organizations, /persons and /deals; emails and phones are lists, custom fields use
  hashed keys and option ids, stages are numbered and won/lost is a separate status.
"""
from __future__ import annotations

import copy

from .data import EXPORT, ZOHO_OWNERS

SOURCES = ("zoho", "salesforce", "pipedrive")
NAMES = {"zoho": "Zoho CRM", "salesforce": "Salesforce", "pipedrive": "Pipedrive"}
OBJECT_NAMES = {"zoho": {"companies": "Accounts", "contacts": "Contacts", "deals": "Deals"},
                "salesforce": {"companies": "Account", "contacts": "Contact", "deals": "Opportunity"},
                "pipedrive": {"companies": "organizations", "contacts": "persons", "deals": "deals"}}
KEY = {"companies": "Accounts", "contacts": "Contacts", "deals": "Deals"}

# canonical (Zoho) field -> the source's field, for the Sources page and the converters
FIELDS = {
    "salesforce": {
        "Accounts": {"Account_Name": "Name", "Website": "Website", "Phone": "Phone", "Industry": "Industry", "Annual_Revenue": "AnnualRevenue",
                     "Billing_City": "BillingCity", "Billing_Country": "BillingCountry", "Description": "Description", "Owner": "OwnerId"},
        "Contacts": {"Email": "Email", "First_Name": "FirstName", "Last_Name": "LastName", "Phone": "Phone", "Mobile": "MobilePhone",
                     "Title": "Title", "Lead_Source": "LeadSource", "Owner": "OwnerId", "Account_ID": "AccountId"},
        "Deals": {"Deal_Name": "Name", "Amount": "Amount", "Closing_Date": "CloseDate", "Stage": "StageName", "Description": "Description",
                  "Owner": "OwnerId", "Account_ID": "AccountId"},
    },
    "pipedrive": {
        "Accounts": {"Account_Name": "name", "Website": "e5f6_website", "Phone": "b7c8_phone", "Industry": "a1b2_industry", "Annual_Revenue": "c3d4_annual_revenue",
                     "Billing_City": "address_locality", "Billing_Country": "address_country", "Description": "notes[0].content", "Owner": "owner_id"},
        "Contacts": {"Email": "email[primary]", "First_Name": "first_name", "Last_Name": "last_name", "Phone": "phone[work]", "Mobile": "phone[mobile]",
                     "Title": "job_title", "Lead_Source": "d9e0_lead_source", "Owner": "owner_id", "Account_ID": "org_id"},
        "Deals": {"Deal_Name": "title", "Amount": "value", "Closing_Date": "expected_close_date", "Stage": "stage_id + status", "Description": "notes[0].content",
                  "Owner": "user_id", "Account_ID": "org_id"},
    },
}
LOSSES = {
    "salesforce": ["Title is capped at 128 characters, so a longer job title was already cut in Salesforce.",
                   "Email is validated when typed in, so the malformed addresses Zoho kept are blank in Salesforce."],
    "pipedrive": [],
    "zoho": [],
}

SF_USERS = {z: f"0055g00000Ab{n:03d}QAC" for n, z in enumerate(ZOHO_OWNERS, 1)}
PD_USERS = {z: 9001 + n for n, z in enumerate(ZOHO_OWNERS)}
PD_STAGES = {"Qualification": 1, "Needs Analysis": 2, "Value Proposition": 3, "Proposal/Price Quote": 4, "Negotiation/Review": 5}
PD_OPTIONS = {"Industry": {"Construction": 31, "Manufacturing": 32, "Retail": 33, "Wholesale": 34, "Facilities": 35},
              "Lead_Source": {"Trade Show": 61, "Web Download": 62, "Referral": 63, "Cold Call": 64, "Partner": 65, "Chat": 66}}
_EMAIL_OK = __import__("re").compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", __import__("re").I)


def _sf_id(prefix, zid):
    return f"{prefix}5g00000{zid}AAQ".ljust(18, "A")[:18]


def _num(raw):
    from .mapping import money
    v = money(raw)
    return v


def _iso(dmy):
    if not dmy:
        return None
    d, m, y = dmy.split("/")
    return f"{y}-{m}-{d}"


def _dmy(iso):
    if not iso:
        return ""
    y, m, d = iso.split("-")
    return f"{d}/{m}/{y}"


def ids(source):
    """Canonical id -> the source's id."""
    if source == "zoho":
        return {r["id"]: r["id"] for o in KEY.values() for r in EXPORT[o]} | {"A999": "A999"}
    if source == "salesforce":
        pre = {"Accounts": "001", "Contacts": "003", "Deals": "006"}
        return {r["id"]: _sf_id(pre[o], r["id"]) for o in KEY.values() for r in EXPORT[o]} | {"A999": _sf_id("001", "A999")}
    return {r["id"]: {"Accounts": 7000, "Contacts": 8000, "Deals": 5000}[o] + int(r["id"][1:]) for o in KEY.values() for r in EXPORT[o]} | {"A999": 7999}


# ---------------------------------------------------------------- exports in each source's shape
def render(source, export=EXPORT):
    if source == "zoho":
        return copy.deepcopy(export)
    idm = ids(source)
    out = {}
    if source == "salesforce":
        out["Account"] = [{"Id": idm[a["id"]], "Name": a["Account_Name"], "Website": a["Website"], "Phone": a["Phone"], "Industry": a["Industry"],
                           "AnnualRevenue": _num(a["Annual_Revenue"]), "BillingCity": a["Billing_City"], "BillingCountry": a["Billing_Country"],
                           "Description": a["Description"], "OwnerId": SF_USERS[a["Owner"]]} for a in export["Accounts"]]
        out["Contact"] = [{"Id": idm[c["id"]], "Email": c["Email"] if _EMAIL_OK.match(c["Email"] or "") else None, "FirstName": c["First_Name"],
                           "LastName": c["Last_Name"], "Phone": c["Phone"], "MobilePhone": c["Mobile"] or None, "Title": c["Title"][:128],
                           "LeadSource": c["Lead_Source"], "OwnerId": SF_USERS[c["Owner"]], "AccountId": idm[c["Account_ID"]],
                           "LastModifiedDate": c["Modified"] + "T00:00:00.000+0000"} for c in export["Contacts"]]
        out["Opportunity"] = [{"Id": idm[d["id"]], "Name": d["Deal_Name"], "Amount": _num(d["Amount"]), "CloseDate": _iso(d["Closing_Date"]),
                               "StageName": d["Stage"], "Description": d["Description"] or None, "OwnerId": SF_USERS[d["Owner"]],
                               "AccountId": idm[d["Account_ID"]]} for d in export["Deals"]]
        return out
    out["organizations"] = [{"id": idm[a["id"]], "name": a["Account_Name"], "e5f6_website": a["Website"], "b7c8_phone": a["Phone"],
                             "a1b2_industry": PD_OPTIONS["Industry"][a["Industry"]], "c3d4_annual_revenue": {"value": _num(a["Annual_Revenue"]), "currency": "EUR"},
                             "address_locality": a["Billing_City"], "address_country": a["Billing_Country"], "owner_id": PD_USERS[a["Owner"]],
                             "notes": [{"content": a["Description"]}] if a["Description"] else []} for a in export["Accounts"]]
    out["persons"] = [{"id": idm[c["id"]], "name": (c["First_Name"] + " " + c["Last_Name"]).strip(), "first_name": c["First_Name"], "last_name": c["Last_Name"],
                       "email": [{"value": c["Email"], "primary": True, "label": "work"}] if c["Email"] else [],
                       "phone": [{"value": c["Phone"], "label": "work"}] + ([{"value": c["Mobile"], "label": "mobile"}] if c["Mobile"] else []),
                       "job_title": c["Title"], "d9e0_lead_source": PD_OPTIONS["Lead_Source"][c["Lead_Source"]], "owner_id": PD_USERS[c["Owner"]],
                       "org_id": idm[c["Account_ID"]], "update_time": c["Modified"] + " 00:00:00"} for c in export["Contacts"]]
    deals = []
    for d in export["Deals"]:
        st = d["Stage"]
        status = "won" if st == "Closed Won" else "lost" if st.startswith("Closed Lost") else "open"
        deals.append({"id": idm[d["id"]], "title": d["Deal_Name"], "value": _num(d["Amount"]), "currency": "EUR", "expected_close_date": _iso(d["Closing_Date"]),
                      "stage_id": PD_STAGES.get(st, 5), "status": status, "lost_reason": "Lost to competition" if st == "Closed Lost to Competition" else None,
                      "user_id": PD_USERS[d["Owner"]], "org_id": idm[d["Account_ID"]], "notes": [{"content": d["Description"]}] if d["Description"] else []})
    out["deals"] = deals
    return out


# ---------------------------------------------------------------- back to the canonical shape
def _owner(source, uid):
    table = SF_USERS if source == "salesforce" else PD_USERS
    return next(z for z, u in table.items() if u == uid)


def _amount(v):
    return "" if v is None else f"{v:.2f}"


def normalize(source, native):
    """The source's export -> canonical records (Zoho field names), keeping the source's own ids."""
    if source == "zoho":
        return copy.deepcopy(native)
    if source == "salesforce":
        return {
            "Accounts": [{"id": a["Id"], "Account_Name": a["Name"], "Website": a["Website"] or "", "Phone": a["Phone"] or "", "Industry": a["Industry"] or "",
                          "Annual_Revenue": _amount(a["AnnualRevenue"]), "Billing_City": a["BillingCity"] or "", "Billing_Country": a["BillingCountry"] or "",
                          "Description": a["Description"] or "", "Owner": _owner(source, a["OwnerId"])} for a in native["Account"]],
            "Contacts": [{"id": c["Id"], "Email": c["Email"] or "", "First_Name": c["FirstName"] or "", "Last_Name": c["LastName"] or "", "Phone": c["Phone"] or "",
                          "Mobile": c["MobilePhone"] or "", "Title": c["Title"] or "", "Lead_Source": c["LeadSource"] or "", "Owner": _owner(source, c["OwnerId"]), "Modified": c["LastModifiedDate"][:10],
                          "Account_ID": c["AccountId"]} for c in native["Contact"]],
            "Deals": [{"id": d["Id"], "Deal_Name": d["Name"], "Amount": _amount(d["Amount"]), "Closing_Date": _dmy(d["CloseDate"]), "Stage": d["StageName"],
                       "Description": d["Description"] or "", "Owner": _owner(source, d["OwnerId"]), "Account_ID": d["AccountId"]} for d in native["Opportunity"]],
        }
    opt = {k: {v: label for label, v in o.items()} for k, o in PD_OPTIONS.items()}
    stage = {v: k for k, v in PD_STAGES.items()}
    deals = []
    for d in native["deals"]:
        st = "Closed Won" if d["status"] == "won" else ("Closed Lost to Competition" if d.get("lost_reason") == "Lost to competition" else "Closed Lost") \
            if d["status"] == "lost" else stage[d["stage_id"]]
        deals.append({"id": d["id"], "Deal_Name": d["title"], "Amount": _amount(d["value"]), "Closing_Date": _dmy(d["expected_close_date"]), "Stage": st,
                      "Description": (d["notes"][0]["content"] if d["notes"] else ""), "Owner": _owner(source, d["user_id"]), "Account_ID": d["org_id"]})
    return {
        "Accounts": [{"id": a["id"], "Account_Name": a["name"], "Website": a["e5f6_website"] or "", "Phone": a["b7c8_phone"] or "",
                      "Industry": opt["Industry"][a["a1b2_industry"]], "Annual_Revenue": _amount(a["c3d4_annual_revenue"]["value"]),
                      "Billing_City": a["address_locality"] or "", "Billing_Country": a["address_country"] or "",
                      "Description": a["notes"][0]["content"] if a["notes"] else "", "Owner": _owner(source, a["owner_id"])} for a in native["organizations"]],
        "Contacts": [{"id": c["id"], "Email": next((e["value"] for e in c["email"] if e.get("primary")), ""), "First_Name": c["first_name"] or "",
                      "Last_Name": c["last_name"] or "", "Phone": next((p["value"] for p in c["phone"] if p["label"] == "work"), ""),
                      "Mobile": next((p["value"] for p in c["phone"] if p["label"] == "mobile"), ""), "Title": c["job_title"] or "",
                      "Lead_Source": opt["Lead_Source"][c["d9e0_lead_source"]], "Owner": _owner(source, c["owner_id"]), "Modified": c["update_time"][:10], "Account_ID": c["org_id"]}
                     for c in native["persons"]],
        "Deals": deals,
    }


def sample(source, n=0):
    """One company, contact and deal as the source sends them (for the Sources page)."""
    nat = render(source)
    names = OBJECT_NAMES[source]
    return {obj: nat[names[obj]][n] for obj in ("companies", "contacts", "deals")}
