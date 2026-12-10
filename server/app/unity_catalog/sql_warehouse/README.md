# Databricks SQL Warehouse enrichment

This package adds SQL metadata extraction to Marketplace's existing Unity Catalog
integration. It reuses a Source system's workspace, encrypted credential, SQL
Warehouse ID, published catalog mappings, Filter Groups, worker queue and Asset
hierarchy. It does not create a second catalog/schema/table/column inventory.

Lineage is now an independent [Source operation](../lineage/README.md), with its
own test/extract actions, `job_kind=lineage` and optional schedule. SQL metadata
enrichment does not implicitly extract lineage. Both operations reuse the same
Statement API transport and fenced extraction infrastructure.

The wider integration is documented in [the Unity Catalog guide](../README.md).
[DESIGN.md](../DESIGN.md) describes the hybrid architecture. The requested SQL
feature's addendum narrows the implementation to enrichment of existing
REST-discovered identities. The common Source framework continues to own
orchestration and persistence boundaries; Databricks-specific SQL stays here.

## Implementation assessment

The following matrix is based on execution paths and persistence code, rather
than treating the feature specification's existing-capability list as proof.

| Area                                 | Existing Marketplace implementation                                                                                                        | SQL extension                                                                                                    |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------- |
| Source configuration and credentials | Shared Source connection, validated options, encrypted PAT and write-only credential responses                                             | Reuses the saved connection and `sql_warehouse_id`; no second credential store                                   |
| Catalogs and schemas                 | REST discovery, mappings, canonical locators, provider identity and shared Assets                                                          | Matches unique eligible existing Assets and stores additional reported fields                                    |
| Tables, views and columns            | REST discovery and typed metadata normalization, stable identity resolution and containment                                                | Adds named INFORMATION_SCHEMA rows to the corresponding existing Assets                                          |
| View definitions                     | Optional REST collection already exists                                                                                                    | Independently configurable SQL view-definition collection                                                        |
| Volumes                              | REST discovery and existing Volume Assets                                                                                                  | Enriches existing volume metadata; does not insert another Volume hierarchy                                      |
| Directories and files                | Existing Files API transport, canonical file identities and nested containment                                                             | Optional bounded traversal using those identities and persistence conventions                                    |
| Declared lineage                     | Explicit Unity dependencies, independent observations and shared Data Flow edges                                                           | Preserved independently                                                                                          |
| Table runtime lineage                | Existing optional `runtime_service.py` adapter with bounded windows                                                                        | Independent lineage operation using shared SQL extraction, configurable lookback and phase receipts              |
| Column runtime lineage               | No equivalent in the earlier runtime adapter                                                                                               | Independent lineage operation resolves observed source/target columns to existing eligible Column Assets         |
| Constraints                          | No provider INFORMATION_SCHEMA constraint extractor in the earlier REST path                                                               | Retains reported declarations and key/reference usage as sourced enrichment                                      |
| Provider tags                        | Marketplace already has shared Tag and TagAssignment models                                                                                | Normal metadata scans synchronize direct assignments. Optional enrichment retains SQL tag evidence on the Asset.                          |
| Provider grants/privileges           | The feature specification describes grants as existing; provider-grant extraction was not established by the inspected REST execution flow | Optional privilege rows are retained as reported enrichment; they do not create Marketplace authorization grants |
| Provider audit                       | Marketplace's own audit trail already exists; it is not a Databricks audit sink                                                            | Separate, optional minimized Databricks audit observations with checkpoints and retention                        |
| Queue and workers                    | Durable Source jobs, Source serialization, leases, cancellation, retries, progress and operational history                                 | Reuses that lifecycle with `job_kind=sql_enrichment`; no independent queue or scheduler                          |
| Scan status                          | Shared run and grouped operational history                                                                                                 | Adds independent SQL phase outcomes to the same run/history contracts                                            |

A provider feature being queryable does not prove that all metadata is visible.
The configured identity and workspace/region/edition still determine results.

## Source choices and shared identity

The Source setup distinguishes **Unity Catalog (REST)** from **Unity Catalog
Databricks-native**. The native choice requires a SQL Warehouse ID. Both belong
to the Unity Catalog Source family and reuse its mapping and ownership model.

Explicit requested Catalog names are bound into SQL root enumeration before identity
lookup; unscoped requests retain full SQL-visible enumeration. Column queries
project the consumed typed facts while preserving the remaining row budget.

Native inventory uses SQL as its metadata and enumeration authority. Reader-local,
bounded REST listing pages accelerate positive opaque-identity lookup for exact,
case-sensitive SQL-discovered names. Listing-only objects, descriptions and Column
metadata never enter the native inventory. Restricted or unusable listings, missing
object IDs and missing Table metastore fences retain exact-name detail lookup.
At most 1,000 bounded identity entries per current operation population are retained;
previous schemas are released and each new enumeration refreshes positive identities.
These identity reads still honor the shared provider request budget and cancellation.
They cannot authorize absence or replace published mappings and Filter Groups.

For an already imported REST Source, configure SQL enrichment on that same
Source. Creating another Source solely for enrichment would introduce another
Source identity boundary. This package deliberately does not merge unrelated
Source registrations by workspace hostname or display name.

The SQL connector is registered internally as `databricks_sql_warehouse`.
`DatabricksSqlWarehouseConnector` implements connectivity and allowlisted
metadata reads; its structural `discover()` operation is deliberately not an
alternate Asset insertion path. REST remains responsible for establishing
catalog, schema, table, column and volume identities.

## Operator workflow

1. Configure a Databricks HTTPS workspace with bearer/PAT authentication through
   the normal Source setup. The SQL Warehouse ID is an ID, not the warehouse HTTP
   path. Native setup requires it; optional SQL enrichment on a REST Source also
   requires it when enabled.
2. Test the ordinary Source connection. With SQL enrichment enabled, Source
   testing verifies both REST connectivity and SQL warehouse execution. A native
   connection therefore cannot pass this test on REST access alone. Catalog
   discovery remains a separate REST operation; the saved **Test SQL warehouse**
   action checks SQL execution directly.
3. Fetch catalogs, define Include/Exclude mappings, assign Data Domains and
   publish the mappings. Add delegated Filter Group exclusions where needed.
4. Run the existing metadata scan so eligible provider objects have Marketplace
   identities. An empty or unpublished mapping scope must not turn into an
   unfiltered SQL scan.
5. In optional settings, enable SQL Warehouse enrichment and select the required
   metadata phases and limits. Audit and file enumeration are off by default.
6. Save the settings. In the saved Source settings, **Test SQL warehouse** executes
   a bounded metadata-context query. **Run SQL enrichment** accepts a durable
   Source job and returns its run ID.
7. Inspect extraction progress and SQL phase outcomes in settings and scan
   details. A successful statement with zero rows is a successful query outcome,
   not proof of complete source visibility or absence.
8. Automatic metadata scanning uses the existing scheduler. When configured, its
   SQL companion is queued through the same Source worker infrastructure. Native
   manual metadata scans also queue their SQL companion; an optional SQL-enabled
   REST Source can run SQL explicitly without changing its REST scan behavior.

The SQL part of connection testing executes only these metadata context
functions; the ordinary Source test also performs the REST connectivity check:

```sql
SELECT current_user() AS current_user,
       current_catalog() AS current_catalog,
       current_schema() AS current_schema
```

It does not query a business table or return the token. During extraction, the
context phase retains current catalog/schema and a fingerprint of execution
identity, rather than the raw SQL user identity. Extraction is never performed
as a long-running HTTP request handler.

## Execution lifecycle

```mermaid
sequenceDiagram
    actor Operator
    participant API as Source API
    participant Queue as Existing Source queue
    participant Worker as Existing metadata worker
    participant SQL as Databricks Statement API
    participant DB as Marketplace PostgreSQL
    Operator->>API: Run SQL enrichment
    API->>API: Check Source authority and saved settings
    API->>Queue: Enqueue sql_enrichment with published scope
    API-->>Operator: 202 and run ID
    Queue->>Worker: Claim serialized Source job and lease
    Worker->>DB: Pin/check Source connection and phase receipt
    Worker->>SQL: Execute bounded, parameterized metadata SELECT
    SQL-->>Worker: Complete named result pages/chunks
    Worker->>DB: Fence and atomically apply evidence + receipt + checkpoint
    Worker->>DB: Record independent phase outcomes and terminal run status
```

`source_systems.sync_service` recognizes the SQL job after the ordinary Source
preparation step. Preparation supplies the published policy, requested scope,
connection revision, existing authorization context and worker lease. SQL work
uses the existing Source execution serialization and additionally obtains a
PostgreSQL session advisory lock for the workspace/warehouse pair. Statements
within one connector execute serially.

Remote SQL and Files API I/O occur outside Asset-write transactions. Polls and
page boundaries check worker ownership and cancellation. Commit-time fencing
prevents a stale worker from applying results after it loses Source authority.
Leaving the settings page stops browser polling; it does not cancel the queued
or running job.

## Extraction phases

All metadata SQL identifiers come from the internal allowlist in
[`connector.py`](connector.py). Catalog names and event-window boundaries are
bound values. No operator-provided arbitrary SQL execution endpoint is exposed.

| Phase            | Source                                                                            | Result destination                                                       |
| ---------------- | --------------------------------------------------------------------------------- | ------------------------------------------------------------------------ |
| Context          | `current_user()`, `current_catalog()`, `current_schema()`                         | Safe connectivity/execution outcome                                      |
| Catalogs         | `system.information_schema.catalogs`                                              | Existing Catalog Asset enrichment                                        |
| Schemas          | `system.information_schema.schemata`                                              | Existing Schema Asset enrichment                                         |
| Tables/views     | `system.information_schema.tables`                                                | Existing Table/View Asset enrichment                                     |
| Columns          | `system.information_schema.columns`                                               | Existing Column Asset enrichment, including reported ordinal/type fields |
| Volumes          | `system.information_schema.volumes`                                               | Existing Volume Asset enrichment                                         |
| View definitions | `system.information_schema.views`                                                 | Existing View Asset enrichment                                           |
| Constraints      | `table_constraints`, `key_column_usage`, `referential_constraints`                | Reported declaration/usage metadata on resolved Assets                   |
| Tags             | `catalog_tags`, `schema_tags`, `table_tags`, `column_tags`                        | Sourced metadata plus shared Marketplace Tags                            |
| Privileges       | `catalog_privileges`, `schema_privileges`, `table_privileges`                     | Reported privilege metadata on resolved Assets                           |
| Table lineage    | `system.access.table_lineage`                                                     | Independent observations supporting shared Data Flow edges               |
| Column lineage   | `system.access.column_lineage`                                                    | Observed Column-to-Column Data Flow edges                                |
| Audit            | `system.access.audit`, restricted to Unity Catalog activity and eligible catalogs | Minimized provider audit observations                                    |
| Volume files     | Existing Databricks Files API directory transport                                 | Existing File/Directory identity and containment conventions             |

The table/column lineage rows above belong to the independent lineage operation,
not the SQL metadata-enrichment job. INFORMATION_SCHEMA enrichment, audit and
files do not run merely because lineage is requested.

The context phase is a prerequisite. If its warehouse/credential check fails,
the run fails and later optional reads and file traversal are not attempted.
With no eligible REST-discovered catalogs, optional phases are recorded as
disabled, no historical checkpoint advances, and SQL cannot fall back to scanning
the whole metastore. Unavailable optional views and permission denial are
recorded distinctly from empty successful results. Do not assume that every
listed INFORMATION_SCHEMA view exists in Free Edition or every deployment version. A completed query may
still expose a permission-filtered subset.

Referential constraints join the supported constraint and key-usage views to
retain the owning table, constrained columns and reported referenced table and
column names. Constraint declarations do not establish physical enforcement.
Privilege rows do not grant Marketplace rights, and the importer does not convert an inherited
provider privilege into a direct Marketplace grant. Available provider fields
remain in the sourced metadata rather than being translated into unsupported
authorization semantics.

## Statement execution and large results

[`DatabricksSqlClient`](client.py) reuses the integration's shared
[`statement_client.py`](../statement_client.py) credential-safe authenticated
HTTPS transport. The transport does not own provider lineage queries. It submits to:

```text
POST /api/2.0/sql/statements
GET  /api/2.0/sql/statements/{statement_id}
GET  /api/2.0/sql/statements/{statement_id}/result/chunks/{chunk_index}
POST /api/2.0/sql/statements/{statement_id}/cancel
```

The client checks PENDING/RUNNING/SUCCEEDED/FAILED/CANCELED state, enforces the
statement deadline, and consumes every expected result chunk. Column names from
the manifest reconstruct named dictionaries. String values and JSON `null`
remain distinct. Duplicate/missing schema fields, wrong offsets/counts,
truncation, missing chunks and unexpected external links cannot certify a
successful phase.

The extractor reads bounded SQL pages of 500 rows and consumes all Statement API
chunks within each page. The aggregate phase row boundary is checked before
applying INFORMATION_SCHEMA enrichment across catalogs. This is the implementation's large-result mechanism;
it does not follow `EXTERNAL_LINKS` or expose their temporary credentials. An
oversized individual result or configured row limit is reported as limited or
incomplete, rather than silently truncating it. No file contents are downloaded. File pages apply through the established Source
upsert, Unity identity and containment services under an existing eligible
parent. A page receipt commits with its observations so a recovered worker
cannot double-count replayed file pages.

Only idempotent GET status/chunk reads retry, with bounded exponential delay.
An ambiguous POST submission is not blindly retried. Best-effort remote
cancellation on failure does not replace the original failure category. Raw SQL
parameters, provider error messages, PATs and signed URLs are excluded from
operator-facing errors.

## Matching and field precedence

SQL enrichment resolves canonical, case-sensitive locators within the existing
Source. Only a unique existing eligible REST-discovered Asset qualifies. Manual,
missing, excluded or ambiguous identities are held rather than adopted. The
published mapping and delegated exclusions still apply to each resolved Asset.
A failed match increments the phase's unresolved count and does not create an
independent catalog/schema/table/column/volume record.

SQL rows are retained under `Asset.metadata_json._databricks_sql`, by phase. This
is additional metadata on the existing Asset model. It is not a replacement for
REST's `_source_sync` identity/field ownership evidence. SQL NULL fields do not
erase earlier values. Constraint/tag/privilege records are additive and
replay-deduplicated; filtered absence does not remove retained evidence.

Structural enrichment preserves explicit REST/steward values. The existing
attribute service fills only missing typed Column attributes from SQL data type,
full/native type, nullability, precision and scale. Explicit existing values,
including `0` and `false`, still win. A missing description can be filled from a
reported SQL comment only when it is not steward-owned; SQL-filled description
authority yields back when REST later reports a nonempty description.

The view-definition component uses a collected SQL definition only as a fallback
when its REST definition is unavailable. It renders definition text without
executing it or inferring relationships. SQL-specific fields such as reported
`ordinal_position`, default/identity facts and provider ownership also remain
available in the sourced enrichment namespace. Provider ownership is not
Marketplace business ownership. SQL provenance identifies the connector, run
and observation time of a semantic enrichment change.

Provider tags reuse `Tag` and `TagAssignment`. The display label and stable
provider-prefixed slug distinguish imported labels, while exact provider key and
value remain on the Asset's sourced metadata. Replaying an unchanged tag does
not insert another assignment. Existing manual tags and relationships are not
removed.

## Incremental lineage and audit

Standalone SQL lineage and optional metadata-audit phases have separate
checkpoints in the shared extraction runner. They are accepted through different
Source jobs; metadata enrichment never implicitly requests lineage. Their scope key includes the saved
connection revision, published policy/delegation settings and requested scope.
A restricted scan therefore cannot advance a broader scan's cursor.

Initial lineage lookback defaults to 30 days; audit defaults to 7 days. The upper
window boundary is five minutes behind the run's start to allow provider
freshness delay. Later windows overlap the previous completed boundary by ten
minutes. An unfinished historical receipt retains its original window for retry.

A complete phase applies its evidence, successful receipt and checkpoint in one
fenced transaction. A failed or incomplete result cannot advance that checkpoint.
Completed phase receipts allow a recovered worker to skip already applied work.
A successful empty window may advance coverage but never deletes an Asset,
relationship or observation.

Lineage fingerprints include resolved endpoint identities plus available event
context, not just event time. Only actual provider observations produce edges.
SQL definitions are stored as metadata; they are never executed or parsed to
invent lineage. Both endpoints must resolve to existing eligible Assets, and
column events must resolve to Column Assets. Declared, earlier runtime and SQL
lineage keep distinguishable provider observations even when they support the
same visible Data Flow edge.

Provider audit is independent of Marketplace's own audit trail. Raw request
parameters, responses and SQL text are not stored. The retained context includes
event/workspace/service/action/request identity and a fingerprint of reported
user identity. Audit retention defaults to 30 days and is applied to that
Source's provider events on successful audit extraction. The admin-only read
endpoint does not expose stored credentials.

## Configuration

These fields are part of the existing Unity Catalog connection options. Their
presence does not create another credential or warehouse selection.

| Option                          | Default | Meaning                                                                                           |
| ------------------------------- | ------- | ------------------------------------------------------------------------------------------------- |
| `sql_enrichment_enabled`        | `false` | Enable the SQL companion on an existing REST Source                                               |
| `sql_warehouse_id`              | unset   | Shared warehouse ID; required when SQL enrichment/runtime lineage is enabled and for native setup |
| `sql_structural_metadata`       | `true`  | Enrich existing structural metadata and volumes                                                   |
| `sql_constraints`               | `true`  | Collect supported constraint declarations and usage                                               |
| `sql_tags`                      | `true`  | Collect supported governance tag views                                                            |
| `sql_privileges`                | `false` | Retain reported provider privileges                                                               |
| `sql_view_definitions`          | `false` | Collect SQL view definitions where visible                                                        |
| `sql_table_lineage`             | `true`  | Select table events for standalone runtime lineage                                                |
| `sql_column_lineage`            | `true`  | Select column events for standalone runtime lineage                                               |
| `sql_audit`                     | `false` | Collect minimized provider audit events                                                           |
| `sql_volume_files`              | `false` | Enumerate files inside existing volumes                                                           |
| `sql_lineage_lookback_days`     | `30`    | Initial lineage history, 1–365 days                                                               |
| `sql_audit_lookback_days`       | `7`     | Initial audit history, 1–90 days                                                                  |
| `sql_audit_retention_days`      | `30`    | Retained provider audit history, 1–365 days                                                       |
| `sql_statement_timeout_seconds` | `300`   | Statement budget, 10–900 seconds                                                                  |
| `sql_maximum_rows`              | `50000` | Configured extraction row boundary, 500–1,000,000                                                 |
| `sql_file_maximum_depth`        | `10`    | Directory recursion limit, 1–100                                                                  |
| `sql_file_maximum_files`        | `10000` | File/directory entry boundary per volume, 1–1,000,000                                             |

For large sources, validate configured limits and runtime against the actual
provider volume. Limits bound extraction; they do not establish authority to
mark unreturned objects missing. Reducing a lookback does not prove old events
are absent. Changing connection/scope settings changes the checkpoint authority
key and can deliberately cause a new historical extraction window.

## API and UI

All paths below have the standard `/api` prefix:

| Method/path                                       | Behavior                                                                     |
| ------------------------------------------------- | ---------------------------------------------------------------------------- |
| `POST /source-systems/{id}/sql-warehouse/test`    | Bounded test of saved encrypted credentials and warehouse execution          |
| `POST /source-systems/{id}/sql-warehouse/extract` | Return `202` with an existing Source run queued for SQL enrichment           |
| `GET /source-systems/{id}/sql-warehouse/audit`    | Administrator-only paginated minimized provider events                       |
| Existing Source run/progress/history APIs         | SQL status and per-phase outcomes alongside the existing execution lifecycle |

Saved Source configuration and SQL operations use existing Source management
checks. The browser does not supply another plaintext credential to these saved
operations. The extraction endpoint also checks Source operation authority.

The optional settings UI groups SQL capabilities and safety limits. The saved
settings panel offers test/extract actions and polls the ordinary Source run
endpoint. Scan details render the `sql_warehouse_result` independently from
metadata and earlier runtime lineage outcomes. Disabled audit/file controls and
unsupported capabilities remain explicit.

## Persistence and migration

The [PostgreSQL baseline](../../../migrations/README.md) includes the optional `source_system_sync_run.sql_warehouse_result` JSON outcome and:

| Table                             | Purpose                                                      |
| --------------------------------- | ------------------------------------------------------------ |
| `unity_sql_extraction_phase`      | Run/phase receipt, safe outcome and pinned historical window |
| `unity_sql_extraction_checkpoint` | Source/scope/phase completed boundary                        |
| `unity_databricks_audit_event`    | Deduplicated minimized external audit observation            |

The tables follow shared non-null `created_at`/`updated_at` conventions.
SQL extraction remains opt-in per Source System.

## Permissions and provider limitations

Use the configured identity's metadata privileges rather than granting broad
business-data access to make a scanner work. SQL execution requires warehouse
access such as CAN USE. INFORMATION_SCHEMA visibility follows Unity Catalog
metadata privileges and workspace scope. View definitions can require additional
visibility. System lineage/audit access has separate catalog/schema/table
permissions and may have edition, region and retention restrictions. Files API
listing requires the corresponding volume access.

No permission recommendation here is a promise that a specific Free Edition
workspace supports the feature. Test each required phase against the actual
workspace. An empty lineage result verifies a completed query only. A live
lineage-import acceptance test requires a known observed event and the matching
persisted, visible edge.

Current intentional boundaries include:

- No independent SQL-only structural hierarchy or automatic adoption of unresolved
  SQL names.
- No execution of view definitions or inference of lineage from their text.
- No business-row reads, arbitrary SQL execution endpoint or file-body download.
- No use of SQL absence for structural deletion detection.
- No conversion of reported provider privileges into Marketplace grants.
- No raw provider audit request/response retention. Catalog filtering can omit
  audit events that do not identify an eligible catalog in the supported field.
- No claim that configured capabilities were validated live merely because
  controlled tests passed. Per-environment evidence belongs under `test-results/`.

## Validation and maintenance

Focused tests are under `server/tests/unity_catalog/test_sql_warehouse_*.py`.
They cover statement submission/polling/chunks, named NULL handling, incomplete
results, optional capability errors, scoped values, shared-Asset enrichment,
repeat behavior, phase failure/checkpoints, Source authorization, file limits and
migration round trips. Select relevant existing runtime, Source queue, mapping,
lineage, file and UI regression callers as well.

Run backend checks from `server/`:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
DB_NAME=marketplace_test uv run pytest tests/unity_catalog
```

Use the repository's configured PostgreSQL test environment. Never substitute the
development or production catalogue for resetting fixtures. Frontend changes
also require the checks in `client/AGENTS.md` and rendered Playwright validation
at applicable wide/narrow widths in light/dark themes. Provider credentials must
remain out of logs, screenshots, traces and generated evidence.

Code map:

| File                       | Responsibility                                                                     |
| -------------------------- | ---------------------------------------------------------------------------------- |
| `client.py`                | Complete bounded Statement API execution and safe failures                         |
| `connector.py`             | Allowlisted INFORMATION_SCHEMA/system-table queries                                |
| `service.py`               | SQL metadata entry point to the shared extraction runner                           |
| `../extraction_service.py` | Shared fenced SQL orchestration, warehouse serialization, receipts and checkpoints |
| `persistence.py`           | Shared-Asset matching/enrichment, Tags, lineage and minimized audit                |
| `normalization.py`         | Missing-only typed metadata and description enrichment through shared services     |
| `files.py`                 | Existing Files API traversal with explicit limits                                  |
| `file_persistence.py`      | Shared Source file upserts, identity/containment and replay receipts               |
| `model.py`                 | SQL processing/evidence persistence                                                |
| `schemas.py`               | Secret-free phase/run/test contracts                                               |
| `router.py`                | Source-authorized saved tests, queue submission and audit reads                    |

Provider contracts were checked during implementation against the official
[Statement Execution API](https://docs.databricks.com/api/statement-execution/v1/execute-statement),
[INFORMATION_SCHEMA columns](https://docs.databricks.com/aws/en/sql/language-manual/information-schema/columns)
and [lineage system-table reference](https://docs.databricks.com/aws/en/admin/system-tables/lineage).
Those references describe provider behavior; they do not expand Marketplace's
implemented capabilities or certify a particular workspace.

## Native structural discovery

Databricks-native Source metadata scans use `NativeMetadataReader` in
`metadata.py` for paginated catalog, schema, table/view, column and volume
inventory through the configured SQL warehouse. Both legacy iteration and staged
page discovery use this adapter. SQL failures fail discovery without falling back
to REST inventory. REST detail requests resolve opaque provider identifiers only;
file operations retain the existing Files API. SQL and REST may expose different
information-schema metadata; reconcile each against its provider-visible scope.

The staged catalog scheduler controls native discovery concurrency through
`UNITY_STAGING_CONCURRENT_CATALOGS` and existing source/run/global bounds.
Catalog workers own independent statement clients. Column reads are batched per
bounded table page, including a final page sized to the remaining row budget.
A filled row budget is incomplete discovery evidence, not proof of exhaustion.
Each reader owns a reusable SQL connection pool for its catalog quantum. Statement
clients borrow that pool but keep separate deadlines, cancellation checks and
result buffers; finishing a statement does not close another statement's sockets.
The reader releases its pool on completion, failure, cancellation or quantum yield.
SQL logs retain statement IDs, adapter, submission/completion
times and success without query text or parameters. These client intervals alone
do not establish warehouse execution overlap; verify provider execution evidence
using the recorded statement IDs.

Column extraction retains SQL numeric precision and scale when available. It
normalizes a complete table's ordinal sequence to zero-based Marketplace
positions, accepting both zero-based deployed views and standard one-based
information-schema views. Unavailable facets remain unavailable.

Optional governance/audit enrichment remains a separate serialized companion job.
Runtime lineage remains an independently executable extractor.
