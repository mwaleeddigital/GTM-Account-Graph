"""Corporate hierarchy: who owns whom, and each company's ultimate parent.

Two kinds of evidence: the vendor's parent domain (newer records weigh more) and the Parent Account a rep set in
Salesforce. Each company keeps the parent with the most weight. Cycles are broken at their weakest link, so every
company has exactly one ultimate parent.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from datetime import date

import duckdb

from . import db


def build(con: duckdb.DuckDBPyConnection) -> dict:
    key_of = dict(con.sql("SELECT record_id, company_key FROM intermediate.entity_map").fetchall())
    domain_key = {}
    for dom, key, n in con.sql("""SELECT r.domain, e.company_key, COUNT(*) n FROM intermediate.int_records r
                                  JOIN intermediate.entity_map e USING (record_id) WHERE r.domain IS NOT NULL
                                  GROUP BY 1, 2 ORDER BY n""").fetchall():
        domain_key[dom] = key  # most-supported company for each domain wins (ORDER BY n, last one kept)
    votes: dict[str, Counter] = defaultdict(Counter)
    evidence: dict[tuple[str, str], list[str]] = defaultdict(list)
    today = date.today()
    for rid, pdom, as_of in con.sql("SELECT record_id, parent_domain, as_of FROM staging.stg_vendor_firmographics WHERE parent_domain IS NOT NULL").fetchall():
        child, parent = key_of.get(rid), domain_key.get(pdom)
        if child and parent and child != parent:
            w = 2.0 if (today - as_of).days <= 365 else 1.0
            votes[child][parent] += w
            evidence[(child, parent)].append(f"vendor parent domain {pdom}")
    for rid, psid in con.sql("SELECT record_id, parent_source_id FROM staging.stg_crm_accounts WHERE parent_source_id IS NOT NULL").fetchall():
        child, parent = key_of.get(rid), key_of.get(f"crm:{psid}")
        if child and parent and child != parent:
            votes[child][parent] += 1.0
            evidence[(child, parent)].append(f"Salesforce parent account {psid}")
    parent = {c: v.most_common(1)[0][0] for c, v in votes.items()}
    weight = {c: v.most_common(1)[0][1] for c, v in votes.items()}

    cycles_broken = 0
    for start in list(parent):
        seen, node = [], start
        while node in parent and node not in seen:
            seen.append(node)
            node = parent[node]
        if node in seen:  # a cycle: drop the weakest edge in it
            loop = seen[seen.index(node):]
            weakest = min(loop, key=lambda n: weight[n])
            parent.pop(weakest)
            cycles_broken += 1

    def ultimate(k: str) -> tuple[str, int]:
        depth = 0
        while k in parent:
            k, depth = parent[k], depth + 1
        return k, depth

    keys = {k for (k,) in con.sql("SELECT DISTINCT company_key FROM intermediate.entity_map").fetchall()}
    rows = []
    for k in keys:
        top, depth = ultimate(k)
        rows.append((k, parent.get(k), top, depth, "; ".join(sorted(set(evidence.get((k, parent.get(k)), [])))) or None))
    con.execute("""CREATE OR REPLACE TABLE intermediate.company_hierarchy (company_key VARCHAR, parent_key VARCHAR,
                   ultimate_parent_key VARCHAR, depth INTEGER, evidence VARCHAR)""")
    db.insert(con, "intermediate.company_hierarchy", rows)
    families = Counter(r[2] for r in rows)
    return {"companies_with_parent": len(parent), "families": sum(1 for n in families.values() if n > 1),
            "largest_family": max(families.values()), "cycles_broken": cycles_broken}


def evaluate(con: duckdb.DuckDBPyConnection, truth_dir) -> dict:
    rec = json.loads((truth_dir / "record_to_company.json").read_text())
    comps = {c["company_id"]: c for c in json.loads((truth_dir / "companies.json").read_text())}
    # each true company's predicted key = the key most of its records got
    votes = defaultdict(Counter)
    for rid, key in con.sql("SELECT record_id, company_key FROM intermediate.entity_map").fetchall():
        if rid in rec:
            votes[rec[rid]][key] += 1
    key = {c: v.most_common(1)[0][0] for c, v in votes.items()}
    pred = dict(con.sql("SELECT company_key, parent_key FROM intermediate.company_hierarchy").fetchall())
    correct = missing = wrong = extra = 0
    for cid, c in comps.items():
        if cid not in key:
            continue
        p = pred.get(key[cid])
        if c["parent_id"]:
            if p is None:
                missing += 1
            elif p == key.get(c["parent_id"]):
                correct += 1
            else:
                wrong += 1
        elif p is not None:
            extra += 1
    total = correct + missing + wrong
    return {"true_parent_links": total, "found": correct, "missed": missing, "wrong_parent": wrong, "invented": extra,
            "recall": round(correct / total, 4) if total else 1.0,
            "precision": round(correct / (correct + wrong + extra), 4) if correct + wrong + extra else 1.0}
