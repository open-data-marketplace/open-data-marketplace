# Rule-connected Filter Groups

A Filter Group connects to one stable logical **source-level catalog inclusion rule**. That rule supplies both the catalog scope and its Data Domain assignment. New catalogs matching its expression automatically enter the group scope; no exact boundary grants are required.

A group has an explicit administrator-maintained editor list. Authorized users can preview, validate and immediately save **additional exclusions** for connector-supported catalogs, databases/schemas or tables (including views and their columns) within that scope. They cannot broaden source inclusion, change Data Domain assignments, override source exclusions, configure connections, add editors or start source-wide scans.

## Source-level conflict validation

The administrator's source catalog-rule editor stages changes locally using **Stage rule**. **Validate staged rules** checks the complete candidate without saving; **Publish** saves the complete batch, validates and publishes it without a separate policy-review screen. Success returns to the Source System overview without starting a scan; errors stay on the mapping screen. Actual Data Domain handovers retain their targeted ownership confirmation. The shared backend checks the complete proposed source policy before writing, including conflicts already elsewhere in the policy, edits replaced by stable logical key, and newly enabled entries. Source-policy row/revision locks make local projections and preview advisory: publication always revalidates, and stale revisions return409 without altering stored rules. Unfinished editor content is never executable. Included, Excluded, Conflicts and All are read-only overviews; only Needs review offers catalog selection. Published policy versions and queued scan snapshots remain immutable. Mapping-group Additional filters retain their separate immediate-save behavior.

Distinct Unity Catalog Mapping rules must not overlap, even when actions or Data Domains agree. This includes future-only intersections. Mandatory exclusions remain an execution veto, not an authoring precedence rule. Exact names within one logical rule do not conflict with each other. Other connectors retain the existing legacy advanced exact-override behavior.

Exact, Glob and legacy bounded Regex keep their stored values `exact`, `glob`, `regex`. Current Unity Catalog editors offer Exact and Glob. Exact against any accepted expression uses the scanner matcher. Future intersections for literal/star/question-mark globs and literal/dot/dot-star regexes use bounded language analysis over supported catalog-name lengths. Character-class globs, more complex accepted regex constructs or analysis-budget exhaustion may be unverifiable; distinct logical Mapping rules then block with **Cannot verify overlap**, even with empty discovered inventory. A verified discovered witness can confirm an overlap, but an empty inventory never proves disjointness.

Refreshing inventory invalidates publication readiness until the complete snapshot has loaded successfully. A failed refresh preserves local rules and unfinished form values, but dismissing its error never makes the retained snapshot publishable. Retry fetching restores readiness after successful classification.

Structured conflict responses identify rule names, match types, expressions, destinations, applicable Filter Groups and verified example names when available. The same checks cover catalog operations, whole-policy writes and publication; reordering rules does not resolve an overlap between distinct Mapping rules.

## Inheritance and evaluation

An inclusion such as “Include `banking_*` and assign to Banking” can have one connected “Banking catalogs” group. With no published group policy, or with an empty policy, the source rule applies unchanged. The group does not need to duplicate the inclusion or its assignment. Source exclusions remain mandatory.

Published group filters narrow scan eligibility without changing the configured mappings. Overlapping exclusions combine: removing one does not restore eligibility while another still matches. They are not conflicting Mapping rules. Excluded Assets retain identity, history and relationships, and ordinarily retain their resolved Data Domain. A Unity Catalog administrator can choose **Suspend inherited Data Domain while excluded** on a Schema filter. Matching Schemas and descendants become effectively unassigned unless they have an explicit Asset assignment. Removing or disabling the last matching suspension restores inheritance, even if an ordinary exclusion still applies. Delegated editors cannot change a suspension filter. Discovery and new-selection results hide excluded Assets; direct reads still require authorization. A Schema filter may apply across the group's Catalogs or name one exact canonical parent Catalog. Broad filter expressions remain clipped to the connected source rule on every evaluation, including future names.

The connection uses the source-local logical rule key rather than a version-specific rule-row ID. Publishing an unchanged inclusion in a new source-policy version preserves this relationship, and newly discovered catalogs follow its already-approved pattern. Connected scope and assignment changes, disabling, conversion and removal are rejected by whole-policy writes as well as the catalog editor. An administrator must first explicitly reconnect or remove the Filter Group. Disabling the group itself suspends its extra filters while preserving the source inclusion and assignment.

Two active groups cannot be connected to potentially overlapping inclusion patterns. Creation, reactivation, reconnection, source-policy saves and publication reject overlap, including future names. Bounded overlap analysis treats an uncertain result as requiring administrator resolution. Worker evaluation also holds ambiguous matches out of scanning.

## Permissions

| Operation                                                                    | Authority                                                                             |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Configure source connections, source rules and schedules                     | Administrator                                                                         |
| Create or update groups, connect source inclusions, enable/disable filtering | Administrator                                                                         |
| Replace authorized editor list                                               | Administrator                                                                         |
| Remove a Filter Group                                                       | Administrator; current revision required                                             |
| Read a group                                                                 | Administrator or explicit member of that group                                        |
| Read memberships, historical policies, activity and group scan history        | Administrator                                                                         |
| Preview/validate/save/remove exclusions                                | Administrator or enabled explicit member, while group and source inclusion are active |
| Start a configured source scan                                               | Existing source-operation authority; membership alone grants none                     |

Application Domain responsibilities confer no implicit group authority. Disabled accounts are rejected and memberships are checked live. A user cannot gain editing rights by guessing a sibling group or source ID. Contribution feature restrictions remain scoped to the inherited Data Domain.

The existing **Filter Groups** source tab is available to administrators and users
with at least one explicit membership on that source. Members may belong to
multiple groups; collection queries, workspace counts and sidebar search include
only their accessible groups. An inaccessible group bookmark is unavailable, not
silently replaced by the first group. With no requested group, the first accessible
group in the existing ID ordering opens Catalogs & schemas.

Restricted members see **Catalogs & schemas** and **Additional filters** only.
Authorized users, membership counts, History and group administration remain
administrator-only. Member responses contain no membership identities; policy
collections return only the active configuration. Historical published versions,
audit activity and group scan history are not available to members, including
through direct requests. Legacy draft operations remain available for the member's
own drafts. Source-context browsing remains administrator-only even if a member
submits `context=true`. Ordinary source/Asset catalogue read permissions are unchanged.

The Unity Catalog development seed gives the first Banking demo editor explicit
membership in both Banking and Finance groups, retaining a third inaccessible
Customer group for authenticated access-boundary checks. No application role or
username is used to grant implicit group access.

The Source systems management overview includes explicitly authorized sources
alongside the user's existing owned Application Domain branches. Its totals and
pagination use the same union. The `access_filter_groups` effective capability
exposes this navigation independently of source editing, description and scan
permissions; Filter Group membership grants none of those operations.

## Publication and execution

Draft and membership writes acknowledge the current group revision. Publication requires a preview token binding the draft, all connected group versions, current source policy, discovered inventory and retained Asset state. Source publication previews include inherited scope and assignment changes. Stale reviews are rejected.

Enqueue pins the immutable source-policy version plus group source-rule keys and published exclusion policies. Workers evaluate these snapshots rather than current editor input. Filter Group creation, editing, membership changes, deletion and filter saves do not acquire the source execution lock or require idle jobs. All configuration transactions share a separate per-source configuration lock, including source-policy saves/publication, before any source or group row locks. This prevents concurrent groups from reconciling Assets against stale combined settings and prevents publication from orphaning a concurrently created group. Changes reconcile retained Assets through the existing bounded Asset history workflow where applicable, resolving connector profiles once per operation. A running scan stops at its next safe fenced transaction boundary when its pinned Filter Group revisions change; removing exclusions never expands that running scan. Ordinary database row contention may still delay a change. Source connection and source-policy execution safeguards remain unchanged. No additional credentials or scan scheduler is introduced.

Creating an empty Filter Group does not reconcile retained Assets: it cannot
change scan eligibility or Data Domain assignments. Existing Asset group
provenance is retained until a subsequent scan or configuration change requiring
reconciliation; group workspace decisions and queued scan snapshots use the
current connection immediately. Group updates and group deletion retain their
existing reconciliation behavior.

Immediate filter saves compare the previous and new filtering decisions before
capturing history or writing retained Assets. Additions, edits and removals update
Assets whose eligibility or matched filter changes, including changes to filter
content or position. Unchanged Assets retain their assignment timestamps and last
effective policy provenance until a later scan or full reconciliation. The saved
filter version, live workspace decisions and newly queued scan snapshots are
current immediately. Changed Assets retain complete previous-state history, and
activation plus reconciliation still commit atomically under the per-source
configuration lock. The legacy preview/publish workflow retains full reconciliation.

## Workspace and API

Open **Source System → Filter Groups** at `#admin/technical-metadata/source-systems/{id}/filter-groups`. The Mapping rules viewer links each inclusion directly to its Filter Group, or offers **Create Filter Group**. Creation chooses a published inclusion. The group workspace displays its connected rule, inherited Data Domain, currently matching catalogs, authorized users, additional filters and policy history. Authorized users shows current members with initials and direct Data Domain/Application Domain responsibility labels. Administrators add people through a bounded searchable dropdown; existing members and disabled accounts are not offered as new choices. Add/Remove stage the list, and Save authorized users applies it. Domain labels provide context and confer no implicit group authority.

Each group card has administrator-only edit and delete actions. Delete requires an HTML confirmation. Removal revokes membership and stops applying the group filters, restoring source-level behavior. Published policies and historical scan snapshots are retained; source rules and Assets are not deleted. The same source inclusion and group name can be reused for a replacement group.

The backend API uses `/source-systems/{system_id}/filter-groups`. Clients use `filter_group_id`, `filter_group_policy_id`, `filter_group_rule_index`, `filter_group_name` and `filter_groups`. OpenAPI remains the client contract source.

The `FilterGroup`, `FilterGroupMember` and `FilterGroupPolicy` models use `source_filter_group`, `source_filter_group_member` and `source_filter_group_policy`. The five-revision fresh-install baseline creates these tables, Asset columns, constraints, indexes, sequences and policy guards directly under their final names. Deploy matching backend/client artifacts after `uv run alembic upgrade head` on an empty catalogue. Retaining an older PostgreSQL catalogue requires a separately reviewed transition, not a stamp or reset.

Immutable audit receipts and version-1 Asset history retain their original recorded keys. History readers recognize both generations without rewriting evidence. Scan decisions use `filter_group_id`.

- `GET/POST /`, `GET/PUT /{group_id}`: authorized groups and configuration.
- `GET /workspace/summary`: visible groups and administrator inclusion choices.
- `DELETE /{group_id}?revision={revision}`: retire the group, revoke its members and reconcile Assets to source rules; repeated removal returns404 and stale revisions return409. Queued/running scans or source execution ownership do not block removal.
- `GET /{group_id}/member-options?search={query}&limit={limit}`: administrator-only enabled-user search with distinct direct domain and ownership labels; limit defaults to20 and is capped at50.
- `PUT /{group_id}/members`: administrator-only, revision-guarded replacement of explicit editors.
- `PUT /{group_id}/filters`: immediate, atomic save of `settings`, `group_revision` and `active_policy_id`; stale versions or changed membership return409, invalid expressions or inherited scope return422. Exclusion filters may overlap. Immutable saved versions retain internal `published` status for scanner/history compatibility. Existing legacy draft endpoints remain available for earlier callers but are not used by the workspace.
- `GET/POST /{group_id}/policies`, `PUT/DELETE /{group_id}/policies/{policy_id}`: administrator history, member active configuration and guarded own drafts.
- `GET /{group_id}/decisions`: scoped, filtered and paginated container decisions.
- `GET /{group_id}/policies/{policy_id}/rule-test`: actual filter matches inside inherited scope.
- `POST /{group_id}/policies/{policy_id}/preview`, `GET /{group_id}/policies/{policy_id}/impacts`, `POST /{group_id}/policies/{policy_id}/publish`: authoritative review and publication.
- `GET /{group_id}/runs`, `GET /{group_id}/activity`: administrator-only scoped execution and audit history.

The source-level rules dialog combines the inclusion and assignment records sharing one logical key into one Include & assign row, with its Data Domain and Filter Group. Exact bulk catalog selections remain one logical row with every expression visible; counts and search use these logical rows. The published-rules API retains its underlying scope/assignment records and direct Filter Group links. It does not infer group ownership from Application Domains or overlapping inventory. The old scope-grant and domain-grant configuration APIs are removed.

## Fresh-install schema

The catalogue phase creates explicit editor memberships and rule-connected groups without obsolete scope/domain grant tables. No historical development-group reset or Asset provenance backfill runs during fresh installation.

Groups have a nullable retirement timestamp. The relationship/index phase creates partial unique indexes for current names and inclusion connections; the protection phase installs immutable policy and same-group active-policy guards. Baseline downgrades refuse all retained business data, including removed groups and saved policies.

## Additional filter editor and read-only preview

The Additional filters tab has a selectable list and an editor, with New filter on the list and Preview filter beside Validate and save. Preview opens a modal over the unchanged editor; it never creates a draft, saves form values, publishes or starts a scan. Validate and save validates the expression and inherited scope, then immediately activates the saved version and reconciles retained Asset eligibility in one transaction. Removal also applies immediately. There are no draft, discard or publish steps.

Current Unity Catalog editors offer Exact and Glob only. Opening Additional filters
never changes saved exclusions. An authorized editor can explicitly choose
**Remove legacy Regex filters** and confirm the warning that removal may broaden
scan scope. The same revision-guarded, versioned save preserves other filters.
Cancellation preserves the saved version. Failed removal stays explicit and can
be retried; editing remains blocked until it succeeds. Read-only users are directed
to an authorized editor. Historical versions and pinned scan snapshots retain their
original expressions for audit and are never rewritten.

`POST /source-systems/{system_id}/filter-groups/{group_id}/filter-preview` accepts `candidate`, optional `existing_filter_id`, and optional `policy_id`. An edited candidate replaces its stable filter ID; a new candidate is appended. Without a policy ID, the server uses the group's active saved policy, ignoring legacy drafts. Read access requires this group's explicit membership or source administration. Immediate saves require active editor authority. The old saved-rule test endpoint remains available for existing callers.

Counts share one population: known metadata of the selected target inside the connected source inclusion, evaluated against source rules and the candidate plus the other saved filters. Catalog previews count catalogs; database/schema previews count their namespace; Table previews count both tables and views. Parent exclusions propagate to descendants. Mandatory source exclusions take attribution precedence. Each result set returns at most 25 records in canonical identity order. Incomplete namespace coverage or the 50,000-record processing limit yields unknown full totals with labeled known counts; the snapshot observation timestamp is shown. No remote discovery or scan is attempted.

Targets follow the registered connector's namespace profile; individual table filters are exposed for table connectors, not collection connectors. Filter Groups still require a catalog inclusion, so database-only connectors cannot currently create a delegated group. Table/view exclusion and column inheritance use the same name ancestor in preview, reconciliation and scan execution. Match expressions apply to the case-sensitive simple name. Exact compares the whole name; Glob uses Python `fnmatchcase` (`*`, `?`, character classes; use `[*]` for a literal asterisk). Legacy API and historical Regex (bounded) expressions use full-name matching, so a prefix example is `^tmp_.*`. Their existing restrictions remain: no groups, alternation or backreferences and at most one repetition. Parent constraints use the exact canonical immediate-parent URI with URL-encoded path segments.

## Filter Group History

History keeps compact policy-version rows, a paginated audit table and separately loaded group scan results. View filters selects the exact recorded version, as a read-only historical version, including after reload. Scan results read both retained `mapping_group_results` and current `filter_group_results` without rewriting scan JSON; the source header's last-scanned indicator is independent.

The existing `GET /source-systems/{system_id}/filter-groups/{group_id}/activity` list contract retains its original fields and adds optional `category`, `label`, `policy_version` and curated `details`. An optional `category=all|filter_policies|filter_group|authorized_users` query filters before offset/limit pagination. Ordering is newest timestamp, then descending event ID for ties. Deleted policy/member receipts remain discoverable through their recorded source/group association. Administrator authorization applies to every page and category; explicit editors cannot read this history.

Expanded rows use only captured before/after values. Stable filter IDs identify edits; exact unchanged snapshots and unique legacy names handle older receipts conservatively. Ambiguous legacy bulk keys never invent edits. Unavailable or omitted values remain absent, and summary-only records stay unexpanded. The projection includes only filter name, target, match, expression, enabled/parent context and approved group/member fields; raw audit payloads and unrelated private fields are not returned. Actor identities remain linked to their recorded IDs, with directory display names when available. No new audit capture or schema migration is needed.

## Offline enterprise demo inventory

The complete `scripts.seed_demo` replaces the eighteen synthetic `dap_*` Source
Systems with `unity_catalog_domain_demo` (Enterprise Unity Catalog demo). It keeps
all eighteen Data Domains, their Application Domains and ownership assignments.
The shared source has no default Data Domain or live connection credentials;
normal published rules assign each catalog and its descendants. Technology and
IT Services retains platform custody; explicit Filter Group membership delegates
filter editing independently of that Application Domain.

The administrator policy contains eighteen logical Include & assign rules, one
per domain, and the mandatory `banking_quarantine` exclusion. The Banking
inclusion groups exact demo catalog names so its scope stays disjoint from
quarantine. Country patterns use
`be_*`, `cz_*`, `gr_*`, `hu_*`, `pl_*`, `ro_*`, `sk_*` and `es_*`; Human Resources
and Information Technology use `hr_*` and `it_*`. Product reference catalogs use
the same domain prefixes. Existing standalone Unity/CRM and PostgreSQL fixtures
remain separate and retain their lineage and quality demonstrations.

Banking, Customer and Finance Filter Groups each have two existing demo users as
explicit editors. Their policies are saved, previewed and published through the
same services as the application, with an editor publishing the exclusions:

| Fixture | Outcome |
| --- | --- |
| `banking_sandbox/live/events` | Excluded catalog; Banking assignment retained |
| `banking_payments/test_integration/events`, `banking_lending/test_quality/events` | Group-wide schema Glob exclusion |
| `banking_payments/scratch/events` | Catalog-specific schema exclusion |
| `banking_lending/scratch/events` | Included; the other catalog's filter does not apply |
| `customer_services/tmp_work/events` | Excluded by bounded Regex `^tmp_.*` (the evaluator matches the whole name) |
| `customer_services/attempts/events` | Included nonmatching Customer example |
| `finance_reporting/test_extract/events` | Excluded Finance test schema |
| `banking_quarantine/live/events` | Administrator exclusion remains authoritative |
| `research_lab`, `external_exchange`, `unclassified_archive` | Unresolved catalogs with retained schemas, tables and columns; ineligible |

The fixture Assets carry `unity_domain_demo_retained: true` and a fixture note in
metadata. They represent previously imported offline snapshots, including Assets
that a new scan would skip. Before and after delegated publication, the seed
checks stable IDs, effective Data Domains, containment relationships and retained
history IDs. Publication changes scan eligibility without removing those records.
The final verifier also checks every domain inclusion, group connection,
membership, published policy and representative descendant decision.

Products, Business Rule check bindings, logical implementations, Data Issues and
quality plans resolve Assets by their catalog identity and effective Data Domain,
rather than treating source custody as domain ownership. Tables stay under
Schemas. `scripts.seed_dap_database_hierarchy` is retained only as a read-only
compatibility validator and is no longer part of the complete seed.

For an **existing isolated disposable PostgreSQL database**, from `server/`:

```bash
DB_NAME=marketplace_unity_seed_test uv run alembic upgrade head
DB_NAME=marketplace_unity_seed_test uv run alembic current
DB_NAME=marketplace_unity_seed_test uv run python -m scripts.seed_demo --confirm
```

Configure its host, port and credentials through the usual `DB_*` environment
variables. Start acceptance with an empty database. If any migration, seed or
verification fails, reset only that disposable database and repeat all three
commands. Running an individual phase does not satisfy complete-seed acceptance.
