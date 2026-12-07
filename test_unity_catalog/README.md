# Unity Catalog scanner design

This environment is for isolated connector development with synthetic data. Its
Unity Catalog images have a separate dependency and security lifecycle. Keep
them on loopback and exclude built images, downloaded checkouts and data volumes
from source release exports. [Release supply-chain review](../docs/release-supply-chain.md)

Marketplace uses the Unity Catalog REST API for core inventory on both open-source Unity Catalog (OSS) and Databricks Unity Catalog, including Azure Databricks. Databricks SQL is an optional extraction interface for observed runtime lineage. Both environments use a single Marketplace source type, **Unity Catalog (REST)**.

## Architecture

The existing Marketplace scheduler and scan worker orchestrate manual and scheduled scans. They apply published catalog mapping rules, manage retries and rate limits, stage normalized records, and persist changes in PostgreSQL. Both scan paths apply the same scope, normalization, and reconciliation rules.

The connector shares REST transport and mappings across providers where their contracts match. OSS and Databricks capability profiles describe which operations are supported. The REST, Files, and SQL adapters own provider requests, pagination or result retrieval, and the coverage of their responses. The worker uses those outcomes to finalize each population independently. Databricks-specific SQL execution stays inside the Databricks adapter.

## Extraction sources

| Metadata | Open-source Unity Catalog | Databricks Unity Catalog |
|---|---|---|
| Catalogs, schemas, tables, views, and columns | Unity Catalog REST API | Unity Catalog REST API |
| View definitions | Optional collection from REST metadata where supported | Optional collection from REST metadata where visible |
| Volume metadata | Unity Catalog REST API where supported | Unity Catalog REST API |
| Volume directories and files | Local storage enumeration where configured | Databricks Files API |
| Declared table and view dependencies | Optional REST dependency metadata where supported | Optional REST dependency metadata |
| Observed runtime lineage | Unavailable | Optional SQL queries against `system.access.table_lineage` |

REST provides the authoritative inventory and native identifiers for both providers. Optional extraction is limited to the published scan scope and the source identity’s visibility. View definitions are stored as metadata. File enumeration collects names, directory hierarchy, and available properties such as size and modification time.

## Connection and capabilities

Databricks uses an HTTPS workspace endpoint and a workspace credential shared by REST and SQL. Marketplace stores the PAT as an encrypted, write-only secret. OSS connections use the deployment’s supported authentication, host, port, and protocol settings.

**Optional settings** groups declared lineage, runtime lineage, view definitions, volume and file scanning, request limits, and automatic scans. Its collapsed summary describes the capabilities available for the configured provider. Databricks exposes **SQL warehouse ID** only when **Import runtime lineage** is enabled. The warehouse ID is required in that state. Existing sources have runtime lineage disabled by default.

**Test connection** reports credential rejection, access denial, or successful REST access, including a distinct outcome for zero visible catalogs. A selected-catalog metadata check reports what representative table and view samples actually expose. Sample verification applies only to the sampled objects. **Test runtime lineage** executes a bounded read from the lineage system table and reports warehouse or SQL access independently. A successful query can return zero events.

The Databricks identity needs the Unity Catalog privileges required for the metadata it scans. Runtime lineage additionally uses warehouse `CAN USE` and the catalog, schema, and read grants for the lineage system table.

## Scope, identity, and reconciliation

Published Include and Exclude rules determine eligible catalogs and their Data Domain assignments. The worker evaluates the published scope for the run before importing assets or resolving lineage endpoints.

Marketplace normalizes provider responses into its existing asset model. Each asset retains its source, qualified name, kind, and native identifier when available. Native identifiers take precedence over name-based matching so renames can preserve Marketplace identity, relationships, and history. A qualified name is the fallback where the source assigns no usable identifier. Provenance records the extraction method and scan that observed the metadata.

The worker tracks coverage separately for each population, including catalogs, schemas, tables and views, and columns. Coverage distinguishes complete authoritative inventory, partial visibility, denied access, unsupported capabilities, and failed requests. A fully paginated response establishes that enumeration ended. Authority also depends on the provider contract, the scan scope, and the visibility and fields available to the scanning identity.

Selective `browse_only` responses and incomplete payloads can contribute valid observations. They carry limited coverage for the affected population unless independent evidence establishes authority. If a previously visible catalog disappears and its absence could result from permission changes, Marketplace retains the catalog and its descendants. Incomplete column metadata preserves existing fields that the scan cannot safely replace. Healthy sibling populations can reconcile independently.

Only authoritative coverage permits an in-scope asset to transition to `missing`. An intentional exclusion affects scan eligibility. A missing asset can recover on a later authoritative scan. Data Product compatibility assessments use the same coverage rules so ambiguous absence does not produce a false breaking change.

## Runtime lineage

After metadata import, the worker submits a fixed, parameterized read-only query to `POST /api/2.0/sql/statements` with `warehouse_id`. It polls and reads result chunks using the returned statement ID. The SQL adapter enforces deadlines and handles cancellation, statement failures, and incomplete results. All requests use the same Databricks workspace endpoint.

The importer reads bounded time windows with overlap for late-arriving events. It resolves each source and target to existing eligible Marketplace assets and deduplicates repeated observations. Applying the window and advancing its durable checkpoint are coordinated so retries cannot duplicate relationships or skip uncommitted events.

Declared dependencies and observed runtime lineage retain distinct provenance even when they describe the same edge. An empty window leaves prior observations intact. A runtime lineage failure has its own scan outcome and leaves committed metadata and the previous checkpoint intact.

## Scan execution

The worker uses bounded concurrency, connection pooling, request budgets, and durable staging to process large catalogs. Inventory scans reconcile against the populations they covered. Verified modification markers can reduce repeated work, while periodic authoritative scans reconcile the full published scope. Runtime lineage advances independently through its event checkpoint.
