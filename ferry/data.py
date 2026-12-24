"""Synthetic data: a made-up company, Brightwater Tools, moving its CRM from Zoho to HubSpot.
The Zoho export is generated from a fixed seed with the problems real exports have:
European number and date formats, invalid and duplicate emails, deals with no close
date, long notes and owners who left. No real people or companies."""
import random

COMPANY = "Brightwater Tools"
PEOPLE = {
    "nina": {"name": "Nina Petrov", "title": "RevOps lead (runs the migration)", "role": "operator"},
    "omar": {"name": "Omar Haddad", "title": "Head of Sales (approves the mapping)", "role": "approver"},
}

# ---------------------------------------------------------------- the target: HubSpot's schema
HUBSPOT = {
    "companies": {
        "name": {"type": "string", "required": True}, "domain": {"type": "string"}, "phone": {"type": "phone"},
        "industry": {"type": "enum", "options": ["CONSTRUCTION", "MANUFACTURING", "RETAIL", "WHOLESALE", "OTHER"]},
        "annualrevenue": {"type": "number"}, "city": {"type": "string"}, "country": {"type": "string"},
        "description": {"type": "text", "max": 65536}, "hubspot_owner_id": {"type": "owner"}, "zoho_id": {"type": "string", "unique": True},
    },
    "contacts": {
        "email": {"type": "email", "unique": True}, "firstname": {"type": "string"}, "lastname": {"type": "string", "required": True},
        "phone": {"type": "phone"}, "mobilephone": {"type": "phone"}, "jobtitle": {"type": "string", "max": 255},
        "lifecyclestage": {"type": "enum", "options": ["subscriber", "lead", "marketingqualifiedlead", "salesqualifiedlead", "opportunity", "customer", "other"]},
        "hs_lead_status": {"type": "enum", "options": ["NEW", "OPEN", "IN_PROGRESS", "OPEN_DEAL", "UNQUALIFIED", "CONNECTED", "BAD_TIMING"]},
        "lead_source": {"type": "enum", "options": ["Trade show", "Website", "Referral", "Cold call", "Partner"]},
        "hubspot_owner_id": {"type": "owner"}, "zoho_id": {"type": "string", "unique": True}, "company_zoho_id": {"type": "association", "to": "companies"},
    },
    "deals": {
        "dealname": {"type": "string", "required": True}, "amount": {"type": "number"}, "closedate": {"type": "date", "required": True},
        "pipeline": {"type": "pipeline", "required": True}, "dealstage": {"type": "stage", "required": True}, "description": {"type": "text", "max": 65536},
        "hubspot_owner_id": {"type": "owner"}, "zoho_id": {"type": "string", "unique": True}, "company_zoho_id": {"type": "association", "to": "companies"},
    },
}
PIPELINE = {"id": "default", "label": "Sales pipeline", "stages": {
    "appointmentscheduled": {"label": "Appointment scheduled", "p": 0.2}, "qualifiedtobuy": {"label": "Qualified to buy", "p": 0.4},
    "presentationscheduled": {"label": "Presentation scheduled", "p": 0.6}, "decisionmakerboughtin": {"label": "Decision maker bought in", "p": 0.8},
    "contractsent": {"label": "Contract sent", "p": 0.9}, "closedwon": {"label": "Closed won", "p": 1.0}, "closedlost": {"label": "Closed lost", "p": 0.0}}}
HUBSPOT_OWNERS = {"101": "anna.kowalski@brightwater.example", "102": "ben.osei@brightwater.example", "103": "carla.diaz@brightwater.example",
                  "104": "jordan.wells@brightwater.example", "105": "nina.petrov@brightwater.example"}

# ---------------------------------------------------------------- the source: a Zoho export
ZOHO_FIELDS = {
    "Accounts": {"Account_Name": "text", "Website": "url", "Phone": "phone", "Industry": "picklist", "Annual_Revenue": "currency",
                 "Billing_City": "text", "Billing_Country": "text", "Description": "textarea", "Owner": "owner"},
    "Contacts": {"Email": "email", "First_Name": "text", "Last_Name": "text", "Phone": "phone", "Mobile": "phone", "Title": "text",
                 "Lead_Source": "picklist", "Owner": "owner", "Account_ID": "lookup"},
    "Deals": {"Deal_Name": "text", "Amount": "currency", "Closing_Date": "date", "Stage": "picklist", "Description": "textarea",
              "Owner": "owner", "Account_ID": "lookup"},
}
ZOHO_STAGES = {"Qualification": 10, "Needs Analysis": 20, "Value Proposition": 40, "Proposal/Price Quote": 75, "Negotiation/Review": 90,
               "Closed Won": 100, "Closed Lost": 0, "Closed Lost to Competition": 0}
ZOHO_PICKLISTS = {"Industry": ["Construction", "Manufacturing", "Retail", "Wholesale", "Facilities"],
                  "Lead_Source": ["Trade Show", "Web Download", "Referral", "Cold Call", "Partner", "Chat"]}
ZOHO_OWNERS = {"z1": "anna.kowalski@brightwater.example", "z2": "ben.osei@brightwater.example", "z3": "carla.diaz@brightwater.example",
               "z4": "j.wells@brightwater.example", "z5": "tom.becker@brightwater.example"}   # z4 uses a short alias; z5 has left

FIRST = ["Lena", "Marco", "Aisha", "Pieter", "Sofia", "Jonas", "Elif", "Tomas", "Maya", "Liam", "Nora", "Ravi", "Ines", "Karl", "Zoe", "Hugo"]
LAST = ["Berg", "Rossi", "Khan", "de Vries", "Novak", "Larsen", "Yilmaz", "Horvat", "Silva", "Byrne", "Moreau", "Iyer", "Costa", "Weber"]
CO_A = ["Alder", "Granite", "Harbor", "Summit", "Kestrel", "Ironwood", "Bluewater", "Northgate", "Copperleaf", "Redstone", "Fairway", "Oakridge"]
CO_B = ["Builders", "Fabrication", "Supply", "Contractors", "Hardware", "Facilities", "Works", "Industrial"]
CITIES = [("Rotterdam", "Netherlands"), ("Hamburg", "Germany"), ("Lyon", "France"), ("Milan", "Italy"), ("Ghent", "Belgium"), ("Leeds", "United Kingdom")]


def euro(amount, rnd):
    """Zoho exports amounts in the user's locale. Some users had a German locale."""
    if rnd.random() < 0.3:
        whole, cents = f"{amount:,.2f}".split(".")
        return "€" + whole.replace(",", ".") + "," + cents
    return f"{amount:.2f}"


def build_export(seed=11):
    rnd = random.Random(seed)
    accounts, contacts, deals = [], [], []
    for i in range(1, 41):
        city, country = rnd.choice(CITIES)
        name = f"{rnd.choice(CO_A)} {rnd.choice(CO_B)} {i:02d}"
        slug = name.lower().replace(" ", "")
        desc = "Key account. " * (rnd.choice([1, 2, 3]) if i % 9 else 40)
        accounts.append({"id": f"A{i:03d}", "Account_Name": name, "Website": f"https://www.{slug}.example", "Phone": f"+31 10 {rnd.randint(100,999)} {rnd.randint(1000,9999)}",
                         "Industry": rnd.choice(ZOHO_PICKLISTS["Industry"]), "Annual_Revenue": euro(rnd.randint(4, 90) * 100000, rnd),
                         "Billing_City": city, "Billing_Country": country, "Description": desc.strip(), "Owner": rnd.choice(list(ZOHO_OWNERS))})
    n = 0
    for a in accounts:
        for _ in range(rnd.choice([1, 2, 2, 3])):
            n += 1
            f, l = rnd.choice(FIRST), rnd.choice(LAST)
            dom = a["Website"].split("www.")[1]
            email = f"{f.lower()}.{l.lower().replace(' ', '')}@{dom}"
            if n % 23 == 0:
                email = email.replace("@", "@@")                     # broken in Zoho
            if n % 31 == 0:
                email = ""
            title = rnd.choice(["Purchasing Manager", "Site Manager", "Director of Operations", "Owner", "Buyer"])
            if n % 37 == 0:
                title = "Head of Procurement, Facilities and Capital Projects for the Northern Region, responsible for vendor onboarding, " * 3
            contacts.append({"id": f"C{n:03d}", "Email": email, "First_Name": f, "Last_Name": l if n % 41 else "", "Phone": a["Phone"],
                             "Mobile": f"+31 6 {rnd.randint(10000000, 99999999)}" if rnd.random() < 0.6 else "", "Title": title.strip(),
                             "Lead_Source": rnd.choice(ZOHO_PICKLISTS["Lead_Source"]), "Owner": a["Owner"], "Account_ID": a["id"]})
    for k in (4, 17, 29, 44, 58):                                   # the same person entered twice
        dup = dict(contacts[k], id=f"C{n + 1:03d}", Mobile="", Title=contacts[k]["Title"])
        n += 1
        contacts.append(dup)
    stages = list(ZOHO_STAGES)
    for i in range(1, 61):
        a = rnd.choice(accounts)
        st = rnd.choice(stages)
        day, month = rnd.randint(1, 28), rnd.randint(1, 12)
        close = f"{day:02d}/{month:02d}/2026" if i % 13 else ""
        deals.append({"id": f"D{i:03d}", "Deal_Name": f"{a['Account_Name']} · {rnd.choice(['Tool fleet', 'Service plan', 'Safety kit', 'Rental'])}",
                      "Amount": euro(rnd.randint(20, 400) * 100, rnd), "Closing_Date": close, "Stage": st, "Description": "",
                      "Owner": a["Owner"] if i % 11 else "z5", "Account_ID": a["id"] if i % 19 else "A999"})
    _people_entered_twice(contacts)
    return {"Accounts": accounts, "Contacts": contacts, "Deals": deals}


def _people_entered_twice(contacts):
    """When each contact was last edited, and what the second entries of the same person hold: some of
    it newer, some older, some only there."""
    rnd = random.Random(29)
    by = {c["id"]: c for c in contacts}
    for c in contacts:
        c["Modified"] = f"2026-{rnd.randint(2, 10):02d}-{rnd.randint(1, 28):02d}"
    second = {
        "C021": {"Title": "Assistant Buyer", "Modified": "2024-05-14"},
        "C076": {"Title": "Head of Purchasing", "Phone": "+31 10 115 9660", "Modified": "2026-11-12"},
        "C077": {"Title": "Site Supervisor", "Mobile": "+31 6 55120934", "Modified": "2025-02-03"},
        "C078": {"Owner": "z2", "Lead_Source": "Referral", "Modified": "2026-10-30"},
        "C079": {"Title": "Purchasing Director", "Lead_Source": "Trade Show", "Modified": "2026-11-20"},
        "C080": {"Email": by["C080"]["Email"].upper(), "Title": "Operations Manager", "Modified": "2025-09-09"},
        # the same person under another spelling, and two people with one name
        "C004": {"First_Name": "H.", "Last_Name": "Khan", "Email": "h.khan@graniteindustrial02.example", "Mobile": "+31 6 40117725", "Modified": "2026-08-17"},
        "C013": {"First_Name": "Zoe", "Last_Name": "Yilmas", "Email": "", "Mobile": by["C012"]["Mobile"], "Modified": "2025-06-21"},
        "C064": {"First_Name": "Marco", "Last_Name": "Moreau", "Email": "m.moreau@alderhardware33.example", "Title": "Site Manager"},
    }
    for cid, values in second.items():
        by[cid].update(values)


EXPORT = build_export()
