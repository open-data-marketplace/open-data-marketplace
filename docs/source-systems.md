# Source Systems

[Marketplace guide](README.md) → Source Systems

A Source System identifies a platform from which the marketplace receives technical metadata: for example, a MySQL database environment or a Databricks Unity Catalog workspace. Its catalogue record explains what the platform is, which environment it represents and, when assigned, who is accountable for the application.

For **Unity Catalog (REST)** connections to Databricks over HTTPS with token authentication, you can optionally save a **SQL warehouse ID** in the connection settings. The field is available before you enter the workspace host. Enter the ID, not the warehouse HTTP path. Saving it does not enable SQL enrichment or runtime lineage. Those features, and **Unity Catalog Databricks-native** connections, still require a warehouse ID.

Scanning a source brings descriptions of technical objects into [Data Assets](data-assets.md). It discovers metadata rather than copying the underlying business data into the marketplace.

## Responsibilities and access

Administrators manage Source Systems through **Metadata Configuration → Source Systems**, available from their profile menu. Application Domain Owners use **Manage source systems** in their profile menu. Their list includes only sources assigned to their owned Application Domains and descendants. Both management views include connection testing, metadata scans, history and settings. Other signed-in users can understand an asset's source through its [provenance information](data-assets.md#understand-provenance-and-dates).

The **Application owner** is the person accountable for the source application. This assignment is optional and does not itself grant administrator rights. It is separate from a technical asset's Data Owner and a Data Product's owner.

## Find and review a Source System

All four Metadata Configuration tabs (Source Systems, Asset Types, Relationship Types and
Attribute Definitions) use the same full-width source-system hero, header layout and
integrated overlay breadcrumb, following the glossary, data issues and data quality
landing-page pattern. Administration tabs use the same standalone, single-row
underline navigation as Data Asset detail pages, scrolling horizontally on narrow
screens. Search and filters remain in the content panel below the tabs;
source-system creation retains this hero and individual source details keep their
own layout. The shared landing header is titled **Metadata Configuration**, without an
Administration label.

1. As an administrator, open **Metadata Configuration** and select **Source Systems**.
2. Search by the source's recorded information and filter by source type, environment or active status.
3. Sort the listing as useful and use pagination for further records.
4. Select a source to open its details.

Review the source's name, description, type, environment, Application owner when assigned, active status and connection health. Check when it was last successfully scanned before relying on its discovered contents.

| Section                      | What it provides                                                                                                              |
| ---------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| **Overview**                 | Source information, connection health, scan information, summary counts and a starting point for browsing discovered objects. |
| **Catalogs**                 | Unity Catalog roots. Use a row's arrow to browse its contents, or follow its name to the Catalog Asset page.                 |
| **Databases** or **Schemas** | Recorded containers and their contents. Unity Catalog uses Schemas in this view.                                              |
| **Tables**                   | Discovered tables and views, with search and paging.                                                                          |
| **Columns**                  | Recorded column metadata.                                                                                                     |
| **Relationships**            | Persisted technical connections between objects.                                                                              |
| **Scan history**             | Attempts to discover metadata, including outcomes, timing, counters and available diagnostics.                                |
| **Settings**                 | Source properties and safe connection and schedule information. Stored passwords are not returned.                            |

Counts include associated catalogue assets, including Missing and Archived records. They are not a count of objects successfully discovered in the latest scan. **Last updated** refers to the source record itself; **Last scanned** refers to its successful scan history.

Catalogs use the same search, pagination, selected-row and contents layout as
Databases and Schemas. The first catalog on the current results page is selected
automatically unless a bookmarked selection is present on that page. Its contents
are scoped through recorded containment relationships, not matching names.
Catalog and Schema selections retain independent URL state.
Catalog and Schema names open their Asset detail pages, including Schemas listed
inside a selected Catalog. Use the separate row arrow to select a container or
inspect its contents without leaving Source System browsing.

## Register a Source System

Administrators and Application Domain Owners can create a source from their listing. The available source types come from the server's installed connector profiles; only available connectors are offered.

**New source system** opens the standalone `#admin/technical-metadata/source-systems/create` page, preserving the landing-page artwork, breadcrumb position and content width. Its hero is titled **Add new source system**, and the Metadata Configuration navigation tabs are hidden while creating a source. The breadcrumb identifies **New source system** and links back to the listing. Refreshing this address reopens an empty creation form; browser Back and Cancel return to the listing, subject to the existing unsaved-change confirmation.

For an Application Domain Owner, a single eligible Application Domain is assigned automatically. If the owner owns multiple domains or has descendant domains, the form requires a selection from the owned domains and their descendants. Owners cannot remove this association or move sources outside those branches. Administrators retain the optional **No Application Domain** choice. Data Domain remains an independent optional association; NULL always means Enterprise Shared Capability.

Registration is a conditional guided flow, without a numbered stepper or a separate review screen:

1. **Let's start with the basics** starts with the source system type, then Name, Unique code and an optional Environment dropdown (Development, Test, Acceptance or Production; stored as lowercase values). The information button beside Unique code explains its stable identity. **Additional information (optional)** is collapsed initially and holds the independent Data Domain and Application Domain assignments, Application owner and description. Required Application Domain choices for owners are called out beside the disclosure. Collapsing it preserves entered values. A **Good to know** sidebar explains the first decisions and moves below the form on smaller screens.
2. **Connector connection** keeps the selected technology's name and icon beside the connection test, with a contextual hero subtitle and a narrower connector-information and Tips sidebar. Its fields still come from the connector's server-owned profile: for example, Oracle uses a service name, MongoDB has authentication/replica-set controls, DuckDB uses a remote Quack service and token, and Unity Catalog uses REST authentication and protocol choices. Secondary controls, including applicable SSL settings, expand under **Advanced options (optional)**; expanding or collapsing preserves values. Scan and capability-aware lineage settings stay separate. Configure automatic scans and the polling interval, then test the connection.
3. Only catalog-mapping connectors such as **Unity Catalog (REST)** continue to **Unity Catalog mapping**. Add Exact or Glob catalog inclusion/exclusion rules and Data Domain decisions. By default, shared Unity Catalog connections scan only included catalogs assigned to a Data Domain. Use **Catalog Scanning Scope** in connection settings to expand scanning without assigning ownership.

**Next** never creates a record. Database connectors finish with **Create source system** on the connection screen; Unity Catalog finishes on the mapping screen. **Back** preserves all entered values and connection-test results. Changing the source type clears incompatible connection details, credentials, connector options, lineage, schedule overrides and mapping rules, and requires another connection test. Leaving the flow uses the existing unsaved-change confirmation; drafts and credentials are not stored in browser storage.

Connection-screen guidance derives ports and available features from the installed profiles and lineage capability response, not from PostgreSQL assumptions. The sidebar lists only applicable table/column or collection/field metadata, optional view definitions or sampling, and supported lineage. Automatic scanning still requires the scheduler. Help links are omitted where no genuine application help destination exists.

Connector marks are bundled locally, with no runtime vendor-image requests. PostgreSQL, MySQL, MongoDB, Unity Catalog (Databricks), MariaDB and DuckDB use CC0 Simple Icons silhouettes. Oracle and SQL Server / Azure SQL deliberately use a neutral database glyph because no approved vendor asset was available in the selected collection. Their names, defaults, controls and guidance remain connector-specific. Existing-source editing and the Unity Catalog mapping screen retain their established layouts.

The source detail **Settings** tab is a read-only overview of general information and ownership, saved connection details, connector-specific options, automatic scanning, lineage and the published scan policy. Source managers can review the protected configuration and follow **Edit source system** to make changes. Protected connection, scan and lineage settings remain limited to source managers. Passwords and tokens are never displayed; only stored-credential status and version are shown. Missing configurations and failed reads are identified explicitly rather than presented as disabled settings.

Creation submits through the existing source, connection, schedule, lineage and scan-policy APIs, then opens the source detail page. Unity Catalog rules are saved as a draft with catalog review enabled and unresolved catalogs excluded by default. After creation, use **Settings → Edit source system** to discover catalogs, preview rule matches and publish through the existing policy workflow; schema overrides and advanced mapping remain available there. No source or discovery inventory is created while navigating the registration screens. If final configuration fails after the source record is saved, the form identifies that source and lets you retry its configuration without creating a duplicate.

Provide:

| Information            | Business purpose                                                                                                            |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------- |
| **Name**               | A recognisable label for the platform and its purpose.                                                                      |
| **Code**               | A stable identifier, starting with a lowercase letter and containing only lowercase letters, digits or underscores.         |
| **Source system type** | The platform classification used by the connector; determines the remaining registration screens.                           |
| **Description**        | What the platform supports and what metadata consumers should expect.                                                       |
| **Environment**        | The environment represented by this connection. The label is descriptive; it does not independently verify the destination. |
| **Application owner**  | An optional existing user accountable for the application.                                                                  |
| **External URL**       | An optional web link to the platform, editable in the saved source's settings.                                              |
| **Active status**      | Whether the source is enabled for use in the catalogue; new sources start active and can be changed in settings.            |

Complete the connection details with the source administrator: host, port, optional database selection, username, password and applicable security settings. Choose the initial database scope and polling interval. The form supports a selected database or all non-system databases.

Use an account authorised to read the required metadata. Select **Test connection** and review the result. The creation form requires a successful connection test before you can save the source. The application stores connection credentials separately and encrypted; the source's business description must not contain passwords.

Unity Catalog bearer tokens require HTTPS with a trusted server certificate. Anonymous HTTP remains available for development servers. It leaves metadata unencrypted in transit, and the connection form displays a warning. Edit any saved HTTP bearer connection to use HTTPS before testing or scanning it.

A successful connection test checks connectivity, not the completeness or business accuracy of discovered assets. If a later setup step fails after the source record has been created, follow the form's retry information rather than assuming that no source was saved.

Source-type setup choices include only connectors whose Python drivers and required native
libraries can load on the backend host. SQL Server / Azure SQL additionally requires
Microsoft ODBC Driver 18 for SQL Server. A missing driver hides only that connector's
setup choice; other connectors and the options page remain available. Existing source
records and their historical type labels remain readable, but their unavailable connector
cannot be configured or run. Backend logs identify unavailable drivers. After provisioning
a missing driver, restart the API and refresh the options; connection testing is still
required to check credentials, network access and source-specific configuration.

The **Code** must be unique across all source systems, including inactive sources. Registration and editing check availability before enabling **Next** when the code is editable. Choose another code or retry the lookup if it is already used or cannot be checked. An existing source may retain its own code. The API and database also enforce uniqueness when saving, including concurrent requests.

## Provider-neutral quality evidence schema

The PostgreSQL baseline includes these fields for provider-neutral evidence.

- Checks gain `scope_json`, `provider_metadata_json`, `provider_updated_at`,
  `last_seen_at` and `last_observed_evaluation_status`.
- Executions gain `execution_kind`, `provider_status`, `external_url` and
  `provider_metadata_json`. Existing and unclassified executions use `unspecified`;
  future writers may explicitly identify a `reported_run` or an `observation`.
- Results gain `external_result_id`, `provider_outcome`, `data_timestamp`,
  `measured_unit`, `definition_snapshot`, `scope_snapshot_json`,
  `mapping_snapshot_json`, `provider_metadata_json` and `ingestion_run_id`.
  External result IDs are exact-case and unique per Check when present.
- Existing Source System runs gain `external_batch_id`, `quality_metrics_json`,
  `diagnostics_json` and nullable `inventory_complete`. Batch IDs are exact-case
  and unique per Source System/job kind when present. Quality metrics permit only
  non-negative integer counters: `checks_seen`, `checks_created`, `checks_updated`,
  `results_received`, `results_created`, `results_duplicate`, `results_skipped`
  and `mapping_failures`. Omitted counters mean unmeasured, not zero.

All new evidence fields are optional except the compatibility-defaulted execution
kind. Existing outcomes, provider defaults, timestamps, ownership and scoring stay
unchanged. Future generic API contracts must explicitly define producer identity;
this schema-only migration does not change the current API's legacy Soda defaults.

The physical Asset remains authoritative through the Check's existing `asset_id`.
No dataset-mapping registry or ingestion-batch table is introduced. Results may
reference the shared Source System run that collected them; deleting that run
clears this optional reference without deleting the result or its provenance
snapshot. This collection identity remains distinct from the quality Execution.
Future writers must provide bounded, versioned metadata and distinguish actual
evaluation-time definitions from import-time snapshots; these fields do not
authorize storing raw provider responses or sensitive failed-row samples.

Upgrade preserves existing data. Downgrade refuses to discard populated new
evidence fields or explicitly classified executions; it is supported only when
those additions contain no retained evidence. Do not remove evidence merely to
force a downgrade.

## Soda Data Cloud configuration

The Soda-only **Catalog mapping** tab shows both the draft preview and saved mapping
results: datasource, target connection, target catalog and status. Saved results are
loaded from Marketplace without contacting Soda and link to current catalog Assets.
API responses
expose the Marketplace name as `catalog_name`, independently of Soda's name and
display label. UUIDs remain available on hover.
**Mapped** is derived from current Asset eligibility and the saved physical path.
**Ambiguous**, **Excluded** and **Not mapped** explain why a source was not linked.
**Not validated** means the selection has no verified relationship yet.
Catalog mapping validates the catalog relationship only, not its Table, View or
Column matches. Use **Preview import** to inspect dataset-level match decisions.

Choose **Soda Data Cloud** in the source type selector to configure a Soda connection
using the same registration and editing screens as other Source Systems. Enter
`cloud.soda.io` as the hostname (without `https://` or a trailing slash), port `443`,
and the **API Key ID** and **API Key Secret** in their separate fields. Generate this
pair in Soda Cloud under **Profile > API Keys**, including when signing in through SSO.
Marketplace combines the fields for Basic authentication; do not enter a combined
pair, Base64 value, browser session token or `Basic` prefix in either field.
The connection test reads one page from `/api/v1/checks` over verified HTTPS.
Invalid credentials and insufficient permissions are reported explicitly.

The API Key ID uses the existing connection username field. The secret is encrypted
in the existing Source System connection record and is never returned to the browser.
The ID is prefilled when editing; leave the secret blank to retain its saved value.
Previously saved combined or pre-encoded credentials continue to work. Their edit
screen allows leaving both fields blank to retain them, or replacing both fields together.
As with other connectors, a new or changed connection must test successfully before
the form saves it. Marketplace then tests the stored connection to record its health.
Connection setup does not load or validate catalog mappings.

This adapter does not discover physical Assets or create mapping rules, lineage
settings or scan policies. Its overview reuses the shared scan dashboard,
with retained quality-check counts, new checks per completed scan, completed-scan
success counts and durations. The bar chart shows newly created quality checks;
the quality collection summary reports committed results, duplicates and exclusions
over the selected period. These are ingestion statistics, not quality scores or
passing-check counts. Missing measurements remain unavailable, not zero.
The **Settings** tab retains the saved connection configuration.
Administrators can use **Scan quality** or configure **Automatic scanning** to
import matched quality evidence.
the **Scan history** tab uses the shared Source System run history and quality counters.

### Catalog mapping configuration and validation

Use **Preview import** or **Reconcile checks** in the **Saved Soda mappings** table
on the Catalog mapping tab. These actions are available only for mapped datasources
on enabled connections and are hidden while reviewing or editing a draft.

Use **Break mapping** on a saved, mapped datasource to stop future imports and
permanently remove that datasource's imported Soda checks and results for the
mapped catalog. The confirmation does not affect the catalog Assets, other
datasources (including those mapped to the same catalog), or checks from other
providers. Data Issues and their history remain; links to deleted observations
are removed. Current asset quality is recalculated from the remaining checks.
Unchecking a saved mapped datasource or catalog shows the same consequences,
but stages the removal until **Save catalog mapping** succeeds. Unchecking a
datasource with no saved mapping requires no confirmation. Canceling the warning
or discarding the draft leaves the evidence unchanged. Saving after removing the
last target connection and clearing its datasource selections also removes the
quality evidence for those mappings.

After saving the connection, open the Soda Source System's **Catalog mapping** tab.
Use **Add connection** to choose an active Unity Catalog Source System with an
enabled connection. **Configure catalogs** opens a searchable, paged picker for
that connection's imported, scan-eligible Catalog Assets. A connection alone does
not include any catalog. **Apply selection** changes the page draft only; new
catalogs are not added automatically. A physical catalog name may be selected
once per Soda configuration. Names are decoded from catalog locator segments and
compared with Unicode `strip().casefold()`; display labels do not establish identity.
To switch a name to another connection, unselect it in the first connection.

Click **Load Soda datasources**, select the sources, and use **Test mapping** to
preview the complete draft. **Save catalog mapping** verifies it again and stores
the selection atomically, without changing credentials or the last connection test.
The editor requires at least one catalog and one Soda datasource to save. The API reads and
saves the full configuration at `/source-systems/{id}/soda/catalog-mapping`; the
`/test` subresource previews it without saving. A revision prevents one editor
from silently overwriting another's save.

The existing connection options JSON stores selected Source System and Catalog
Asset IDs, their verified locators, the datasource UUIDs, and sparse resolved
relationships. A catalog that moves, is renamed at the provider, or becomes
ineligible must be removed or reselected; a same-named Asset is not substituted.
Short datasource names and unmapped outcome codes allow local display without
a provider call. No database migration or bulk rewrite is needed. Retired
single-target mappings are treated as unconfigured. Select and save catalogs in
the editor before scanning again. Saved credentials and Business Rule translation
settings are unaffected.

The datasource label `bnkfrtdl-dev` and its name `bnkfrtdldev` come from Soda's
`/api/v1/datasources` metadata, not Unity Catalog. Marketplace stores the datasource
UUID so a display label is not its identity.

Datasource and dataset identity reads overlap using two bounded workers; database
access stays on the request thread. The mapper considers the union of explicitly
selected catalogs. It looks up the physical catalog segment in the Soda dataset
path, then verifies exact case and spelling against the selected Asset's locator.
When the provider path includes a `unity_catalog://` Source System discriminator,
it must match the selected connection. Incomplete paths or multiple roots are
ambiguous, and exact paths outside the selection are **Not mapped**. There is no alias,
display-name, fuzzy, unselected-Asset or first-match fallback. Two datasources can
legitimately resolve to the same selected catalog.

Save independently repeats catalog validation and overwrites any client-supplied
catalog IDs with server-resolved IDs. Provider failures block saving and leave the
previous configuration unchanged; they are not treated as an unmapped result.
Each metadata endpoint is limited to 100 pages of 100 rows with a 60-second
elapsed-time budget, and failures never return partial success. No matches may
still be saved, with those datasource UUIDs retained but excluded from future
scans. Remove saved Soda mappings before deleting a referenced target.

Soda quality scans process only datasources whose saved catalog relationship
remains valid and eligible, then resolve individual datasets against current
physical Assets at scan time. Unmapped and unvalidated datasources are excluded.
Replacing credentials invalidates the catalog relationships until configuration
is validated and saved again.

Configuration and validation do not collect quality evidence. A quality scan
imports accepted checks and evaluations; no dataset-to-Asset mapping registry
or unmatched provider catalogue is persisted.

### Soda evidence in the Data Quality tab

The Asset Data Quality tab can now read live Soda evidence for mapped assets via
`GET /data-quality/assets/{asset_id}/soda-evidence`. The response groups each
mapped dataset with its current Soda checks, published contract revisions
(`contents` YAML and timestamps), and recent scans (state, type, reference and
cloud URL). The endpoint is administrator-only because it reuses stored Soda API
credentials and returns provider payloads directly for that mapped scope.

### Soda quality scans

An administrator starts a scan with **Scan quality**, using the existing
`POST /source-systems/{id}/sync` endpoint without a discovery-scope override.
It queues a `quality` job in `source_system_sync_run`; the existing worker lease,
cancellation, progress stream and history endpoints remain authoritative.
No physical scan policy is created.

Use **Automatic scanning** in the Soda connection setup to enable scheduled
imports and set the polling interval. The existing Source System schedule and
scheduler enqueue the same quality job. A due run skips an inactive or disabled
source and skips a source with no eligible saved catalog mapping. The schedule
controls when Marketplace imports the latest evaluations. Soda controls when
the underlying checks run.

The scanner reads complete, bounded Soda datasource, dataset and check inventories.
Unselected and unmapped datasources are discarded in memory. Dataset IDs connect
checks to exact qualified paths under the saved catalog in the target Source System.
Only one eligible Table/View match is accepted. An explicit Column additionally
requires an exact eligible Column match; a missing Column never falls back to its
Table. Ambiguous, cross-dataset and unsupported scopes are excluded before check
or result persistence.

Mapped definitions are created or refreshed even when no supported evaluation is
available. Latest evaluations require an external result ID, a recognized
pass/warn/fail/error status and an offset-qualified `lastCheckRunTime`.
`lastCheckResultValue.dataTimestamp` is retained separately as the measured data's
time, never substituted for execution time. Creation time and collection time are
not evaluation-time fallbacks. This is latest-snapshot collection, not historical
Soda result backfill.

The provider instance is the stable `source-system:{id}` namespace. External
result identity is unique per Marketplace Check. Unchanged evaluations are skipped
across retries and changing scan batches; newly mapped Assets can receive an older
latest evaluation because there is no global timestamp watermark.
Executions are explicitly classified as `observation`, not invented Soda runs.
Zero accepted evaluations create no empty Data Quality Execution.

Bounded transactions recheck current configuration and Asset eligibility, then
commit checks, results, shared assessments and run counters together. Provider
failure before application writes leaves existing evidence unchanged. Later failure
retains only committed batches and their counters. The scanner never creates or
modifies physical Assets, changes existing Check severity/weight/status, creates
Data Issues or Business Rule mappings, or deprecates checks absent from a snapshot.
Existing scoring and freshness rules are reused without Soda-specific policies.

Shared quality counters cover checks seen/created/refreshed, evaluations received,
created/duplicate/excluded and mapping failures. Exclusion diagnostics retain only
aggregate reason counts, not rejected names, IDs or payloads. Accepted provenance
includes the definition, physical scope and mapping; provider diagnostics are
restricted to allowlisted aggregate counts, excluding failed-row samples and
personal/governance information. Removing a mapping excludes future imports without
erasing previously accepted history.

Operational logs emit `scan.quality_mapping_unresolved` at **WARNING** for received
checks whose selected catalog or physical scope cannot be resolved, unsupported
scopes, and matches that become unavailable before application. Warnings retain
scan/source correlation, the target Source System, provider check/dataset IDs and
bounded `catalog_name`, `database_name`, `table_name` and `column_name` identifiers
when available. For Unity Catalog, `database_name` denotes the schema. Exact lookup
failures also include the expected qualified name and match counts. Intentionally
unselected datasources do not generate warnings. Definitions, result payloads,
failed-row samples and credentials are never included; rejected evidence remains
excluded from persistence.

## Edit a Source System

Use the listing's edit action or **Settings → Edit source system**. Both open the standalone `#admin/technical-metadata/source-systems/{id}/edit` address, which can be refreshed or bookmarked. An **Edit [source name]** banner shares the form's content alignment; administration and source-detail tabs are hidden while editing.

Supported connectors use the same guided layout as registration: **Review the basics**, **Connector connection**, and, for Unity Catalog, the existing **Resolve catalog scope** mapping worklist. Saved general information, connection options, usernames, schedule, lineage and mapping configuration are loaded. Existing field locks remain: identity fields cannot change while assets reference the source, and initialized Unity Catalog sources retain their read-only general assignments. Historical environment values are preserved.

Passwords and tokens are write-only. A **Stored credential configured** placeholder indicates that a saved secret will be reused; the actual secret is never returned to the browser. Leave the field empty to retain it, or enter a replacement. Unchanged saved connections do not need another test just to navigate or save descriptive changes. Changed connection settings require a successful test.

Database connectors finish with **Save changes**. For Unity Catalog, **Next** on an unchanged connection opens mapping without rewriting the setup. Changed settings use **Save changes & continue**, explicitly saving before catalog discovery. Saving setup cancels queued and running jobs and revokes their write leases atomically with the configuration update: invalid settings leave existing jobs unchanged. Already committed assets and history are retained. **Back to connection** restores the saved settings; **Back** then returns to general information.

The Unity Catalog mapping screen fetches catalog-name pages using the saved REST connection. **Discover catalogs** refreshes the list or retries a failed request. It does not wait for the worker or traverse schemas, tables, views or columns, and creates no Assets. The mapping list shows catalogs only; a later metadata scan collects eligible child metadata. Failed pages preserve the previous inventory and allow a retry. A concurrent setup change rejects obsolete discovery results. Rule validation and publication safeguards remain required before a draft policy becomes active.

For process startup, queued-work diagnosis and scheduler behaviour, see the [Operations Runbook](operations-runbook.md#operate-metadata-discovery).

## Test connectivity and scan metadata

On a saved source, **Test connection** checks the configured connection and updates its recorded health. It does not discover assets.

Connection health distinguishes **Not configured**, **Not tested**, **Connected** and **Connection failed**. It reflects the most recent explicit test. Configuration or password changes invalidate the previous result, and a past successful test does not guarantee current availability.

To discover metadata:

1. Check that the source is active, its connection is enabled and credentials are configured.
2. Select **Scan metadata**.
3. Review the queued or running state, then check **Scan history** for the completed result.
4. Browse the discovered databases or schemas, tables and columns.

A scan is queued for a background worker that the API starts and supervises automatically by default. Clicking **Scan metadata** needs no separate worker startup step; available work is picked up on the next worker poll (two seconds by default). Queueing successfully does not mean discovery has finished. Only one queued or running scan is accepted for a source at a time. Deployments with an externally managed metadata worker can set `SYNC_WORKER_AUTOSTART=false`. If work remains queued, ask the application operator to check worker availability and the queue.

Continuous scan workers also run scheduling in an independent background thread, so normal API startup needs no separate scheduler command. Scheduled scans still require a saved enabled schedule; registering a Source System does not enable one. `SYNC_SCHEDULER_POLL_SECONDS` controls scheduling independently of scan polling, including during long scans. An optional standalone scheduler remains available for external deployments and bounded `--once` ticks. Administrators can configure interval or calendar-based schedules through the secured administration interfaces; the existing source Settings page displays the saved schedule but does not offer a general schedule editor.

## Understand scan results

Scan history records attempts and their outcomes. Distinguish successful completion from failure, partial results or a scan that is still queued or running. Review available diagnostics and counters before interpreting a source as fully refreshed.

A qualifying complete scan can identify objects that are no longer reported within its recorded scope and mark them **Missing**. A failed, incomplete or warning-bearing scan does not mark unseen objects Missing. Missing detection also depends on the connector's supported reconciliation behavior.

A scan may update existing objects, discover new ones and record relationships. It preserves curated descriptions, explicit ownership and unrelated manual relationships. Repeated scans use source identity to match objects; a renamed object can appear as a new identity rather than a renamed catalogue record.

Discovered content depends on the connector. MySQL discovery includes database, table, view and column metadata. Do not infer that every source supports the same object types or automatically supplies [Technical Lineage](technical-lineage.md). A source relationship list represents what is recorded, rather than proof of complete platform coverage.

### Technical discovery inventory and publication evidence

Regular metadata syncs persist lightweight `DiscoveredContainer` inventory for
catalogs, databases, schemas, tables, views and columns. Namespace-only setup or
discovery jobs still create namespace inventory only. Policy rules, mapping
grants, review counts and `Asset.discovery_container_id` remain namespace-based.

Successfully imported tables/views and columns receive `imported_asset_id`
directly from Asset reconciliation in the same fenced transaction. Technical
inventory uses the reconciled Asset's effective external identity, falling back
to its qualified name; namespace inventory retains its qualified-name identity.
Stable provider IDs retain the inventory row through supported renames/moves.
Name-only remove/add and provider generation rules remain the connector's
decision, never a guess based on column position or similar names.
Tables/views reference observed namespace inventory where available; columns
reference their actually reconciled table/view inventory from the same run.
Technical details such as datatypes, nullability and keys remain on Assets/EAV,
not duplicated in inventory.

Inventory proves a **positive observation/import**, not complete enumeration.
`DiscoveryEnumeration` in the owning run separately records which requested
populations completed. Table/view `enumeration_complete` requires a positive
import in that metadata run, requested columns, policy eligibility and complete
applicable column coverage. A specific failed table population overrides a
broader complete population. Legacy adapters without scoped enumerations record
their actual complete, warning-free terminal result against observed requested
roots and pinned requested types; retained catalogue rows never generate proof.
Column inventory is leaf evidence: its completeness flag remains false because
it does not enumerate a child population.

Publication checks both the table/view receipt and its terminal,
column-inclusive metadata run's enumeration evidence. Incomplete, unavailable,
failed or excluded populations cannot certify a full schema; healthy complete
siblings in a partial run can. Unseen columns survive incomplete discovery.
Positive observations reset prior completeness before finalization; failed or
cancelled runs cannot promote it. Not-requested scopes retain unrelated evidence.
An unverified Unity Catalog listing does not revoke the last complete column
receipt for an unseen table or view. Publication can still use that stored
receipt and does not query Unity Catalog. A new observation with incomplete
column discovery still cannot certify a full schema.
Confirmed missing Assets retain inventory with a missing diagnostic and cleared
completeness; reappearance updates the real identity's observation and clears the
diagnostic. Policy-held/excluded observations never manufacture imported IDs.

This is **mutable current inventory**, not an immutable per-run schema ledger.
Positive rescans update the row's run and last-seen association while preserving
first-seen identity; old missing rows may remain until source deletion. Source
deletion clears the hierarchy with the existing catalogue cleanup. Earlier
namespace-only inventory is not backfilled: a future regular metadata scan is
required to establish technical receipts. Published schema snapshots and hashes
are untouched. Automatic post-scan Data Product compatibility assessment remains
outside this workflow.

## Maintain source information

Open **Settings → Edit source system** to update the source's descriptive properties, optional Application owner and active state. Once assets reference the source, its Code and Source type cannot be changed.

The **Settings** summary shows whether credentials are configured. Open **Edit source system** to update the Soda connection or its **Automatic scanning** settings. Marketplace keeps stored passwords hidden.

Deactivation preserves discovered catalogue records and prevents new Assets. The existing
`DELETE /source-systems/{id}` endpoint retains this behavior.

Administrators can choose **Delete** from the source overview's three-dot menu and confirm
permanent removal in the HTML dialog. **Retain all data assets** is selected by default.
With this option selected, Assets keep their IDs, metadata, history, lifecycle status,
quality records, lineage and catalogue links. They become manually maintained Assets
without a Source association. Their current effective Data Domain becomes an explicit
assignment, and source-owned scan exclusions and policy references are released.
Discovery inventory links are cleared before the retained Assets are detached.
Source configuration, credentials, schedules and scan history are still removed, as
are provider observation receipts belonging to the deleted Source and Issue subjects
that refer directly to that Source. Data Flow edges and other Sources' evidence remain.

The dialog sends `DELETE /source-systems/{id}/permanent?retain_assets=true` when
retaining Assets, or `retain_assets=false` when removing them. Omitting the parameter
keeps the existing API behavior of deleting Assets. The endpoint returns
204 on success, 403 for non-Administrators, and 404 for a missing source. If another
source operation holds the execution lock, deletion waits up to 10 seconds for it
to finish before returning a retryable 409. Relationships changing during deletion
can also result in a 409. Deletion cancels queued and running source jobs and revokes their
write leases. Workers stop that source's work at the next cancellation check; an
already in-flight provider request may finish or time out, but cannot commit
after deletion. Workers remain available for other sources.

Clearing **Retain all data assets** removes every associated Asset (including archived, missing and
scan-excluded records), incoming/outgoing lineage and provider observations, physical
attributes, product memberships, logical entity/attribute mappings, Business Term
mappings, direct tag/classification assignments, AI mapping proposals and analyses,
and Asset quality checks, results and assessments. Issue subjects and recurring-quality
relationships are removed; submitted Issue evidence remains with its optional result
reference cleared. Data Products, Logical Data Models, Business Terms, Tags,
Classifications, Data Issues and Business Rules remain. Source connections, schedules,
scan runs, published policies, discovered containers and delegated scope reservations
are removed after breaking their cyclic references. Immutable publication snapshots,
Issue timelines, audit receipts and retained comment history remain historical evidence;
they do not constitute live Asset memberships.
If a removed Asset was a promised output of a currently Published Data Product,
Marketplace records a breaking compatibility finding against that release. It does
not change the Product lifecycle or release. Retained Assets and links outside the
published interface do not trigger this finding.

The source execution lock and row lock fence the entire operation. Cleanup uses one
transaction and bounded audited batches, rolling back every change on failure. The source
row lock waits for any current metadata write transaction to finish. All queued and running
jobs are cancelled and their worker leases revoked before catalogue cleanup. A worker
already reading remote metadata unwinds at its next safe boundary; its revoked lease
prevents further metadata, lineage or reconciliation writes. Background polling handles
removed jobs without terminating the worker. Migration
`0128_source_deletion` adds the private `is_deleting` context used by database guards.
Only the Administrator deletion workflow sets it inside the locked transaction, and
it disappears with the source or is rolled back. It is absent from writable API schemas.
Ordinary published-membership, published-policy and reservation deletion guards remain
in force outside that source's permanent removal.

The PostgreSQL baseline indexes the foreign-key lookups that unlink imported
Assets and check references when removing discovery inventory.

## Use discovered metadata responsibly

Consumers can inspect [Data Assets](data-assets.md) to understand the objects discovered from a source. Curated [Data Products](data-products.md) group selected assets with business meaning, and [Data Use Contracts](data-use-contracts.md) record approval for a particular use. Source connectivity and successful discovery do not replace those governance decisions.

Return to the [Marketplace guide](README.md), or consult the [domain glossary](../GLOSSARY.md) for detailed source and synchronization definitions.

## Data-domain association

Source systems optionally reference an existing Data domain through `data_domain_id`.
`NULL` explicitly means **Enterprise Shared Capability — Shared across data domains**;
a positive ID means **Domain-specific — Associated with [Data Domain Name]**.
This association does not change authorization, ownership, connections or Asset provenance.

Create requests may omit `data_domain_id` to choose enterprise sharing. PATCH requests
preserve the association when the field is omitted and explicitly choose enterprise
sharing with `{"data_domain_id": null}`. Unknown, non-positive or non-integer IDs are rejected.
GET `/source-systems` accepts `data_domain_id=<id>` or `data_domain_id=null` to filter
before counting and pagination; omission includes both configurations. Responses include
the ID and resolved `data_domain_name`. Administrators use the Data Domain selector in
the existing create/edit form; the overview offers the same domain and enterprise filters.
Referenced Data domains cannot be deleted until source systems are explicitly reassigned
or switched to Enterprise Shared Capability, avoiding accidental widening of scope.

## Application-domain association

`application_domain_id` independently associates a Source system with an existing
Application Domain. `NULL` explicitly displays **No Application Domain**. Both this
field and `data_domain_id` may be populated, or either may be left null.
For administrators, create omission defaults to null and explicit PATCH null removes
the association. Owners receive the automatic or required domain choice described
above and cannot clear it. PATCH omission preserves the association for both roles. Unknown, non-positive or non-integer IDs are rejected.
GET `/source-systems` accepts `application_domain_id=<id>` or
`application_domain_id=null`, independently or together with the Data Domain filter.
Read responses include the resolved `application_domain_name`. The create/edit
form offers the Application Domain selector and the detail page links to the domain.
A referenced Application Domain cannot be deleted until its Source systems are
explicitly reassigned or cleared by an administrator. Application Domain ownership
grants Source System management in the owned branch without granting platform
administration. Data Custodian Asset and Custom lineage writes follow this
canonical association and inherited Application Domain custody; legacy lineage-scope
rows do not independently grant write access.

GET `/source-systems/management-options` returns current eligible Application Domains,
creation permission and whether **No Application Domain** is allowed. The management
overview requests `managed=true` so owner-branch filtering applies before counting and
pagination. Ordinary catalogue reads remain unchanged. Ownership and hierarchy changes
are read on each operation rather than cached as source-management grants.

## Unity Catalog resolution worklist

The setup mapping step shows catalogs only. Catalog discovery fetches names without
creating Assets. Only the Unity Catalog mapping step displays a compact **Fetching
catalogs...** dialog during its existing REST discovery request. Success closes it
only after the complete catalog snapshot and local working copy are ready,
including an empty catalog result, without leaving a successful
discovery job banner on the mapping page. An API error or a 30-second
client-side waiting limit offers **Close** and **Retry fetching**; the page continues
to show interrupted discovery after dismissal. Closing a failed, partial or timed-out
fetch hides the entire catalog-resolution workspace while keeping the retry notice
visible and focused. The workspace stays mounted to preserve local work and remains
hidden through retries until complete discovery and snapshot preparation succeed.
Retry uses the same connection and
preserves staged rules, form values and available catalog selections. The
dialog also distinguishes partial discovery from a complete result. Back to
connection and forward again reuse the mounted workspace without rediscovery
when the connection is unchanged. Changed connections and explicit refresh
retrieve inventory while retaining staged rules.
The waiting limit abandons the browser request, not the backend operation: connector timeouts
and REST contracts are unchanged. Obsolete responses cannot replace a newer retry.

The default **Needs review** category contains unresolved catalogs;
**Included**, **Excluded**, **Conflicts** and **All** are read-only overviews: they
have no checkboxes, bulk actions or rule editor. Only **Needs review** offers
page-scoped catalog selection and Include/Exclude actions. Both actions prefill
one named Exact rule; only **Stage rule** applies it to the working copy. Exclusions
have no Data Domain assignment. Suggested names use Include/Exclude and the selected
catalog names, stay within 255 characters, and gain a numeric suffix when a name
already exists (ignoring case and surrounding whitespace). Names remain editable.
**Stage rule** shows validation failures in red immediately above the button,
including missing names, missing catalog names/expressions and duplicate rule names.
Editing a rule can retain its current name.
Manual Exact input accepts comma-separated
literal names and rejects duplicate or empty entries. Use **Rules** to edit or
remove an existing mapping. Editing a multi-catalog Exact rule displays the complete
comma-separated selection and preserves each separate catalog name when staging changes.
Global progress includes every inventoried catalog,
regardless of search or the current page.

Unity Catalog rule editors offer **Exact** and **Glob** matching only, including
registration and advanced source rules. Opening a source working copy stages
removal of existing Regex mappings and their linked assignments; **Publish**
applies that removal through the ordinary publication checks. They are never
reinterpreted as Glob expressions. Existing unfinished Regex editor input is discarded.
Other connector types retain their existing matcher support.

The workspace loads one complete catalog-only snapshot. Switching categories,
searching and pagination use Vue state without further requests. **Stage rule**,
bulk actions, removal, conversion and Undo change only the local working copy.
Simple Exact/Glob outcomes update provisionally; complex patterns, legacy rules
and delegated outcomes retain their last validated decisions with an explicit
warning where the browser cannot determine the result. **Validate staged rules**
evaluates the complete candidate on the server without saving it.

**Publish** saves the entire candidate in one revision-guarded, retryable draft
transaction, obtains the authoritative validation token and publishes without an
additional policy-review screen. Successful publication returns to the Source
System overview, where **Scan metadata** can be started manually; publication
never starts a scan. The **Publishing…** state remains visible throughout draft saving
and validation. The editor stays open until the API confirms success.
Catalog-rule validation uses the stored rules and catalog inventory, not requests to
Unity Catalog or retained Assets. Publication does not read or update Assets and does
not perform an Asset ownership-handover review. Asset impact counts are returned as
`null` (not assessed), not zero. Existing Asset assignments and scan eligibility
remain unchanged until the next metadata scan applies the published rules in bounded,
recoverable windows. Previously imported excluded Assets retain their metadata,
lifecycle, Data Domain assignments, assignment provenance and semantic timestamps
rather than becoming missing. Scope reconciliation changes only their scan eligibility
and Filter Group exclusion evidence; unobserved Assets do not receive a new last-seen timestamp.
Operational discovery records retain the scan's exclusion explanation and pinned
Filter Group, filter-policy and rule provenance without importing excluded Assets.
Subsequent observed reinclusion clears obsolete exclusion evidence.
Filter Group saves remain independent of scan ownership. A running metadata scan
whose pinned Filter Group revisions change stops at its next safe transaction
boundary with `filter_configuration_changed`; its current transaction rolls back.
Start a new scan to use the saved configuration. Removing a filter never expands
the scope of an already-running scan.
Excluded Assets remain readable through authorized direct Asset references while
normal catalogue discovery and new-selection results omit them. Complete catalog
discovery may still prove that a previously included catalog disappeared; that
absence is reconciled even when no catalogs remain in the current inventory.
Failures remain visible on the mapping screen for correction
or retry. Changed rules, inventory or Filter Groups invalidate
a stale publication token. Refresh discovery preserves local rules; concurrent
shared-policy changes require explicit reconciliation or reload, never silent overwrite.

An Include rule requires an explicit permitted Data Domain, Enterprise shared or
Unassigned. An empty selector is not an assignment. Scope and domain rules share a
logical key and are saved, edited, removed and undone atomically. Exact selections
are one logical rule with multiple names; patterns also apply to future matching
catalogs. Backend validation supplies authoritative catalog decisions.
In Unity Catalog catalog-review policies, distinct enabled rules must not overlap,
regardless of action, Data Domain, match type or order. Include/Exclude and
Exclude/Exclude overlaps also block publication. Conflicting catalogs are unresolved and do not count
toward coverage. Potential future intersections also block review/publication
without requiring present catalog matches. A single zero-match Glob is valid
and remains applicable to future catalogs. Unverifiable intersections block
with explicit diagnostics; the server always revalidates before saving and
publication. Unresolved catalogs alone do not prevent publication.
Other connectors retain their existing precedence behavior.

New Unity Catalog policies use `catalog_review_enabled=true` and default exclusion.
By default, shared Unity Catalog connections require both a published catalog Include and a
specific Data Domain assignment before a catalog can import Assets or become a lineage
endpoint. Legacy defaults and child rules cannot admit a catalog.
In connection settings, **Catalog Scanning Scope → Scan all catalogs and assets** scans
all accessible catalogs without requiring a mapping. Unmapped Assets are Unassigned;
published mapping rules still set ownership and explicit exclusions and Filter Group
filters still apply. A connection assigned directly to a Data Domain already scans all
accessible catalogs under that Domain, even if the setting is unchecked.
This execution safety rule does not authorize publishing overlapping mapping rules.
With the override off on a shared connection, no rules or Exclude-only rules mean zero eligible catalogs. Draft rules never
grant execution scope, and no Include-all migration is performed. An empty working copy
without existing rules or delegated mappings automatically stages catalog review:
unmatched catalogs start in **Needs review** with zero coverage in the default scope, without writing or
publishing any policy. Nonempty legacy drafts require explicit conversion and
review of its effects before publishing. Unlinked legacy catalog, database and
schema rules remain available through **Manage legacy advanced rules**; conversion
preserves their assignment decisions but cannot use child Includes to bypass catalog
admission. MySQL keeps its existing mapping experience.

Catalog-name discovery remains available regardless of scan eligibility and never
retrieves schemas/tables/columns. Manual, scheduled, retried and resumed asset scans
use their job's immutable published policy ID and pinned Filter Group snapshot.
Both legacy and staged Unity traversal enforce the evaluator before schema requests
and before creating catalog-worker work. Explicit requested catalog lists only narrow
the configured scope. Lineage queries and persisted relationships require eligible
endpoints on both ends; dependencies never expand the scan scope.

A complete scan with zero eligible catalogs succeeds as a no-op, recording
**No catalogs are eligible for asset scanning** and guidance to publish an Include
rule. It does not import, update, delete or mark retained Assets Missing. Job
`scope_json.catalog_scope` records the published version, enabled rule counts,
discovered/eligible/excluded/unmatched/conflict counts and selected catalog names.
Structured `scan.scope_resolved` logs omit catalog lists and credentials.
Previously imported Assets, history and relationships remain retained when scope
is removed. Catalog inventory coverage is not asset-scan coverage.

This is an intentional rollout change for existing Unity Catalog connections:
operators should inspect their active policy's enabled catalog Include rules before
scheduling scans. The optional `seed_unity_domain_policy.py` demo configuration already
publishes explicit Includes; provider-only demo seeds do not grant Marketplace scope.

The authorized worklist endpoints below share the existing policy evaluator and
source-management permissions:

- `GET /source-systems/{id}/scan-policies/{policy_id}/catalog-review`:
  category/search/pagination plus full-inventory counts and permitted domain choices.
- `GET .../catalog-review/snapshot`: complete catalog inventory, decisions, rules
  and permitted domain choices; child namespaces and technical Assets are not loaded.
- `POST .../catalog-review/snapshot`: read-only evaluation of a complete candidate,
  using a revision-guarded `restore` operation containing the proposed policy.
- `POST .../catalog-review/preview`: evaluate a proposed logical operation without writes.
- `POST .../catalog-review`: atomically save, delete, convert or restore a prior draft.

All write/validation operations require the current draft revision. Local Undo
does not make a request; the complete review batch rejects concurrent changes;
failed saves preserve the prior rule set. Draft changes never replace the active
policy. The existing impact review and publication endpoints validate freshness and
publish immutable versions; queued scans pin their policy and delegation snapshots.
Migration `0131_catalog_review` adds a conservative false-default flag and nullable
logical rule keys. Downgrade refuses to discard worklist-enabled policy history.

## Durable catalog configuration sessions

Shared logical rules remain part of the editable Scan Policy. The catalog workspace
stages Create, Edit, Delete, bulk operations and Undo in memory until review.
Publication is a separate confirmation. Unchanged rule targets retain physical rule IDs;
logical keys remain stable when their editor changes a name, expression or assignment.
Reopening setup selects the latest existing editable draft. **Resume saved catalog
work** opens that draft directly rather than creating an empty replacement.

New unfinished input is local, with no background autosave. Navigation and browser
reload warn about unsaved work; unfinished rule text must be staged or explicitly
discarded before review. Existing private editor buffers are restored once for
compatibility, but they are never executable and never alter published scan settings.
Closing or reloading after discarding local work does not retain those local edits.

GET/PUT `/source-systems/{id}/scan-policies/{policy_id}/catalog-editor` read or update
only the signed-in user's buffer. PUT requires its current revision and the policy
revision on which the text was based; null content explicitly discards the buffer.
Catalog mutation requests carry a request UUID. An omitted UUID uses the canonical
payload hash as a retry key. `source_catalog_mutation_receipt` commits with both rule
sets and any editor clear. Same-request replays return the original response; a reused
UUID with different content is rejected. A lost batch response preserves the same
request and locks further local edits until retry or explicit reload. Catalog
publication also records a receipt bound to the reviewed token and publish/scan
action, so retrying the same confirmation cannot publish or enqueue twice.
The source row lock serializes concurrent rule commits and publication.

Private editor buffers and operational retry receipts do not produce governance audit
changes on every keystroke. The resulting shared Scan Policy and rule mutations retain
the existing audit attribution. Both operational tables cascade with an explicitly
deleted draft or source; published policy history remains protected. Migration
`0132_catalog_sessions` adds these tables without altering existing policy behavior;
downgrade refuses to discard nonempty operational tables.

### Catalog conflict prevention and future-name limits

All source-policy replacement, logical-rule, bulk, Undo and publication paths validate
catalog assignments. Delegated group-policy writes also validate their own catalog
assignments after existing scope/domain grant checks. Commit validation runs under the
same source lock as persistence. Structured `catalog_rule_conflict` errors identify the
authorized source/group rules and permitted catalog examples. They never enumerate
another group's private rule settings or infer assets from patterns.

Unity Catalog exclusions, including duplicate/overlapping exclusions, are explicit
negative decisions and override all Include matches. Compatible unlinked same-domain
overlaps are explained as nonblocking notices. New logical Include exact/pattern combinations with different
assignments are rejected; existing unlinked advanced exact overrides retain their
runtime precedence. A mandatory exclusion covering an overlap is reported as shadowed,
not as competing effective domains. Excluded catalogs are omitted from conflict
examples. Existing conflicting configuration is retained: valid work elsewhere can
save, but publication requires correction. Runtime evaluation still holds newly
encountered legacy conflicts out of import.

Future analysis is case-sensitive and considers full names up to 255 characters:

- Exact names are tested with the actual matcher, including accepted safe regexes.
- Literal/`*`/`?` glob intersections are analyzed without expanding wildcard strings.
- Literal regexes, anchors, dot and dot-star forms are analyzed conservatively.
- Glob character classes and other accepted regex forms can produce an actionable
  **disjointness cannot be established** result for incompatible assignments. A finite
  discovered inventory is never used to certify that such patterns cannot overlap.
- Analysis is bounded to 4,096 product states per pair and 10,000 incompatible pairs.
  Exceeding a bound blocks certification; provably narrowing corrections remain
  possible. Complex exclusion unions may require narrower patterns or exact rules.

Previews expose compatibility issues separately from current-container counts, so an
unseen possible overlap is not presented as an exact count of conflicting catalogs.

## PostgreSQL metadata connector

PostgreSQL is a remote metadata source; Marketplace's application database remains MySQL.
The installed adapter registry advertises PostgreSQL alongside MySQL and Unity Catalog in
`connector_configurations` on the existing filter-options response. Profiles describe
connection defaults, SSL modes, optional configuration fields and the business workflow.
Source details also expose their non-secret `connector_configuration`. The client uses
these generated API contracts for creation, filtering and editing rather than adding
PostgreSQL branches to the shared wizard. Historical type labels remain readable.

PostgreSQL and MySQL use connection settings, a successful connection test, optional
namespace selection, then Save. The source's existing Data Domain association governs
imported assets. There is no catalog-domain rule editor or mandatory policy publication
screen for these database profiles. Unity Catalog retains catalog discovery, persisted
rule drafts, conflict validation, review and publication. Previously published database
policies are retained and still enforced by the shared worker.

PostgreSQL defaults to port 5432 and requires a database and username. A mapped local
Docker port can be entered instead. SSL accepts libpq's `disable`, `allow`, `prefer`,
`require`, `verify-ca` and `verify-full`; the default is `verify-full`. Connection timeout
is bounded to 1–120 seconds and statement timeout to 1–300000 milliseconds. Schemas are
optional, one exact original name per line; empty means accessible user schemas. The
adapter excludes `information_schema` and `pg_*` namespaces. Newlines delimit the UI
selection; schemas whose names themselves contain a newline require the configuration API.

Credentials use the existing encrypted, write-only storage. A blank edit preserves them.
POST `/source-systems/{id}/connection/test-draft` lets an authorized source manager test
pending non-secret changes with the stored secret; it neither saves those changes nor
updates the stored connection's test status. Connection failures expose fixed error codes
and safe explanations, never driver diagnostics or supplied passwords.

Discovery reads `pg_catalog` in a read-only repeatable-read transaction, never business
rows or exact row counts. The hierarchy is database → schema → table/view → column.
Ordinary and partitioned tables and their physical partitions have distinct relation OIDs;
views and materialized views use the existing View asset type. Original column positions,
`format_type` strings, nullability, defaults, identity/generated flags, comments, ordered
primary/unique keys and composite foreign-key mappings are retained. Definitions are
collected only with the explicit option, are never executed or parsed into lineage, and
remain stored when collection is disabled.

Qualified names percent-encode each database, schema, relation and column segment.
Provider IDs use the source/database namespace plus object OID, and columns add `attnum`.
OIDs support repeated scans and ordinary object renames, but are not permanent global
UUIDs and may be reused after sufficiently long source history. Missing detection uses
only successfully enumerated eligible boundaries; excluded, inaccessible, failed or
unselected schemas do not establish absence. NULL source comments do not clear an
existing description. Automatically managed non-null comments refresh; later steward
edits, explicit domain overrides and manual lifecycle choices remain authoritative.

Migration `0133_postgresql_foreign_keys` adds the structural Foreign key relationship
type (referencing table → referenced table). Multiple constraints between the same
pair share one visible edge with their ordered mappings. These edges are not Data Flow
lineage. A downgrade refuses to drop retained foreign-key evidence.

Local validation can opt into `tests/connectors/postgresql/test_postgresql_live_mysql.py` with
`POSTGRES_E2E_PASSWORD` and optional `POSTGRES_E2E_HOST`, `POSTGRES_E2E_PORT`,
`POSTGRES_E2E_DATABASE`, `POSTGRES_E2E_USER`, against an isolated MySQL `_test` catalogue.
The test reads the remote PostgreSQL demo without changing its objects or data.
Browser validation uses `POSTGRES_E2E_LIVE=1`, `POSTGRES_E2E_SOURCE_ID`, the existing
Marketplace E2E account variables and `e2e/postgresql-live.spec.mjs`.

## SQL Server / Azure SQL metadata connector

The `sql_server` adapter uses SQLAlchemy's `mssql+pyodbc` dialect and one shared
**SQL Server / Azure SQL** configuration profile. It connects directly to one required
database with SQL username/password authentication. Marketplace storage remains MySQL.
The standard database flow is connection → Test connection → Save → Scan; schema selection
does not enable Unity Catalog's catalog-domain mapping workflow.

Port defaults to 1433. **Encrypt connection** defaults on; **Trust server certificate**
defaults off. Enable certificate trust only for an intentionally trusted local/self-signed
server. Azure deployments should use a trusted certificate and normally port 1433.
Entra ID authentication and Azure cloud connectivity are not implemented or validated by
the local SQL Server demo. No database switching or server-wide database enumeration occurs.

### Python and operating-system dependencies

Run `cd server && uv sync` to install the locked `pyodbc` dependency. The backend host
also requires unixODBC and **Microsoft ODBC Driver 18 for SQL Server**. Installing
`pyodbc` alone does not install that driver. This repository has no backend Dockerfile;
container operators must install the same native packages in their backend image.

For supported Ubuntu releases, follow Microsoft's
[Linux ODBC installation instructions](https://learn.microsoft.com/en-us/sql/connect/odbc/linux-mac/installing-the-microsoft-odbc-driver-for-sql-server):

```bash
curl -fsSLO "https://packages.microsoft.com/config/ubuntu/$(. /etc/os-release; echo "$VERSION_ID")/packages-microsoft-prod.deb"
sudo dpkg -i packages-microsoft-prod.deb
rm packages-microsoft-prod.deb
sudo apt-get update
sudo ACCEPT_EULA=Y apt-get install -y msodbcsql18 unixodbc-dev
cd server
uv sync
uv run python -c 'import pyodbc; print(pyodbc.drivers())'
```

The deployment operator must accept Microsoft's license. Use the documented distribution
instructions for non-Ubuntu hosts. Missing Driver 18 produces `driver_unavailable`;
authentication, certificate, database-access and reachability failures have sanitized
codes and help text. Driver diagnostics and credentials never appear in API messages.

### Metadata, identities and safety

The read-only account needs CONNECT plus SELECT and VIEW DEFINITION on selected schemas.
Schema-level VIEW DEFINITION is required to certify enumeration completeness: SQL Server
otherwise silently hides catalog rows. Missing/inaccessible selected schemas, denied
relations, failed queries and unstable listings cannot prove that unseen Assets vanished.
The connector compares listed object identity with detail metadata and rechecks each
schema listing. This detects observed DDL changes; SQL Server catalog enumeration is
not advertised as a transactional source snapshot. Only SELECT metadata queries run;
ApplicationIntent=ReadOnly is a routing hint, not a substitute for source permissions.

Connection timeout defaults to 10 seconds, bounded by the worker's connection deadline;
query timeout defaults to 30 seconds and uses pyodbc's per-connection statement timeout.
Optional schema names are exact, one per line. System and built-in role schemas are
excluded. User tables and views retain database/schema containment, original column order,
MS_Description comments, default and computed expressions, identity flags/seed/increment,
primary/unique keys, index keys/included columns/filters, and ordered composite foreign keys.
Unicode lengths are normalized from bytes; MAX, numeric precision/scale and fractional
time precision remain in native types. Foreign keys are structural relationships, not
Data Flow lineage. Native lineage is unsupported by this adapter.

Qualified names use `mssql://source/database/schema/relation/column`, encoding each name
segment. Relation identities combine source/database namespace, object_id and creation
time so an ordinary rename retains identity while a different creation generation cannot
inherit governance by name. Column identity adds column_id. Schema identity uses schema_id;
SQL Server does not expose a schema creation generation, so deletion/recreation with a
reused schema_id cannot be distinguished reliably. Schema removal is not inferred from
partial source visibility. Existing steward overrides and manual lifecycle choices are
preserved. Absent MS_Description properties do not clear existing descriptions.

View definitions are opt-in. Disabling collection retains stored definitions, skips
new definition queries and never executes or parses SQL into lineage. The existing
Foreign key relationship type from migration `0133_postgresql_foreign_keys` is reused;
this connector adds no schema migration.

Real integration tests opt in with `SQLSERVER_E2E_PASSWORD` and optional
`SQLSERVER_E2E_HOST`, `SQLSERVER_E2E_PORT`, `SQLSERVER_E2E_DATABASE`, `SQLSERVER_E2E_USER`:
`uv run pytest tests/connectors/sql_server/test_sql_server_live_mysql.py`. Use a disposable MySQL `_test`
catalogue as required by the test harness, never the development catalogue.
Browser coverage is `e2e/sql-server-live.spec.mjs` with `SQLSERVER_E2E_LIVE=1`,
`SQLSERVER_E2E_SOURCE_ID` and the normal Marketplace E2E authentication variables.

## Oracle metadata connector

Oracle uses the standard database workflow: connection → Test connection → optional
owner selection → Save → Scan. The profile labels the shared database-address field
**Service name** and explains that it is not a SID. The configuration API retains this
address in `database_name`; the driver receives it explicitly as `service_name`.
Port defaults to 1521. Owner names are exact: use `CUSTOMER` and `INSURANCE` for unquoted
owners from the local demo, preserving mixed-case quoted owners. Namespace selection does
not change the source's Data Domain.

Run `cd server && uv sync` to install the locked python-oracledb dependency. Connections
use **Thin mode** and normal username/password authentication. No Oracle Instant Client,
SYSDBA/SYSOPER mode, SID, wallet or external-authentication flow is configured. A process
already initialized in Thick mode is rejected rather than silently depending on native
client libraries. In production, enable **Use verified Oracle TLS (TCPS)** and enter the
Oracle TCPS listener port. The listener certificate must chain to a trusted CA and match
the configured host. Plain TCP remains available in development for the local demo.

Passwords use the existing encrypted write-only storage and blank edits preserve them.
`ConnectParams` receives separate host, port and service values; credentials are separate
arguments. Descriptor syntax is rejected in address fields so a service cannot inject SID
or administrative connection options. TCP connect timeout defaults to 10 seconds, bounded
by the worker deadline, with driver retries disabled. Per-call timeout defaults to 30000
milliseconds. Driver errors, including nested Thin-mode listener errors, map to fixed codes
for unreachable sources, unknown services, authentication, locked/expired accounts, permission
and unsupported authentication without exposing raw diagnostics or credentials.

### Dictionary visibility and safe reconciliation

Discovery reads accessible `ALL_*` views with the reader's existing privileges; it never
queries business rows or DBA dictionaries and never expands grants. Oracle-maintained
owners are excluded using `ALL_USERS.ORACLE_MAINTAINED`, not a hard-coded system-user list.
By default, only application owners with accessible tables/views are listed. Explicit owners
remain context even without visible objects; empty visibility cannot establish whether an
owner is empty or inaccessible.

**Coverage is limited to granted/accessible objects.** Owner enumeration is recorded as
`limited` with diagnostic `granted_objects_only`, not authoritative completion. Setup, scan
progress and history explain this. Unseen tables, views and namespaces retain their existing
lifecycle/history: disappearing dictionary rows cannot distinguish deletion from revoked
access. Columns reconcile only after their relation and visible column population were
successfully observed. Incomplete, excluded or failed scopes never establish absence.
Stored relationships retain the shared lifecycle and visibility rules.

The hierarchy is service/PDB database → owner/schema → table/view → column. Root metadata
retains reported database, PDB and service context. User tables, views and materialized
views use provider object types. Materialized-view storage tables, partitions, nested/IOT
overflow storage, recycle-bin tables, generated sequences and hidden system columns are
not imported as duplicate business Assets. Materialized views use the existing View type.
Optional inaccessible identity/index/definition metadata is reported without discarding
accessible objects; unavailable definitions do not clear stored text.

Native types preserve unspecified NUMBER precision/scale, negative scales, byte/character
length semantics, national character types, DATE, TIMESTAMP precision/time-zone variants,
LOBs and RAW. Oracle DATE includes time; underlying data is never cast or queried. Defaults,
identity options, virtual expressions, comments, ordered primary/unique keys, indexes and
cross-owner composite foreign-key mappings are retained. Dictionary LONG/LOB text is read
within its cursor lifetime. View definitions are opt-in, never executed or logged by the
application, and retained when collection is disabled.

Qualified names encode each exact segment as `oracle://source/service/owner/object/column`.
Persistent relation IDs combine source/service namespace, OBJECT_ID and creation generation;
column IDs add INTERNAL_COLUMN_ID rather than mutable display order. Owner identities use
USER_ID and creation time. Reused names never prove identity; provider generation changes
are distinct identities. Source comments refresh automatically managed text; steward
metadata, explicit domains and manual lifecycle intent remain authoritative.

Foreign keys are structural relationships (referencing → referenced table), not Data Flow
lineage. Both endpoints must have been discovered within scope; missing/inaccessible
references never create Assets. Native Oracle lineage is unsupported. Existing MySQL
persistence and Foreign key relationship types are reused; no migration is added beyond
existing head `0133`.

Real integration tests opt in with `ORACLE_E2E_PASSWORD` and optional `ORACLE_E2E_HOST`,
`ORACLE_E2E_PORT`, `ORACLE_E2E_SERVICE_NAME`, `ORACLE_E2E_USER`:
`uv run pytest tests/connectors/oracle/test_oracle_live_mysql.py`. They read Oracle and write only a fixture-
owned MySQL `_test` catalogue. Browser coverage is `e2e/oracle-live.spec.mjs` with
`ORACLE_E2E_LIVE=1`, optional `ORACLE_E2E_SOURCE_ID`, and Marketplace E2E account variables.
Oracle 23 Free is the live validation target. Materialized views, virtual columns, composite
keys, account-lock/expiry and optional metadata restrictions use controlled tests where
absent from the demo. Older Oracle versions and TCPS/Thick mode are not claimed validated.

### Remote DuckDB (Quack)

DuckDB uses a running Quack service with encrypted token credentials and the simple single-Data-Domain database workflow. It discovers remote catalogs/schemas and table/view metadata without server-file access. See [DuckDB deployment, transport and identity limitations](duckdb-quack.md).

### MariaDB

MariaDB reuses the compatible MySQL connection and paging implementation, with its own source type, native dictionary adaptations and identity namespace. It uses one database and one source Data Domain. See [MariaDB setup and limitations](mariadb.md).

## Connector configuration and execution contract

Installed connector registrations provide configuration profiles through the source filter-options API. Profiles declare supported source aliases, authentication modes, credential requirements, connection option fields (including select choices), TLS options, container kinds and a setup flow. The client derives connector choices and renders these fields through existing form controls; it does not maintain a second connector list. Client DTOs are generated from FastAPI OpenAPI with `npm run generate:source-connections`.

Namespace structure and Data Domain mapping are independent. The `database` flow supports connection testing, optional namespace selection and a single source Data Domain, including connectors exposing multiple schemas or catalogs. The `catalog_mapping` flow retains catalog review, domain rules, conflict handling and policy publication. A profile separately declares the review container kind and whether lineage is restricted to the native provider.

Authentication modes identify username/password, token or explicitly credential-free access. The selected mode is persisted in the adapter's typed connection options when a selector is declared. Unknown modes never waive credentials. Password-preserving edits, encryption and source-management permissions retain their existing server-side contracts. The API remains authoritative for connector-specific option validation.

`SyncPolicy` supplies adapter hooks for matching source identities, supported type evolution, metadata field ownership, containment moves and evidence of missing parent containers. Unity Catalog's UUID/generation handling and population coverage live under its adapter. Ordinary database connectors retain their existing locator-based and metadata-update contracts. Shared scan orchestration retains transaction boundaries, source leases and fencing, authorization, domain resolution, asset/relationship upserts, operational run history, progress, cancellation and completeness safeguards. Policy hooks do not commit independently.

This configuration/policy refactor changes no persisted database schema and requires no migration.

### Live counts in scan policy review

Connectors opt into read-only scope counting through `scope_preview_supported` and their adapter's `preview_scope` method. Unity Catalog uses catalog → schema → table/view, so its Domain assignment preview displays Catalogs, Schemas, Tables and Views rather than a redundant Databases column. Other configuration flows retain their existing summaries.

Opening review calls `POST /source-systems/{id}/scan-policies/{policy_id}/scope-counts` with the current `preview_token`. The request lists metadata only, requests no columns, excludes definitions from normalized results, follows existing pagination/completeness rules, and shares the scan evaluator and child-traversal exclusion/delegation gate with execution. Unity Catalog review counts proposed catalog names but retrieves child metadata only within both the candidate and active published scope. Newly admitted draft catalogs produce partial counts with `unpublished_catalog_scope` until publication; draft rules cannot authorize provider asset reads. It does not queue jobs, cancel active work, write inventory, publish policies, import Assets, collect lineage or reconcile missing objects. Explicit Asset domain overrides remain independent of these container assignment totals.

Results carry the token, observation time and complete/partial coverage. Permission failures, source errors, unknown provider object kinds, repeated page tokens and bounded time/observation limits never become exact zeroes. Partial totals are displayed as lower bounds (`≥`); failed requests remain unknown and retryable. A source/connection/policy/grant/Asset change during enumeration invalidates the response. Counts are limited to the connection's visibility and are a current observation, not a transactional source snapshot or a promise of new Asset totals. The earlier catalog-resolution step remains catalogs-only.

### Filtering the Data Assets overview by source type

The Data Assets filter panel offers supported connector families in alphabetical display-name order. `/assets/source-types` (and its public-safe catalogue counterpart) returns registry-owned labels, without registered source names or credentials. SQL Server / Azure SQL is one connector family, matching the configuration choice.

The Asset list and Data Quality overview accept repeated `source_types` filters. Registered aliases, such as `databricks_unity_catalog`, match their canonical family. Filtering happens in SQL before counts, quality summaries and pagination; it combines with existing search/type/status/quality filters. The selection is retained in the browse URL/session state, and Clear all removes it. The Asset-list fallback applies the same filter if the quality projection is unavailable.

## Confirm catalog Data Domain changes

Asset-aware legacy source-policy and delegated **Publish group policy** operations
open **Confirm Data Domain changes** when the server preview identifies actual
retained Asset domain changes or relevant ownership exceptions. Rules-only
**Publish** in the Unity Catalog editor does not use this gate: it stores rules
without inspecting or changing Assets, and the next metadata scan applies them.
Saving draft work alone does not transfer ownership.

The dialog shows exact retained Assets and Qualified Names, old and new Data
Domains, and separate paginated ownership exceptions. Explicit Asset domain
overrides keep their current domain, with the proposed inherited domain shown.
Named Data asset owners remain assigned and are identified for handover review.
An unchanged existing override is not a new exception for an unrelated policy.
An Asset with a named owner can appear in both lists. Undiscovered Assets are
not presented as an exact affected-Asset count.

Cancel or Escape preserves the draft without publishing or starting a scan.
Impact-loading errors disable confirmation until the complete review is retried.
Confirmation uses the same preview token as publication; concurrent policy,
inventory or ownership changes require a fresh preview. Publication applies the
inherited domain assignments immediately; starting a scan is a separate choice.
The dialog retains source/group authorization and does not automatically transfer
a named person or Data Product owner.

## Durable scan operation history

The backend records metadata/quality scan context and every explicit Unity Catalog
listing request, including catalog discovery, Marketplace catalog options and the
listing used to validate catalog assignments. No log-viewing UI is added by this
feature. Connection tests retain their existing separate connection-test receipt.

`source_system_sync_run` remains the authority for scan timing, status, pinned
scope, policy, result counters and completeness. `source_scan_operation` adds
requester/origin, correlation ID, connector type, configuration revision and code
revision. Each run has at most one operation receipt. Standalone listing requests
use the operation's own timing/status fields and do not enter or cancel the scan
queue. Successful immediate discovery links its existing discovery run to the
same operation receipt. Query joined run fields for scan outcomes rather than the
standalone-listing fields on the context table.

`source_scan_diagnostic` contains one row per operation/stage/severity/cause,
with an occurrence count. Counts represent observed diagnostic signals, not a
count of inaccessible objects. Checkpoint rollback and exact page replay do not
increment counts. Only controlled codes and generated guidance are exposed; no
individual object error messages, object names, provider responses, credentials,
URLs or stack traces are copied into these diagnostic rows. Existing internal
reconciliation evidence and bounded activity remain separate from this log.

A catalog-listing receipt commits before remote requests, including credential
decryption. Failure commits independently of inventory rollback. Interrupted
standalone requests are closed by existing background stale-work maintenance;
a late response cannot replace that interrupted outcome. Recovery does not
advance the Source execution generation or alter another scan's ownership.
An empty complete list is successful: it describes what the identity could see,
not proof that it can see every catalog in the metastore. Incomplete results
never authorize additional missing-Asset reconciliation.

History is available to users with current Source operation permission through:

- `GET /source-systems/{id}/scan-history`: stable, paginated summaries, newest first.
  Filters: `operation` (`metadata_scan`, `quality_scan`, `catalog_listing`), `status`,
  `origin`, `requested_by_id`, `since`, `until`, `diagnostic_code`, `offset`, `limit`
  (maximum 100). Date filters accept ISO 8601 timestamps; returned timestamps are UTC.
- `GET /source-systems/{id}/scan-history/{operation_id}`: outcome, timing, counters,
  context and grouped diagnostics with a safe explanation and recovery action.
- `GET /source-systems/{id}/scan-history/export`: CSV summaries with the same filters,
  `offset` and `limit` (maximum 1,000); `X-Total-Count` supports paged exports.

The operation ID differs from a sync-run ID. For queued scans, `run_id` links to
existing `/sync-runs/{run_id}/submissions` attribution and `/sync-runs/{run_id}/performance`
request/retry telemetry. Multiple coalesced submissions retain separate requesters
and application identities; they do not create duplicate executions. The context's
`execution_attempts` counts worker claims, including resumptions/handoffs, rather
than claiming to count provider HTTP retries. Provider retries remain in performance
telemetry; unmeasured values must not be interpreted as zero.

Configuration revisions hash connection settings and credential-version metadata;
secrets and endpoints are not copied into the operational context. Scope snapshots
can contain selected names and are protected by Source operation authorization.
The published policy version and schedule configuration are retained when known.
Historical runs are backfilled with `context.legacy=true`; missing historic causes,
versions and occurrence counts are not reconstructed from private error strings.

Guidance distinguishes rejected credentials, denied metadata access, timeouts,
unreachable sources, request limits and unavailable saved credentials. Generic
incomplete results explicitly state when no specific cause was recorded and direct
the operator to investigate using run/correlation IDs. New scan failure messages
and catalog-listing HTTP failures use controlled guidance. The existing history UI
retains its current rendering until a later UI change.

Retention follows existing scan-history ownership: no automatic expiry is introduced.
Operational summaries and aggregates remain until their owning scan history or
Source is explicitly deleted; standalone listings are removed with their Source.
The migration preserves existing run results and never invents missing historical
configuration or per-object diagnostics. Migration downgrade removes only the two
new operational tables; it preserves sync-run and Asset outcomes.

### Retained scope history (backend recording)

New metadata scans also retain `source_scan_scope_history` rows linked by `run_id`
to `source_system_sync_run`. This release adds recording and storage only: the
operation-details UI, existing responses and CSV exports are unchanged.

Each row identifies one Catalog, Database or Schema using the connector's canonical
locator, a historical display name and its parent namespace. Equal Schema names
in different parents remain distinct. Counters are **direct**, not recursive:
parent rows exclude child namespaces, so summing rows does not double-count Assets.
The receipt stores listed object-kind counts, committed observed/created/updated/
unchanged outcomes, exclusions, controlled enumeration/diagnostic counts and
missing transitions. No individual Table/Column names, provider payloads, arbitrary
error strings or per-Asset events are added to these receipts.

Unity staged-page receipts also record bounded discovery summaries before Asset
application, so interrupted or held-out discovery is not lost. Exact page replay
does not increment these summaries. A restarted discovery epoch replaces the
revisited namespace's abandoned discovery counts; names seen only in abandoned
epochs remain explicitly identified as abandoned. These counts describe received
metadata records, not a second canonical Asset inventory.

Milestones retain first recorded evidence, last metadata received, last save,
last enumeration, missing transitions and terminal completion when observed.
`started_at` is the first persisted scope evidence, not the start of the first
remote request. `completed_at` is a recorded scope completion or interruption;
`finished_at` closes the receipt with the run. Their elapsed intervals include
waiting between checkpoints and are not provider-only or CPU durations. Scope
rows can overlap; sort by `started_at, id` for first-recorded order, not an implied
serial execution sequence. Unmeasured phases remain absent.

`marked_missing` remains NULL when no complete assessment was established.
`missing_detection` distinguishes `not_assessed`, `performed`, `partial`,
`withheld` and `not_requested`, with a controlled reason. Proven transitions are
retained even when other coverage was withheld. **Full coverage not verified** is
informational: the Observed count still reflects successfully processed metadata,
but previously known Assets are kept when their absence cannot be confirmed.

Writers share the existing source fence, application checkpoint and reconciliation
transaction: rollback/replay cannot inflate committed effects. Terminal success,
failure and cancellation close unfinished receipts without discarding earlier
outcomes. These run-owned receipts are separate from epoch-specific display
projections and temporary staging, which remain unchanged; they cannot authorize
reconciliation. Staging cleanup and the 100-message activity limit do not remove
them. They have no automatic expiry and cascade only with their owning run/Source.
The PostgreSQL baseline creates the Scope History table, which starts empty.

For direct SQL investigation, join the existing run rather than treating a queued
context receipt as the execution's current status:

```sql
SELECT o.id AS operation_id, o.run_id, o.operation, o.origin,
       o.requested_by_id, o.created_at AS requested_at,
       COALESCE(r.status::text, o.status) AS status,
       COALESCE(r.started_at, o.started_at) AS started_at,
       COALESCE(r.completed_at, o.completed_at) AS completed_at,
       o.configuration_revision, o.application_revision
FROM source_scan_operation o
LEFT JOIN source_system_sync_run r ON r.id = o.run_id
WHERE o.source_system_id = :source_system_id
ORDER BY o.created_at DESC, o.id DESC;
```

Catalog-listing routes accept `trigger=manual` (default) or `trigger=api`, matching
scan submission semantics. Failed provider calls return `X-Scan-Operation-ID` and
`X-Scan-Correlation-ID` headers for support lookup without exposing provider text.
The history's requester/origin filters also match coalesced submissions; the
execution still appears once. Unknown historical correlation IDs remain null.

Listing context also retains aggregate `provider_requests` and `provider_retries`.
`provider_metrics_complete` distinguishes a finished observation from the partial
counters retained at a liveness checkpoint after process interruption. No individual
HTTP requests or responses are stored in the history. A worker-recovery warning
can coexist with a subsequently successful scan; the final successful outcome
does not instruct the operator to retry completed work.

## Generic ODBC

Install the native ODBC driver and configure the same named DSN on the Marketplace
API and scan worker. The DSN controls the endpoint, selected database and TLS.
Register a **Generic ODBC** Source system with the DSN name and a dedicated
metadata reader. Passwords use the existing encrypted Source system credential.
The connection API represents the DSN in `host` and uses `port: 1` for the
DSN-managed endpoint. For driver compatibility, credentials cannot contain
semicolons, braces, null characters, or leading or trailing whitespace. Configure
statement timeouts on the DSN or database role when the driver does not accept
an ODBC query timeout.

The connector reads the default table, view and column inventory exposed by the
driver. It preserves any schemas and catalogs reported by the driver. To restrict
a schema-aware source, provide exact schema names under Advanced options. A driver
may expose metadata for objects the reader cannot query. The scan records limited
visibility and retains unseen Assets. Keys, indexes and lineage are outside
Generic ODBC discovery.

## Move assets between Source systems

Administrators can open **Move assets** in Metadata Configuration. The existing
page hero is shared unchanged with Source Systems. Search by Source system,
Catalog or Schema/database and filter by Source or type. The table includes
scan-excluded inventory and retained Assets without a Source association.

Select up to 100 parent items across pages, then choose **Move to source system**.
The header checkbox selects only the visible page. The server review counts each
selected hierarchy once, including all containment descendants; choosing a
Catalog and one of its Schemas does not double-count that Schema. The selection
count and dialog list still include every checked row. The additional child count
excludes those explicitly selected rows, so selection and child totals never overlap.
Choose another active Source through the searchable destination picker, then press
**Validate**. **Move assets** remains disabled until validation succeeds. Changing
the destination, refreshing the selection or reopening the dialog requires a new
validation. Name conflicts appear inside the dialog and leave confirmation disabled.

Validation checks every moving Catalog, Schema and Database, including descendants
of selected items and scan-excluded destination inventory. Names of the same kind
must be unique within the destination Source system, using Marketplace's existing
case/accent-insensitive comparison. The check also rejects duplicate container
names among incoming hierarchies from different Sources and existing provider
identity conflicts. A successful response supplies a proof bound to the human
Administrator, reviewed population and chosen destination. Confirmation requires
that proof and repeats conflict checks under Source locks, so a change after
validation cannot bypass the rule.

The move preserves Asset IDs, lifecycle state, provider identifiers, metadata,
effective Data Domain context, history, quality records, Product/Term/Logical
Model mappings and Data Flow links. Current Data Domain context becomes explicit
so a different Source default does not silently transfer stewardship. Internal
containment remains. A Schema moved independently loses its containment link to
the old Catalog; the operation does not invent a destination Catalog or merge
existing hierarchies. Source-owned policy pointers are cleared and discovery
inventory releases its current imported-Asset association. Normal destination
assignment resolution still applies, including its scan eligibility rules.

Queued or running scans on any involved Source must finish or be cancelled first.
The server locks involved Sources in identity order and validates the reviewed
population, Asset versions, containment, contribution permissions and destination
identity uniqueness before committing all Asset changes and history together.
A changed review or conflict returns 409 and requires reviewing the selection again.
Direct table/column selections and malformed input return 422; missing selections
or Sources return 404. Every overview, picker, preview and write endpoint requires
an authenticated Administrator.

This reassigns Marketplace metadata only. It does not move physical data, change
provider locators, edit scan mappings or prevent a later source scan from
rediscovering objects that remain in scope. Review both Sources' scan mappings
before the next scan.

API contracts (generated client types come from FastAPI OpenAPI):

- `GET /source-asset-moves`: `search`, `source_id`, `kind`, `offset`, `limit`; returns items and total.
- `GET /source-asset-moves/sources`: bounded Source search; `active_only=true` for destinations.
- `POST /source-asset-moves/preview`: `{asset_ids}`; returns normalized parents, unique counts and an actor-bound review token.
- `POST /source-asset-moves/validate`: `{asset_ids, destination_source_system_id, token}`; returns `valid`, readable `conflicts` and a `validation_token` on success; this operation does not move Assets.
- `POST /source-asset-moves`: `{asset_ids, destination_source_system_id, token, validation_token}`; returns `moved_count`. A missing validation proof is rejected with 422; an invalid proof or changed destination names is rejected with 409.

No database schema migration is required. Existing Asset identity constraints,
Source locks, contribution policy, audit and Asset history remain authoritative.
