"""Writes the console's data: one JS file with everything the static console reads, built from the warehouse."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import duckdb


def _rows(con, sql):
    cur = con.sql(sql)
    cols = cur.columns
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def snapshot(con: duckdb.DuckDBPyConnection, report: dict, out: Path) -> None:
    companies = _rows(con, """
        select d.company_key k, d.name n, d.domain dom, d.employees emp, d.employees_source emp_src, d.industry ind,
               d.hq_country ctry, d.region reg, d.annual_revenue_usd rev, d.parent_key par, d.ultimate_parent_key top,
               d.hierarchy_depth depth, d.product_orgs orgs, d.seats, d.spend_30d_usd spend, d.mrr_usd mrr,
               d.crm_account_ids crm, d.missing_from_crm no_crm, d.has_conflict conflict, d.has_stale_attribute stale,
               d.needs_review review, s.segment seg, s.territory terr, s.icp_score icp, s.ai_use_case ai,
               s.ai_use_case_confidence ai_conf, s.family_size fam
        from marts.dim_company d join marts.company_scores s using (company_key) order by s.icp_score desc""")
    prov = defaultdict(list)
    for r in _rows(con, """select company_key k, attribute a, value v, source s, cast(as_of as varchar) d, age_days age, fresh f,
                                  conflict c, [x.value || '|' || x.source || '|' || cast(x.as_of as varchar) || '|' || cast(x.fresh as varchar)
                                               for x in alternatives] alt
                           from marts.company_attribute_provenance"""):
        seen, alt = set(), []
        for a in r["alt"]:  # one entry per distinct (value, source), newest first
            v, src = a.split("|")[:2]
            if (v, src) not in seen:
                seen.add((v, src))
                alt.append(a)
        r["alt"] = alt if len(alt) > 1 else []
        prov[r.pop("k")].append(r)
    recs = defaultdict(list)
    for r in _rows(con, """select e.company_key k, r.record_id id, r.source s, r.name_raw n, r.domain dom, r.country_iso c,
                                  e.match_reason why, e.confidence conf
                           from intermediate.entity_map e join intermediate.int_records r using (record_id)"""):
        recs[r.pop("k")].append(r)
    ai_unpub = dict(con.sql("select company_key, ai_use_case || '|' || confidence || '|' || published from intermediate.ai_attributes").fetchall())
    for c in companies:
        c["prov"], c["recs"], c["ai_raw"] = prov.get(c["k"], []), recs.get(c["k"], []), ai_unpub.get(c["k"])
    ai_eval = json.loads(con.execute("select report from intermediate.ai_eval").fetchall()[0][0])
    plan = con.sql("select * from sync.crm_plan order by action, company_key, field").fetchall()
    reasons = sorted({r[7] for r in plan})
    sync_rows = {"columns": ["action", "crm_id", "company_key", "field", "current", "proposed", "ownership", "reason"],
                 "reasons": reasons, "rows": [list(r[:7]) + [reasons.index(r[7])] for r in plan]}
    runs = _rows(con, "select run_at, healthy, seconds from ops.runs order by run_at")
    data = {"report": report, "companies": companies, "ai_eval": ai_eval, "sync": sync_rows, "runs": runs}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("window.__SNAPSHOT__ = " + json.dumps(data, default=str, separators=(",", ":")) + ";\n")
