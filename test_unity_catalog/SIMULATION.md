# Five isolated Unity Catalog scan-simulation batches

The five runnable scripts are `simulate_batch_01.py` through
`simulate_batch_05.py`. They share `simulate_unity_catalog.py`, require Python
3.10+ on Linux (the Docker host), and need no additional packages. Keep them
beside `seed_unity_catalog_demo.py`. They use the real Unity Catalog REST API;
there is no simulated successful provider response in these scripts.

## Inventory and percentages

Apply the expanded base seed first: **100 catalogs, 1,220 schemas, 5,700 tables**.
Each batch adds 10% of the previous completed managed inventory, rounded up
separately for catalogs, schemas and tables. Each also replacement-renames 1%
of that previous table inventory and removes a **different** 1%, rounded up.
We intentionally use the permitted **table** branch of “tables and/or columns”:
column renames/removals are not implemented or silently emulated.

The additions are gross additions: removing 1% means roughly **9% net table
growth**, while catalogs and schemas grow by approximately 10%. Replacement
renames do not change the final table count. Unrelated live catalogs, other
simulation IDs, views and assets created separately are not the denominator.

| Batch script | Added catalogs | Added schemas | Added tables | Replacement-renamed tables | Removed tables | Final managed catalogs / schemas / tables |
|---|---:|---:|---:|---:|---:|---|
| `simulate_batch_01.py` | 10 | 122 | 570 | 57 | 57 | 110 / 1,342 / 6,213 |
| `simulate_batch_02.py` | 11 | 135 | 622 | 63 | 63 | 121 / 1,477 / 6,772 |
| `simulate_batch_03.py` | 13 | 148 | 678 | 68 | 68 | 134 / 1,625 / 7,382 |
| `simulate_batch_04.py` | 14 | 163 | 739 | 74 | 74 | 148 / 1,788 / 8,047 |
| `simulate_batch_05.py` | 15 | 179 | 805 | 81 | 81 | 163 / 1,967 / 8,771 |

New catalogs use the same ten Data Domain prefixes as the expanded seed, for
example `customer_sim_rehearsal01_b01_01`. They contain medallion schemas and
synthetic business tables, columns, comments and CSV files. Domain mapping and
exclusion decisions remain Marketplace configuration; no Marketplace domains,
grants, users, scan jobs or policies are created or changed by these scripts.

All mutations target **the current batch's own newly added objects**. The base
100 catalogs, previous batches and unrelated/demo objects are never modified.

## Important: these are replacement-renames

The Unity Catalog **0.7.0 REST API supports table create/get/list/delete, but no
table PATCH/rename or column mutation**. See the authoritative
[Unity Catalog 0.7 API definition](https://github.com/unitycatalog/unitycatalog/blob/v0.7.0/api/all.yaml).

A replacement-rename creates `<original>_renamed_bNN` with the original columns
and external CSV location, verifies it, then deletes the old registration.
**It receives a new provider table ID.** This tests missing/replacement handling
and whether governance incorrectly transfers to a replacement object; it does **not**
prove identity-preserving rename handling. No direct Unity Catalog database
edits, unsupported PATCH calls, SQL execution or data-file queries are used.
These fixtures do not add views or native lineage observations.

## Run a batch in two phases

A rename/removal before Marketplace has ever scanned its original table cannot
test change detection. Each script therefore pauses between the two phases.

```bash
cd /path/to/marketplace/test_unity_catalog
export UC_DOCS_ROOT="$(cd .runtime/data && pwd -P)"

# First apply the expanded base seed if it has not already been applied.
python3 seed_unity_catalog_demo.py --apply

# Preview the complete batch offline: no requests or file writes.
python3 simulate_batch_01.py --simulation-id rehearsal01

# 1. Create additions; do not rename/remove them yet.
python3 simulate_batch_01.py --simulation-id rehearsal01 --apply

# NOW run a real Marketplace discovery/metadata scan and wait for completion.
# Include the new catalogs in an approved scan policy. Check scope/domain rules,
# imported IDs and counts. Discovery alone does not import assets.

# 2. Replacement-rename and remove the selected tables.
python3 simulate_batch_01.py --simulation-id rehearsal01 --apply --phase mutate

# NOW run another complete Marketplace metadata scan and inspect changes.
# Missing-state outcomes follow your actual Marketplace policy/configuration.
```

Repeat that same prepare → scan → mutate → scan sequence with
`simulate_batch_02.py`, `simulate_batch_03.py`, `simulate_batch_04.py` and
`simulate_batch_05.py`, in order. Keep **the same simulation ID and arguments**.
A later batch refuses to run until every earlier batch's mutation phase has
completed and its surviving source identities have been verified.

The scripts do not trigger or wait for Marketplace scans themselves. There is no
claim that a Marketplace scan passed merely because source mutation succeeded.
Do not scan while a script is actively mutating: create/delete changes are not
one transactional source snapshot.

### Independent suffixed replicas

All five entry points accept `--catalog-suffix`, with the same ASCII letters,
digits and underscore validation as the base seed. Empty remains the default:
existing plans, names, CSV paths and saved journal hashes are unchanged.
A nonempty suffix selects that suffixed seed as the required baseline and is
appended to generated simulation catalogs and their child/CSV references.
Each replica must have a unique simulation ID and its own state directory;
reuse those arguments unchanged across all five batches and on recovery.

```bash
python3 simulate_batch_01.py --catalog-suffix _scale01 \
  --simulation-id rehearsal01 --state-dir ./replica01-state \
  --data-root "$UC_DOCS_ROOT" --rows 5 --json
```

For a multi-replica rehearsal, prepare every replica, scan the union once and
verify all originals, then mutate every replica and scan/verify the union once.
Round growth separately per original baseline. Suffixed plans reject foreign
catalogs, original mutation targets, replacement parents and CSV paths before
provider writes. Reusing a journal with another suffix or plan is rejected.

The existing broad exclusions for `test_*`, `dev_*` and `sandbox_*` still apply.
Map the ten Data Domain prefixes through the normal approved Marketplace policy.
Keep mandatory exclusions ahead of broad includes; a mapping must not override
an excluded scope. Excluded simulation tables will intentionally not import.

## Inspect exact changes and provider IDs

```bash
# Full machine-readable plan, including old/new qualified names and removals.
python3 simulate_batch_01.py --simulation-id rehearsal01 --json > batch_01_plan.json

# Optional connection, CSV root and journal location.
python3 simulate_batch_01.py --simulation-id rehearsal01 \
  --url http://localhost:8081/api/2.1/unity-catalog \
  --data-root "$UC_DOCS_ROOT" \
  --state-dir ./simulation-state --rows 5 --timeout 30 --apply
```

CSV roots must be bind-mounted at the same absolute path in Unity Catalog.
Optional bearer authentication uses `UNITY_CATALOG_TOKEN`; credentials are not
accepted in URLs. Provider error bodies are withheld from diagnostics.

By default, durable journals live in
`.simulation-state/<simulation-id>/batch_NN.json` beside the scripts. They record
the API URL, plan hash, sizes, operation intent/completion, original and replacement
provider IDs, qualified names and final counts. Preserve these files and the CSVs
for retries and comparison with Marketplace asset IDs. CSV files are retained
when table registrations are removed or renamed; the scripts do not delete data.

## Reruns, failures and isolation

- Dry runs are always offline. `--apply` defaults to **prepare**; `--phase mutate`
  explicitly starts destructive changes within the prepared batch.
- Preparing again verifies existing identities without duplicating objects.
  A completed batch rerun is verification-only, with no writes.
- Interrupted operations resume with the identical command. Recorded intent
  allows verification after an uncertain create/delete response. Mutations are
  not blindly retried; requests have a bounded timeout.
- Names, ownership markers, expected metadata and provider IDs must match before
  deleting anything. Reuse of a name by a different ID blocks deletion.
- Changed arguments, changed plans, a missing base seed, partial/failed inventory,
  repeated page tokens, destination collisions and changed prior batches fail
  explicitly. No conflicting objects are adopted or overwritten.
- One local process lock protects the simulation ID within the shared state
  directory. Do not run the same ID using different state directories or hosts,
  and do not concurrently change these fixtures through other tools. Unity
  Catalog offers no conditional identity-fenced DELETE; an external concurrent
  replacement between the final check and deletion cannot be made atomic here.
- Use a new `--simulation-id` for a separate rehearsal. It creates a separate
  namespace and journal; it does not reset or delete an earlier rehearsal.
- Normal runs retain fixtures for review. No broad cleanup or cascade deletion
  is performed, and no active schedules are created.

## Validation

```bash
python3 -m unittest -v
python3 -m py_compile simulate_unity_catalog.py simulate_batch_*.py test_simulate_unity_catalog.py
```

Automated tests use an isolated loopback HTTP fixture for create/delete,
replacement identity, lost-response recovery, collision protection, phase order,
repeated pagination, sanitized failures, local process locking and all five
plans. They are labeled controlled tests, not live Marketplace scan evidence.
A tiny separate live Unity Catalog probe also verified create/readback,
replacement IDs, delete, reruns and cleanup. The full five batches are left for
intentional scan rehearsals rather than automatically applied during testing.

## Mixed-size seed baseline

Use `--layout <seed-layout.json>` plus a nonempty `--catalog-suffix` on any batch
entry point to select a mixed normal/enlarged seed baseline. See the
[README mixed-layout instructions](#mixed-size-seed-baseline)
for the JSON contract and complete preview example. Keep the same layout, CSV
root, suffix and simulation ID for all phases and predecessor checks. The exact
baseline is included in journal fingerprints. Only generated additions are mutation
targets; baseline schemas and other groups are not mutated. New catalogs still
follow the existing growth algorithm; fixed-catalog schema growth is not implied.
Default invocations without `--layout` retain their existing journal contracts.

## Databricks managed Delta fixtures

For the hosted three-adapter campaign, the same five batch entry points accept
`--databricks-warehouse-id`. Supply the workspace Unity Catalog REST URL and keep
its bearer token in `UNITY_CATALOG_TOKEN`; do not put the token on the command line.
Use a one-replica layout, suffix and simulation ID consistently for all batches:

```bash
python3 simulate_batch_01.py \
  --url https://YOUR-WORKSPACE.cloud.databricks.com/api/2.1/unity-catalog \
  --databricks-warehouse-id YOUR_WAREHOUSE_ID \
  --layout /absolute/path/to/one-replica-layout.json \
  --catalog-suffix YOUR_SUFFIX --simulation-id YOUR_REPLICA_ID \
  --data-root /absolute/path/to/fixture-reference-data \
  --state-dir /absolute/path/to/replica-journals --rows 5 --apply
# Run and independently reconcile the Marketplace additions scan before mutation.
# Repeat the same command with --phase mutate, then scan and reconcile again.
```

`DatabricksFixtureClient` implements managed Delta creation and explicit
DROP/recreate replacements, while the common simulator retains plan validation,
provider-ID fences, journal intents, ordered prepare/mutate phases and recovery.
A resumed table-create intent populates missing data and verifies exactly five
rows before its journal can complete. Destructive operations remain restricted
to the current batch's original prepared targets and frozen catalog allowlist.

Managed storage differs from the local CSV fixture. Comparisons retain the same
logical columns, comments and simulation ownership markers, while accounting for
Delta format/storage, decimal REST precision representation, canonical type JSON,
and provider-generated Delta/clustering/statistics properties. Unexpected custom
properties still reject mutation. Raw provider metadata must be retained
separately for reconciliation; this comparison does not turn Delta into CSV.
Databricks catalog responses omit a native catalog UUID: namespace journals use
explicit metastore/name/creation-time generation evidence with a
`dbx:catalog:generation:` prefix. Schema and Table journals retain native IDs.

The default OSS behavior is unchanged. A dry run never contacts the warehouse,
creates journals or requires a token. Verify the managed adapter on disposable
canaries before preparing a scaled hosted batch.
