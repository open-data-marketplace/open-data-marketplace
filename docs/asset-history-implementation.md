# Asset history backend implementation

> Migration history notice: the per-feature PostgreSQL revisions and their
> upgrade/downgrade instructions below describe the retired development history,
> not runnable migration targets. Their final objects are included in the
> [five-revision fresh-install baseline](../server/migrations/README.md).
> Do not reset or stamp a retained catalogue; plan its transition separately.

## Scope

Asset history preserves semantic metadata snapshots and their attribution as
the catalogue changes. Business changes create versions at the applicable
operation boundary. Operational updates outside the semantic snapshot do
not create history entries.

## Implemented modules

| Responsibility | Implementation |
| --- | --- |
| Immutable persistence | [history_model.py](../server/app/assets/history_model.py), [catalogue baseline](../server/migrations/versions/0002_catalogue_schema.py) |
| Pure versioned normalization and diff policy | [history_policy.py](../server/app/assets/history_policy.py) |
| Explicit pre-state capture, finalization and transaction guards | [history_service.py](../server/app/assets/history_service.py) |
| Application-session enforcement and registration | [session.py](../server/app/core/database/session.py), [model_registry.py](../server/app/core/database/model_registry.py) |
| Audit exclusion and independent immutability coverage | [coverage.py](../server/app/audit/coverage.py), [audit service](../server/app/audit/service.py) |
| Asset/editor and attribute owners | [service.py](../server/app/assets/service.py), [attribute_service.py](../server/app/assets/attribute_service.py) |
| Scanner reconciliation | [source_sync_service.py](../server/app/assets/source_sync_service.py), [sync_service.py](../server/app/source_systems/sync_service.py) |
| Unity identity and accepted application | [identity.py](../server/app/unity_catalog/connector/identity.py), [Unity application](../server/app/unity_catalog/sync/application.py), [Unity finalization](../server/app/unity_catalog/sync/finalization.py) |
| Assignment and Source configuration | [scan_router.py](../server/app/source_systems/scan_router.py), [scan_service.py](../server/app/source_systems/scan_service.py), [catalogue coordination](../server/app/source_systems/catalog_service.py), [Source service](../server/app/source_systems/service.py), [setup_service.py](../server/app/source_systems/setup_service.py) |
| Product publication composition | [publication_service.py](../server/app/data_products/publication_service.py), [Product service](../server/app/data_products/service.py), [application_service.py](../server/app/data_products/application_service.py) |
| Explicit permanent purge | [deletion_service.py](../server/app/source_systems/deletion_service.py) |

Maintenance coverage includes
[DAP technical Assets](../server/scripts/seed_dap_technical_assets.py),
[Unity demo Assets](../server/scripts/seed_unity_catalog_demo.py),
[Product reference Assets](../server/scripts/seed_data_products.py), and
[Product schema-facts backfill](../server/scripts/backfill_product_schema_facts.py).
The backfill remains dry-run by default; only `--apply` stages and commits changes.
Its atomic multi-Source apply locks every referenced Source in ascending ID order
before locking any Asset, then revalidates Source identity and rejects concurrent
movement with an explicit retry error.
Unsupported direct semantic writes must fail rather than manufacture pre-state.

## Database contract

`asset_history` is created only by Alembic. Each row has:

- bigint primary key and positive bigint `revision_number`;
- non-null `asset_id`, with `ON DELETE RESTRICT`, and unique
  `(asset_id, revision_number)`;
- positive `schema_version`, object `previous_state_json`, and nonempty object
  `changed_fields_json`, with envelope version matching the scalar version;
- constrained `change_source` and `change_category`;
- audit-compatible `actor_kind`, `actor_id`, optional scalar user/agent/application
  and initiating-user IDs, required `operation_id`, optional request/correlation IDs;
- optional scalar `scan_run_id` and object `provenance_json`;
- non-null, automatically initialized UTC `created_at` and automatically refreshed
  `updated_at`, as the final model columns.

Historical actor and scan IDs have no foreign keys: removing an actor or a scan
receipt must not rewrite evidence. String columns use explicit `C` collation.
Indexes support the unique revision lookup, reverse creation order, actor lookup,
scan-run lookup and change-source/creation lookup.

Database triggers reject all history updates and reject deletes unless the owning
Asset's Source is explicitly being destroyed. ORM/bulk protection independently
rejects mutation of historical rows. Ordinary history-table downgrade is
**unconditionally destructive, including when populated**; it is not data recovery.
The migration tests exercise upgrade, populated downgrade, unrelated catalogue
preservation, re-upgrade and reflected/model alignment.

## Version 1 semantic snapshot

The envelope contains `schema_version`, `asset`, `attributes`,
`attribute_definitions`, and `context`. Curated provider JSON lives under
`asset.metadata_json`, including its `_source_sync` subtree.
The policy module is the executable field/path inventory.

Historical Asset fields include identity, type, names, description, lifecycle,
origin, Source, external locator/URL, Data Owner, explicit/effective Data Domain,
assignment mode/origin/policy/rule, mapping-group/policy/rule, discovery container
and eligibility. Changing provenance IDs matters even if the effective domain
does not change.

`data_owner_since`, `first_discovered_at` and `metadata_updated_at` are context
only. They accompany a real transition but cannot create one. Last seen,
assignment evaluation clocks and ordinary creation/update clocks are excluded.
Product membership/claims, tags, graph edges, physical mappings, quality records
and derived product ownership are not Asset-history fields.

All persisted historical attribute values are read, including values whose
definitions are inactive. Their data type and multiplicity descriptors are
retained for interpretation, without making definition activation a transition.
JSON null, absent key, empty object/list, false, zero, nested values and ordered
multi-values remain distinct. Observation/profile measurements and definition
bodies are excluded by attribute code.

Description comparison normalizes CRLF/CR to LF and trims only the whole string;
null and an empty normalized string are equal. Internal whitespace, indentation
and paragraph breaks remain significant. This normalization does not rewrite the
live description or change channel-specific persistence contracts.

The same history policy applies to existing Assets from all metadata connectors.
Each connector supplies the levels and fields the source exposes.

| Asset | Examples of scan changes that create a revision |
| --- | --- |
| Catalog | A Definition or source comment added or revised, such as a Unity Catalog catalog comment |
| Database | A Definition or source comment added or revised, such as a PostgreSQL database comment |
| Schema | A Definition or source comment added or revised, such as a PostgreSQL schema comment |
| Table or View | A Definition or source comment added or revised, a table or view type change, or a supported key or index change |
| Column | A Definition or source comment added or revised, `data_type` or `native_type` changes such as `INT` to `BIGINT`, and accepted structural changes such as nullability, precision and scale |

The Asset's Definition and the provider's comment are separate historical fields.
A provider can add or revise a comment while the Asset keeps a steward's
Definition. An omitted comment preserves the last observation on connectors that
report comments as descriptions. MySQL reports native table and column comments
in source Properties. ODBC uses the remarks returned for tables, views and columns
by the driver. Standalone Databricks SQL enrichment keeps its comment and column
type observations under separate provenance even when an existing value takes
precedence in the catalogue. First discovery and equal repeat observations create
no revision.

Provider JSON is curated, never copied wholesale. Version 1 retains approved
identity/continuity, field ownership, and source descriptions independently of ownership,
structural type/property and key/index/constraint names and columns. Mongo declared
constraints retain reviewed names, not literal bounds, patterns or enum bodies.
The internal lifecycle-before-missing receipt is excluded; lifecycle status itself
is historical. The policy also excludes
unknown paths, SQL/view/default/check/generated-expression and validator bodies,
credentials, connection details, profiling/statistical samples, visibility and
limitation diagnostics, fingerprints, run clocks and lease/retry material.
See the allowlists and focused tests before extending this disclosure contract.

Diffs use escaped JSON Pointer leaf paths and explicit presence information.
Categories are technical metadata, business metadata, assignment, lifecycle or
mixed; context/descriptor-only differences do not trigger a row.

## Coordinator, locks and savepoints

`stage_existing` / `stage_existing_many` freeze immutable normalized preimages
before the first meaningful write. New Assets are transaction-marked at insert
and remain creation-excluded through later initialization flushes. Listeners
validate orchestration; they never reconstruct a preimage from mutated ORM state.

State is keyed by the actual root `SessionTransaction`, with separate nested
SAVEPOINT frames. A successful child release merges into its parent, with the
earliest preimage winning. Child rollback discards child-only entries and creation
markers. Root rollback discards all state, including after released savepoints or
failed flushes. Session reuse cannot inherit the prior transaction's coordinator.
Internal flush subtransactions are not SAVEPOINT owners.

`finalize_history_unit` is called only by a real root transaction owner. It flushes
pending business changes and existing derived listeners, reads authoritative
after-state from bounded scalar and attribute/definition projections, computes the
net diff, inserts history and flushes again. It does not commit. A to B to A creates
no row; multiple setters/flushes from A to C create one previous-A row.
The Asset commit owner finalizes inside its existing integrity-error boundary:
constraint failures during the settling flush still roll back and return HTTP 409.
Committing with outstanding preimages or writing meaningful state after sealing
fails and rolls back instead of silently losing evidence.

Ordinary application sessions require explicit history capture for semantic ORM
writes. Bulk Asset/EAV writes are rejected except the existing narrow operational
clock updates, explicitly staged attribute replacement and deliberate Source purge.
Creation uses normal ORM inserts so transaction-local creation markers are reliable;
unsupported bulk inserts fail closed rather than losing creation exclusion.
This is not a general parser or auto-capture engine for arbitrary
raw SQL or external database clients.

Asset edits lock Source rows first in stable ID order, then lock and refresh the
Asset, and revalidate the Source identity. Source-wide writers retain their Source
fence and stable ordered Asset locks. Publication keeps its existing Product
authorization and Product/family/Asset locking protocol. Its description helper
stages history under those existing locks; it does not introduce Source locks
inside that leaf helper.

Revision allocation has one query per changed window of at most 500 IDs:

```sql
SELECT wanted.asset_id, COALESCE(last.revision_number, 0) + 1
FROM unnest(CAST(:asset_ids AS integer[])) wanted(asset_id)
LEFT JOIN LATERAL (
  SELECT revision_number
  FROM asset_history
  WHERE asset_id = wanted.asset_id
  ORDER BY revision_number DESC
  LIMIT 1
) last ON true;
```

The parent Asset lock serializes revisions; the unique constraint is a final
invariant, not an optimistic retry mechanism. Disjoint ordered Source-wide windows
release normalized documents after finalization and retain only a monotonic Source
frontier for late-write detection. Composed non-windowed owners can retain small
creation/sealing markers for their root transaction; this is not a claim that all
existing ORM or business-operation memory is constant.

## Actual finalization boundaries

| Mutation | Capture and final owner |
| --- | --- |
| Editor/API scalar, business metadata, owner, archive, attributes | Capture locked existing Asset before setters/replacement; finalize after dependent work immediately before the existing commit |
| Product description intent | Capture before applying description; `commit=False` helpers defer to the actual publication/application commit owner |
| Direct assignment | Capture before resolution; finalize after derived effects and before route commit |
| Published policy, mapping/settings and Source default | Re-evaluate final configuration under Source-first locks; finalize ordered disjoint windows without intermediate commits |
| Scanner `_batch` | Capture retained targets before identity/type/assignment/scalar/EAV changes; finalize after all batch bookkeeping/checkpoint work, inside its existing fenced commit |
| Unity `missing_unit` | Capture before missing receipt/status; finalize after inventory, counters, receipt and cursor changes in that same unit |
| Legacy `_finish` | Finalize disjoint missing windows without commits; final completion/compatibility work remains in the same root transaction |
| Seeds/backfill | Helpers do not commit history independently; the existing outer transaction owner finalizes |

Unity bulk application captures materialized retained targets before mapping,
identity and type evolution. Scalar unchanged snapshots are not materialized just
for history; if live reevaluation reveals a semantic mapping change, a separately
evaluated transient copy leads to locked materialization and pre-state capture
before applying that change. Legacy verified-token adoption captures before token
mutation, and type evolution captures before deleting/replacing type-bound values.
Generic connector batches share a bounded preimage/value preload rather than
issuing history reads per Asset.

## Attribution, audit, recovery and destruction

History freezes trusted `AuditContext`, not request-supplied actor metadata.
Human, agent/application, system and publication channels are explicit.
Scanner sessions, including supplied recovery factories, bind the registered
scanner system identity. Scan run, execution generation, accepted epoch,
application checkpoint or missing cursor are scalar/curated provenance;
credentials, scopes and lease tokens are never copied.

History is explicitly classified in audit coverage and excluded from recursive
audit payloads. Existing user audit receipts remain; scanner observation exclusion
from ordinary audit remains. History is semantic evidence, not a replacement for
the operation/authorization audit log.

History shares the business transaction, fencing checks and durable receipt.
Rollback/retry writes no committed duplicate; lost commit acknowledgement replays
the receipt instead of the transition. A stale worker cannot bypass existing
Source/generation fencing. A later failed/cancelled scan does not erase earlier
committed batch evidence or authorize false missing transitions.

Permanent Source deletion first establishes its existing destruction fence and
revokes worker ownership. It explicitly deletes history by bounded primary-key
windows before deleting the owning Assets, in the same transaction. The database
checks the Source's destruction state; unrelated Source/manual history remains.
Any later deletion failure rolls back history purge and catalogue deletion together.
Test fixture disposal uses a separate, test-only helper that verifies an actual
`_test` database and uniquely owned `marketplace_fixture_*` schema; there is no
application purge bypass for individual Assets.

## Coordinated cutover and rollback

Do not treat this as a transparent schema-first rolling upgrade. API startup
requires exact migration-head compatibility, and standalone workers do not supply
an equivalent automatic startup guarantee.

1. Prepare one complete history-aware artifact after all required checks pass.
2. Pause scheduler delivery and Asset-mutating API writes using existing deployment
   controls; do not introduce a speculative application toggle.
3. Gracefully drain/stop scanner workers, preserving durable recovery state.
4. Apply the reviewed history migration with the new artifact.
5. Deploy/restart the API, worker supervisors, dedicated workers and scheduler
   consistently.
6. Verify process versions and schema compatibility; perform isolated, authorized
   smoke checks for creation/no-op/change/recovery behavior.
7. Record the activation release and UTC time as the start of completeness.
8. Resume writes and scheduling.

Do not synthesize history before that point. Rolling back to non-history-aware
code ends completeness at rollback time; record that boundary. Decide separately
whether to preserve the table for investigation or execute the destructive
downgrade. Neither approach restores historical states or makes an old binary safe
against the new exact-head startup gate.
