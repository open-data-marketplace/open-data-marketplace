# Optional source-system lineage collection

Source administrators can enable **Import lineage** under source setup → Scan settings. Existing and new configurations default off. Disabling collection preserves existing edges and independent provider evidence. Mapping-group publication and technical Asset editing do not authorize this source-wide configuration.

`GET/PUT /source-systems/{id}/lineage-settings` returns/persists the opt-in, provider configuration, capabilities and last collection outcome. `GET /source-systems/lineage-capabilities/{source_type}` exposes non-secret adapter capabilities. Configuration reads are administrator-only because an uploaded file can contain excluded names. Writes use source/execution locks and reject active jobs. `source_system_sync_run.lineage_snapshot` pins the setting and validated document at queue time; a database trigger rejects later changes. Historical runs without a snapshot behave as disabled.

The provider-neutral contract in `app/connectors/lineage.py` describes granularity, bounded pages, completeness and distinct unsupported/unavailable/permission-denied/partial/success outcomes. Provider adapters own authentication, URLs, parsing, retries and timeouts. The explicit file provider is local and requires no network retries; it still observes page limits, deadline and cancellation. Metadata-only connectors return unsupported by default. Shared services own identity resolution, policy evaluation, transactions, audit and evidence upserts.

## Unity Catalog support

The `unity_catalog` REST connector imports **declared dependencies** from the provider's `view_dependencies.dependencies[].table.table_full_name` field. Both [Databricks TableInfo](https://docs.databricks.com/api/uc-tables/v1/get-table#object) and the [Unity Catalog view documentation](https://docs.unitycatalog.io/explanation/views-and-metric-views) describe this metadata. This is registered dependency metadata, not automatically captured runtime lineage or inference from SQL. Databricks documents this field on table detail responses, not list responses. Availability remains token/provider dependent: an absent/null field or `{}` container is unavailable, not proof of no lineage. Only an explicit `{"dependencies": []}` proves an empty declared list. Function dependencies are outside table/view granularity.

The adapter reuses enumerated dependency metadata and, where lists omit dependencies, reads only selected existing objects through the table detail endpoint. It never queries a dependency reference or expands discovery. Three-part identifiers support backtick quoting, embedded periods and doubled backticks without case folding. Malformed or unqualified identities remain incomplete. Detail responses must match the inventory's observed metastore and native identity; dependencies cannot bridge conflicting observed metastores. Bounded pages, request timeouts, a collection deadline and cancellation apply. Earlier scans labelled as imported test lineage retain their independent evidence.

### Databricks REST-only boundary

The connector uses the saved workspace HTTPS host and encrypted bearer token. No warehouse identifier or compute configuration is required. Normal discovery and declared dependency acquisition perform only metadata GET requests; they do not execute SQL, start compute, read business rows or change provider objects.

No supported public REST retrieval interface for automatically captured native table/Column lineage has been verified. [Azure Databricks lineage documentation](https://learn.microsoft.com/en-us/azure/databricks/data-governance/unity-catalog/data-lineage) describes programmatic system-table access; that is **not** a REST-only acquisition path. Undocumented Catalog Explorer endpoints are not implemented or probed. The documented [external-lineage relationship API](https://docs.databricks.com/api/uc-external-lineage/v1/list-external-lineage-relationships) is a preview API for externally registered relationships, not general native runtime lineage. It is not used as a substitute.

When declared dependencies are unavailable, metadata may still be accepted, but enabled lineage reports unavailable/partial and makes the overall scan partially succeeded under the existing publication contract. It does not publish fabricated empty lineage or retire prior evidence. Runtime/Column lineage remains unsupported by this adapter even where declared dependencies are available. Enabling Import lineage cannot grant additional Databricks privileges.

Table/View source-owned properties now allowlist `metastore_id`, `data_source_format`, `provider_created_at_ms` and `provider_updated_at_ms`, alongside existing kind/native identity. Provider timestamps are epoch milliseconds, never replacements for Marketplace's local `created_at`/`updated_at`. Owners, creator/updater names, storage paths, arbitrary properties, tags, constraints and processing-entity details are not automatically copied. View SQL remains separately opted in. Catalog/schema and Column behavior is unchanged.

The first enrichment scan may update existing Table/View source properties; subsequent identical input is unchanged. Existing source-local native identity tokens and numeric Asset IDs are preserved. Once a metastore assertion is recorded, a conflicting or missing assertion cannot adopt that Asset; it fails explicitly rather than moving governance between metastores. First observation of metastore context enriches earlier registrations but cannot retrospectively prove an unrecorded metastore. Separate Sources remain independent identity boundaries.

No migration or additional dependency is required. To roll back, first wait for active scans to finish, disable Import lineage through normal source settings if desired, and restore the preceding connector artifact. Retain imported properties and additive lineage evidence; do not delete Assets or rewrite scan history. An older artifact may remove the additional source-owned properties on a later scan, so export them through authorized administration if they must be retained.

Where a connector explicitly offers an imported-file development mode, upload an **Imported test lineage file** JSON document. Native-only configuration profiles do not offer a provider selector. It is explicitly labelled as test lineage in settings, scan results and graph edges. The server validates every document and identity. No source filesystem path or arbitrary remote URL is accepted. The immutable queued document prevents file replacement races.

```json
{
  "version": 1,
  "provider_id": "my-explicit-test-lineage",
  "complete": true,
  "observations": [
    {
      "observation_id": "explicit-assertion-1",
      "upstream": {"qualified_name": "unity_catalog://SOURCE_CODE/CATALOG/SCHEMA/UPSTREAM_TABLE"},
      "downstream": {"qualified_name": "unity_catalog://SOURCE_CODE/CATALOG/SCHEMA/DOWNSTREAM_TABLE"},
      "evidence": "Explicit development assertion; not observed native lineage"
    }
  ]
}
```

Replace placeholders with actual connector identities; names do not imply dependencies. Both endpoints must already exist as eligible table/view Assets. An optional `external_id` selects the current source-local identity independently of a stale name; ambiguous name-only matches are rejected. Evidence keys use resolved Asset identities, so renames refresh evidence while replacements create separate observations. Bare names, credential-bearing URIs, query strings and fragments are rejected. Import also validates the connector’s canonical identity and requested namespace limits; an old manual registration with another connector’s URI cannot qualify solely through its Source ID. Files are limited to 2,000 observations; the UI bounds uploads to 4 MB. Selected Asset identities are bounded to 10,000 and collection to 100 pages; limit hits are partial coverage. Providers query selected identities only; observations can mention another endpoint, which shared code resolves and checks independently. Direction is always upstream → downstream. Cross-domain/group edges are allowed; external-source endpoints are skipped with counts, never imported as Assets.

## Evidence and graph preservation

The canonical visible edge reuses the directional `data_flow` relationship type and uniqueness constraint. `source_lineage_observation` retains provider/key, both Asset IDs, edge ID, first/last seen times and scan IDs, coverage, evidence and policy snapshot. Provider metadata never overwrites manual/custom edge metadata. Multiple provider observations share one visible edge. Deletion is rejected while retained provider evidence independently supports the relationship. This first implementation is additive even for complete files; it performs no authoritative retirement. Partial results, failures, disabling collection and disappearance from a file cannot erase earlier evidence.

Metadata commits before lineage collection. Incomplete metadata skips collection. Lineage errors preserve successful metadata and produce a separate outcome; non-success lineage outcomes make the overall run partially succeeded. Counters distinguish fetched/deduplicated observations, created/refreshed edges, unresolved/excluded/external endpoints, unsupported capability and errors. Ordinary graph traversal filters both endpoints by scan eligibility and existing visibility rules. Graph provenance exposes a safe provider label, not raw evidence or excluded names. Displayed imported lineage is limited to configured source scope.

Migrations: `0124_source_lineage` adds the off-by-default setting, snapshots/results and independent evidence; `0125_lineage_views` protects queued input and extends only the default Data Flow type with table/view combinations. Downgrades preserve visible graph edges; compatible view constraints remain because an older installation may have added them independently.

## Unity Catalog views

The same `/tables` inventory recognizes `VIEW`, `MATERIALIZED_VIEW` and `METRIC_VIEW` as View Assets; supported physical/streaming/foreign table kinds remain Tables. Unknown kinds are skipped with incomplete metadata coverage, never defaulted to Table. Provider type and native IDs are retained. Views share catalog/schema rules, delegation, domain resolution, containment, columns and generic lineage. Source cards and scan history display separate table/view counts. The existing technical Asset browser provides a persisted View type filter.

`UnityCatalogConnectionOptions.include_view_definitions` defaults false. The administrator checkbox opts into source-owned `view_definition` storage, displayed as escaped text in Properties/details. Definitions are never executed or parsed for lineage. Missing optional types/nullability/comments remain absent. Missing output-column enumeration retains the parent view but marks metadata incomplete so old columns cannot be retired.

Native table IDs preserve table/view identities through supported renames and compatible type evolution. Unity canonical tokens are source-local and namespace/case-sensitive. Columns use a stable parent plus an explicit native column ID when supplied, otherwise exact column names; name-only column renames create new identities. Legacy tokens upgrade only with stored native assertions or verified parent containment. Curated descriptions, Product links, discussions, ownership, quality checks and explicit domain overrides stay on the same numeric Asset ID. Incompatible type-bound values or custom relationship constraints hold evolution with `ConnectorTypeEvolutionError`; compatible custom values retain their IDs. Replacements with new provider IDs never adopt old names or governance. See [Unity identity strategy](unity-catalog.md#asset-identity).

No schema migration is needed: the existing View metamodel, default containment/Data Flow pairs (head `0125_lineage_views`) and JSON connector options already support these records.

## Native dependency readers for database connectors

The single **Import lineage** checkbox uses the connector's own dependency reader. It remains off by default. No provider choice, SQL parsing, business-row query, external endpoint discovery, or recursive scope expansion is required. Existing source administration permissions apply; mapping-group publication does not grant this permission.

| Connector | Native source | Prerequisites and limits |
| --- | --- | --- |
| MySQL | `information_schema.VIEW_TABLE_USAGE` | MySQL 8.0.13 or later; view/reference visibility is permission-filtered. |
| PostgreSQL | `pg_rewrite` / `pg_depend` | Selected views/materialized views; source account must see the view and use its schema. Relation OIDs resolve identities. |
| SQL Server / Azure SQL | `sys.sql_expression_dependencies` | Database `VIEW DEFINITION` and `SELECT` on the dependency catalog. Permissions are checked explicitly. Unresolved/dynamic dependencies are incomplete, not guessed. |
| Oracle | `ALL_DEPENDENCIES` / `ALL_OBJECTS` | Visible view/materialized-view dependencies; database-link targets are diagnosed as external. No DBA catalog permission is required. |
| Remote DuckDB | `duckdb_dependencies()` via Quack | Views must be created with `enable_view_dependencies=true`. Foreign-key records are not lineage. Missing tracking records are partial coverage; recording/reload behavior depends on the remote server version. Enabling tracking does not backfill old views. |
| MongoDB | `listCollections` view metadata | `viewOn` and declared `$lookup`, `$graphLookup`, `$unionWith`, and nested pipeline references. Collection UUIDs are resolved freshly. No `find`/`aggregate` is executed by this reader; this is declared dataset dependency lineage, not runtime or field-level lineage. |
| MariaDB | Unavailable | MariaDB 11.8 has no equivalent native view-dependency catalog. MySQL wire compatibility does not establish lineage support. SQL-definition parsing or an external query/ETL event collector would be a separate, explicitly labeled capability. |

Readers query only eligible imported consumer views. Shared orchestration independently resolves and authorizes both endpoints against source identities, requested namespace limits, and pinned scope/domain/delegation policies. References never create Assets. MongoDB Collections use the existing dataset graph alongside Views; field-level SQL graph controls are not offered for document structures.

Native paging deduplicates normalized observations, limits collection to 10,000 observations and 100 rows per page, checks cancellation/deadlines, and reports permission denied, unavailable, partial, unsupported, and successful empty separately. Driver failures use sanitized fixed diagnostics. These readers are **additive**: even a completed visible catalog query is not a guarantee of complete authoritative coverage across changing source permissions. No native absence retires earlier evidence. Manual/custom lineage and independent provider evidence remain intact.

Migration `0136_document_lineage` adds only Collection/View Data Flow metamodel permissions. It preserves existing types, identities, relationship history, and configuration. Downgrade is refused while Collection lineage exists.

Authoritative contracts: [PostgreSQL rewrite catalog](https://www.postgresql.org/docs/current/catalog-pg-rewrite.html), [SQL Server dependency catalog](https://learn.microsoft.com/en-us/sql/relational-databases/system-catalog-views/sys-sql-expression-dependencies-transact-sql), [Oracle ALL_DEPENDENCIES](https://docs.oracle.com/en/database/oracle/oracle-database/19/refrn/ALL_DEPENDENCIES.html), [MySQL information schema manual](https://downloads.mysql.com/docs/mysql-infoschema-excerpt-8.0-en.pdf), [DuckDB metadata functions](https://duckdb.org/docs/current/sql/meta/duckdb_table_functions), and [MongoDB view pipeline references](https://www.mongodb.com/docs/manual/reference/operator/aggregation/lookup/).
