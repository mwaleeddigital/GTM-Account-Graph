# Account Graph

One trusted record for every company a go-to-market team sells to, built the way a GTM data foundation has to work:
entity resolution across sources, a canonical layer with provenance and freshness, corporate hierarchy, an AI-generated
attribute held to the same quality bar as everything else, and delivery to Salesforce that never overwrites people.

Built as a portfolio project for the Data Engineer, GTM Systems role at Anthropic.

```
 Salesforce ─┐
 Product     ├─ dbt staging ─ entity resolution ─ hierarchy ─ AI attribute ─ dbt marts + 31 tests ─┬─ Salesforce sync plan (Bulk API 2.0)
 Billing     │   (normalise)   (union-find,        (votes,     (Claude or      (survivorship,        ├─ access views per role
 Vendor     ─┘                  stable keys)        cycles)     rules, gated)   scores, territory)    └─ run record + console
```

## What a run produces

Numbers from the run committed in `console/snapshot.js`, on simulated sources (see "What is real" below).

| | |
|---|---|
| Source records | 9,218 across four systems |
| Canonical companies | 2,613, in 155 corporate families; 75 held for a person to confirm |
| Matching, pairwise | precision 100.0%, recall 96.9%, 0 keys holding two companies, 128 companies still split |
| Hierarchy | 425 of 549 true parent links found, 0 wrong, 0 invented |
| dbt | 31 of 31 tests pass. A failure stops the run before anything is planned for Salesforce |
| AI use case | keyword rules, 70.9% accurate on 244 labelled companies overall. At confidence 0.8 they are 90.5% precise on 61% of companies, so only those 1,305 labels are published |
| Salesforce plan | 9,927 safe updates on 2,004 accounts, 1,214 changes sent to review, 225 merge and 217 create suggestions |
| Time | about 10 seconds end to end on a laptop |

## The parts

**Entity resolution** (`account_graph/resolve.py`). Evidence strongest first: hard links (a billing customer points at the
product org it pays for), the same registrable domain, then the same normalised name and country when a domain is missing or
differs (rebrands). Records are blocked on their first name token, one-word names never match on name alone, and a name match
may not join two clusters already known to sit in different countries. Clusters come from union-find. Company keys are stable:
on a rerun each cluster keeps the key most of its records had; new clusters are hashed from their anchor record.
Clusters spanning more than one domain are marked for review.

**Canonical layer** (`dbt/models/marts`). `company_attribute_provenance` picks each attribute by rules in a seed
(`survivorship_rules.csv`): a value within its maximum age beats a stale one, then source priority, then the newest. Every chosen
value keeps its source, record, age and the alternatives that lost, and disagreements are flagged. `dim_company` is the wide
record; `company_scores` holds segment, territory and ICP score.

**Hierarchy** (`account_graph/hierarchy.py`). Parent evidence comes from the vendor's parent domain (recent records weigh double)
and the Parent Account reps set in Salesforce. Each company keeps its best-supported parent, cycles are broken at the weakest
link, and every company gets an ultimate parent, which family-level segmentation uses.

**AI attribute** (`account_graph/ai_attributes.py`). Each company's primary AI use case, read from its description by Claude
(forced tool call, fixed label set) or by keyword rules when no key is set. Predictions are scored against a labelled gold set.
The confidence threshold is the lowest that keeps precision at 90%, and the attribute is published only if that threshold still
labels at least 60% of companies. Below the bar it is stored but kept out of scores and out of Salesforce. Token use and cost go
into the run record.

**Delivery to Salesforce** (`account_graph/sync.py`). Field ownership decides what may be written: platform fields (company key,
segment, territory, ICP score, AI use case, parent) are written when they differ; shared fields (website, employees, industry,
country) are filled only when blank and otherwise sent to review; human fields (name, owner) are never written. Duplicate
accounts become merge suggestions, paying companies with no account become create suggestions, and clusters awaiting review get
no writes. The run writes the Bulk API 2.0 CSV to `data/sync/account_update.csv`; `--apply` with credentials sends it.

**Observability and access** (`observe.py`, `access.py`). Each run records step and model timings from dbt's run results, row
counts, test results, source freshness against per-source SLAs, and LLM cost, and appends itself to `ops.runs`. Consumers read
role views: finance sees revenue and spend exactly, sales sees bands, the partner export sees neither.

## Run it

```bash
pip install -r requirements.txt
python -m account_graph.pipeline demo     # regenerate sources, run everything, rewrite console/snapshot.js
python -m account_graph.pipeline run      # rerun on the same sources; keys stay stable
python -m pytest -q                       # 20 tests, including one full pipeline run
cd console && python -m http.server 8000  # the console reads snapshot.js
```

dbt can also be run directly from the repo root:
`AG_WAREHOUSE=$PWD/data/warehouse.duckdb AG_RAW_DIR=$PWD/data/raw dbt build --project-dir dbt --profiles-dir dbt`.

## What is real and what is not

- **The sources are simulated.** Every company is fictional and uses the reserved `.example` domain. `sim.py` generates 2,500 companies (160 corporate families, rebrands, typos, free-mail domains,
  stale vendor rows) and writes them the way each system would export them. That is what makes the accuracy numbers measurable:
  the simulator knows the right answer. Real data would be harder, and the evaluation would run against a hand-labelled sample.
- **The gold set is not hand-labelled.** Its labels come from the simulator. The descriptions were written to include the cases
  that break keyword matching (negation, a main use beside a pilot, no obvious keyword), which is why the rules only just clear
  the gate, and only by leaving 39% of companies unlabelled.
- **The Claude path is unit-tested against a mocked client, not run in this repo.** No API key was available. Whether Claude clears
  the 90% bar here is unknown until it is run.
- **The Salesforce Bulk API adapter has never been run against an org.** Dry runs are exercised by the tests; the live path is
  written to the Bulk API 2.0 ingest flow but untested. The custom fields (`Segment__c` and so on) would need to exist.
- **DuckDB stands in for the cloud warehouse.** The dbt models are plain SQL apart from a few DuckDB functions (`list`,
  `struct_pack`, `filter`); the role views would become masking policies or authorized views in Snowflake or BigQuery.
