"""Access control: each consumer reads a view built for its role, never the marts directly.

Revenue and spend are commercially sensitive, so only finance sees exact values; sales sees bands; the
enrichment partner export gets no commercial data at all. The policy is data, so a review is a diff of this dict.
"""

from __future__ import annotations

import duckdb

COLUMNS = ["company_key", "name", "domain", "employees", "industry", "hq_country", "region", "parent_key",
           "ultimate_parent_key", "annual_revenue_usd", "spend_30d_usd", "mrr_usd", "seats", "crm_account_ids"]
BAND = """case when {c} is null then null when {c} < 1000 then 'under 1k' when {c} < 10000 then '1k-10k'
          when {c} < 100000 then '10k-100k' else '100k+' end"""
POLICY = {
    "finance":  {"annual_revenue_usd": "exact", "spend_30d_usd": "exact", "mrr_usd": "exact", "seats": "exact"},
    "sales":    {"annual_revenue_usd": "band", "spend_30d_usd": "band", "mrr_usd": "band", "seats": "exact"},
    "partner_export": {"annual_revenue_usd": "drop", "spend_30d_usd": "drop", "mrr_usd": "drop", "seats": "drop",
                       "crm_account_ids": "drop"},
}


def build(con: duckdb.DuckDBPyConnection) -> dict:
    con.execute("create schema if not exists access")
    out = {}
    for role, rules in POLICY.items():
        cols = []
        for c in COLUMNS:
            how = rules.get(c, "exact")
            if how == "exact":
                cols.append(c)
            elif how == "band":
                cols.append(f"{BAND.format(c=c)} as {c}_band")
        con.execute(f"create or replace view access.company_{role} as select {', '.join(cols)} from marts.dim_company")
        out[role] = [c.split(" as ")[-1] if " as " in c else c for c in cols]
    return out
