"""Entity resolution: which source records are the same company.

Evidence, strongest first:
  1. hard links (a billing customer points at the product org it pays for)
  2. the same registrable domain
  3. the same normalised name and country, when domains are missing or disagree (rebrands)
Records are blocked by domain and by name tokens so only plausible pairs are compared, edges are merged with
union-find, and every company gets a stable key that survives re-runs.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from itertools import combinations

import duckdb

from . import db
from rapidfuzz import fuzz

SOURCE_RANK = {"vendor": 0, "crm": 1, "billing": 2, "product": 3}


class UnionFind:
    def __init__(self):
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def name_score(a: str, b: str) -> float:
    return fuzz.token_sort_ratio(a, b) / 100.0


def resolve(con: duckdb.DuckDBPyConnection, name_threshold: float = 0.92) -> dict:
    recs = con.sql("SELECT record_id, source, name_norm, domain, country_iso, link_record_id FROM intermediate.int_records").fetchall()
    cols = ["record_id", "source", "name_norm", "domain", "country_iso", "link"]
    R = {r[0]: dict(zip(cols, r)) for r in recs}
    uf = UnionFind()
    reasons: dict[tuple[str, str], tuple[str, float]] = {}
    for rid in R:
        uf.find(rid)

    countries: dict[str, set] = {rid: ({r["country_iso"]} if r["country_iso"] else set()) for rid, r in R.items()}

    def link(a: str, b: str, why: str, conf: float, check_country: bool = False):
        if a not in R or b not in R:
            return
        ra, rb = uf.find(a), uf.find(b)
        if ra == rb:
            return
        # a name match must not bridge two clusters already known to be in different countries
        if check_country and countries[ra] and countries[rb] and not countries[ra] & countries[rb]:
            return
        uf.union(a, b)
        root = uf.find(a)
        countries[root] = countries[ra] | countries[rb]
        reasons[(a, b)] = (why, conf)

    # 1. hard links
    for r in R.values():
        if r["link"]:
            link(r["record_id"], r["link"], "billing customer pays for this product org", 1.0)
    # 2. same registrable domain
    by_domain: dict[str, list[str]] = defaultdict(list)
    for r in R.values():
        if r["domain"]:
            by_domain[r["domain"]].append(r["record_id"])
    for ids in by_domain.values():
        for b in ids[1:]:
            link(ids[0], b, "same domain", 0.97)
    # 3. names, blocked by first token so only plausible pairs are compared
    blocks: dict[str, list[dict]] = defaultdict(list)
    for r in R.values():
        if r["name_norm"]:
            blocks[r["name_norm"].split()[0]].append(r)
    compared = 0
    for block in blocks.values():
        if len(block) > 400:  # a very common first word: fall back to exact-name grouping inside it
            groups: dict[str, list[dict]] = defaultdict(list)
            for r in block:
                groups[r["name_norm"]].append(r)
            pairs = (p for g in groups.values() for p in combinations(g, 2))
        else:
            pairs = combinations(block, 2)
        for a, b in pairs:
            compared += 1
            # one-word names ("acme" from "Acme prod") are too ambiguous to match on name alone
            if len(a["name_norm"].split()) < 2 or len(b["name_norm"].split()) < 2:
                continue
            if a["country_iso"] and b["country_iso"] and a["country_iso"] != b["country_iso"]:
                continue
            s = name_score(a["name_norm"], b["name_norm"])
            if s < name_threshold:
                continue
            if a["domain"] and b["domain"] and a["domain"] != b["domain"]:
                if s == 1.0 and a["country_iso"] and a["country_iso"] == b["country_iso"]:
                    link(a["record_id"], b["record_id"], "same name and country, different domain (likely rebrand)", 0.8, True)
                continue
            link(a["record_id"], b["record_id"], f"name {s:.2f} and country agree, one domain missing", round(0.6 + 0.3 * s, 2), True)

    clusters: dict[str, list[str]] = defaultdict(list)
    for rid in R:
        clusters[uf.find(rid)].append(rid)

    # Stable keys: a cluster keeps the key most of its members had last run; otherwise it is hashed from its anchor.
    prev = {}
    try:
        prev = dict(con.sql("SELECT record_id, company_key FROM intermediate.entity_map").fetchall())
    except duckdb.Error:
        pass
    why_of: dict[str, tuple[str, float]] = {}
    for (a, b), v in reasons.items():  # each record's first edge into its cluster
        why_of.setdefault(a, v)
        why_of.setdefault(b, v)
    # pass 1: old keys go to the cluster holding most of their records; pass 2: the rest are hashed from their anchor
    anchors = {root: min(ms, key=lambda m: (SOURCE_RANK[R[m]["source"]], m)) for root, ms in clusters.items()}
    claims = sorted(((n, root, k) for root, ms in clusters.items()
                     for k, n in Counter(prev[m] for m in ms if m in prev).items()), reverse=True)
    key_of: dict[str, str] = {}
    used: set[str] = set()
    for n, root, k in claims:
        if root not in key_of and k not in used:
            key_of[root] = k
            used.add(k)
    for root in clusters:
        if root not in key_of:
            salt = 0
            while (k := "AG-" + hashlib.sha1(f"{anchors[root]}{salt or ''}".encode()).hexdigest()[:10].upper()) in used:
                salt += 1
            key_of[root] = k
            used.add(k)
    rows = []
    for root, members in clusters.items():
        key, anchor = key_of[root], anchors[root]
        domains = {R[m]["domain"] for m in members if R[m]["domain"]}
        for m in members:
            why = why_of.get(m, ("only record for this company", 1.0))
            rows.append((m, key, R[m]["source"], why[0], why[1], len(members), len(domains), anchor))
    con.execute("CREATE SCHEMA IF NOT EXISTS intermediate")
    con.execute("""CREATE OR REPLACE TABLE intermediate.entity_map (record_id VARCHAR, company_key VARCHAR, source VARCHAR,
                   match_reason VARCHAR, confidence DOUBLE, cluster_size INTEGER, cluster_domains INTEGER, anchor_record VARCHAR)""")
    db.insert(con, "intermediate.entity_map", rows)
    return {"records": len(R), "companies": len(clusters), "pairs_compared": compared,
            "needs_review": sum(1 for c in clusters.values() if len({R[m]["domain"] for m in c if R[m]["domain"]}) > 1),
            "reasons": dict(Counter(r[3].split(" (")[0] if r[3].startswith("same name") else r[3].split(",")[0] if r[3].startswith("name") else r[3] for r in rows))}


def evaluate(con: duckdb.DuckDBPyConnection, truth_path) -> dict:
    """Pairwise precision and recall against the simulation's truth, plus how many companies came out whole."""
    truth = json.loads(open(truth_path).read())
    pred = dict(con.sql("SELECT record_id, company_key FROM intermediate.entity_map").fetchall())
    def pairs(assign: dict) -> set:
        groups = defaultdict(list)
        for r, c in assign.items():
            groups[c].append(r)
        return {tuple(sorted(p)) for g in groups.values() for p in combinations(sorted(g), 2)}
    t = {r: truth[r] for r in pred if r in truth}
    tp_pairs, pp = pairs(t), pairs({r: pred[r] for r in t})
    tp = len(tp_pairs & pp)
    prec = tp / len(pp) if pp else 1.0
    rec = tp / len(tp_pairs) if tp_pairs else 1.0
    by_company = defaultdict(set)
    for r, c in t.items():
        by_company[c].add(pred[r])
    whole = sum(1 for keys in by_company.values() if len(keys) == 1)
    keys_to_companies = defaultdict(set)
    for r, c in t.items():
        keys_to_companies[pred[r]].add(c)
    overmerged = sum(1 for cs in keys_to_companies.values() if len(cs) > 1)
    return {"precision": round(prec, 4), "recall": round(rec, 4), "f1": round(2 * prec * rec / (prec + rec), 4) if prec + rec else 0,
            "true_companies": len(by_company), "companies_in_one_record": whole, "split_companies": len(by_company) - whole,
            "overmerged_keys": overmerged}
