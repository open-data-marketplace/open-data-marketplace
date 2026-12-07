# Mixed-Size Unity Catalog Stress Test After Computer Restart

## Objective and execution boundary

Restore the local Unity Catalog environment after a computer restart, establish
what source metadata and CSV files survived, and run an evidence-backed Marketplace
Source System robustness/performance test with many normal catalogs and a small
number of much larger catalogs. Target roughly the volume of the earlier 10× test.

Execute this protocol only when explicitly asked to run it. Creating or reviewing
this prompt does not authorize starting services or seeding data.

Use the repository's current mixed-layout seed support. Do not rewrite seed business
schemas, change application code to obtain a PASS, or fabricate provider responses.
Read `AGENTS.md`, `GLOSSARY.md`, applicable ADRs, `test_unity_catalog/README.md`,
`test_unity_catalog/SIMULATION.md`, and the original
end-to-end protocol. This prompt's scope,
preservation rules, layout and expectations override conflicting cleanup instructions
in older prompts. Never reset a database or delete fixtures for this run.

## 1. Inventory shape and size

Use **600 normal catalogs plus 10 additional large catalogs**, one large catalog
per supported Data Domain. A normal copy retains the original schemas/tables.
Each large catalog has **40 copies of its original schemas** inside that single
catalog. Table and Column definitions remain unchanged. This deliberately creates
skew: a large portfolio has 480 schemas and 2,400 tables, compared with 12 schemas
and 60 tables in an ordinary copy of that same portfolio.

The 40× factor allows a small number of very large catalogs while keeping six normal
catalog sets and approximately the previous total workload. Do not use the shipped
`mixed-layout.example.json` unchanged: its five 10× catalogs produce a smaller test.
Do not interpret schema copies as extra catalog registrations or CSV rows.

Expected full managed base inventory for the current seed:

| Type | Six normal sets | Ten large catalogs, 40 schema copies each | Total |
|---|---:|---:|---:|
| Catalogs | 600 | 10 | **610** |
| Schemas | 7,320 | 4,800 | **12,120** |
| Tables | 34,200 | 24,000 | **58,200** |
| Columns | 346,206 | 244,800 | **591,006** |
| Metadata objects | 388,326 | 273,610 | **661,936** |

This is 2.3% above the earlier ten-copy **base** inventory of 647,210 objects.
The earlier approximately one-million count was its post-Batch-5 inventory, not
its base. The new run's post-batch counts must come from its own simulation plans.
Never reuse the old 10× incremental counts, including the old missing-table totals.

These counts include all managed source objects before mapping and exclusions.
Recompute them from the checked-out seed and stop to explain any discrepancy
before live writes. Marketplace eligible counts are a separate evaluated set.

## 2. Recover services without assuming data loss

First create `test-results/source-system-robustness/<unique-run-id>-mixed-size/`.
Put generated layouts, manifests, logs, screenshots, plans, journals, intermediate
work and final reports under this directory. Record current code/schema versions,
Python version (3.10+ required), endpoints, hardware and active processes.

Inspect the repository's actual Compose project, containers, volumes, mounts and
startup scripts. Expected Unity Catalog API is
`http://localhost:8081/api/2.1/unity-catalog`; UI is `http://localhost:3000`.
Discover the actual Marketplace development endpoints and worker configuration.

A stopped service is not evidence that catalogs were deleted. The current Compose
configuration retains metadata in its `catalog-metadata` named volume. CSVs have
a separate host bind mount. Diagnose both independently:

1. Verify Docker is available/running; start the existing local services as needed.
2. Inspect retained containers and volumes, including stopped containers. Use the
   existing project/volume identity; do not accidentally create an empty replacement
   project and conclude the old source is gone.
3. Determine the previous physical `UC_DOCS_ROOT`, mount and registration paths.
   Preserve them when recovering old registrations; inspect metadata after startup.
4. Start services without seeding first. The convenience
   `start_unity_catalog_demo.sh` also applies the seed, so do not use it blindly.
   Prefer the documented Compose startup once the correct environment is known.
5. Verify REST readiness at `/catalogs`, pagination and UI connectivity. Save a full
   read-only provider inventory, not just the first page.
6. Classify state: metadata and files retained; metadata retained/files absent;
   files retained/metadata absent; or both absent. Record actual evidence.

Do not run `docker compose down -v`, prune volumes, reset persistent storage,
drop/recreate Marketplace databases, delete old Assets, or remove unrelated data.
If metadata survived but CSVs vanished, restore matching files at their original
locations where possible. If provider registrations are recreated, expect new
provider IDs; do not claim identity continuity or reuse old scan receipts/journals.

Before restarting workers, applying fixtures or changing limits, check that no
other stress test or source mutation is active. Preserve other runs. Start
Marketplace in development/hot-reload mode when needed. Do not install/upgrade
packages or run reset tests against an active database.

## 3. Create and verify the layout offline

Choose a fresh run-specific namespace using ASCII letters/digits/underscores and
save the exact suffixes. The example below uses `_mix01`; replace it consistently
if it collides with an earlier rehearsal. Keep `--rows 5` throughout.

Create `<evidence-dir>/layout.json` with this structure. Expand the listed suffix
sequences into literal JSON arrays; do not leave ellipses in the JSON file.

- Group A: omit `catalogs` (all 100 base catalogs); `catalog_suffixes` is
  `_mix01_normal01` through `_mix01_normal06`; omit `schema_suffixes` (default `[""]`).
- Group B: `catalog_suffixes` is `["_mix01_large"]`; `schema_suffixes` is
  `_copy01` through `_copy40`; select exactly these base catalog names:

```text
customer_crm
finance_general_ledger
workforce_core_hr
technology_configuration
reinsurance_treaties
risk_operational
banking_payments
life_protection
nonlife_motor
international_legal_entities
```

Groups are expanded as a Cartesian product of their catalog/schema suffix lists.
Shared catalogs are counted once. No unsuffixed baseline or extra original schema
population is added to the large catalogs: forty suffixes means forty copies total.
All CSV paths and child references must use the final catalog/schema names.

From `test_unity_catalog/`, using the configured Python interpreter and resolved
absolute paths:

```bash
python3 seed_unity_catalog_demo.py --layout <evidence-dir>/layout.json \
  --data-root <verified-absolute-mounted-root> --rows 5
```

Save preview output. Independently obtain the exact plan via `layout_plan`, with
per-catalog counts, qualified identities and expected metadata. Verify 610 catalogs,
12,120 schemas, 58,200 tables and 591,006 Columns; 600 normal/10 large groups; no
conflicting identities or storage paths; correct child parents and layer metadata.
Preview is offline: do not call `--apply` until these checks pass.

For a fresh installation choose a durable CSV root under project-root `test-results/`
and mount the same physical absolute path inside Unity Catalog. For retained source
registrations preserve their existing runtime mount/path instead of relocating
files and invalidating registrations. All new evidence and journals remain under
this run's evidence directory. Record the runtime path explicitly.

## 4. Capacity, preservation and scope gates

Inspect current staging limits and how they count retained/abandoned observations.
The observation default is **1,000,000** (`UNITY_STAGING_MAX_OBSERVATIONS`). Base
volume is below it, but five growth batches, historical evidence and interrupted
attempts may exceed its accounting. Preview all five plans before execution and
configure documented bounded headroom where needed; do not guess from active
object counts alone. Also check:

- `UNITY_STAGING_MAX_POPULATIONS` (historical default 20,000)
- `UNITY_STAGING_MAX_RUN_BYTES` (historical default 1 GiB)
- `UNITY_STAGING_MAX_TOTAL_BYTES` (historical default 8 GiB)
- `UNITY_STAGING_MAX_PAGES` and `UNITY_STAGING_MAX_REQUESTS`
- Disk headroom, CSV file counts, worker pools, leases and harness deadlines.

Verify current defaults in code. Record API/worker environment and pinned modes.
Apply necessary environment changes before starting jobs, not mid-measurement.
Account for the shared provider request quota. Set realistic multi-minute scan
and outer harness timeouts in advance; do not mistake slow progress for a hang.

Preserve Marketplace's existing data/history. Use a dedicated Source System for
this fixture unless an existing one demonstrably matches the exact namespace and
provider identities. If source storage was lost, do not scan a historical Source
System against an empty/recreated provider and cause broad false missing states.
Do not manually transfer governance or internal IDs to recreated source objects.

## 5. Apply base fixture and configure mappings

Apply the reviewed layout sequentially using the existing seed's preflight,
conflict and readback checks:

```bash
python3 seed_unity_catalog_demo.py --layout <evidence-dir>/layout.json \
  --data-root <verified-absolute-mounted-root> --rows 5 --apply
```

Save duration/logs; independently reconcile exact provider identities and metadata.
A matching rerun must reuse objects/files. Conflicts require diagnosis, not deletion.

Use Playwright to register/test the Source System and configure existing domains:

| Catalog pattern | Data Domain |
|---|---|
| `banking_*` | Banking |
| `customer_*` | Customer |
| `finance_*` | Finance |
| `workforce_*` | Human Resources |
| `technology_*` | Information Technology |
| `international_*` | International |
| `life_*` | Life & Pensions |
| `nonlife_*` | Non-Life |
| `reinsurance_*` | Reinsurance |
| `risk_*` | Risk |

Translate to actual glob/regex syntax. Scope must restrict scanning to this run's
normal/large groups and its isolated simulation additions. Prefix mapping alone
must not import earlier rehearsals. Preserve `test_*`, `dev_*`, `sandbox_*` and
applicable table exclusions with precedence over includes. Exact schema includes
must account for suffixes. Unresolved legacy catalogs stay outside import scope;
do not invent domains to force full source totals into Marketplace.

Save the evaluated eligible identity set separately from all managed source objects,
reopen the UI to prove policy persistence, and capture screenshots.

## 6. Full robustness and incremental execution

Follow the original protocol's independent correctness and historical-retention
requirements, with this layout and its derived counts:

1. Capture Marketplace/source baseline IDs and metadata.
2. Submit the initial full scan via UI. Around 50% of actual processed work, use
   supported cancel/abort after Asset application has started. Elapsed time is not
   progress. Verify terminal status, consistent records, resource recovery and no
   false missing states from incomplete coverage.
3. Run a recovery scan and independently reconcile every eligible identity/metadata
   field. Preserve correctly imported internal IDs. Report cancellation and crash
   recovery separately; do not silently substitute one failure mode for another.
4. Run an unchanged scan to prove stable identities and no duplicates.
5. Execute five incremental batches with strict barriers:
   **Prepare → Scan → Reconcile → Mutate → Scan → Reconcile**.
6. Finish with another unchanged scan and exact active/historical reconciliation.

Simulation entry points accept `--layout` as their mixed baseline and require a
nonempty catalog suffix for isolated additions. Use a unique valid simulation ID,
the same arguments for every batch/phase, and journals under this evidence directory:

```bash
python3 simulate_batch_01.py --layout <evidence-dir>/layout.json \
  --catalog-suffix _mix01_growth --simulation-id mix01growth \
  --state-dir <evidence-dir>/simulation-journals \
  --data-root <verified-absolute-mounted-root> --rows 5 --json
```

Inspect/record previews for all five batches. Add `--apply` for prepare, scan and
validate original mutation targets, then `--apply --phase mutate`. Repeat with
`simulate_batch_02.py` through `simulate_batch_05.py`. Do not scan while source
mutations are active. Resume journals after errors; do not reset the rehearsal.

The current simulation algorithm adds **new catalogs**, not extra schemas inside
the ten large catalogs. Keep those large baselines intact and label the new batch
catalogs separately in performance reports. Derive rounding, additions, replacements,
removals, Column counts and cumulative missing sets from this single mixed baseline.
If fixed-catalog incremental enlargement is required, report it as unsupported by
this protocol rather than silently changing fixture code.

Replacement-renames create new provider IDs. Preserve old Marketplace records,
last-known schema, historical relationships and governance according to contract;
new replacements must not inherit old identities/governance based on similar names.
Only imported eligible originals are expected as Marketplace missing records.
Reconcile excluded targets separately. Never claim PASS based only on matching totals.

## 7. Mixed-size performance analysis

Measure every scan separately from seeding, source mutations, startup, screenshots,
post-scan verification and evidence packaging. Use durable job wall time; separate
queue delay, actual execution and intentional interruption/lease-recovery downtime.
Record modes, schema/code, cache conditions and other load before comparisons.

For each normal catalog, large catalog and simulation-added catalog capture:

- Schemas/tables/Columns observed and eligible, requests/pages/bytes.
- First work start, last completion, duration, throughput and errors.
- Time waiting for scheduling, quota, ownership or connections where measurable.
- Work quantum counts, retries, checkpoints and worker concurrency.

Specifically assess whether large catalogs monopolize workers, whether small
catalogs finish promptly while large ones remain active, whether work interleaves,
and which catalogs dominate the final completion tail. Compare each large catalog
to an ordinary copy of the **same base portfolio**, controlling for exclusions.

Also measure provider HTTP latency versus quota waiting; staging, comparison,
verification, application, readiness and finalization; SQL count/time, repeated
lookups, inserts/updates, unchanged bookkeeping, flushes/commits; worker CPU/RSS;
PostgreSQL waits, I/O/WAL and table/index growth; UI/API responsiveness.
Use read-only bounded diagnostic snapshots without resets or invasive profiling.

Phase durations overlap. Parallel worker seconds are not wall time. Summed RSS is
not physical RAM. State missing instrumentation explicitly. Diagnose source latency,
intentional throttling, database operation volume, transaction overhead and skew
separately. Compare with prior 10× evidence only with explicit comparability caveats.
Do not invent performance thresholds after observing results.

## 8. Evidence, acceptance and final response

Save `report.md`, `performance.md`, `findings.md`, `results.json`, `layout.json`,
source/Marketplace inventories, per-catalog/group manifests, scan histories,
reconciliation differences, logs, screenshots, traces, journals and database samples
under the unique `test-results/` directory. Redact secrets. Report confirmed defects
separately from hypotheses and recommendations; do not silently fix application code.

PASS requires correct provider/eligible inventories, ten working domain rules,
proper exclusions, supported interruption/recovery, all five verified batch pairs,
stable unchanged identities, distinct replacements, retained historical/missing
records, zero unexpected duplicates and measured performance. Missing scenarios
are BLOCKED or FAIL with evidence, never implicitly passed. Preserve completed
results and continue independent safe checks if blocked.

The final response must state:

1. What survived the reboot, what was restored and whether provider IDs changed.
2. Actual normal/large/base/final inventories and exact eligibility accounting.
3. Whether cancellation, recovery and all five batches succeeded.
4. Whether metadata/history/identities reconcile and duplicates are absent.
5. Pure scan durations and the difference between normal and very large catalogs.
6. Scheduling fairness, long-tail behavior and measured source/database bottlenecks.
7. Findings, recommended improvements and limits of any production-readiness claim.

Do not stop after writing scripts when asked to execute this protocol. Conversely,
when asked only to write the prompt, create this document and do not run it.
