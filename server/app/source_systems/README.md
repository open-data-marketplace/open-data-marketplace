# Source Systems — Design, discovery and operational principles

This file defines the required behavior of Source Systems.

**Agents must not modify, replace or weaken this rulebook. Only a human maintainer may change it. If implementation conflicts with these rules, report the discrepancy and correct the implementation.**

## Purpose

A Source System registers a platform from which physical Data Assets originate, such as a database instance or a Databricks workspace. It gives those Assets a source identity, a place to record business and technical accountability, and, where a connector is configured, a governed way to discover and reconcile metadata. A Manual Source System represents a real platform whose catalogue metadata is maintained manually.

## 1. Keep source identity, accountability, and authority distinct

Each Source System has a unique code, a source type, and its own lifecycle. Its code and source type remain fixed while Assets reference it. Assets retain their Source System association independently of which Data Domain governs them.

| Association | Responsibility |
| --- | --- |
| Application Owner | Optional named person accountable for the Source System. The assignment alone grants no operational or Asset management authority. |
| Application Domain | Optional technical context. Its owner can maintain source descriptions and initiate eligible scans in the owned branch using saved configuration. Applicable custody and engineering responsibilities are evaluated through this association. |
| Data Domain | Optional source-wide business governance assignment. Shared data ownership allows catalogue mappings and Asset assignments to resolve business governance at a finer scope. |

Administrators register sources and manage their connections, credentials, source-wide policies, schedules, and domain assignments. Scoped operators use the operational authority of their Application Domain branch. External Applications require explicit grants for their supported operations and scopes. Catalogue readers see permitted source and Asset metadata under the applicable visibility policy.

## 2. Manage connection settings separately from the source record

A connected source has a separate connector configuration. The connector profile determines supported source types, authentication, required settings, namespace structure, and discovery capabilities. Manual sources use the same Asset governance and relationships without a connector or scan schedule.

Connection settings are privileged. Credentials are encrypted at rest and omitted from read responses and diagnostics. Replacing a credential advances its version. A saved credential can be retained only for an approved unchanged connection identity. A connectivity test checks access and records a safe outcome and timestamp. Changing configuration or credentials invalidates that outcome. Discovery requires its own authorized run.

## 3. Publish scan scope and Data Domain decisions explicitly

A scan policy answers two questions independently. Scan scope determines which namespaces a scan may import. Assignment rules determine the effective Data Domain of admitted Assets. Assigning a domain does not admit a namespace to a scan. Exclusions narrow scope and preserve existing Asset identity, lifecycle, history, and relationships.

Inventory discovery records observed containers for review. Published policies are immutable, and queued scans pin the applicable published policy. Workflows that apply policy changes immediately to retained Assets validate the reviewed impact against current state. Rules-only Unity Catalog publication activates the mapping rules without running a scan. The next metadata scan applies those rules to Assets.

For Unity Catalog, shared ownership can use reviewed catalog mappings to distinguish included, excluded, and unresolved catalogs. A directly domain-owned connection supplies that domain across its exposed catalogs. Team Filter Groups can narrow the applicable scan scope. Connector-specific rules are defined in the [Unity Catalog rulebook](../unity_catalog/UNITY_CATALOG_RULEBOOK.MD).

## 4. Queue and execute scans under current authority

Manual, scheduled, and supported API submissions enqueue durable work. A separate worker executes it. Schedules use an interval or a cron expression, and saving a schedule does not start a scan. An equivalent request that has never started may share a queued execution while retaining its own submission receipt. Running work is not automatically joined.

Only one execution has mutation authority for a Source System at a time. The worker must hold a current execution lease to write metadata and finalize reconciliation. Cancellation, expiry, or takeover revokes stale authority. Valid earlier batches can remain committed. A failed, cancelled, or displaced worker cannot finalize missing detection. Run history records scope, progress, outcome, and sanitized diagnostics.

| Work | Evidence collected |
| --- | --- |
| Metadata scan | Supported physical objects, properties, and source comments, with coverage evidence for each requested population. |
| Lineage extraction | Supported declared dependencies or observed lineage for eligible known Assets. A standalone lineage run leaves metadata discovery and its schedule independent. |
| Quality scan | Supported provider checks and results matched to eligible Assets using the configured source and provider mappings. |

## 5. Reconcile only what the scan can establish

A connector returns normalized observations and scope coverage. Marketplace matches them to source identities and applies metadata changes under the published policy. Source-managed fields can reflect observations such as a provider comment, while curated definitions, named Asset owners, and unrelated manual relationships remain protected.

Only a successfully and reliably enumerated eligible population can establish that a previously seen Asset is absent. An accessible, fully enumerated scope can reconcile independently of an inaccessible sibling. Excluded, unrequested, limited, and incomplete populations preserve their unseen Assets. A successful empty enumeration can establish absence within its covered scope. A scan can mark an Asset Missing and later restore its recorded prior state when it reappears. Scans do not permanently remove unseen Assets. See the [Data Assets rulebook](../assets/README.md) for the Asset lifecycle.

## 6. Preserve provenance during source lifecycle changes

| Operation | Effect |
| --- | --- |
| Deactivate a Source System | Keeps the source registration and its Assets while preventing new Asset creation against the inactive source. |
| Disable a connection | Disables connector access while retaining the source registration and its Assets. |
| Move Assets to another Source System | An administrator reviews and validates selected Catalogs, Schemas, or Databases and their contained Assets. The move preserves Asset IDs, effective Data Domain context, history, and relationships. Active work or destination conflicts block the move. |
| Permanently delete a Source System and retain Assets | Keeps Asset identities and evidence, detaches them from the deleted source, and preserves their current Data Domain context. Retained Assets become manually maintained. |
| Permanently delete a Source System and remove Assets | Removes the associated Asset records and their source-bound catalogue evidence under the governed deletion workflow. Immutable Product releases and shared business records survive. Removal of a promised Asset can affect current Product compatibility. |

Permanent deletion cancels queued and running source jobs and revokes execution authority before cleanup. Source moves and deletion change Marketplace registration. The provider's physical objects and data remain governed on the external platform.

## Verification expectations

| Area | Expected evidence |
| --- | --- |
| Registration and authority | Source identity stays stable while referenced. Named accountability, branch operation, and administrator configuration have distinct permission checks. |
| Connection | Tests and scan diagnostics protect credentials. Configuration changes invalidate prior connection health and preserve credentials only under the approved identity rules. |
| Scope and domain assignment | Published policy and queued snapshots are reproducible. Domain assignment alone grants no scan inclusion, and exclusion preserves retained Assets. |
| Execution and reconciliation | Competing triggers preserve durable request history and a single execution owner. Only complete eligible scope can mark Assets Missing. Stale and cancelled workers cannot finalize. |
| Lifecycle | Deactivation and connection disablement preserve catalogue Assets. Moves preserve identity, and deletion applies the selected retention outcome without allowing late worker writes. |
