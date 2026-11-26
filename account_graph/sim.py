"""The simulated GTM data estate: one set of real-world companies, seen through four messy systems.

Truth (which source record belongs to which company, who owns whom, each company's real AI use case) is written
to data/truth/ and read only by the evaluation code. Everything else has to work it out from the sources.
"""

from __future__ import annotations

import csv
import json
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW, TRUTH = ROOT / "data" / "raw", ROOT / "data" / "truth"

A = ["Acme", "Beacon", "Cobalt", "Driftwood", "Ember", "Fathom", "Granite", "Harbor", "Iris", "Juniper", "Keystone",
     "Lumen", "Meridian", "Northwind", "Orchid", "Pinnacle", "Quantum", "Redwood", "Sierra", "Tidal", "Umber", "Vertex",
     "Willow", "Xenon", "Yarrow", "Zenith", "Atlas", "Brightline", "Cascade", "Delta", "Evergreen", "Foxglove", "Gemstone",
     "Halcyon", "Ironclad", "Jasper", "Kinetic", "Lattice", "Monarch", "Nimbus", "Onyx", "Polaris", "Quill", "Riverstone"]
B = ["Analytics", "Health", "Logistics", "Labs", "Robotics", "Systems", "Commerce", "Energy", "Learning", "Financial",
     "Media", "Bio", "Software", "Security", "Insurance", "Legal", "Retail", "Mobility", "Foods", "Networks", "Capital",
     "Data", "Cloud", "Studios", "Pharma", "Telecom", "Manufacturing", "Travel"]
LEGAL = ["Inc.", "Inc", "LLC", "Ltd", "Ltd.", "GmbH", "Corp.", "Corporation", "Co.", "S.A.", "PLC", ""]
COUNTRIES = {"US": ["US", "USA", "United States", "U.S.", "United States of America"],
             "GB": ["GB", "UK", "United Kingdom", "England"], "DE": ["DE", "Germany", "Deutschland"],
             "FR": ["FR", "France"], "CA": ["CA", "Canada"], "IN": ["IN", "India"], "JP": ["JP", "Japan"],
             "AU": ["AU", "Australia"], "SG": ["SG", "Singapore"], "BR": ["BR", "Brazil"]}
COUNTRY_W = {"US": 0.48, "GB": 0.1, "DE": 0.08, "FR": 0.05, "CA": 0.06, "IN": 0.07, "JP": 0.05, "AU": 0.04, "SG": 0.03, "BR": 0.04}
INDUSTRY = {  # canonical -> labels each source uses
    "Software": (["Software", "SaaS", "Computer Software", "Information Technology"], "Software Publishers"),
    "Financial Services": (["Fintech", "Financial Services", "Banking", "Finance"], "Financial Services"),
    "Healthcare": (["Healthcare", "Health Care", "Hospitals", "Medical"], "Health Care Providers"),
    "Retail and E-commerce": (["Retail", "E-commerce", "Ecommerce", "Consumer Goods"], "Retail Trade"),
    "Manufacturing": (["Manufacturing", "Industrial", "Hardware"], "Manufacturing"),
    "Media and Entertainment": (["Media", "Entertainment", "Publishing"], "Media and Publishing"),
    "Professional Services": (["Consulting", "Legal", "Professional Services"], "Professional Services"),
    "Education": (["Education", "EdTech", "E-Learning"], "Educational Services"),
}
USE_CASES = {  # phrasings vary; several avoid the obvious keywords on purpose
    "customer_support": ["support agents", "its help desk", "resolving customer tickets", "a virtual assistant that handles customer inquiries",
                         "deflecting inbound questions before they reach a human"],
    "coding_assistant": ["developer tooling", "code review", "writing and reviewing code", "an internal copilot for its engineers",
                         "speeding up software delivery"],
    "document_processing": ["contract review", "invoice handling", "claims intake", "reading and extracting data from paperwork",
                            "working through underwriting files"],
    "search_and_knowledge": ["enterprise search", "its internal wiki", "answering employees' questions from internal docs",
                             "a research assistant for its analysts", "finding precedent across past cases"],
    "content_generation": ["marketing copy", "product descriptions", "drafting campaigns", "personalised outreach at scale",
                           "first drafts for its editorial team"],
    "data_analysis": ["forecasting", "dashboards", "turning spreadsheets into answers", "natural-language questions over its warehouse",
                      "spotting anomalies in operational metrics"],
    "none": [],
}
TRAPS = {  # descriptions of companies that do NOT use AI, but whose business sounds like a use case
    "customer_support": "runs outsourced customer service centres", "data_analysis": "builds analytics dashboards for clients",
    "content_generation": "is a content and copywriting agency", "document_processing": "offers document storage and shredding",
    "search_and_knowledge": "publishes research reports", "coding_assistant": "runs coding bootcamps",
}
FREE = ["gmail.com", "outlook.com", "yahoo.com", "hotmail.com", "proton.me"]
FIRST = ["alex", "sam", "jordan", "priya", "chen", "maria", "omar", "lena", "kofi", "yuki", "diego", "anna"]


def _w(rng, weights: dict):
    r, acc = rng.random(), 0.0
    for k, w in weights.items():
        acc += w
        if r < acc:
            return k
    return list(weights)[-1]


def _typo(rng, s: str) -> str:
    if len(s) < 5:
        return s
    i = rng.randrange(1, len(s) - 2)
    return s[:i] + s[i + 1] + s[i] + s[i + 2:] if rng.random() < 0.5 else s[:i] + s[i + 1:]


def _describe(rng, name: str, use: str, industry: str) -> str:
    base = f"{name} is {'an' if industry[0] in 'AEIOU' else 'a'} {industry.lower()} company"
    if use == "none":
        if rng.random() < 0.4:  # sounds like a use case, but there is no AI in it
            return f"{name} {rng.choice(list(TRAPS.values()))}; it has no AI programme yet."
        return base + rng.choice([" serving mid-sized businesses.", " with offices in several countries.",
                                  " founded by industry veterans.", " focused on operational excellence."])
    a, b = rng.sample(USE_CASES[use], 2)
    other = rng.choice([u for u in USE_CASES if u not in ("none", use)])
    r = rng.random()
    if r < 0.15:
        return base + f" exploring AI across the business, starting with {a}."
    if r < 0.30:
        return base + f" using AI mainly for {a}, with a smaller pilot in {rng.choice(USE_CASES[other])}."
    if r < 0.40:
        return base + f" that uses AI for {a}; it decided against AI for {rng.choice(USE_CASES[other])}."
    if r < 0.55:
        return base + f" whose teams rely on AI for {a} and {b}."
    return base + f" using AI for {a} and {b}."


def build(n: int = 2500, seed: int = 7, today: date | None = None) -> dict:
    rng = random.Random(seed)
    today = today or date.today()
    RAW.mkdir(parents=True, exist_ok=True)
    TRUTH.mkdir(parents=True, exist_ok=True)

    # ---- true companies, with corporate families ----
    names, companies = set(), []
    for i in range(n):
        for tries in range(10_000):
            nm = f"{rng.choice(A)} {rng.choice(B)}" if tries < 40 else f"{rng.choice(A)} {rng.choice(A)} {rng.choice(B)}"
            if nm not in names:
                break
        else:
            raise SystemExit("could not generate unique names")
        names.add(nm)
        country = _w(rng, COUNTRY_W)
        ind = rng.choice(list(INDUSTRY))
        emp = max(5, int(rng.lognormvariate(5.2, 1.5)))
        use = _w(rng, {"customer_support": 0.18, "coding_assistant": 0.17, "document_processing": 0.14,
                       "search_and_knowledge": 0.14, "content_generation": 0.12, "data_analysis": 0.12, "none": 0.13})
        dom = nm.lower().replace(" ", "") + ".example"  # reserved TLD: no real company
        companies.append({"company_id": f"C{i:05d}", "name": nm, "domain": dom, "country": country, "industry": ind,
                          "employees": emp, "revenue_usd": int(emp * rng.uniform(80_000, 350_000)), "use_case": use,
                          "parent_id": None, "old_domain": None})
    # 160 parents get 2-5 subsidiaries each (subsidiaries are other companies in the list)
    pool = companies[:]
    rng.shuffle(pool)
    parents = [c for c in pool[:160]]
    kids = iter(pool[160:])
    for p in parents:
        p["employees"] = max(p["employees"], 2000)
        for _ in range(rng.randint(2, 5)):
            k = next(kids)
            k["parent_id"] = p["company_id"]
            if rng.random() < 0.4:  # some subsidiaries carry the parent's brand
                k["name"] = f"{p['name'].split()[0]} {k['name'].split()[-1]}"
                base = k["name"]
                for extra in ("", " Group", " International", " Partners", " Holdings", " Worldwide"):
                    if base + extra not in names:
                        k["name"] = base + extra
                        break
                else:
                    k["name"] = k["name"] + f" {len(names)}"
                names.add(k["name"])
                k["domain"] = k["name"].lower().replace(" ", "") + ".example"
    for c in companies:  # rebrands: some sources still use the old domain
        if rng.random() < 0.06:
            c["old_domain"], c["domain"] = c["domain"], c["name"].lower().replace(" ", "-") + "-hq.example"
        c["description"] = _describe(rng, c["name"], c["use_case"], c["industry"])

    truth_map: dict[str, str] = {}
    legal = lambda nm: (nm + " " + rng.choice(LEGAL)).strip()

    # ---- Salesforce accounts: reps typed them in ----
    crm = []
    owners = ["005A01", "005A02", "005A03", "005A04", "005A05", "005A06"]
    acct_of: dict[str, list[str]] = {}
    for c in companies:
        if rng.random() > 0.82:
            continue
        copies = 2 if rng.random() < 0.12 else 1
        for k in range(copies):
            aid = f"001{len(crm):07d}"
            nm = c["name"] if k == 0 else rng.choice([legal(c["name"]), c["name"].upper(), _typo(rng, c["name"]), c["name"] + " (old)"])
            if rng.random() < 0.06:
                nm = _typo(rng, nm)
            site = rng.choice([c["domain"], f"www.{c['domain']}", f"https://{c['domain']}", f"https://www.{c['domain']}/"])
            if c["old_domain"] and rng.random() < 0.5:
                site = c["old_domain"]
            if k == 1 and rng.random() < 0.5:
                site = ""
            crm.append({"Id": aid, "Name": nm, "Website": site, "BillingCountry": rng.choice(COUNTRIES[c["country"]]),
                        "Industry": rng.choice(INDUSTRY[c["industry"]][0]) if rng.random() > 0.15 else "",
                        "NumberOfEmployees": int(c["employees"] * rng.uniform(0.6, 1.5)) if rng.random() > 0.25 else "",
                        "OwnerId": rng.choice(owners), "ParentId": "",
                        "LastModifiedDate": str(today - timedelta(days=rng.randint(1, 700)))})
            truth_map[f"crm:{aid}"] = c["company_id"]
            acct_of.setdefault(c["company_id"], []).append(aid)
    for row in crm:  # reps linked some subsidiaries to their parent account
        cid = truth_map[f"crm:{row['Id']}"]
        parent = next((c["parent_id"] for c in companies if c["company_id"] == cid), None)
        if parent and parent in acct_of and rng.random() < 0.45:
            row["ParentId"] = acct_of[parent][0]

    # ---- product orgs (first party): teams sign up on their own ----
    orgs = []
    for c in companies:
        if rng.random() > 0.7:
            continue
        for _ in range(1 if rng.random() < 0.6 else rng.randint(2, 4)):
            oid = f"org_{len(orgs):06d}"
            nm = rng.choice([c["name"], c["name"].lower(), f"{c['name']} - {rng.choice(['ML', 'Platform', 'Data', 'Support', 'R&D'])}",
                             f"{c['name'].split()[0]} {rng.choice(['prod', 'dev', 'team'])}", f"{rng.choice(FIRST).title()}'s Org"])
            dom = c["domain"] if rng.random() < 0.82 else (c["old_domain"] or rng.choice(FREE)) if rng.random() < 0.5 else rng.choice(FREE)
            orgs.append({"org_id": oid, "org_name": nm, "email_domain": dom, "created_at": str(today - timedelta(days=rng.randint(10, 900))),
                         "seats": rng.randint(1, 60), "spend_30d_usd": round(rng.lognormvariate(6, 1.6), 2)})
            truth_map[f"product:{oid}"] = c["company_id"]
    # whitespace: orgs from companies the CRM has never seen are already included (18% of companies have no account)

    # ---- billing: paying orgs have a customer record with a hard link to the org ----
    billing = []
    for o in orgs:
        if o["spend_30d_usd"] < 300 or rng.random() < 0.15:
            continue
        cid = truth_map[f"product:{o['org_id']}"]
        c = next(x for x in companies if x["company_id"] == cid)
        bid = f"cus_{len(billing):06d}"
        billing.append({"customer_id": bid, "org_id": o["org_id"], "invoice_name": legal(c["name"]).upper() if rng.random() < 0.3 else legal(c["name"]),
                        "billing_email": f"ap@{c['domain'] if rng.random() < 0.85 else rng.choice(FREE)}",
                        "country": rng.choice(COUNTRIES[c["country"]]), "mrr_usd": round(o["spend_30d_usd"] * rng.uniform(0.9, 1.1), 2)})
        truth_map[f"billing:{bid}"] = cid

    # ---- third-party firmographics vendor ----
    vendor = []
    by_id = {c["company_id"]: c for c in companies}
    for c in companies:
        if rng.random() > 0.86:
            continue
        for k in range(2 if rng.random() < 0.02 else 1):
            vid = f"v{len(vendor):06d}"
            pd = by_id[c["parent_id"]]["domain"] if c["parent_id"] and rng.random() < 0.85 else ""
            vendor.append({"vendor_id": vid, "legal_name": legal(c["name"]), "domain": c["old_domain"] if c["old_domain"] and rng.random() < 0.3 else c["domain"],
                           "employees": int(c["employees"] * rng.uniform(0.9, 1.1)), "revenue_usd": int(c["revenue_usd"] * rng.uniform(0.8, 1.2)),
                           "industry": INDUSTRY[c["industry"]][1], "hq_country": c["country"], "parent_domain": pd,
                           "description": c["description"], "updated_at": str(today - timedelta(days=rng.randint(1, 400)))})
            truth_map[f"vendor:{vid}"] = c["company_id"]

    for name, rows in (("crm_accounts", crm), ("product_orgs", orgs), ("billing_customers", billing), ("vendor_firmographics", vendor)):
        with (RAW / f"{name}.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
    (TRUTH / "record_to_company.json").write_text(json.dumps(truth_map))
    (TRUTH / "companies.json").write_text(json.dumps(companies))
    return {"companies": n, "crm_accounts": len(crm), "product_orgs": len(orgs), "billing_customers": len(billing),
            "vendor_records": len(vendor), "corporate_families": len(parents)}


if __name__ == "__main__":
    print(build())
