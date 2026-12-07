# ODCS Data Use Contract demonstration seed

> The application now uses PostgreSQL. Follow the [current installation](installation.md#database-migrations-and-demo-data)
> and [isolated test setup](development.md). MySQL backend validation results and port examples
> below are historical; `_mysql.py` test filenames are retained compatibility names.
> External MySQL source examples remain supported.

`scripts.seed_data_use_contract_odcs` creates fifty-four deterministic consumer
requests using existing Published Products, active Use Cases, enabled people and
real source-qualified Asset metadata. Production services generate every initial
ODCS, validate every revision and enforce each copied owner's scope. No source
permissions, views, grants or implemented access are created.

The final distribution is **32 Approved, 12 Proposed and 10 Rejected**. The original
15 scenarios retain their keys and histories; 15 additional scenarios broaden
Product coverage. Four additional Approved requests reuse Customer 360 Profile
when eligible, otherwise an eligible Customer-domain Product. Additional requests
prefer Products absent from the original scenarios, while reserving an unused
eligible Product when available. Published Products do not all need a Contract.

The original thirty scenarios select only original-domain Products, preserving
their deterministic receipts and immutable histories when country Products are
added. Each country appends three explicit same-country requests against its
Published Product: one Approved, one Proposed and one Rejected. Build and Design
Products remain ineligible under the existing contract policy. The complete
`scripts.seed_demo --confirm` entry point includes these requests without a
country-specific runner or reconciliation phase.

## Architecture inspected

The current ORM, Alembic graph and services establish these dependencies:

| Concern | Authoritative implementation |
| --- | --- |
| Initial database | Alembic `upgrade head` using the current PostgreSQL migration graph; migrations install the default technical metamodel. |
| Main entry point | `scripts.seed_demo --confirm`: migration gate → bootstrap Administrator and configured PostgreSQL discovery → reference catalogue → Unity → DAPs/Assets → domain Products/Terms → Database hierarchy and quality → Issues → **ODCS contracts** → governance overlays and linkage validation. |
| Domain fixtures | The same existing Application Domain/DAP → technical table/column → domain Product → Product–Term → Database hierarchy → domain DQ/history commands cover all eighteen Domains. Twenty-five domain Products are published normally; eleven remain Build and eight Design, ineligible for Contracts. Standalone ODCS execution follows these prerequisites. |
| Additional technical fixtures | Separate Unity Catalog metadata/lineage, technical comments, Data Quality and demo activity commands retain their existing prerequisites and behavior. Run the standalone ODCS command last when using these optional extensions. |
| Consumer request | `data_use_contract` references an existing `use_case` and exactly one human/agent requester; current, effective and implemented revision pointers remain distinct. This seed reuses the Use Case's enabled human owner. |
| Independent approvals | `data_use_contract_data_product` uniquely joins each Contract/Product and copies its accountable owner; decisions retain actor, revision and Product-specific fingerprint. |
| Immutable evidence | `data_use_contract_revision` has sequential numbers, same-contract parent references, complete ODCS JSON, stored YAML, policies, actor, timestamp, native retry receipts and content hash. ORM and database guards prevent historical rewrites. |
| Product publication | A Published lifecycle label, current published version, current immutable release, successful release validation, stored declaration and acknowledged enabled owner are required. A historical release on a Contained/Retired Product is insufficient. |
| Asset identity | `data_product_asset` selects Product outputs; typed `asset_relationship` containment resolves requested tables/columns. There is no invented Asset parent field. MySQL, Unity Catalog and registered `dap_catalog://` identifiers are resolved by `physical_locations.resolve_location`; discovered types by `native_types.column_metadata`. DAP metadata retains its `other` Source System type and is represented as an ODCS custom server, without claiming a live database deployment. |
| Generation and validation | `service.create_data_use_contract`, `generation.persist_initial_revision`, the pinned official validator, `build_snapshot`, `validate_policy_document` and `validate_marketplace_extension`. |
| Owner lifecycle | `OwnerWorkflow.addendum`, `.scope`, `.decision` and `.amendment`; ordinary confirmations and optimistic revision/fingerprint checks apply. The last approval is the effective revision, without a redundant final snapshot. |

The baseline seed declares six Published Products, owned across Customer, Finance,
Human Resources and Information Technology. Canonical identities are available
from discovery. There was no existing integrated DUC lifecycle seed.

Inspection of a genuinely fresh standard seed found that all six originally
selected Products contained JSON/ENUM columns unsupported by the current ODCS
physical-to-logical mapper. The integrated reference command now asks the Product
allocation phase for ODCS-compatible outputs **only when allocating new Published
fixtures**. It selects real scanned tables with canonical locations, contained
columns and types already supported by production. Existing published releases
and memberships are preserved. The 15-Product/47-membership distribution remains
unchanged; direct Product seed callers retain their existing default behavior.
No JSON/ENUM fallback mapping, fabricated location or publication bypass is added.
An older incompatible catalogue fails with per-Product eligibility diagnostics;
it is never republished or silently repaired.

## Scenarios and policies

| Stable scenario key | Events after the original request | Final state |
| --- | --- | --- |
| `single-standard-a`, `single-standard-b` | One owner approval | Approved |
| `exclude-column` | Exclude an actual column; approve | Approved |
| `exclude-table` | Exclude every requested column of one actual table; approve | Approved |
| `mask-column` | Apply reviewed `redact` version `1`; approve | Approved |
| `mask-and-minimise` | Exclude a column; redact an included string column; approve | Approved |
| `row-filter-a`, `row-filter-b` | Add a structured table restriction; approve | Approved |
| `multi-independent` | Owner A excludes then approves; B filters, excludes and approves | Approved |
| `multi-restricted` | A redacts and approves; B filters and approves | Approved |
| `multi-standard` | Two independently accountable owners approve | Approved |
| `multiple-addendums` | Exclude → Include → redact → filter → approve | Approved |
| `pending-owner` | A excludes and approves; B filters but has not approved | Proposed |
| `owner-rejected` | Exclude; reject with a reason | Rejected |
| `pending-amendment` | Both approve; consumer requests narrower Product usage terms | Proposed, previous effective declaration retained |
| `expanded-approved-01` through `expanded-approved-12` | One owner approval per request; four reuse Customer data, others broaden coverage | Approved |
| `expanded-pending-owner` | Await the selected Product Owner's first decision | Proposed |
| `expanded-pending-amendment` | Owner approves; consumer requests narrower Product usage terms | Proposed, previous effective declaration retained |
| `expanded-owner-rejected` | Owner rejects the requested scope with a reason | Rejected |

Selection is deterministic by Data Domain, Product name, environment, major and
identity. It prefers distinct owners/domains and different sources when available.
The main multi-owner examples never collapse two Products owned by the same
person. Real catalogues may expose only MySQL; the seed does not manufacture a
Unity deployment to claim diversity. Insufficient independent owners, string
columns or multi-table scope stops the seed before new requests.

Initial projections are Include. Whole-table exclusion uses the existing UI/backend
meaning: exclude all requested output columns, while retaining the original
requested schema. Masks use only `redact/1`, a fixed string replacement and string
output. Filters use an actual requested column and the reviewed `is_not_null`
predicate; the explanation names that real field. They are table policies, not
projection actions. The WHERE text is derived by the existing renderer. No claim
about Dutch customers, email addresses or other business fields is made when the
actual selected schema does not contain those fields.
DAP restrictions use only the `source_system` metadata-preview profile; they do
not qualify for a MySQL-only or Databricks-only filter profile.

The fixed v1 demonstration period is **2026-11-01 through 2027-10-31**. All events
retain their real creation/approval timestamps. Existing Use Case names inform
purposes and justifications; no extra Use Cases or people are invented.

## Transactions, idempotency and historical integrity

UUIDv5 keys under `marketplace/data-use-contract-odcs/v1` use the existing native
submission and owner-event receipts. They are independent of database primary
keys. No seed table, hidden status override or direct revision insert is needed.

Production services commit each event atomically. A later event failure stops
seeding and retains already committed evidence. A rerun first checks every
existing seed receipt and its complete expected history **before creating any
missing scenarios**. Partial histories, changed prerequisites, manual field
changes, unexpected event actors/keys, invalid pointers, changed fingerprints or
invalid artifacts fail for explicit reconciliation. The seed never deletes,
backfills or rewrites an approved historical snapshot to make a rerun pass.

Completed scenarios are revalidated read-only and preserved: no new Contracts,
approval assignments, addendums or revisions, and no changes to YAML bytes or
hashes. Unrelated manually created Contracts have no matching native key and are
not modified. Request input hashes also prevent a different Product selection
from being attached to an existing scenario key.

Every stored snapshot is checked with the pinned official **ODCS v3.2.0**
`PinnedODCSValidator` (vendored schema SHA-256
`edb41f33ec46e84780e99872ab2bd67f074959d2bf3e9c9fc54e61f8982b0d93`), plus production
Marketplace membership, containment, physical identity, native-type,
classification and access-policy validation. YAML must parse to the stored JSON;
content hashes, parent links, sequential versions, submitted actors and native
receipts must match. Current approved fingerprints are checked independently of
server-owned version/status labels. No provisioning pointer is assigned.

## Run

Use development configuration, migrations and a previously approved local seed
target. Do not reset an existing database to satisfy these prerequisites.

```bash
cd server
uv run --no-sync alembic upgrade head
uv run --no-sync python -m scripts.seed_reference_data \
  --development-database marketplace_test --confirm
```

For a fresh extended catalogue including the new domain Products, defer Contracts
until publication is complete:

```bash
uv run --no-sync python -m scripts.seed_reference_data \
  --development-database marketplace_test --confirm --defer-data-use-contracts
uv run --no-sync python -m scripts.seed_application_domains_and_daps \
  --database-name marketplace_test --confirm
uv run --no-sync python -m scripts.seed_dap_technical_assets \
  --database-name marketplace_test --confirm
uv run --no-sync python -m scripts.seed_domain_data_products \
  --database-name marketplace_test --confirm
uv run --no-sync python -m scripts.seed_data_use_contract_odcs \
  --development-database marketplace_test --confirm
```

The complete command runs the ODCS phase last. When optional standalone domain,
Unity Catalog, classification or DQ seeds are also used, run this command **after**
them:

```bash
uv run --no-sync python -m scripts.seed_data_use_contract_odcs \
  --development-database marketplace_test --confirm
```

Database acknowledgement must match the effective backend configuration; it does
not select a different database. Production mode is rejected. Without `--confirm`
no seed writes are authorized. Output is a JSON report of created/preserved
scenarios, final states, participating Product/owner IDs, revision/policy counts,
validation failures and ineligible Product reasons. Rerunning the standalone
command reports `created: 0`, `preserved: 30` on an unchanged completed dataset.
An existing original 15-scenario seed with unchanged eligible inventory gains only
the additional 15 scenarios. Changing the eligible catalogue can change selection;
existing receipt conflicts still fail for explicit reconciliation rather than
rewriting historical Contracts.
