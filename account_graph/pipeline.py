"""Runs the whole graph in order and records the run.

  sources -> dbt staging -> entity resolution -> hierarchy -> AI attribute (gated) -> dbt marts + tests
          -> Salesforce sync plan -> access views -> run record -> console snapshot

A failed dbt test stops the run before anything is planned for the CRM: bad data is never delivered.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import duckdb

from . import access, ai_attributes, hierarchy, observe, resolve, sim, sync

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
WAREHOUSE = DATA / "warehouse.duckdb"


def _env() -> dict:
    return os.environ | {"AG_WAREHOUSE": str(WAREHOUSE), "AG_RAW_DIR": str(DATA / "raw")}


def dbt(*args: str, results_name: str) -> None:
    cmd = [sys.executable, "-m", "dbt.cli.main", *args, "--project-dir", str(ROOT / "dbt"), "--profiles-dir", str(ROOT / "dbt")]
    p = subprocess.run(cmd, env=_env(), cwd=ROOT, capture_output=True, text=True)
    target = DATA / "dbt_target"
    if (target / "run_results.json").exists():
        (target / "run_results.json").replace(target / f"run_results_{results_name}.json")
    if p.returncode != 0:
        tail = "\n".join(l for l in p.stdout.splitlines() if "ERROR" in l or "FAIL" in l)[-3000:]
        raise RuntimeError(f"dbt {' '.join(args)} failed:\n{tail or p.stdout[-3000:]}")


def run(fresh: bool = False, apply_sync: bool = False) -> dict:
    steps, stats = [], {}

    def step(name, fn):
        t = time.perf_counter()
        out = fn()
        steps.append({"step": name, "seconds": round(time.perf_counter() - t, 2)})
        print(f"  {name:<22} {steps[-1]['seconds']:>6.2f}s", flush=True)
        return out

    for f in (DATA / "dbt_target").glob("run_results*.json"):
        f.unlink()
    if fresh or not (DATA / "raw" / "crm_accounts.csv").exists():
        stats["sources"] = step("simulate sources", sim.build)
        WAREHOUSE.unlink(missing_ok=True)  # new sources reuse record ids, so last run's keys and gold set mean nothing
        (DATA / "gold" / "ai_use_case_gold.csv").unlink(missing_ok=True)
    step("dbt staging", lambda: dbt("build", "--select", "+int_records", results_name="staging"))
    con = duckdb.connect(str(WAREHOUSE))
    try:
        stats["resolution"] = step("entity resolution", lambda: resolve.resolve(con))
        stats["resolution_eval"] = resolve.evaluate(con, DATA / "truth" / "record_to_company.json")
        stats["hierarchy"] = step("hierarchy", lambda: hierarchy.build(con))
        stats["hierarchy_eval"] = hierarchy.evaluate(con, DATA / "truth")
        gold = DATA / "gold" / "ai_use_case_gold.csv"
        ai_attributes.make_gold(DATA / "truth", gold, con)
        stats["ai"] = step("AI attribute", lambda: ai_attributes.run(con, gold))
    finally:
        con.close()  # dbt needs the file lock
    step("dbt marts and tests", lambda: dbt("build", "--exclude", "+int_records", results_name="marts"))
    con = duckdb.connect(str(WAREHOUSE))
    try:
        stats["sync"] = step("Salesforce sync plan", lambda: sync.plan(con))
        stats["sync_apply"] = step("sync (dry run)" if not apply_sync else "sync (live)",
                                   lambda: sync.apply(con, ROOT, dry_run=not apply_sync))
        stats["access"] = step("access views", lambda: access.build(con))
        report = observe.record(con, DATA / "dbt_target", steps, stats)
        from . import export
        export.snapshot(con, report, ROOT / "console" / "snapshot.js")
    finally:
        con.close()
    return report


def main() -> None:
    ap = argparse.ArgumentParser(prog="account-graph")
    ap.add_argument("command", choices=["demo", "run"], help="demo: regenerate sources and run everything; run: use existing sources")
    ap.add_argument("--apply", action="store_true", help="send the Salesforce update (needs SF_INSTANCE_URL and SF_ACCESS_TOKEN)")
    a = ap.parse_args()
    print("account-graph run")
    r = run(fresh=a.command == "demo", apply_sync=a.apply)
    s = r["stats"]
    print(json.dumps({
        "entity_resolution": {k: s["resolution_eval"][k] for k in ("precision", "recall", "f1")} | {"companies": s["resolution"]["companies"]},
        "hierarchy": {k: s["hierarchy_eval"][k] for k in ("precision", "recall")},
        "ai_attribute": {k: s["ai"][k] for k in ("method", "accuracy_all", "threshold", "coverage_at_threshold", "published")},
        "dbt_tests": {k: r["tests"][k] for k in ("total", "passed", "failed")},
        "sync": s["sync"]["by_action"], "seconds": r["seconds_total"]}, indent=2))


if __name__ == "__main__":
    main()
