# Data Assets

[Marketplace guide](README.md) → Data Assets

A Data Asset is a technical object described in the marketplace, such as a database, table, column, file, report or API. Its catalogue record helps you understand what the object represents, where it comes from and who is accountable for it.

A [Data Product](data-products.md) brings selected assets together for consumers. A [Source System](source-systems.md) identifies the platform from which technical metadata originates. Business Terms, Use Cases and Data Products are separate business concepts, rather than technical assets.

## Find a Data Asset

The catalogue uses the shared landing-page section spacing between its hero and
the filters and results, matching the glossary and Technical Metadata pages.

1. Open **Data assets** from the marketplace navigation.
2. Search by name, description or qualified name. A qualified name identifies the object's location in its source, which helps distinguish objects with the same short name.
3. Filter by asset type or status. To browse objects from one platform, use the [Source System browser](source-systems.md#find-and-review-a-source-system) with administrator or scoped Application Domain Owner access.
4. Use pagination to review further results, then select an asset to open its details.

Status labels remain fully visible beside **Last updated**. On narrow screens, scroll the results table horizontally to reach all columns.

![Data Assets catalogue showing search, filters and technical objects from the running application.](screenshots/data-assets-overview.png)

_Screenshot of the live Data Assets catalogue using the existing demonstration metadata. Types, counts and records depend on the sources registered in your environment._

All signed-in users can browse assets. In public access mode, visitors who are not signed in can also discover every asset, regardless of status or classification, using the catalogue, search, details, lineage and Markdown pages. The unfiltered catalogue total is the same for visitors, signed-in Guests and administrators; explicit search and filters can reduce it. Anonymous responses continue to omit connector metadata, external identifiers, source paths and arbitrary metadata JSON. Catalogue visibility does not grant source-data access or editing rights. Private access mode still requires sign-in.

In public access mode, everyone can review each Asset's current Data Quality score and status in the catalogue, sort by score, and filter by quality status without signing in. The **Data Quality** landing page under **More → Governance** also provides current assessments, check coverage and trend history. The catalogue reuses the same Data Quality overview projection for rows and distribution counts; search remains scoped to Asset fields rather than check names. **Not assessed** means there is no usable current assessment; it is not a zero score. Quality distribution counts follow the active search, Asset type and lifecycle-status filters, and remain stable while a quality status is selected. Connector metadata remains protected, and creating or changing checks and ingesting results still requires authorized access. Private deployments retain their sign-in requirement. Selecting a quality indicator opens the Asset's **Data quality** tab.

Asset and Data Quality inventories, their summary, and Data Domain quality rollups
calculate live direct scores from current check results using the same execution,
weighting, freshness, coverage and critical-failure rules as Asset scoring. These
reads do not lock Assets, recalculate persisted assessments, or create history.
Expired evidence therefore changes live scores and filters immediately without
requiring a background worker. `assessed_at` remains the last persisted assessment
time (or null when none exists), not the time the inventory was opened. Ingestion,
check changes and the existing explicit/detail assessment recalculation paths
continue to maintain snapshots; trend charts represent that persisted history,
not an observation recorded for every catalogue visit.

The current application restricts technical asset maintenance and Data Owner assignments to administrators. Being a Data Steward, a named Data Owner or a Data Product Owner does not by itself grant these maintenance rights.

On the **Data Quality** landing page, select **Healthy**, **Needs attention** or
**Critical** to filter the inventory and update the sidebar's **Quality status**.
Select the same card again to remove that status filter. **Assets monitored**
toggles **Assets with active checks**, independently of the quality status.
Both selections can be changed in the sidebar and reset with its existing
**Clear all** button. Summary counts and the trend retain the broader search,
type, domain and source scope while these inventory filters are selected.

## Understand an asset

Asset details use the full-width Data Asset hero, integrated overlay breadcrumbs and standard physical-type icon sizing shared with other catalogue pages. Tabs and metadata retain the standard content gutter; Lineage can still expand its workspace without widening the hero's text gutter.

![Data Asset overview showing the object's definition, technical context and available sections.](screenshots/data-asset-details.png)

_Screenshot of a discovered table in the running demonstration catalogue. The record describes a technical object; it does not display the table's business data rows._

Start with **Overview** and review the information available for this object:

| Information                          | What it helps you understand                                                                                                                                    |
| ------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Name and type**                    | Which object you are viewing: for example, a table rather than a column with the same name. A display name may provide a more readable label.                   |
| **Definition**                       | What the object represents. An absent description means the catalogue has no definition to show; it does not establish that the object has no business meaning. |
| **Key properties**                   | Details recorded for the asset's type, such as a column's data type. These describe the object rather than its individual data values.                          |
| **Technical context and provenance** | The originating platform, external identity and discovery history. See [provenance and dates](#understand-provenance-and-dates).                                |
| **Ownership**                        | The effective Data Owner, including whether responsibility is assigned directly or inherited.                                                                   |
| **Hierarchy and columns**            | Recorded containment relationships, such as a schema containing a table and a table containing columns.                                                         |
| **Data product**                     | The product containing this asset, when an association exists. Follow its link for the business description and request process.                                |

Tabs depend on the available information. **Overview**, **Ownership** and **Data quality** are always offered. **Properties**, **Relationships** and **Data product** appear when relevant information exists. **Lineage** is available for tables and columns.

In public access mode, all Overview cards are readable without signing in. This
includes recorded properties, Source system identity, qualified name and external
ID, ownership, hierarchy, child-asset properties, published product links, quality,
classification sources and Tags. Document structure and collected view definitions
are also readable when available. Connector credentials, saved connection settings,
arbitrary scanner payloads and raw sampled source values are not part of these
cards. Public reads do not grant permission to edit metadata or access source data.

For a **Catalog**, Overview also includes a **Databases and schemas** block, styled
like the Columns list on a Table. It lists directly contained Database and Schema
assets, with their type, description and status. Select a name to open that
asset's details. Use Next and Previous to browse more than ten entries. Other
relationship types and nested tables or columns are not included. Loading,
failed reads with Retry, and an empty catalog are shown explicitly. This read-only
inventory is also available to visitors when public access is enabled.

For a **Database** or **Schema**, Overview includes a **Tables** block using the
same layout. It lists directly contained Tables with their description and
status; selecting a name opens the Table's details. Pagination, loading, Retry
and empty states work the same way. Views and other relationship types are not
included in this list. Contained Asset names have a reserved-width column and
physical-type icons; narrow screens scroll the table within its card.

Missing information or an empty relationship list should prompt a discussion with the responsible owner or administrator; it is not evidence that the underlying platform has no relationships.

## Review Data Quality

### Browse Datasets

Open **Data Quality → Datasets** at `/#data-quality/datasets` to review distinct
physical Tables with active Checks. Direct Table Checks and Checks on contained
Columns contribute to one row per canonical Table ID; Views and individual
Columns are not dataset rows. Table ownership and effective Data Domain remain
authoritative. Search, quality status, Data Domain, physical Source System,
owner, sorting and rows per page are retained in the URL.

The server derives counts from each Check's unique current Result, not its
historical executions. Dataset status describes the worst current outcome:
failed Checks are **Critical**, warnings **Need attention**, and only complete,
fresh passing evidence is **Healthy**. Missing or unavailable evidence remains
**Not assessed**. This inventory does not change weighted Asset scores.
The five cards count Tables across the full filtered scope, independently of
pagination. Newer failed collection attempts are shown rather than presenting
an older successful scan as current.

Dataset names open their canonical Asset's Data Quality tab. Nonzero Passed,
Warning, Failed and Not assessed counts open interactive Check previews on hover,
focus or click/tap. The preview includes contained Column Checks and uses current
policy outcomes, never historical Pass results as proof of current health.
Not assessed combines technical errors and missing/stale evaluations. Lists load
only on demand, show at most ten Checks, and are cached per row/status for 30
seconds until the inventory refreshes. Loading, retryable errors and unavailable
details are explicit; unavailable details for a nonzero count also emit a safe
browser diagnostic containing the Table ID, status and expected count.
Select a Check to open its existing details dialog, or **View all N checks** to
open the Table's Data Quality detail. Escape restores focus; Tab and Shift+Tab
connect the preview to the Dataset row's controls. Scan timestamps display UTC.

`GET /api/data-quality/datasets` accepts `search`, `quality_status`,
`data_domain_id`, `source_system_id`, `owner_id`, `sort_by` (`name` or
`last_scan_at`), `sort_direction`, `offset` and `limit` (1–100, default 25).
The default is latest scan first with a stable Table ordering.
`GET /api/data-quality/datasets/owners` provides bounded owner lookup with
`search`, optional `owner_id`, `offset` and `limit`, without connector metadata.
Equivalent catalogue reads are mounted under `/api/public/data-quality`;
public readers do not receive or search private qualified connector paths.

The current Soda adapter imports Check/evaluation identities rather than a
separate table-level summary. Dataset/configuration versions, verification and
anomaly counts have no verified persisted meaning and are omitted instead of
displaying fabricated values. No scanner, persistence or migration change is
required. Row actions open existing Table details and Data quality details;
unsupported export, selection and bulk actions are not displayed.

### Browse Quality checks

Open **Data Quality → Quality checks** at `/#data-quality/checks` to review
checks across physical Assets. **Assets overview** retains its existing
Asset-centric assessments and remembered browsing state. **Quality checks** starts
with default filters, sorting and pagination when revisited through navigation;
explicit filtered links and browser Back still retain their URL context.
Both are readable without signing in
in public access mode; private deployments retain the catalogue sign-in gate.

- Search check names, descriptions and associated Asset names. Qualified Asset
  paths are displayed and searchable only for authenticated catalogue readers;
  anonymous browsing does not expose connector paths.
- Combine Data Domain, Source System, Asset Type, check type, severity, current
  result and check lifecycle filters. Domain follows the Asset's Source System:
  **Enterprise shared** is not assigned to a specific Data Domain.
- Sorting and filtering apply on the server before pagination. **Clear all**
  resets the filters. Passed, Warnings and Failed cards toggle the corresponding
  result filter; the Active checks card removes the result filter.
- Cards count active **checks**, not Assets, within the current filter scope.
  Pass, warn, fail, execution error and not evaluated counts reconcile. Missing,
  stale and incomplete-execution evidence is not treated as passing; failed and
  cancelled executions are technical errors. Inactive/deprecated-only views
  therefore have zero active-check counts.
- Measurements and thresholds come from persisted results. Each 30-day sparkline
  uses the last recorded observation per UTC day. Numeric history is plotted
  only when its explicit units are compatible; gaps and execution errors do not
  become zeroes. Neutral lines do not claim that increasing a measurement
  improves quality. Structured observations use an outcome timeline instead.
- Select a check name or **View history** for its read-only details. The chart
  offers 7, 30 and 90 days; the paginated results table defaults to **All recorded
  results**, including archived evidence, with optional time-period filters.
  Results retain actual thresholds, messages, execution references/status and
  timestamps. Select the associated Asset link to continue to its Data quality tab.

The existing `GET /api/data-quality/checks` contract adds `data_domain_id`,
`asset_type_id`, `check_type`, `sort_by` and `sort_direction`, canonical
`current_outcome`, a filter-scoped active-check `summary`, and metadata-derived
`check_types`. Sorting supports name, lifecycle status, severity, outcome,
Asset, Domain and creation/update/latest-execution times. The public catalogue
mount exposes equivalent reads under `/api/public/data-quality`.

`GET /api/data-quality/checks/trends` accepts 1–100 repeated positive `check_ids`
and a `days` window of 1–90 (default 30). One bulk read supplies the visible
page's histories; it does not fetch history separately for every row. Each
check has an ordered list of actual daily observations; absent history is an
empty list, not fabricated measurements.

`GET /api/data-quality/checks/{id}/results` additionally accepts inclusive
`from_date`/`to_date` bounds and `sort_direction`. Bounds are normalized to UTC,
and reversed ranges return HTTP 422. Reads do not execute checks, change results,
create assessments or alter the existing scoring policy.

### Review one Asset

The **Overview** sidebar places a compact **Data quality** card above
**Ownership**, using the same presentation as the Data Product quality card.
**View quality details** opens this Asset's Data quality tab.

The sidebar shows **effective hierarchical quality**. An Asset's own active
checks and checks on physical descendants contribute according to their check
weights, not by averaging parent and child scores. The label distinguishes
**Based on checks on this asset** from **Aggregated from N descendant physical
assets**, including the selected Asset when it also has direct checks.

Only active `contains` relationships that satisfy the metamodel's configured
source/target Asset Type pairs are traversed. For example, database/schema/table/
column and catalog/schema/table/column hierarchies are supported, along with
other configured physical containment. An empty pair set retains the existing
unrestricted-type meaning. Data flow, lineage, dependency and other arbitrary
relationship types do not contribute. The projection deduplicates Assets and
Checks and terminates cycles. Existing quality eligibility applies to all Asset
lifecycle states, including missing, deprecated and archived Assets; lifecycle
status alone does not erase existing check evidence.

The established scoring policy still applies: pass 100, warn 50, fail 0, weighted
by eligible Check weights. Errors, incomplete/failed/cancelled executions,
missing and stale results do not improve the numeric score and reduce coverage.
Coverage below the existing minimum produces Unknown, while an eligible
critical failure overrides the parent's RAG to Critical. No checks means Unknown,
not 100%. This derived read never creates or modifies direct assessments.

The existing **Data quality** tab consolidates direct and effective quality in
one card. Equal numeric scores do not imply that descendants have no Checks.
Collapsed scoring and **Contributing asset evidence** disclosures preserve the
calculation, contributor links and pagination without duplicating the summary.
Tables include Checks and executions from valid physical containment. Columns
show their own Checks without a nested Column inventory or Table-only filters.
Persisted assessment history remains explicitly **direct**; no synthetic
effective historical scores are created.

The hierarchy summary offers a **How is this score calculated?** disclosure,
collapsed by default. Select it to show the explanation, or **Hide score
explanation** to collapse it again. Labelled sections separate this Asset's
results, the calculation, coverage and contributing Assets.
It explains the direct score using current outcome counts,
the Pass = 100 / Warn = 50 / Fail = 0 policy and the weighted-average formula:
sum of (outcome points × Check weight) divided by the sum of eligible Check
weights. It distinguishes weights from severity, raw measurements from outcome
points, and evidence coverage from record/field coverage. It also explains
whether descendant checks contribute to the effective score. The quality score
is neither a check pass rate nor the percentage of correct source records.

Open **Data quality**, after **Lineage** where that tab is available. The shareable
hash route is `#assets/{id}?tab=data-quality`. Quality reads are lazy-loaded on the
first visit; switching sections keeps check filters and pagination intact.
This is a read-only experience, available anonymously in public access mode.

- **Current quality** shows the server's score and RAG status, including critical
  overrides, active-check counts, coverage and last execution. Technical errors and
  missing/stale evidence are separate from passed checks. No active checks and
  configured checks without usable results have distinct explanations.
- **Quality history** supports 30 and 90 days on a fixed 0–100 score scale. Each day
  shows the latest persisted assessment effective that day, not a reconstructed
  execution score. Hover or focus a point for score, actual policy status,
  coverage and the original assessment timestamp; carried-forward points are not
  new observations. Unknown scores remain gaps. **View history** expands the
  paginated persisted assessments, including archived records and policy versions.
- A separate daily outcome chart counts actual latest Results per active Check
  per UTC day in the selected physical scope. Outcomes are never carried forward.
  Neutral days mean no observation, not a successful scan. Failed/cancelled
  executions are technical errors, separate from failed quality Checks.
- **Quality checks** lists active checks with server-side search, outcome,
  dimension/type, severity and Table/Column-level filters. Table Checks are grouped
  separately from expandable contained-asset Checks. Recent tiles show at most
  eight actual Results per visible Check in the last 90 days, including multiple
  evaluations on the same day; they never repeat a current outcome to fill gaps.
  Metadata Columns use the existing paginated relationship read. A Column is
  labelled without Checks only when the aggregate proves that absence; incomplete
  Check or contributor pages are not proof. Check details show definitions, provider
  identity, explicit measurements and thresholds, and paginated result history.
  Expand **Measurement details** to inspect structured provider evidence.
- **Recent executions** shows five entries per page, uniquely identified and counted
  using server-derived scoped result counts, even when a run covers multiple Assets.
  Soda observation entries are labelled **Observation**, not invented provider scans. Run
  completion is not a passing quality outcome. Historical execution scores are not
  invented where no attributable assessment exists.

Each section has independent loading, error and retry feedback. A failed history
or checks request does not replace a valid current score with zero.

The existing read contracts are reused. `/api/data-quality/checks` supports
`latest_outcome=not_evaluated`, name/description search, `check_type`, `severity`,
`check_level=direct|column` and `include_descendants=true` with an `asset_id`.
The executions and trend reads also accept `include_descendants=true` with
`asset_id`; their default scope remains direct. Execution result projections and
counters exclude siblings outside that scope. An individual execution read retains
the complete shared run.
`/api/data-quality/trend?asset_id={id}&days=30` (or `days=90`) returns direct
persisted score `points` and actual daily scoped `outcomes`.
`/api/data-quality/checks/trends?check_ids={id}&days=90&recent_limit=8` batches
bounded individual histories; omitting `recent_limit` preserves daily coalescing.
Without `asset_id`, the existing catalogue-wide trend semantics are unchanged.
These reads also have public aliases under `/api/public` in public mode.

`GET /api/assets/{id}/data-quality/aggregate?offset=0&limit=10` provides the
effective score, RAG, coverage, check counts, latest execution, direct contribution,
aggregation type, descendant counts and a page of contributing Assets. The
contributor page limit is 1–100. Contributors are Assets with active checks,
including those with missing evidence; the separate descendant count includes
reachable Assets without checks. Data Product aggregation is unchanged.

Traversal batches complete containment levels rather than querying per Asset.
It is bounded to 100 levels and 10,000 distinct Assets; exceeding either returns
an explicit 422 error rather than a silently partial quality summary. Only
current check evidence is loaded, never full result or assessment history.
Both standard and public URL families retain the existing deployment and
credential checks.

### Explain a score in the quality inventory

On the **Data Quality** overview, hover a Quality badge for approximately 200 ms
to open its score explanation. Move into the panel to review the current checks;
it closes approximately 150 ms after leaving both surfaces. Only one explanation
is open at a time. Enter or Space opens it from the keyboard, Escape dismisses it
and restores badge focus, and Tab reaches **View all checks**. Touch users can tap
the badge and tap outside to dismiss. The panel floats above the table, flips
below where needed, stays within the viewport and scrolls internally on short
screens without moving the inventory layout.

The explanation uses the inventory's **direct Asset assessment scope**, not the
sidebar's hierarchical summary. It shows current coverage and outcome counts
alongside up to five active checks in this order: fail, warn, technical error,
pass, not evaluated; names and IDs break ties. Missing, stale or incomplete
execution evidence is never labelled Passed. Measurements and thresholds use
provider metadata only; no units are inferred from check names. Structured
results are concise previews; full evidence remains available in the Asset tab.

`GET /api/data-quality/assets/{id}/score-details?offset=0&limit=5`
returns this explanation, including `scope: "direct"`, the total active-check
count and policy-classified current results. The limit is 1–5 with a nonnegative
offset. Its public alias is under `/api/public`; both retain existing deployment
and credential gates and send `Cache-Control: no-store`. The read uses the same
scoring and freshness policy as the inventory, loads no history, and does not
persist a new assessment. Complete evidence is classified in a bounded number
of queries before the priority page is selected, avoiding per-check requests.

Details load only after opening. Successful responses are cached locally for
30 seconds while that inventory row remains mounted; row refresh/unmount
invalidates the cache. Loading, no-check, unavailable-assessment and explicit
error/retry states remain inside the panel. **View all checks** closes it and
opens `#assets/{id}?tab=data-quality`.

The supplied [score-popover reference](design/data-quality-score-popover-reference.png)
is preserved separately from implementation captures. Run its live browser
regressions against the existing development seed:

```bash
cd client && ASSET_QUALITY_LIVE=1 npm run test:e2e -- e2e/data-quality-score-popover.spec.mjs
```

With the development application and existing quality demonstration seed running,
the read-only browser regression suite is:

```bash
cd client && ASSET_QUALITY_LIVE=1 npm run test:e2e -- e2e/asset-data-quality.spec.mjs
```

The sidebar and Product presentation regression is
`ASSET_QUALITY_LIVE=1 npm run test:e2e -- e2e/asset-quality-sidebar.spec.mjs`
from `client/`. It uses live database and empty-Asset summaries plus explicit
column-check and table-with-column-check API fixtures, because the current
demonstration seed has no column checks. These fixtures do not modify local
data. The backend hierarchy suite verifies actual column and parent aggregation
against an isolated application test database.

It exercises healthy, warning, critical and unassessed Assets, check dialogs,
history, deep links, retries and narrow/wide light/dark layouts. Save new browser captures under the project's ignored `test-results/` directory.

## Understand provenance and dates

The detail page shows source identity and synchronization dates under **Technical context**. Additional **Source / Provenance** information is available in the asset editor. An asset's origin is **Discovered** when source synchronization created it, or **Manual** when it was registered directly. Repeated discovery uses the object's source identity to update the existing record rather than create a duplicate.

| Date                              | Meaning                                            |
| --------------------------------- | -------------------------------------------------- |
| **First discovered**              | When the marketplace first discovered this object. |
| **Last seen / Last synchronized** | When a scan last reported the object.              |
| **Metadata updated**              | When the recorded technical metadata last changed. |

These dates describe catalogue discovery and metadata. They do not establish when the underlying data rows were refreshed or whether the data meets your quality requirements.

Where available, **Open in source** opens the external platform's link. The platform applies its own access permissions; a catalogue entry does not grant source access.

## Interpret asset status

| Status         | How to read it                                                                                                                         |
| -------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| **Active**     | The object is recorded as active in the catalogue. This alone does not certify its quality or authorise use.                           |
| **Deprecated** | The asset has been marked as deprecated. Discuss replacement and continued use with its owner.                                         |
| **Archived**   | The catalogue record is archived. Archived assets cannot be newly linked to products or other assets.                                  |
| **Missing**    | A qualifying completed scan no longer reported the discovered object within its scan scope. Investigate with the source administrator. |

Missing assets are retained rather than automatically deleted. If a later scan reports the object again, synchronization can return it to Active. A failed or incomplete scan does not mark unseen assets Missing. See [scan outcomes](source-systems.md#understand-scan-results) for the operational context.

## Review Data Ownership

Open **Ownership** to review the accountable person and the source of that assignment.

- A direct Data Owner assignment on the asset takes precedence.
- Without a direct assignment, the nearest containing ancestor's assignment applies. A column may, for example, inherit its table's Data Owner.
- Removing a direct assignment restores inheritance. If no containing ancestor has an owner, the asset remains unowned.
- Conflicting owners at the same nearest level are reported as an ownership conflict. An administrator must resolve the assignments or assign an owner directly to the asset.

Inheritance follows containment, not every relationship. A lineage connection does not transfer ownership. Assignments are not copied into every child record, and a child's own assignment remains its override.

Confidentiality follows a different rule: the **highest applicable classification
wins**, including over a lower direct label. Ownership's nearest-ancestor and
direct-override rules do not apply to confidentiality. See
[Confidentiality Classifications](classifications.md) for its five inheritance
paths, source explanations and administrator assignment controls.

Administrators can select an existing user in **Ownership** and save the assignment. **None — inherit from parent** removes the direct assignment. The displayed owner-since date reflects the applicable assignment, including the ancestor's date when inherited.

A technical asset's Data Owner and a [Data Product Owner](data-products.md#create-or-edit-a-data-product) are different responsibilities. Changing one does not transfer the other or reassign an existing contract approval.

Administrators maintain shared Asset Types, technical Relationship Types and Attribute Definitions through [Technical Catalogue Configuration](technical-catalogue-configuration.md). Changing a definition is separate from editing one Asset.

## Maintain the business description

### Export and import definitions with Excel

Signed-in readers can choose **Actions → Export definitions** to download an
Excel workbook immediately. Databases, Catalogs, Schemas, Tables, Views and
Columns are supported. The workbook includes the selected Asset and its supported
descendants through **Contains** relationships; lineage does not expand the scope.
Exports include all scoped Assets regardless of page filters or pagination.

The workbook has one worksheet and exactly these two column headers, in order:

| global_asset_name         | description         |
| ------------------------- | ------------------- |
| Exact exported Asset name | Editable Definition |

Keep names and headers unchanged. Names include the Source System code and
technical qualified name; Assets without a source locator use a Marketplace
Asset key. These are current names: after an Asset or source rename, export again.
Only existing Assets in the selected hierarchy can be updated. Missing rows never
delete Assets or definitions. Blank or whitespace-only descriptions preserve the
current definition. Text is trimmed and may contain up to 1,000 characters.

Asset managers can choose **Actions → Import definitions…**, attach one `.xlsx`
workbook, and select **Validate file**. The modal shows Excel row numbers for
errors and the current/proposed wording for a valid file. Unknown, ambiguous,
out-of-scope, missing or duplicate names; incorrect headers; non-text descriptions;
formulas; and insufficient editing authority block the whole file. External links,
macros and embedded objects are unsupported. Limits are 5 MB compressed, 25 MB
expanded and 5,000 data rows; larger hierarchies must be exported in smaller scopes.

Review the changed, unchanged and blank counts, then select **Import definitions**.
Nothing is saved during validation. Confirmation checks the same attachment, current
hierarchy and Asset versions, editing rights and Data Domain contribution settings.
If the preview expires after 15 minutes, an Asset changes or authority is lost,
validate again. All updates and their normal Asset history commit together, or
none do. Imported wording is curated metadata and is preserved by metadata scans.

The authenticated endpoints are `GET /assets/{asset_id}/definitions/excel`,
`POST /assets/{asset_id}/definitions/preview` (multipart `file`), and
`POST /assets/{asset_id}/definitions/import` (multipart `file` and the preview's
`token`). Validation returns rows, issues, counts and a token only for a valid file.
Confirmation returns the committed `updated` count; stale confirmations return
409 without updates. Invalid attachment types return 422 and oversized uploads 413.

An administrator can select **Edit asset** from the detail page to maintain its **Definition** and **Data asset owner**, then choose **Save changes**. The definition field displays its supported length limit. Review an error before retrying if the update cannot be saved.

The editor places **Asset information** beside **Data classification** and **Tags**
on wide screens, stacking these cards on narrow screens. Search existing active
Tags, select a result to add it, or remove a selected pill. Existing inactive
Tags remain visible and can be removed. This page does not create shared Tag
definitions; administrators create them through **Manage tags**.

**Save changes** saves changed asset details first, then the complete reviewed Tag
selection through the existing assignment API. These are separate transactions.
If Tag saving fails after details succeed, the editor explicitly reports the
partial save and retains unsaved Tags; retry does not resubmit saved details.
Concurrent Tag changes require **Reload tags** and confirmation before replacing
the draft. Cancel and navigation use the application's unsaved-changes dialog.

Classifications remain the four fixed confidentiality levels, not arbitrary labels:
an asset has at most one direct assignment plus inherited sources. Administrators
use **Manage classification** and its impact preview to save or remove that
assignment separately. Saving Tags refreshes effective classification because
Tag assignments can affect inheritance. See [Classifications](classifications.md).
The full-width **Logical representation** card retains its separate
**Save logical link** action and conflict protection.

This editor does not rename source objects, alter database columns or change source-system connection details. Source synchronization preserves curated descriptions and ownership rather than replacing them with each scan.

To give the asset broader business meaning, work with the relevant product editor to [include it in a Data Product](data-products.md#link-and-remove-data-assets) and associate the product with [Business Terms](business-terms.md). Each asset can belong to at most one Data Product. Linking a table does not automatically include its columns; removal of a product link leaves the technical asset in the catalogue.

## Explore relationships and lineage

See [Technical Lineage](technical-lineage.md) for a real canvas example, hop counts and step-by-step exploration guidance.

**Relationships** shows recorded incoming and outgoing connections. Containment explains where an object sits in a technical hierarchy. Technical lineage explains how data contributes to another object.

In **Lineage**, an arrow points from the upstream source to the downstream object that uses or derives data from it. Review upstream dependencies when assessing origin, and downstream dependencies when considering the impact of a change. The current supported lineage endpoints are tables and columns; catalogues and schemas provide surrounding structure.

Use the lineage controls to explore the available graph and inspect an object. A graph reflects recorded relationships, not a guarantee that every transformation or dependency in the platform has been discovered. An empty lineage view means no qualifying lineage is available to display.

Asset details and lineage help you assess suitability, but do not grant permission to use the data. Follow the product's [Data Use Contract process](data-use-contracts.md) for a particular [Use Case](use-cases.md).

Return to the [Marketplace guide](README.md), or continue to [Source Systems](source-systems.md).

## Data Custodian management

Administrators retain global Asset maintenance. A Data Custodian may create, edit,
archive and maintain ownership metadata and attribute values for Assets whose
Source system belongs to an assigned Application Domain or any descendant.
Authorization follows `Asset → Source system → Application Domain`; Data Domain
and Data Owner metadata do not confer this authority. Inheritance has no depth cap
and never flows to parents or sibling branches. Null Application Domains and
Assets without Source systems are outside custodian scope.

Moves require custody over both current and destination sources; relationship
changes require custody over all affected endpoints. Assignment, hierarchy and
source changes take effect on subsequent operations without an authorization cache.
The detail and edit screens use server-computed `data_asset` capabilities and hide
management when access is unavailable or revoked. Asset custody grants no permission
to edit Source Systems, Application Domains, custodian assignments or metamodels.
