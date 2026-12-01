"""The fixes an operator applies to the recorded mapping in the demo and the evals.
Each one answers a problem the checks found."""

LEAD_SOURCE = {"Trade Show": "Trade show", "Web Download": "Website", "Referral": "Referral", "Cold Call": "Cold call", "Partner": "Partner", "Chat": "Website"}


def industry_other(m):
    m["fields"]["companies"][3]["values"]["Facilities"] = "OTHER"


def mobile_to_mobilephone(m):
    next(r for r in m["fields"]["contacts"] if r["from"] == "Mobile")["to"] = "mobilephone"


def lead_source_property(m):
    r = next(r for r in m["fields"]["contacts"] if r["from"] == "Lead_Source")
    r["to"], r["values"] = "lead_source", dict(LEAD_SOURCE)


def default_pipeline(m):
    m.setdefault("constants", {}).setdefault("deals", {})["pipeline"] = "default"


def lost_stays_lost(m):
    m["stages"]["Closed Lost to Competition"] = "closedlost"


def close_date_default(m):
    m.setdefault("fill_empty", {}).setdefault("deals", {})["closedate"] = "2026-12-31"


ALL = [("Map Facilities to OTHER", industry_other), ("Send Mobile to mobilephone", mobile_to_mobilephone),
       ("Map Lead_Source to lead_source", lead_source_property), ("Put every deal in the default pipeline", default_pipeline),
       ("Keep lost-to-competition deals lost", lost_stays_lost), ("Fill empty close dates with 2026-12-31", close_date_default)]
