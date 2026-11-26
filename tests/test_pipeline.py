"""End to end: run the whole graph once on fresh simulated sources and check the guarantees that matter downstream."""

import csv

import duckdb
import pytest

from account_graph import pipeline, sync


@pytest.fixture(scope="module")
def run():
    report = pipeline.run(fresh=True)
    con = duckdb.connect(str(pipeline.WAREHOUSE), read_only=True)
    yield report, con
    con.close()


def q(con, sql):
    return con.execute(sql).fetchall()


def test_dbt_tests_all_pass(run):
    report, _ = run
    assert report["tests"]["total"] >= 30 and not report["tests"]["failed"]


def test_entity_resolution_quality(run):
    ev = run[0]["stats"]["resolution_eval"]
    assert ev["precision"] >= 0.98 and ev["recall"] >= 0.95 and ev["overmerged_keys"] <= 5


def test_hierarchy_never_invents_parents(run):
    ev = run[0]["stats"]["hierarchy_eval"]
    assert ev["precision"] >= 0.98 and ev["recall"] >= 0.7


def test_one_row_per_company_and_every_crm_account_mapped_once(run):
    _, con = run
    assert q(con, "select count(*), count(distinct company_key) from marts.dim_company")[0] == q(con, "select count(distinct company_key), count(distinct company_key) from intermediate.entity_map")[0]
    assert q(con, "select count(*) from (select unnest(crm_account_ids) id from marts.dim_company) group by id having count(*) > 1") == []


def test_sync_never_writes_human_fields(run):
    _, con = run
    assert q(con, "select count(*) from sync.crm_plan where field in ('Name', 'OwnerId')")[0][0] == 0


def test_sync_only_fills_blank_shared_fields(run):
    _, con = run
    assert q(con, "select count(*) from sync.crm_plan where action = 'update' and ownership = 'shared' and current_value is not null")[0][0] == 0


def test_sync_holds_clusters_that_need_review(run):
    _, con = run
    assert q(con, """select count(*) from sync.crm_plan p join marts.dim_company d using (company_key)
                     where d.needs_review and p.action in ('update', 'propose')""")[0][0] == 0


def test_dry_run_job_matches_plan(run):
    _, con = run
    rows = list(csv.DictReader(open(pipeline.DATA / "sync" / "account_update.csv")))
    assert len(rows) == q(con, "select count(distinct crm_id) from sync.crm_plan where action = 'update'")[0][0]
    assert not {"Name", "OwnerId"} & set(rows[0])


def test_partner_view_has_no_commercial_columns(run):
    _, con = run
    cols = {r[0] for r in q(con, "describe access.company_partner_export")}
    assert not cols & {"annual_revenue_usd", "spend_30d_usd", "mrr_usd", "seats", "crm_account_ids"}
    sales = {r[0] for r in q(con, "describe access.company_sales")}
    assert "spend_30d_usd_band" in sales and "spend_30d_usd" not in sales


def test_unpublished_ai_attribute_never_reaches_scores(run):
    report, con = run
    if not report["stats"]["ai"]["published"]:
        assert q(con, "select count(*) from marts.company_scores where ai_use_case is not null")[0][0] == 0
