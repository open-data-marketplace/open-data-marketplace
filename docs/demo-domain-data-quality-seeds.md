# Domain Data Quality demo

This additive seed creates synthetic monitoring evidence over the declared
table portfolios from eighteen domains in one enterprise Unity Catalog. The original monitoring plan covers
100 tables; each country adds ten. Operational extensions outside that plan
retain honest unassessed coverage. The maturity differences are fictional demonstration
profiles, **not an assessment of any real organizational domain**.

## Order and execution

Apply migrations first. Complete these explicit phases:

1. Reference domains, domain owners and glossaries: `scripts.seed_reference_data`.
2. Application Domains and published Unity Catalog assignments: `scripts.seed_application_domains_and_daps`.
3. Tables and columns: `scripts.seed_dap_technical_assets`.
4. Forty-four Products and their table links: `scripts.seed_domain_data_products`.
5. Product terms: `scripts.seed_domain_data_product_terms`.
6. This quality seed: `scripts.seed_domain_data_quality`.

Products and quality checks both require the connector's Catalog → Schema →
Table → Column containment. No Database reparenting phase is required. The
complete demo runner supplies these dependencies in order; the old hierarchy
entry point is now a read-only compatibility validator.

From `server/`, acknowledge the exact configured development database:

```bash
uv run python -m scripts.seed_domain_data_quality \
  --database-name marketplace --confirm
```

The command refuses production, an incorrect database acknowledgement,
incomplete/cross-domain inventories, unexpected parents, or changed Product
links. It runs atomically. No migration, live connector, source records,
scoring-policy change, or new API endpoint is required.

The existing `scripts.seed_data_quality` remains a separate optional phase for
the Unity Catalog and configured reference source; this seed neither requires
nor changes those sources' quality records.

## Monitoring profiles

Selections are deterministic and spread over each domain's declared table
inventory, including its declared Products. Fields are resolved through the preceding
technical seed's stable identities and actual containment links, not inferred
from a domain-like table name.

| Canonical domain | Tier | Tables | Monitored | Active checks |
| --- | --- | ---: | ---: | ---: |
| Finance | High | 12 | 11 | 75 |
| Banking | High | 8 | 7 | 46 |
| Life & Pensions | Medium-high | 10 | 9 | 52 |
| Non-Life | Medium-high | 10 | 9 | 52 |
| Customer | Medium | 10 | 7 | 27 |
| Risk | Medium | 10 | 7 | 27 |
| Reinsurance | Medium | 10 | 6 | 24 |
| Human Resources | Low | 8 | 3 | 6 |
| Information Technology | Low | 10 | 4 | 8 |
| International | Low | 12 | 4 | 8 |

The original ten-domain plan retains 325 active checks, 345 checks total,
67 monitored tables and 33 unmonitored tables. Each country adds 24 active
checks, plus one paused and one deprecated check with retained evidence.
Across eighteen domain portfolios this is 517 active checks and 553 checks in total.
The country profiles cover consent, premium collection, reporting completeness,
reconciliation, claim intake/reserves, renewals, customer matching and service channels;
these are fictional country scenarios, not assessments of actual operations.
Important original-domain tables receive up to ten active controls, while
some sparse tables have just one.

Functional names and definitions reference actual identifiers and fields, with
completeness, uniqueness, freshness and positive-identifier controls. The seed
uses the existing `marketplace-demo` provider convention, not a fictional live
Soda integration. Measurements and thresholds use percentages, duplicate/invalid
record counts or hours as appropriate; technical errors have no fabricated
numeric measurement. Weights and severities vary, with critical controls limited
to selected identifier failures. Their modest numeric weight makes the
critical-failure override visible even when the remaining passing checks would
otherwise produce an amber or green score.

## History and scoring

The initial calendar covers 90 UTC dates, ending at midnight of the reference
date. Mature tables have ten observations, medium tables six, and low-maturity
tables four, with missing/stale scenarios intentionally skipping observations.
This produces hundreds of executions and a few thousand results, not daily
runs for every check.

`--reference-time 2026-10-28T12:00:00+00:00` can provide an explicit cutoff for
reproducible validation. Future cutoffs are rejected. The default uses the
current UTC time. Initial execution identities preserve the original calendar;
later-date reruns append weekly and latest-date observations rather than
rebuilding historical snapshots. Same-day reruns add no duplicate evidence.

The trusted `create_seed_execution` path ingests every execution and maintains
current/archived results. After each chronological observation, the existing
`recalculate_asset_assessments` function calculates snapshots using evidence
available at that point. A final recalculation uses the requested reference
time. Only changed evidence creates another snapshot.

Stable high, improving, declining, volatile, coverage-improving, persistent poor,
critical-failure, missing, stale, failed and cancelled scenarios are explicit.
Each country uses its own deterministic profile and the same 90-day window;
the existing dense-history phase reuses its provider identities and preserves
immutable results on same-day reruns.
Evidence is evaluated under the existing policy: 80% usable coverage is needed
for known status; critical failures override the numeric score. Ordinary
fortnightly observations have a 21-day evidence freshness interval, while
deliberately weak-evidence tables use 24 hours. An observation-freshness rule's
measured source age is separate from evidence eligibility.

No scores or RAG colors are inserted directly. Current and historical direct
assessments use the production scoring function. Database quality uses the
existing physical-containment aggregation; the original Catalog/Schema
placeholders no longer contain these tables and therefore do not acquire
quality through lineage or invented links. Products use their existing
equal-weighted linked-Asset projection. Domain overviews retain their existing
all-Asset denominator, including unmonitored columns and namespace Assets;
their coverage percentages therefore differ from table-monitoring percentages.

## Idempotency and preservation

Rule identities hash the stable source-qualified table identity and rule key.
Executions identify the source, table and UTC observation date. Provider and
instance `marketplace-domain-quality-v1` scope all lookups. The seed creates
missing rules, never overwrites curated checks, and stops if targeted tables
have unrelated checks or external evidence. Unrelated quality records and
unmonitored tables are not modified.

Historical results remain immutable; only ingestion controls their current/
archived state. Database uniqueness constraints protect one current result per
Check and one current assessment per Asset. Same-cutoff recalculation preserves
snapshot identity. Asset and Data Quality inventories, summaries and Data Domain
rollups evaluate freshness without persisting or archiving assessments. Existing
detail/explicit recalculation paths may still archive a snapshot when evidence
ages beyond its freshness interval; trend charts use persisted snapshots.

## Optional denser history extension

After the original quality seed has completed, add more observations within its
original 90-day window, without rerunning or resetting earlier catalogue seeds:

```bash
uv run python -m scripts.seed_domain_data_quality_history \
  --database-name marketplace --confirm
```

This separate additive seed uses daily observations for high and medium-high
maturity domains, every three days for medium domains, and weekly for low
maturity domains. Existing observations are retained. The window stays anchored
to the original seed, even on a later-date rerun; this does not add another
90 days or future observations.

Additional synthetic observations repeat the preceding original measurement,
threshold and outcome. They provide denser examples, not new claims about actual
source data or invented historical improvements. No observations are added
before a check's first evidence, at or after its last original evidence, or
across stale/interrupted evidence gaps. Never-evaluated checks remain empty;
deliberately stale and unknown scenarios are preserved. Inactive and deprecated
checks retain their status.

The existing trusted ingestion path inserts all added results as **archived**.
Additional archived Asset assessments use production scoring over the latest
evidence available **as of each historical date**, not today's current results.
The normal current-assessment recalculation is deliberately not called: it
would replace today's snapshot instead of inserting historical snapshots.
Existing assessment dates are skipped. Existing checks, executions, results,
assessment rows and current projections are not rewritten. Product and domain
current rollups therefore stay unchanged. Check measurement trends and
assessment history have more actual observation dates. The existing quality
score chart already carries snapshots forward between observations, so a
denser history does not necessarily change its line or number of plotted days.

The extension uses the original provider/instance with a distinct stable
`domain-dq-history-v1:` execution prefix. It refuses missing prerequisites,
curated checks, external evidence, production or an unconfirmed database.
All additions are atomic; rerunning either this extension or the original seed
at the same cutoff adds no duplicates.

Focused regression checks (database tests must use an isolated PostgreSQL database):

```bash
uv run pytest tests/scripts/test_domain_data_quality_history_seed.py
DB_NAME=marketplace_test uv run pytest tests/scripts/test_domain_data_quality_history_seed_mysql.py
```

The PostgreSQL regression checks all pre-existing quality rows and their timestamps,
unchanged current scores, exact production scoring for historical snapshots,
denser history/trend reads, both seeds' idempotency, and curated-check safety.
