"""Unit tests: small, hand-built inputs where the right answer is obvious."""

import types
from datetime import date, timedelta

import duckdb
import pytest

from account_graph import ai_attributes, hierarchy, resolve, sync


def records(con, rows):
    con.execute("create schema if not exists intermediate")
    con.execute("""create or replace table intermediate.int_records (record_id varchar, source varchar, name_norm varchar,
                   domain varchar, country_iso varchar, link_record_id varchar)""")
    con.executemany("insert into intermediate.int_records values (?, ?, ?, ?, ?, ?)", rows)


def clusters(con):
    out = {}
    for rid, key in con.execute("select record_id, company_key from intermediate.entity_map").fetchall():
        out.setdefault(key, set()).add(rid)
    return sorted(sorted(v) for v in out.values())


def test_union_find_merges_transitively():
    uf = resolve.UnionFind()
    uf.union("a", "b"); uf.union("c", "b")
    assert uf.find("a") == uf.find("c")
    assert uf.find("d") != uf.find("a")


def test_resolution_uses_domain_link_and_name_but_not_one_word_names():
    con = duckdb.connect()
    records(con, [
        ("crm:1", "crm", "acme robotics", "acmerobotics.com", "US", None),
        ("vendor:1", "vendor", "acme robotics", "acmerobotics.com", "US", None),
        ("product:1", "product", "acme robotics", None, None, None),        # name + country agree, no domain
        ("billing:1", "billing", "acme robo", None, "US", "product:1"),      # hard link
        ("product:2", "product", "acme", None, None, None),                  # one word: never matched on name
        ("crm:2", "crm", "acme robotics", None, "DE", None),                 # same name, other country
    ])
    resolve.resolve(con)
    assert clusters(con) == [["billing:1", "crm:1", "product:1", "vendor:1"], ["crm:2"], ["product:2"]]


def test_keys_survive_a_rerun():
    con = duckdb.connect()
    records(con, [("crm:1", "crm", "acme robotics", "acme.com", "US", None), ("crm:2", "crm", "zeta labs", "zeta.io", "US", None)])
    resolve.resolve(con)
    first = dict(con.execute("select record_id, company_key from intermediate.entity_map").fetchall())
    resolve.resolve(con)
    assert dict(con.execute("select record_id, company_key from intermediate.entity_map").fetchall()) == first
    assert len(set(first.values())) == 2


def test_hierarchy_breaks_cycles_and_finds_ultimate_parent():
    con = duckdb.connect()
    con.execute("create schema staging; create schema intermediate")
    con.execute("create table intermediate.entity_map as select * from (values ('v:a','A'),('v:b','B'),('v:c','C'),('crm:x','A')) t(record_id, company_key)")
    con.execute("create table intermediate.int_records as select * from (values ('v:a','a.com'),('v:b','b.com'),('v:c','c.com')) t(record_id, domain)")
    recent, old = date.today() - timedelta(days=10), date.today() - timedelta(days=900)
    con.execute("create table staging.stg_vendor_firmographics (record_id varchar, parent_domain varchar, as_of date)")
    # C -> B -> A, plus a weak old claim A -> C that would close a loop
    con.executemany("insert into staging.stg_vendor_firmographics values (?, ?, ?)",
                    [("v:c", "b.com", recent), ("v:b", "a.com", recent), ("v:a", "c.com", old)])
    con.execute("create table staging.stg_crm_accounts (record_id varchar, parent_source_id varchar)")
    out = hierarchy.build(con)
    assert out["cycles_broken"] == 1
    rows = {k: (p, top) for k, p, top in con.execute("select company_key, parent_key, ultimate_parent_key from intermediate.company_hierarchy").fetchall()}
    assert rows == {"A": (None, "A"), "B": ("A", "A"), "C": ("B", "A")}


@pytest.mark.parametrize("desc,label", [
    ("Acme uses AI for its help desk and resolving customer tickets.", "customer_support"),
    ("Acme is a retailer serving mid-sized businesses.", "none"),
])
def test_rules_on_plain_cases(desc, label):
    assert ai_attributes.rules(desc)[0] == label


def _gate_fixture(tmp_path, monkeypatch, right: int):
    con = duckdb.connect()
    con.execute("create schema staging; create schema intermediate")
    con.execute("create table staging.stg_vendor_firmographics (record_id varchar, description varchar, as_of date)")
    con.execute("create table intermediate.entity_map (record_id varchar, company_key varchar)")
    gold = tmp_path / "gold.csv"
    lines = ["vendor_record_id,label"]
    for i in range(100):
        con.execute("insert into staging.stg_vendor_firmographics values (?, ?, current_date)", [f"v:{i}", f"d{i}"])
        con.execute("insert into intermediate.entity_map values (?, ?)", [f"v:{i}", f"K{i}"])
        lines.append(f"v:{i},coding_assistant")
    gold.write_text("\n".join(lines))
    monkeypatch.setattr(ai_attributes, "rules", lambda d: ("coding_assistant" if int(d[1:]) < right else "none", 0.9))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return con, gold


def test_gate_publishes_when_the_bar_is_met(tmp_path, monkeypatch):
    con, gold = _gate_fixture(tmp_path, monkeypatch, right=95)
    rep = ai_attributes.run(con, gold)
    assert rep["published"] and rep["companies_published"] == 100


def test_gate_holds_back_below_the_bar(tmp_path, monkeypatch):
    con, gold = _gate_fixture(tmp_path, monkeypatch, right=70)
    rep = ai_attributes.run(con, gold)
    assert not rep["published"]
    assert con.execute("select count(*) from intermediate.ai_attributes where published").fetchall()[0][0] == 0


def test_claude_path_uses_a_forced_tool_call(monkeypatch):
    calls = []

    class FakeMessages:
        def create(self, **kw):
            calls.append(kw)
            items = [{"id": "K1", "label": "data_analysis", "confidence": 0.93}]
            return types.SimpleNamespace(content=[types.SimpleNamespace(type="tool_use", input={"items": items})],
                                         usage=types.SimpleNamespace(input_tokens=100, output_tokens=20))

    fake = types.SimpleNamespace(Anthropic=lambda api_key: types.SimpleNamespace(messages=FakeMessages()))
    monkeypatch.setitem(__import__("sys").modules, "anthropic", fake)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    out = ai_attributes.claude([("K1", "Forecasting with AI.")])
    assert out == {"K1": ("data_analysis", 0.93)}
    assert calls[0]["tool_choice"] == {"type": "tool", "name": "submit"}
    assert calls[0]["tools"][0]["input_schema"]["properties"]["items"]["items"]["properties"]["label"]["enum"] == ai_attributes.LABELS


def test_bulk_csv_leaves_untouched_fields_empty():
    con = duckdb.connect()
    con.execute("create schema sync")
    con.execute("""create table sync.crm_plan (action varchar, crm_id varchar, company_key varchar, field varchar,
                   current_value varchar, proposed_value varchar, ownership varchar, reason varchar)""")
    con.execute("""insert into sync.crm_plan values ('update','001A','K','Segment__c',null,'SMB','platform','x'),
                   ('update','001B','K2','Industry',null,'Software','shared','x'), ('propose','001B','K2','Website','a.com','b.com','shared','x')""")
    text = sync.bulk_csv(con)
    assert text.splitlines() == ["Id,Industry,Segment__c", "001A,,SMB", "001B,Software,"]
