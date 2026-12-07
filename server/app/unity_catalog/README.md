# Unity Catalog integration

This guide describes how **this Marketplace implementation** connects to Unity
Catalog, discovers its namespaces, applies catalog mappings and Filter Groups,
imports metadata, records operational history and publishes approved contract
views. It is intended for administrators, operators and backend developers.

The implementation supports Source types `unity_catalog` and
`databricks_unity_catalog` through one connector, `unity_catalog`. These names
select the integration; they do not establish that two provider installations
have identical API behavior or metadata visibility.

The code is the authority for Marketplace behavior. External provider references
at the end explain provider concepts and compatibility differences. Provider
references were reviewed on **29 November 2026**; features and privileges can
change between provider releases.

## Contents

1. [Responsibilities and terminology](#responsibilities-and-terminology)
2. [End-to-end workflow](#end-to-end-workflow)
3. [Connection configuration](#connection-configuration)
4. [Open-source Unity Catalog and Databricks](#open-source-unity-catalog-and-databricks)
5. [Immediate catalog discovery](#immediate-catalog-discovery)
6. [Mappings and delegated filtering](#mappings-and-delegated-filtering)
7. [Scan execution](#scan-execution)
8. [Durable staged processing](#durable-staged-processing)
9. [Identity, updates and missing metadata](#identity-updates-and-missing-metadata)
10. [Lineage and optional volume discovery](#lineage-and-optional-volume-discovery)
11. [History, diagnostics and troubleshooting](#history-diagnostics-and-troubleshooting)
12. [Marketplace destinations and view deployment](#marketplace-destinations-and-view-deployment)
13. [Runtime settings](#runtime-settings)
14. [Package map and maintenance](#package-map-and-maintenance)
15. [Validation and provider references](#validation-and-provider-references)

## Responsibilities and terminology

| Concept | Responsibility |
| --- | --- |
| Source system | A Marketplace registration of an external system and its connection, technical responsibility, schedules and operational history. |
| Catalog mapping | An administrator-managed rule that includes or excludes Unity catalogs and optionally assigns included catalogs to a Data Domain. |
| Published scan policy | The executable version of source mapping rules. An editor working copy is not itself permission to scan. |
| Filter Group | A delegated filtering workspace linked to a published mapping inclusion. Members can narrow their inherited scope; they cannot enlarge its catalog authority or change its inherited Data Domain. |
| Discovered container | A stored namespace observation used for scope management. Discovering a catalog name does not import its complete Asset hierarchy. |
| Asset | Imported physical metadata, such as a catalog, schema, table, view or column, with Marketplace identity and governance. |
| Scan run | One accepted unit of queued background work with progress, ownership and a terminal outcome. |
| Catalog listing | An immediate request for catalog names, recorded in operational history independently of metadata scans. |
| Marketplace catalog assignment | A deployment destination for approved Use Case data sharing. It does not decide which source catalogs are scanned. |

The full domain vocabulary lives in [GLOSSARY.md](../../../GLOSSARY.md).
Data Domain ownership is a business boundary; Application Domain responsibility
is a technical boundary. They are not interchangeable.

This package owns provider behavior. Shared Source registration, HTTP routes,
authorization, policies, workers, scheduling, execution leases and history remain
in [`../source_systems/`](../source_systems/). Other connectors reuse that code.

## End-to-end workflow

1. **Register the Source.** Choose the Unity Source type and configure its endpoint,
   connection options and credentials. Assign technical responsibility and, where
   appropriate, business ownership through the shared Source setup.
2. **Test connectivity.** Confirm that the configured identity can contact the
   service. Optionally inspect bounded table/view metadata samples for a catalog.
3. **Fetch catalog names.** Mapping Catalogs and Marketplace catalogs use the
   immediate listing path. This does not wait for a metadata worker.
4. **Define and publish mappings.** Include the catalogs that Marketplace should
   scan, exclude unwanted catalogs and resolve Data Domain assignments/conflicts.
5. **Delegate narrower filtering.** Create Filter Groups where teams need to
   refine the catalogs/schemas they manage within a published mapping scope.
6. **Request a scan.** A manual, scheduled or authorized API request creates
   durable work. The API accepts it; a metadata worker performs it.
7. **Read provider metadata.** Enumerate eligible catalogs, schemas and table/view
   objects, including requested column metadata and optional volume metadata.
8. **Validate and apply.** Resolve identity, preserve governance, update owned
   metadata and containment, and retain incomplete or conflicting evidence safely.
9. **Finalize and report.** Reconcile only where coverage proves absence, collect
   eligible lineage and publish the outcome, counters and grouped diagnostics.
10. **Optionally configure secure sharing.** Choose Marketplace catalog
    destinations; approved Data Use Contracts use a separate deployment worker.

```mermaid
flowchart TD
    A[Source connection] --> B[Test connection]
    A --> C[Immediate catalog-name discovery]
    C --> D[Published catalog mappings]
    D --> E[Optional delegated Filter Groups]
    D --> F[Accepted metadata scan]
    E --> F
    F --> G[Worker and execution lease]
    G --> H[Provider enumeration]
    H --> I[Validate identity and coverage]
    I --> J[Apply metadata and containment]
    J --> K[Safe reconciliation and lineage]
    K --> L[History and grouped diagnostics]
    D --> M[Marketplace destination assignments]
    M --> N[Approved contract view deployment]
```

The diagram shows responsibilities, not one database transaction. Provider I/O
and database writes are separated; durable safe units can commit independently.

## Connection configuration

The connector profile is in [`connector/profile.py`](connector/profile.py).
Validated provider options live in [`configuration.py`](configuration.py).

| Setting | Meaning |
| --- | --- |
| `host` | Hostname or supported loopback address, without scheme, API path or embedded credentials. |
| `port` | Explicit service port; the connector profile offers 443. |
| `connector_type` | `unity_catalog` for both supported Source types. |
| `database_name` | Must be unset for this REST connector. Catalog scope comes from mappings. |
| Credential | Existing encrypted Source credential storage; the connector receives a `SecretStr`. With bearer authentication this is a non-empty token. |
| `protocol` | `https` by default; `http` is available for local development. |
| `authentication` | `bearer` by default, or `none` for an anonymous local service. |
| `import_runtime_lineage` | Default `false`. Opt into Databricks table-level runtime events independently of declared dependencies. |
| `sql_warehouse_id` | Optional saved setting for Databricks REST connections. Required for SQL enrichment, runtime lineage, or Databricks-native setup; metadata REST requests never use it. |
| `include_view_definitions` | Default `false`. Collect available SQL/metric-view definitions as metadata; never execute them or infer lineage from their text. |
| `include_volumes` | Default `false`. Enable volume, directory and file metadata discovery. |
| `quota_group` | Optional shared provider rate-budget grouping for endpoint aliases. |
| `request_starts_per_second` | Optional per-connection rate setting; unset inherits the operator default. |

Example **options only**, not a complete Source creation request:

```json
{
  "protocol": "http",
  "authentication": "none",
  "include_view_definitions": false,
  "include_volumes": false
}
```

For a remote authenticated endpoint, retain HTTPS and bearer authentication.
Marketplace sends the saved bearer token; this connector does not acquire OAuth
tokens or refresh expired credentials itself. Token provisioning and rotation
belong to the provider/operator setup.

The client constructs `/api/2.1/unity-catalog` URLs itself. It validates the
endpoint, uses the application's outbound TLS trust and does not follow redirects
with credentials. Transport logging suppresses credential/URL-bearing provider
traces in favor of aggregate operational measurements.

### What Test connection proves

`test_connection()` requests a bounded catalog listing and records latency and a
sanitized result. A successful request with no visible catalogs is still a
successful connection: inspect `catalogs_visible` separately.

When a catalog is supplied, the connector samples schemas/tables using at most
eight requests and reports table/view samples as verified, limited, unavailable
or access denied. A passing connection test is not proof of complete inventory,
access to every schema, successful future scans or permission to create views.

## Open-source Unity Catalog and Databricks

Both expose Unity metadata concepts and REST resources, but Marketplace must
respect the exact server version, identity and endpoint behavior.

| Area | Open-source / standalone installation | Databricks installation | Marketplace consequence |
| --- | --- | --- | --- |
| Deployment | Operator-run service; local development can use anonymous HTTP. | Workspace-hosted service with platform authentication and authorization. | Configure the actual host, port, protocol and credential mode. Source type alone does not change the transport. |
| API overlap | Provides catalog/schema/table/volume REST resources. Exact fields and operations depend on the release. | Provides corresponding Unity resources plus platform-specific services. | Shared read paths do not imply complete feature parity. |
| Visibility | May be unfiltered in an explicitly controlled local setup; secured installations can also filter results. | Listings depend on the caller's privileges and workspace context. | Seeing the final page does not certify global absence. |
| Metadata detail | Depends on the server's supported response fields. | `BROWSE` can expose discoverable objects without full operational access; list-table responses omit some detail fields. | Classify limited metadata explicitly; preserve earlier objects when visibility is uncertain. |
| Dependencies | Only dependencies actually returned by the provider can be imported. | Declared dependencies may require a table-detail read; runtime lineage is a separate platform capability. | Declared dependencies use the REST adapter; optional runtime events use the SQL system-table adapter described below. |
| Volume contents | Supported loopback setup uses the application's configured local shared-storage root. | Non-local volume traversal uses the Files API. | A working Unity metadata endpoint does not prove that file traversal is available. |
| Contract publishing | The worker registers views through Unity Catalog REST. | The worker creates views through SQL on the configured warehouse. | The saved Databricks connection must have warehouse access and the required Unity Catalog privileges. |

Databricks documents `BROWSE` as metadata discovery without data access. See the
[securable-object reference](https://docs.databricks.com/aws/en/data-governance/unity-catalog/securable-objects).
Its [Table API reference](https://docs.databricks.com/api/uc-tables/v1/table)
also distinguishes list and detail responses. Do not equate `BROWSE`, `SELECT`,
metadata completeness and view-creation rights.

Open-source Unity Catalog also has authentication/authorization capabilities;
`authentication=none` is an explicit local connection choice, not a statement
that every OSS installation is anonymous. Consult the deployed release's
[REST API documentation](https://unitycatalog.io/docs/api/).

### Explicit local inventory authority

The client considers inventory authoritative only when **all** of these hold:

- authentication is `none`;
- protocol is `http`;
- host is `localhost` or `127.0.0.1`;
- the port equals the operator-configured
  `UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT`.

That port has **no default**. The setting is an operator attestation that this
specific local endpoint returns unfiltered inventory. It is not a performance
switch or a way to suppress warnings. A remote/bearer Databricks endpoint does
not satisfy this condition.

For a bearer-authenticated REST source, a column-inclusive scan verifies each
non-browse table or view using its table-detail endpoint. A matching response
with complete, typed columns certifies only that object's column population for
publication and detecting removed columns. When a full-detail read fails or
returns incomplete metadata, the scan withholds that object's listed columns.
For a table or view listed as browse-only, the scan imports visible columns as
positive observations and records limited coverage. It cannot certify the column
population or infer that hidden columns are missing. Table-detail evidence alone
cannot certify the enclosing schema's table and view population.

In a column-inclusive scan, a failed schema or catalog enumeration invalidates
stale column-population coverage for unseen tables and views in the affected
scope. Their Assets and prior scan evidence remain available. A successful but
visibility-limited listing leaves the last verified coverage for unseen
relations in place.

Even on an attested endpoint, malformed data, browse-only metadata, failed pages
or conflicting identities can prevent complete coverage for a population.

## Immediate catalog discovery

[`catalog_discovery.py`](catalog_discovery.py) serves the catalog-name workflow.
The shared route is `POST /source-systems/{system_id}/catalog-discovery`.
These paths are backend route paths; deployment-specific API prefixes are omitted.

1. Authorize the Source manager before creating operational history.
2. Create a listing operation and capture request/configuration context.
3. Read the saved connection and its revision key; end the database transaction
   before provider requests.
4. Call `discover_catalogs()` and follow catalog pages only. Do not traverse
   schemas, tables, columns or lineage.
5. Recheck the user session, Source authority and connection revision after I/O.
6. Persist validated catalog names and the listing receipt atomically. Existing
   containers retain scan ownership/coverage; listing refreshes their last-seen
   time rather than resetting their scan state.
7. Finalize history with safe counters or a classified failure and guidance.

This request does **not** claim or revoke the metadata scan lease, cancel queued
work, or consume a metadata worker slot. A scan can continue while an authorized
user opens Mapping Catalogs or Marketplace catalogs. Listing still depends on
API request capacity, provider availability and its own request timeout; worker
independence is not a guarantee that an unavailable provider will respond.

A listing's `inventory_complete` receipt describes its catalog-name operation.
It is not evidence that all child metadata was imported or that remote visibility
is authoritative for missing-Asset reconciliation.

## Mappings and delegated filtering

The rule editor and policy lifecycle remain in shared Source code:
[`catalog_service.py`](../source_systems/catalog_service.py),
[`catalog_editor_service.py`](../source_systems/catalog_editor_service.py) and
[`scan_service.py`](../source_systems/scan_service.py).

### Mapping Catalogs

Administrators work from discovered catalog names, create inclusion/exclusion
rules and optionally assign a Data Domain. For example, an Include glob
`customer_*` can assign the matching catalogs to the Customer Data Domain.
A current-match count is an observation of available catalog names, not a fixed
snapshot of what the provider will contain forever.

Only catalogs covered by published Include rules and not excluded are eligible
for scanning. Resolve conflicting Domain assignments before expecting those
subtrees to import. Private editor work and unpublished edits are separate from
the executable published policy. Publishing uses the established revision and
validation rules; do not bypass the editor by inserting policy rows directly.

The retired ungrouped advanced-rule pathway is not the supported Unity workflow.
Use mapping groups and the published policy rather than reintroducing that path.

### Filter Groups

A Filter Group links to a published mapping inclusion and inherits its catalog
boundary and Data Domain. Administrators and explicitly authorized group members
can manage the allowed additional filtering. Membership does not grant authority
to broaden the parent mapping or reassign its Domain.

Filtering can narrow which inherited containers are scanned. A scan pins the
relevant configuration/revisions and rechecks authority at safe writes. If Filter
Groups change during execution, the worker must not continue committing under
stale assumptions: the affected transaction is rolled back and the operator is
asked to start a scan with the saved filters.

## Scan execution

### 1. Accept durable work

The shared `POST /source-systems/{system_id}/sync` endpoint returns **202** after
accepting queued work. Manual/API requests, schedules and delegated requests use
shared authorization and queue rules. Idempotency/coalescing and source ordering
are handled by that shared subsystem; the Unity client does not schedule itself.

### 2. Claim and pin execution context

A metadata worker claims eligible work under Source coordination and an execution
lease. The run captures effective scope, policy/filter revisions, connection
context and rollout settings. Ownership generations and expiring private tokens
prevent an old worker from committing after another owner takes over.

A run's persisted execution contract matters more than a subsequently changed
environment variable. In-flight staged work must resume under its retained
contract rather than silently switch to legacy processing.

### 3. Enumerate provider populations

The normal hierarchy is:

```text
Source system
└── Catalog
    └── Schema
        ├── Table
        │   └── Column
        ├── View
        │   └── Column
        └── Volume                 optional
            └── Directory / File  optional
```

Provider reads use:

| Resource | Endpoint / behavior |
| --- | --- |
| Catalogs | `GET /api/2.1/unity-catalog/catalogs` |
| Schemas | `GET /api/2.1/unity-catalog/schemas`, with `catalog_name` |
| Tables/views | `GET /api/2.1/unity-catalog/tables`, with catalog/schema names |
| Table detail | `GET /api/2.1/unity-catalog/tables/{full_name}` when required for detail/dependencies |
| Volumes | `GET /api/2.1/unity-catalog/volumes` when enabled |
| Remote directories | `GET /api/2.0/fs/directories/Volumes/...` when applicable |

The staged page reader requests `include_browse=true`, requests table pages of
50 and other namespace pages of 100, and sets `omit_columns` according to the
scope. These are request sizes, not claims that every provider returns exactly
that many rows. Continuation tokens are opaque; malformed pages, repeated/cyclic
tokens and rejected continuations cannot be treated as successful empty results.

### 4. Normalize and validate

`connector/mapping.py` validates provider objects and produces shared discovery
DTOs. Managed, external, shallow-clone, foreign and streaming-table kinds map to
Table; ordinary, materialized and metric views map to View while retaining their
provider kind. Unknown kinds do not silently become tables.

Column observations carry available names, types, positions and other supported
metadata. Missing/invalid columns affect coverage: an omitted column list is not
permission to remove all previously imported columns. Optional definition text
is retained only when requested.

### 5. Apply and finalize

The shared orchestrator consumes normalized batches through Unity's identity and
field-ownership policy. It updates metadata and containment, resolves Domain
outcomes, finalizes safe missing detection and imports eligible lineage. Healthy
siblings can remain useful when another population is incomplete.

A warning or partial outcome is meaningful even when some Assets were imported.
An empty eligible scope, an empty successful provider response and an inaccessible
scope are different situations and must not be conflated.

## Durable staged processing

There are two supported discovery modes. The **code default** is `legacy`; an
installation can select `staged` through `SYNC_UNITY_DISCOVERY_MODE`. Check the
actual runtime and saved run context before assuming staged behavior is enabled.

| Mode | Processing |
| --- | --- |
| `legacy` | Enumerate through connector batches and apply through the ordinary shared synchronization path. It does not provide staged cursor/receipt recovery. |
| `staged` | Persist discovery pages and observations, validate an accepted enumeration epoch, then replay/apply/finalize with durable checkpoints. Optional comparison, bulk application and catalog concurrency extend this same path. |

### Staged lifecycle

1. **Initialize.** Persist the run's configuration fingerprint, limits and
   enumeration epoch. A population is one listing boundary, such as tables within
   one schema, rather than the entire metastore.
2. **Discover.** Fetch a bounded page outside its database checkpoint transaction.
   Normalize and commit the page, observations and continuation evidence together.
3. **Validate enumeration.** Detect inconsistent identities, invalid or repeated
   pages, changed source context and insufficient visibility. Rejected continuation
   evidence can require a fresh epoch within the configured budget.
4. **Compare where enabled.** Calculate candidate changes against retained Assets.
   Comparison modes are `off`, `calculate` and `verify`; these are operator rollout
   controls, not the removed user-facing Compare feature.
5. **Apply accepted observations.** Replay accepted evidence through the ordinary
   path or the enabled bulk path. Application receipts make committed units
   distinguishable from uncommitted/replayed units.
6. **Verify readiness.** Check accepted evidence, conflicts, receipts and coverage
   before finalization. Uncertain scopes remain held rather than becoming proof
   that previously known Assets disappeared.
7. **Finalize incrementally.** Advance durable missing, coverage, lineage,
   compatibility and terminal checkpoints. Completion requires the appropriate
   terminal evidence, not merely exhausting an in-memory iterator.

### Persisted evidence

Table names remain stable even though their Python models live in this package.

| Table | Purpose |
| --- | --- |
| `source_staged_discovery` | Run/epoch state, retained contract and phase checkpoints. |
| `source_staged_population` | Listing boundaries, continuations and population outcomes. |
| `source_staged_page` | Durable provider-page receipts. |
| `source_staged_observation` | Normalized discovery observations. |
| `source_staged_conflict` | Identity/evidence conflicts that block unsafe decisions. |
| `source_staged_change` | Calculated changes and application evidence. |
| `source_staged_finalization_receipt` | Durable finalization/readiness units. |
| `source_staged_catalog_work` | Optional catalog child-work attempts and ownership. |
| `unity_provider_quota` | Shared provider request-start/cooldown coordination. |

These are internal processing evidence, not an API for users to edit scan state.
Do not repair a run by manually changing epochs, receipt rows or lease tokens.

### Concurrency, recovery and cancellation

With `UNITY_STAGING_CONCURRENT_CATALOGS=true`, the parent enumerates catalog
scope once for the accepted epoch and schedules eligible catalog children.
Children cannot rediscover a broader authority boundary. They work in bounded
page/time/byte quanta, yield fairly and obey global, Source and run limits.
Provider quotas/cooldowns coordinate request starts across workers.

Expired staged ownership can be recovered by the background worker with a new
generation and retained checkpoints. Recovery does not grant a stale worker
permission to write, and replay does not mean counters should be applied twice.
Legacy stale execution instead follows the shared stale-run failure behavior.

Explicit cancellation uses the shared cancel endpoint and revokes the run and
child attempts. Already committed metadata/evidence is retained. A crash,
authority change, explicit cancellation and graceful shutdown have distinct
handling; do not assume every interrupted run resumes automatically. Most
importantly, ordinary navigation to a catalog tab is not cancellation.

## Identity, updates and missing metadata

### Identity and hierarchy

Provider IDs, Source scope, metastore context and qualified locators are checked
by [`connector/identity.py`](connector/identity.py) and
[`sync/identity_validation.py`](sync/identity_validation.py).
Where stable provider identity is available, rename/move matching must respect
it. Losing a previously stable ID is incomplete evidence, not a reason to merge
records by display name. Conflicting identities are held out of unsafe updates.

Qualified Marketplace names use a credential-free `unity_catalog://` namespace.
They are identifiers, not connection URLs. Containment is stored through verified
relationships; a renamed string alone cannot justify inventing a different
parent or deleting a subtree.

### Field ownership

Scans refresh connector-owned technical metadata. They preserve Marketplace-owned
governance according to the shared and Unity ownership rules. A metadata scan is
not a reset of business descriptions, ownership or other curated information.
See `UnityCatalogSyncPolicy` in `connector/mapping.py` and the identity/application
code before adding another provider field to the mutating path.

### Absence requires proof

There are two separate questions:

1. Did pagination finish for the **visible result set**?
2. Was that result set authoritative for the population whose earlier Assets
   might now be considered missing?

A successful final page answers only the first. `browse_only_visibility` and
`visibility_unverified` preserve unseen Assets. Failed/limited populations,
malformed children, held identities and incomplete columns likewise restrict
reconciliation. Complete evidence for one schema does not automatically cover
another schema or a previously known missing catalog.

[`connector/reconciliation.py`](connector/reconciliation.py) establishes safe
missing-container boundaries from explicit enumeration evidence. Missing detection
updates retained Marketplace inventory according to reconciliation rules; it is
not a request to delete source data or provider objects.

## Lineage and optional volume discovery

### Declared dependencies

[`connector/lineage.py`](connector/lineage.py) imports provider-reported table/view
dependencies into the shared lineage subsystem. It can read table detail when
list responses lack the required fields. It does not parse stored SQL to invent
dependencies, capture executed Databricks jobs, or claim runtime column lineage.
Missing dependency evidence is unavailable/partial evidence, not automatically
proof that an earlier relationship no longer exists.

`include_view_definitions` and lineage are separate concerns: disabling stored
SQL definitions does not mean declared dependency collection becomes SQL parsing.

### Standalone lineage extraction

Lineage runs independently from metadata scanning. The configured declared Unity
dependencies and Databricks runtime table/column mechanisms reuse existing
eligible Assets, published mappings, Source credentials, worker leases and history.
Metadata scanning establishes identity; it does not need to be rerun merely to
refresh dependency evidence, and it does not implicitly execute lineage.

The Lineage experience has independent test/extract actions and its own optional
schedule. `POST /source-systems/{id}/lineage/extract` accepts a durable existing
Source job with `job_kind=lineage`; the shared scheduler accepts due lineage jobs
without changing metadata schedule timing. REST transport success is explicitly
not proof of declared dependency visibility. A successful empty runtime query is
not proof that dependencies do not exist.

See the [standalone lineage guide](lineage/README.md) for provider selection,
API contracts, independent scheduling, checkpoints, authorization and migration
compatibility. The existing runtime compatibility modules remain importable;
provider-specific implementations now live under `lineage/`.

### Volumes, directories and files

When `include_volumes=true`, eligible schemas also enumerate volumes. The adapter
maps supported directory/file metadata and walks directory layers without
downloading file contents. For a configured anonymous loopback OSS endpoint,
`connector/volumes.py` uses the supported local shared-storage path. Other
connections use the Files API. Path validation and safe local traversal rules
remain mandatory; arbitrary provider storage locations are not permission to
read arbitrary Marketplace host files.

An installation that supports namespace metadata but not the Files API/local
storage arrangement can still scan tables with volume discovery disabled.
Function/model/permission catalog resources exposed by a provider are not
implicitly imported merely because the provider has endpoints for them.

## History, diagnostics and troubleshooting

Shared history implementation lives in `source_systems/scan_history*`,
`scan_diagnostics.py`, `scan_logging.py` and `telemetry*`.
Authorized users can inspect listing and scan operations, including request/start/
finish timing, origin, requester, status, counters, configuration context and
correlation identifiers. The API includes history listing, detail and CSV export;
read/export authorization is enforced server-side.

Diagnostics deliberately retain **grouped signals and fixed actionable guidance**,
not an error/warning text record for every catalog, schema, table or column.
Counts of diagnostic signals are not counts of affected Assets. Internal staging
observations serve recovery; they do not change this diagnostic retention rule.
Tokens, raw provider response errors and credential-bearing URLs must not become
history messages.

| Symptom / code | Meaning and next action |
| --- | --- |
| `authentication_failed` | Provider rejected credentials. Update/rotate the token, save and test the connection. |
| `permission_denied` | Provider denied requested metadata access. Verify privileges for the configured identity and affected scope. |
| `connection_unavailable` | Check endpoint, network/TLS trust and provider availability. |
| `request_timeout` | Check provider health, request timeout and scope size; retry after resolving the cause. |
| `credentials_unavailable` | Marketplace could not decrypt saved credentials. Check encryption configuration and resave/test credentials. |
| `browse_only_visibility` | Selective metadata was returned; unseen Assets were preserved. Review metadata visibility. |
| `visibility_unverified` | Listing finished without proof of unfiltered visibility. Do not treat unseen Assets as removed. |
| `column_metadata_unavailable` | Requested column metadata was missing/limited. Check provider response fields and privileges. |
| `ambiguous_identity` | Resolve conflicting native identifiers; do not force a name-based merge. |
| `domain_conflicts` | Resolve published mapping assignments and rescan. |
| `filter_configuration_changed` | Start a new scan using the saved Filter Group configuration. |
| `setup_changed` | The connection/setup changed during catalog discovery; fetch the list again. |
| `stale_worker` | Check supervision and server logs; retained staged work may recover, while other runs require retry. |

A practical investigation order is: inspect the operation and correlation ID,
check connection health, inspect grouped diagnostics, confirm published scope,
check the exact provider identity/visibility, then inspect worker progress and
retained run settings. Repeated retries cannot fix missing permissions or a
mapping that excludes the intended catalogs.

### HTTP safety

The REST client classifies authentication, permission, configuration, timeout,
rate-limit, service and discovery errors without retaining raw provider bodies.
Safe reads have bounded retries, response sizes and delays. `Retry-After` is
respected within the configured budget; an excessive wait fails rather than
silently shortening the provider's cooldown. Cancellation remains distinguishable
from a successful empty response.

## Marketplace destinations and view deployment

This is a separate workflow from metadata import.

1. Published mappings make live, included catalogs available to their assigned
   Data Domain. The assignment list shows only Domains with eligible catalogs;
   saved destinations for hidden Domains remain retained.
2. An administrator chooses within-domain and cross-domain destinations using
   only the catalogs eligible for that Domain. Save validates the same boundary.
3. A Use Case requests tables through a Data Use Contract. The effective approved
   revision determines the allowed tables, columns, masks and row predicates.
4. Final approval queues deployment through the shared durable contract workflow.
5. `views.py` resolves each source connection and the requesting Use Case Domain's
   destination. All required targets must converge on the same endpoint/catalog
   before writing views.
6. The worker verifies the Use Case and Activity markers on the shared
   `duc__<use_case_name>__<activity_name>` schema. It adds `_<activity_id>` if
   the base name is owned by a different Activity. It publishes
   `vw_<table_name>_<duc_id>` after checking for duplicate names and
   unexpected objects, using only plain `CREATE VIEW` on Databricks.
7. It verifies provider results and records deployment state. Later contracts
   for that Activity reuse the schema in the same catalog; cleanup only retires
   views owned by the contract being deployed, not the shared schema.

Within-domain sharing requires the requester and requested products to meet the
same-domain rules; other sharing uses the cross-domain destination. These rules
live in the contract/deployment workflow and are not inferred from catalog names.

Publishing writes provider metadata, unlike the ordinary read-only scan. It uses
Unity REST for schema creation, ownership checks and view inventory. For
Databricks workspaces the worker creates views with SQL on the
warehouse configured on the Source system connection; standalone Unity Catalog
continues to use REST view registration. Registration of a secure
view also does not itself prove that an execution engine enforces grants or has
provided end users access; validate those provider/engine responsibilities
separately. This README does not claim automatic grant provisioning.

## Runtime settings

Settings remain centrally validated in
[`core/config.py`](../core/config.py). The following are **code defaults**, not
claims about a particular installation's environment. Runs pin applicable
settings; changing operator configuration is not a migration of an active run.

| Environment variable | Default | Purpose |
| --- | --- | --- |
| `SYNC_WORKER_AUTOSTART` | `true` | API supervision of metadata workers. |
| `SYNC_WORKER_PROCESSES` | `3` | Supervised worker process count. |
| `SYNC_WORKER_POLL_SECONDS` | `10` | Idle worker polling interval in seconds. |
| `SYNC_BATCH_SIZE` | `100` | Shared application batch target. |
| `SYNC_CONNECTION_TIMEOUT_SECONDS` | `10` | Connector request timeout setting. |
| `SYNC_STALE_RUN_SECONDS` | `900` | Shared stale execution threshold. |
| `SYNC_UNITY_LEASE_SECONDS` | unset | Optional staged Unity lease override. |
| `SYNC_UNITY_DISCOVERY_MODE` | `legacy` | Select `legacy` or `staged`. |
| `UNITY_STAGING_COMPARISON_MODE` | `off` | `off`, `calculate` or `verify`. |
| `UNITY_STAGING_APPLICATION_MODE` | `legacy` | Ordinary or `bulk` staged application. |
| `UNITY_STAGING_CONCURRENT_CATALOGS` | `false` | Enable catalog child scheduling. |
| `UNITY_STAGING_DISCOVERY_GLOBAL_LIMIT` | `3` | Concurrent discovery admission limit. |
| `UNITY_STAGING_DISCOVERY_SOURCE_LIMIT` | `3` | Per-Source discovery admission limit. |
| `UNITY_STAGING_DISCOVERY_RUN_LIMIT` | `3` | Per-run discovery admission limit. |
| `UNITY_STAGING_DISCOVERY_QUANTUM_PAGES` | `20` | Page ceiling before a catalog worker yields. |
| `UNITY_STAGING_DISCOVERY_QUANTUM_SECONDS` | `20` | Soft elapsed ceiling, checked between bounded pages. |
| `UNITY_STAGING_NATIVE_SCHEMA_BATCH_SIZE` | `20` | Native approved-schema SQL window; `0` restores independent namespace reads. |
| `UNITY_STAGING_DEFER_COLUMN_WRITES` | `true` | Group new leaf column creation inside one ordinary bulk application receipt. |
| `UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND` | `10` | Shared provider request-start budget. |
| `UNITY_STAGING_MAX_REQUESTS` | `200000` | Staged request budget. |
| `UNITY_STAGING_MAX_EPOCHS` | `3` | Enumeration restart budget. |
| `UNITY_STAGING_MAX_RUN_BYTES` | `1073741824` | Logical staged evidence budget per run. |
| `UNITY_STAGING_MAX_TOTAL_BYTES` | `8589934592` | Logical staged evidence budget across retained work. |
| `UNITY_STAGING_COMPACT_PROGRESS` | `false` | Keep bounded display progress separate from accepted enumeration evidence. |
| `UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT` | unset | Explicit local unfiltered-inventory attestation described above. |
| `UNITY_CATALOG_HTTP_MAX_ATTEMPTS` | `3` | Maximum safe-read HTTP attempts. |
| `UNITY_CATALOG_HTTP_MAX_RESPONSE_BYTES` | `33554432` | Maximum response size. |
| `UNITY_CATALOG_HTTP_RETRY_MAX_DELAY_SECONDS` | `5` | Maximum supported retry delay. |

Additional page, observation, batch-byte, replay, heartbeat, finalization and
quantum limits are defined in `UnityStagingSettings`. Consult that model for the
full supported range and defaults rather than copying arbitrary tuning values.
Logical byte limits bound accepted processing evidence; they are not a precise
measurement of PostgreSQL disk consumption.

### Bounded scanning optimizations

Native SQL can share structural reads across up to twenty already admitted pending
schemas in one catalog quantum. The warehouse remains the metadata authority;
REST contributes positive opaque identities only. Table and column windows must
exhaust below the existing 500-row response cap. A full cap, invalid/foreign rows,
or batch permission failure discards that window and retains independent SQL
namespace reads. Cancellation is propagated. Each schema still commits its own
page/coverage receipt, and all selected identities pass the global validation
barrier before Asset application. Reader-local windows are discarded on yield,
failure, cancellation or restart. This does not certify unfiltered visibility.
Structural SQL projects only consumed fields; optional governance and lineage
remain independent extractors. Catalog-only REST pages request up to 1000 rows;
native SQL catalog pages request up to 500. Table page bounds remain unchanged.

Bulk application holds the immutable published Mapping policy strongly for the
current transaction so Asset hooks do not reload a weakly referenced policy for
each new Asset. Every mapping decision and live authority/commit fence still runs.
There is no cross-run assignment cache.

For new leaf columns, the bulk application context reserves a bounded block of
PostgreSQL sequence IDs. Namespaces/tables retain parent-first insertion. New
column Assets are flushed together through ordinary ORM hooks before their
inventory and typed rows are added. Database ownership constraints, history,
relationships, counters and receipt/cursor atomicity remain active. A rollback
may leave sequence gaps, but no partially committed Asset or advanced receipt.
Existing IDs and provider identities remain unchanged. Other connectors retain
their ordinary creation path. Setting `UNITY_STAGING_DEFER_COLUMN_WRITES=false`
restores immediate column insertion for newly submitted bulk jobs.

Both optimization switches are pinned with operational scan settings. Historical
jobs without those fields retain independent native namespace reads and immediate
column insertion. Existing quantum settings remain pinned when a worker resumes.
The longer page/time defaults do not change worker admission, provider quota,
request/page cancellation checks, byte budgets or namespace-specific coverage.

## Package map and maintenance

```text
app/unity_catalog/
├── configuration.py               Provider connection options
├── catalog_discovery.py           Immediate catalog-name listing
├── marketplace_catalog_model.py   Deployment assignment persistence
├── marketplace_catalogs.py        Destination eligibility and saves
├── views.py                      Approved contract view publication
├── runtime_sql.py                Read-only Statement API, polling and chunks
├── runtime_service.py            Scoped runtime windows and atomic evidence
├── runtime_model.py              Window/checkpoint persistence
├── runtime_schemas.py            Secret-free test and run outcomes
├── runtime_router.py             Source-authorized SQL test routes
├── runtime_test_service.py       Draft/saved credential test orchestration
├── connector/
│   ├── profile.py                Registry profile and setup capabilities
│   ├── client.py                 REST transport, pagination and retry safety
│   ├── connector.py              Discovery adapter and connection checks
│   ├── mapping.py                Provider normalization and sync policy
│   ├── identity.py               Provider identity matching
│   ├── fingerprints.py           Metadata change fingerprints
│   ├── lineage.py                Declared dependency adapter
│   ├── reconciliation.py         Missing-container coverage boundaries
│   ├── staging.py                Provider pages to durable staging
│   └── volumes.py                Volume/file normalization and local traversal
├── sync/
│   ├── staging_model.py          Durable evidence ORM models
│   ├── staging_store.py          Checkpoint/page persistence and replay
│   ├── enumeration_evidence.py   Accepted population evidence
│   ├── enumeration_replay.py     Bounded replay units
│   ├── comparison*.py            Candidate change calculation
│   ├── identity_validation.py    Cross-observation identity checks
│   ├── application.py            Receipted bulk metadata application
│   ├── readiness.py              Finalization safety gates
│   ├── finalization.py           Durable completion stages
│   ├── generation_coverage.py    Current-generation coverage
│   ├── scope_progress.py         Bounded scope progress representation
│   └── concurrency.py            Catalog children and provider quotas
└── UNITY_CATALOG_RULEBOOK.MD      Existing integration constraints
```

Shared code intentionally remains outside this folder:

- `source_systems/`: Source CRUD, routes, authorization/orchestration, queue,
  schedules, execution leases, published policies, mapping editor, Filter Groups,
  progress, diagnostics and history.
- `source_systems/connection_identity.py`: connection revision keys used by other
  connectors as well as Unity.
- `source_systems/connection_options.py`: credential-safe validation base.
- `connectors/`: provider-neutral discovery DTOs, errors, interfaces and registry.
- `core/database/model_registry.py`: registration of every ORM model for startup
  and Alembic discovery, including this package's models.
- `data_use_contracts/`: generic contract approvals, effective access and durable
  deployment state; `views.py` provides only the Unity-specific publication side.

Import Unity implementation directly from this package. Do not restore duplicate
implementations or compatibility copies at the former module paths. Moving Python
models does not rename SQL tables or rewrite applied migrations.

Before changing behavior, read the existing
[Unity Catalog rulebook](UNITY_CATALOG_RULEBOOK.MD), relevant Source contracts and
regression tests. Preserve its own editing restrictions. Keep provider-specific
behavior here without moving generic orchestration into the provider package.

## Validation and provider references

For backend changes, run from `server/` in the configured environment:

```bash
uv run ruff check .
uv run ruff format --check .
uv run pyright
DB_NAME=marketplace_test uv run pytest tests/unity_catalog tests/connectors -q
```

The database name is an example isolated test database ending in `_test`; configure
its PostgreSQL credentials through the established environment. Do not point reset
fixtures at development application or production data. Run shared-database suites
sequentially. Test selection must also cover affected Source, contract, lineage,
volume, worker/recovery or migration callers; package tests alone are not full
coverage of this integration. Existing tests under `tests/source_systems/` remain
relevant even where implementation has moved.

For structural changes, verify fresh-process worker imports, app/router startup,
model discovery, OpenAPI and schema compatibility. For schema changes use Alembic
and isolated PostgreSQL migration tests. Documentation-only edits require checking
referenced paths, commands and contracts rather than running application suites.

Local API development uses hot reload:

```bash
uv run uvicorn app.main:app --reload
```

Provider background and compatibility references:

- [Unity Catalog OSS documentation](https://unitycatalog.io/docs/): release-specific setup and capabilities.
- [Unity Catalog REST API](https://unitycatalog.io/docs/api/): namespace and metadata resource contracts.
- [Run a local Unity Catalog server](https://unitycatalog.io/docs/how-to/run-local-server/): local deployment topology; its example port is not Marketplace's inventory-authority setting.
- [Databricks Unity Catalog securable objects](https://docs.databricks.com/aws/en/data-governance/unity-catalog/securable-objects): hierarchy and privilege/visibility context.
- [Databricks Table API](https://docs.databricks.com/api/uc-tables/v1/table): list/detail contracts and supported metadata fields.

Provider documentation describes the provider; it does not expand the capabilities
implemented by Marketplace. Validate a deployment against the actual provider
release, configured identity and required read/write workflow.

Runtime API references: [Statement Execution](https://docs.databricks.com/api/statement-execution/v1/execute-statement)
and [lineage system tables](https://docs.databricks.com/aws/en/admin/system-tables/lineage).
These describe the provider contracts used by the optional adapter, not a claim
that a live workspace was validated in every installation.


## SQL Warehouse enrichment

The complementary Databricks SQL adapter reuses the existing Source connection,
worker lifecycle and REST-established Asset identities. It adds configurable
INFORMATION_SCHEMA enrichment, minimized provider audit and bounded file
inventory. Independent table/column lineage shares the Statement API transport
and uses the standalone [lineage workflow](lineage/README.md). See the [SQL Warehouse implementation guide](sql_warehouse/README.md)
for the functionality matrix, precedence, settings, API, checkpoints and current
boundaries. Provider permissions and per-environment validation remain explicit;
an empty successful query is not a live lineage-import acceptance result.
