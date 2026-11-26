"""Observability for each run: how long each step and model took, row counts, test results, source freshness against
its SLA, and what it cost. Every run is appended to ops.runs so trends can be read back."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb

FRESHNESS_SLA_DAYS = {  # how stale each source's newest record may be before the run is flagged
    "crm": 2, "product": 14, "billing": 2, "vendor": 45,  # product: newest sign-up; two quiet weeks means the export stalled
}
SOURCES = {"crm": "staging.stg_crm_accounts", "product": "staging.stg_product_orgs",
           "billing": "staging.stg_billing_customers", "vendor": "staging.stg_vendor_firmographics"}
TABLES = ["intermediate.int_records", "intermediate.entity_map", "intermediate.company_hierarchy", "intermediate.ai_attributes",
          "marts.company_attribute_provenance", "marts.dim_company", "marts.company_scores", "marts.fct_company_usage",
          "sync.crm_plan"]


def dbt_results(target_dir: Path) -> list[dict]:
    out = []
    for f in sorted(target_dir.glob("run_results*.json")):
        for r in json.loads(f.read_text())["results"]:
            uid = r["unique_id"]
            out.append({"node": uid.split(".")[-1] if not uid.startswith("test.") else uid.split(".")[2],
                        "kind": uid.split(".")[0], "status": r["status"], "seconds": round(r["execution_time"], 3),
                        "failures": r.get("failures")})
    return out


def record(con: duckdb.DuckDBPyConnection, target_dir: Path, steps: list[dict], stats: dict, today: date | None = None) -> dict:
    today = today or date.today()
    fresh = []
    for src, table in SOURCES.items():
        newest = con.execute(f"select max(as_of) from {table}").fetchall()[0][0]
        age = (today - newest).days if newest else None
        fresh.append({"source": src, "newest_record": str(newest), "age_days": age, "sla_days": FRESHNESS_SLA_DAYS[src],
                      "ok": age is not None and age <= FRESHNESS_SLA_DAYS[src]})
    rows = {}
    for t in TABLES:
        try:
            rows[t] = con.execute(f"select count(*) from {t}").fetchall()[0][0]
        except duckdb.Error:
            rows[t] = None
    nodes = dbt_results(target_dir)
    tests = [n for n in nodes if n["kind"] == "test"]
    report = {
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "steps": steps, "seconds_total": round(sum(s["seconds"] for s in steps), 2),
        "models": [n for n in nodes if n["kind"] in ("model", "seed")],
        "tests": {"total": len(tests), "passed": sum(t["status"] == "pass" for t in tests),
                  "failed": [t["node"] for t in tests if t["status"] in ("fail", "error")],
                  "warned": [t["node"] for t in tests if t["status"] == "warn"]},
        "freshness": fresh, "row_counts": rows, "stats": stats,
        "llm_cost_usd": stats.get("ai", {}).get("cost_usd", 0.0),
    }
    report["healthy"] = not report["tests"]["failed"]
    con.execute("create schema if not exists ops")
    con.execute("create table if not exists ops.runs (run_at varchar, healthy boolean, seconds double, report json)")
    con.execute("insert into ops.runs values (?, ?, ?, ?)", [report["run_at"], report["healthy"], report["seconds_total"],
                                                             json.dumps(report, default=str)])
    return report
