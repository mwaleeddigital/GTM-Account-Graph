"""Delivery to Salesforce: compare the canonical record with what is in the CRM, and plan the smallest safe set of writes.

Field ownership decides what the platform may write:
  platform  - fields the platform computes (company key, segment, territory, ICP score, AI use case, parent account).
              Always written when they differ.
  shared    - fields reps also edit (website, employees, industry, country). Filled when the CRM is blank;
              when the CRM disagrees, the change is proposed for review, never written.
  human     - fields only people own (name, owner). Never written.
Duplicate CRM accounts that resolve to one company become merge suggestions, and companies with real product spend
but no CRM account become create suggestions. Nothing is sent unless the plan is applied with a live adapter.
"""

from __future__ import annotations

import csv
import io
import json
import os
from collections import Counter
from dataclasses import dataclass, asdict
from pathlib import Path

import duckdb

from . import db

OWNERSHIP = {
    "Canonical_Company_Key__c": "platform", "Segment__c": "platform", "Territory__c": "platform",
    "ICP_Score__c": "platform", "AI_Use_Case__c": "platform", "ParentId": "platform",
    "Website": "shared", "NumberOfEmployees": "shared", "Industry": "shared", "BillingCountry": "shared",
    "Name": "human", "OwnerId": "human",
}
CREATE_MIN_SPEND = 500  # 30-day product spend that makes an un-tracked company worth an account


@dataclass
class Change:
    action: str          # update | propose | merge | create
    crm_id: str | None
    company_key: str
    field: str | None
    current: str | None
    proposed: str | None
    ownership: str | None
    reason: str


def _s(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    return s or None


def plan(con: duckdb.DuckDBPyConnection) -> dict:
    crm = {r[0]: r for r in con.sql("""
        select c.source_id, e.company_key, c.domain, c.employees, c.industry, c.country_iso, c.parent_source_id, c.as_of,
               c.name_raw
        from staging.stg_crm_accounts c join intermediate.entity_map e using (record_id)""").fetchall()}
    canon = {r[0]: r for r in con.sql("""
        select d.company_key, d.domain, d.employees, d.industry, d.hq_country, d.parent_key, s.segment, s.territory,
               s.icp_score, s.ai_use_case, d.crm_account_ids, d.spend_30d_usd, d.name, d.needs_review
        from marts.dim_company d join marts.company_scores s using (company_key)""").fetchall()}
    # the CRM account that stands for each company: the most recently edited one
    primary = {}
    for sid, key, *_rest in sorted(crm.values(), key=lambda r: r[7]):
        primary[key] = sid
    changes: list[Change] = []

    for key, (_, dom, emp, ind, ctry, parent, seg, terr, icp, ai, ids, spend, name, review) in canon.items():
        ids = list(ids or [])
        if not ids:
            if (spend or 0) >= CREATE_MIN_SPEND:
                changes.append(Change("create", None, key, None, None, name, None,
                                      f"${spend:,.0f} product spend in 30 days and no Salesforce account"))
            continue
        if len(ids) > 1:
            keep = primary[key]
            for other in ids:
                if other != keep:
                    changes.append(Change("merge", other, key, "MasterRecordId", None, keep, None,
                                          f"{len(ids)} accounts resolve to one company; keep the most recently edited"))
        if review:
            continue  # the cluster spans several domains; hold writes until a person confirms it
        sid = primary[key]
        _, _, c_dom, c_emp, c_ind, c_ctry, c_parent, _, _ = crm[sid]
        parent_id = primary.get(parent) if parent else None
        wanted = {
            "Canonical_Company_Key__c": (None, key), "Segment__c": (None, seg), "Territory__c": (None, terr),
            "ICP_Score__c": (None, icp), "AI_Use_Case__c": (None, ai),
            "ParentId": (c_parent, parent_id),
            "Website": (c_dom, dom), "NumberOfEmployees": (c_emp, emp), "Industry": (c_ind, ind),
            "BillingCountry": (c_ctry, ctry),
        }
        for field, (cur, new) in wanted.items():
            cur, new = _s(cur), _s(new)
            if new is None or cur == new:
                continue
            own = OWNERSHIP[field]
            if own == "platform":
                why = "platform-owned field" if field.endswith("__c") else "parent from the resolved hierarchy"
                changes.append(Change("update", sid, key, field, cur, new, own, why))
            elif own == "shared" and cur is None:
                changes.append(Change("update", sid, key, field, cur, new, own, "blank in Salesforce"))
            elif own == "shared":
                changes.append(Change("propose", sid, key, field, cur, new, own, "rep-edited field disagrees; needs review"))

    con.execute("create schema if not exists sync")
    con.execute("""create or replace table sync.crm_plan (action varchar, crm_id varchar, company_key varchar, field varchar,
                   current_value varchar, proposed_value varchar, ownership varchar, reason varchar)""")
    if changes:
        db.insert(con, "sync.crm_plan", [tuple(asdict(c).values()) for c in changes])
    by_action = Counter(c.action for c in changes)
    return {"changes": len(changes), "by_action": dict(by_action),
            "accounts_touched": len({c.crm_id for c in changes if c.action == "update"}),
            "by_field": dict(Counter(c.field for c in changes if c.action == "update").most_common()),
            "held_for_review": sum(1 for v in canon.values() if v[13] and v[10])}


def bulk_csv(con: duckdb.DuckDBPyConnection) -> str:
    """One row per account with only the fields being written, in Bulk API 2.0 upsert CSV form."""
    rows: dict[str, dict] = {}
    for crm_id, field, val in con.sql("select crm_id, field, proposed_value from sync.crm_plan where action = 'update'").fetchall():
        rows.setdefault(crm_id, {"Id": crm_id})[field] = val
    fields = ["Id"] + sorted({f for r in rows.values() for f in r if f != "Id"})
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    w.writeheader()
    for r in rows.values():
        w.writerow({f: r.get(f, "") for f in fields})  # an empty cell leaves the field as it is ("#N/A" would clear it)
    return buf.getvalue()


class MockSalesforce:
    """Writes the job it would have sent to disk, so the dry run can be inspected."""

    def __init__(self, out: Path):
        self.out = out

    def update(self, csv_text: str) -> dict:
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.out.write_text(csv_text)
        return {"adapter": "mock", "records": max(csv_text.count("\n") - 1, 0), "written_to": "/".join(self.out.parts[-3:])}


class BulkSalesforce:
    """Salesforce Bulk API 2.0 ingest job (update). Not run against a live org in this repo."""

    def __init__(self, instance_url: str, token: str, version: str = "v61.0"):
        import requests
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}"})
        self.base = f"{instance_url.rstrip('/')}/services/data/{version}/jobs/ingest"

    def update(self, csv_text: str) -> dict:
        job = self.s.post(self.base, json={"object": "Account", "operation": "update", "contentType": "CSV",
                                           "lineEnding": "LF"}).json()
        self.s.put(f"{self.base}/{job['id']}/batches", data=csv_text.encode(), headers={"Content-Type": "text/csv"}).raise_for_status()
        self.s.patch(f"{self.base}/{job['id']}", json={"state": "UploadComplete"}).raise_for_status()
        return {"adapter": "bulk_api_2", "job_id": job["id"]}


def adapter(root: Path):
    if os.getenv("SF_INSTANCE_URL") and os.getenv("SF_ACCESS_TOKEN"):
        return BulkSalesforce(os.environ["SF_INSTANCE_URL"], os.environ["SF_ACCESS_TOKEN"])
    return MockSalesforce(root / "data" / "sync" / "account_update.csv")


def apply(con: duckdb.DuckDBPyConnection, root: Path, dry_run: bool = True) -> dict:
    text = bulk_csv(con)
    if dry_run:
        return MockSalesforce(root / "data" / "sync" / "account_update.csv").update(text) | {"dry_run": True}
    return adapter(root).update(text) | {"dry_run": False}


if __name__ == "__main__":
    print(json.dumps(plan(duckdb.connect(os.environ["AG_WAREHOUSE"])), indent=2))
