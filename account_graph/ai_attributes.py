"""An AI-generated attribute held to the same bar as any other source: each company's primary AI use case, read
from its description.

Claude classifies when a key is set (keyword rules otherwise). Before anything is published, predictions are scored
against a hand-labelled gold set. The confidence threshold is the lowest one that keeps precision at the target, and
the attribute ships only if it does so with enough coverage. Below the bar it is computed but not published.
"""

from __future__ import annotations

import csv
import json
import os
import random
import re
from collections import Counter
from pathlib import Path

import duckdb

from . import db

LABELS = ["customer_support", "coding_assistant", "document_processing", "search_and_knowledge", "content_generation",
          "data_analysis", "none"]
KEYWORDS = {
    "customer_support": ["support", "help desk", "customer service", "ticket", "customer questions"],
    "coding_assistant": ["code", "coding", "developer", "software engineering", "pull request"],
    "document_processing": ["document", "contract", "invoice", "claims", "forms"],
    "search_and_knowledge": ["search", "knowledge", "wiki", "research", "finds answers"],
    "content_generation": ["content", "copy", "product descriptions", "emails", "creative"],
    "data_analysis": ["analytics", "dashboard", "forecast", "sql", "insights"],
}
PRIMARY = re.compile(r"\b(mainly|primarily) for ([^,.]+)")


def rules(desc: str) -> tuple[str, float]:
    text = desc.lower()
    m = PRIMARY.search(text)
    scope = m.group(2) if m else text  # "mainly for X, with a pilot in Y": only X counts
    hits = Counter({k: sum(scope.count(w) for w in ws) for k, ws in KEYWORDS.items()})
    (top, n1), (_, n2) = (hits.most_common(2) + [("none", 0)] * 2)[:2]
    if n1 == 0:
        return "none", 0.7
    conf = 0.55 + 0.15 * (n1 - n2) + (0.1 if "exploring" not in text else -0.2)
    return top, round(max(0.3, min(0.97, conf)), 2)


USAGE = {"input_tokens": 0, "output_tokens": 0}


def claude(descs: list[tuple[str, str]]) -> dict[str, tuple[str, float]] | None:
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        return None
    import anthropic
    client = anthropic.Anthropic(api_key=key)
    out: dict[str, tuple[str, float]] = {}
    for i in range(0, len(descs), 40):
        chunk = descs[i:i + 40]
        r = client.messages.create(
            model=os.getenv("AG_MODEL", "claude-haiku-5-5"), max_tokens=3000,
            tools=[{"name": "submit", "description": "Return one label per company.", "input_schema": {
                "type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "string"}, "label": {"type": "string", "enum": LABELS},
                    "confidence": {"type": "number"}}, "required": ["id", "label", "confidence"]}}}, "required": ["items"]}}],
            tool_choice={"type": "tool", "name": "submit"},
            messages=[{"role": "user", "content": "For each company, pick the primary way it uses AI from the labels. Use 'none' if the "
                       "description does not say. Confidence 0-1; be lower for vague descriptions.\n\n" +
                       json.dumps([{"id": k, "description": d} for k, d in chunk])}])
        USAGE["input_tokens"] += r.usage.input_tokens
        USAGE["output_tokens"] += r.usage.output_tokens
        block = next(b for b in r.content if b.type == "tool_use")
        for it in block.input["items"]:
            out[it["id"]] = (it["label"], float(it["confidence"]))
    return out


def make_gold(truth_dir: Path, gold_path: Path, con: duckdb.DuckDBPyConnection, n: int = 250, seed: int = 11) -> None:
    """The demo's stand-in for a hand-labelled set: 250 companies, labels from the simulation."""
    if gold_path.exists():
        return
    rec = json.loads((truth_dir / "record_to_company.json").read_text())
    comps = {c["company_id"]: c for c in json.loads((truth_dir / "companies.json").read_text())}
    rows = con.sql("SELECT record_id, description FROM staging.stg_vendor_firmographics").fetchall()
    random.Random(seed).shuffle(rows)
    gold_path.parent.mkdir(parents=True, exist_ok=True)
    with gold_path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["vendor_record_id", "label"])
        for rid, _ in rows[:n]:
            w.writerow([rid, comps[rec[rid]]["use_case"]])


def run(con: duckdb.DuckDBPyConnection, gold_path: Path, precision_target: float = 0.9, min_coverage: float = 0.6) -> dict:
    rows = con.sql("""SELECT e.company_key, v.record_id, v.description FROM staging.stg_vendor_firmographics v
                      JOIN intermediate.entity_map e USING (record_id) QUALIFY row_number() OVER (PARTITION BY e.company_key ORDER BY v.as_of DESC) = 1""").fetchall()
    by_record = {rid: (key, d) for key, rid, d in rows}
    llm = claude([(k, d) for k, _, d in rows])
    method = "claude" if llm else "rules"
    preds = {k: (llm[k] if llm and k in llm else rules(d)) for k, _, d in rows}

    gold = [(r["vendor_record_id"], r["label"]) for r in csv.DictReader(gold_path.open())]
    scored = [(preds[by_record[rid][0]], label) for rid, label in gold if rid in by_record]
    def at(th):
        kept = [(p, l) for (p, c), l in scored if c >= th]
        correct = sum(1 for p, l in kept if p == l)
        return (correct / len(kept) if kept else 0.0), len(kept) / max(len(scored), 1)
    acc_all = sum(1 for (p, _), l in scored if p == l) / max(len(scored), 1)
    threshold, prec, cov = None, 0.0, 0.0
    for th in sorted({c for (_, c), _ in scored}):
        p, c = at(th)
        if p >= precision_target:
            threshold, prec, cov = th, p, c
            break
    published = threshold is not None and cov >= min_coverage
    curve = [{"threshold": th, "precision": round(at(th)[0], 4), "coverage": round(at(th)[1], 4)}
             for th in sorted({c for (_, c), _ in scored})]
    per_label = {}
    for lab in LABELS:
        tp = sum(1 for (p, _), l in scored if p == lab and l == lab)
        fp = sum(1 for (p, _), l in scored if p == lab and l != lab)
        fn = sum(1 for (p, _), l in scored if p != lab and l == lab)
        per_label[lab] = {"precision": round(tp / (tp + fp), 3) if tp + fp else None, "recall": round(tp / (tp + fn), 3) if tp + fn else None,
                          "support": tp + fn}
    con.execute("""CREATE OR REPLACE TABLE intermediate.ai_attributes (company_key VARCHAR, ai_use_case VARCHAR, confidence DOUBLE,
                   method VARCHAR, published BOOLEAN)""")
    db.insert(con, "intermediate.ai_attributes", [(k, lab, c, method, bool(published and c >= threshold)) for k, (lab, c) in preds.items()])
    report = {"method": method, "gold_size": len(scored), "accuracy_all": round(acc_all, 4), "precision_target": precision_target,
              "threshold": threshold, "precision_at_threshold": round(prec, 4), "coverage_at_threshold": round(cov, 4),
              "published": published, "companies_labelled": len(preds), **USAGE,
              # prices per million tokens come from env so they track the price list, not this file
              "cost_usd": round(USAGE["input_tokens"] / 1e6 * float(os.getenv("AG_PRICE_IN", "1")) +
                                USAGE["output_tokens"] / 1e6 * float(os.getenv("AG_PRICE_OUT", "5")), 4),
              "companies_published": sum(1 for _, c in preds.values() if published and c >= threshold), "per_label": per_label, "curve": curve, "min_coverage": min_coverage,
              "misses": [{"description": by_record[rid][1], "gold": label, "predicted": preds[by_record[rid][0]][0],
                          "confidence": preds[by_record[rid][0]][1]}
                         for rid, label in gold if rid in by_record and preds[by_record[rid][0]][0] != label][:12],
              "reason": ("meets the bar" if published else
                         f"held back: precision {precision_target:.0%} is only reached at {cov:.0%} coverage" if threshold else
                         f"held back: no threshold reaches {precision_target:.0%} precision")}
    con.execute("CREATE OR REPLACE TABLE intermediate.ai_eval AS SELECT ? AS report", [json.dumps(report)])
    return report
