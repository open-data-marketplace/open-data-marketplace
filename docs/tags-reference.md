# Tags implementation reference

Developer notes for shared Tags, assignment authorization, APIs and persistence. See [Tags and tagging](tags.md) for the current illustrated user guide. Validation sections below record the original implementation milestones, not a claim that those historical test totals describe the current release.

Tags are globally reusable metadata labels without categories or hierarchy.
The capability lives in `server/app/tags/`; `app/domains/` owns Data Domains.
Root/client/server AGENTS.md, existing models, policy/capability code, glossary visibility,
Application Domain custody, deletion services and audit hooks were inspected.
No applicable ADR files were found. No parallel role store or RBAC framework or new dependencies are introduced.
The CDE extension below expands the existing assignment-type constraint.

The Manage tags catalogue search keeps a thin, theme-aware focus border for
pointer and keyboard interaction, without an outer outline or glow.

## API

Every endpoint requires the existing human session authentication dependency.
The routes below are registered at `/tags`; the existing `/api` mount exposes
identical `/api/tags` aliases with the same dependencies and policies.

| Method | Path                                                   | Result                                                  |
| ------ | ------------------------------------------------------ | ------------------------------------------------------- |
| GET    | `/tags`                                                | Search/page global definitions                          |
| POST   | `/tags`                                                | Create global definition (201)                          |
| GET    | `/tags/{id}`                                           | Read definition                                         |
| PATCH  | `/tags/{id}`                                           | Update definition                                       |
| DELETE | `/tags/{id}`                                           | Delete definition and its assignments (204)             |
| GET    | `/tags/{id}/assignments`                               | Page accessible, existing assigned entities             |
| GET    | `/tags/entities/{entity_type}/{entity_id}`             | Page entity Tags                                        |
| POST   | `/tags/entities/{entity_type}/{entity_id}`             | Assign existing active Tag (201)                        |
| GET    | `/tags/entities/{entity_type}/{entity_id}/permissions` | Backend assignment decision and authorized scope labels |
| PATCH  | `/tags/entities/{entity_type}/{entity_id}`             | Atomically replace a reviewed selection                 |
| DELETE | `/tags/entities/{entity_type}/{entity_id}/{tag_id}`    | Remove assignment (204)                                 |

Definition searches accept `search` and optional `is_active`. Paged Tag APIs use
`offset >= 0`, `1 <= limit <= 100` (default 25), and `{items, total}` responses.
Definition search matches name, slug and description with literal wildcard handling.
Assignments accept only `{"tag_id": 12}`; they cannot create definitions, nominate
another assigning User or supply a domain as authority. Duplicate definitions or
assignments and attempts to assign inactive Tags return 409. Missing references
return 404, invalid input returns 422, and unauthorized edits return 403.

All six supported catalogue models currently have integer primary keys. Assignment
and response IDs follow those actual models. Polymorphic assignments store BIGINT
entity IDs; existing User IDs and `assigned_by` remain INTEGER for FK compatibility.

## Validation and persistence

Names are trimmed and limited to 100 characters. Slugs are trimmed, lowercased,
and whitespace/underscore/hyphen runs become one hyphen; the result must contain
only ASCII letters, digits and internal hyphens (maximum 120 characters).
Optional colors use `#RRGGBB` and normalize to lowercase. Descriptions are optional
and limited to 500 characters. Pydantic schemas share validation with ORM writers;
patch omission preserves stored values and explicit null clears optional fields.
MySQL checks enforce nonblank names, canonical slugs and valid colors for other
writers. Explicit MySQL 8 `utf8mb4_0900_as_ci` collation makes name and slug
uniqueness case insensitive and accent sensitive, independent of database defaults.

`TagEntityType` is the central target registry: `business_term`, `glossary`,
`use_case`, `data_product`, `data_asset`, `critical_data_element`. `targets.py` maps that vocabulary to
existing ORM models. The migration freezes its own historical vocabulary;
extending supported types requires a migration for the database check constraint.

The unique `(tag_id, entity_type, entity_id)` constraint prevents duplicate links
and its leading column indexes Tag lookups and the FK. The separate
`(entity_type, entity_id)` index supports entity lookups and cleanup. Tag deletion
cascades to assignments; User deletion clears assignment attribution. Both tables
inherit non-null, automatically maintained `created_at` and `updated_at` timestamps.
Migration `0067_shared_tags` follows `0066_business_values` and changes only these
new tables. Downgrade removes assignments before Tags and preserves prior tables.

## Authorization architecture and reuse

`CurrentUser` / `get_current_user` authenticates enabled human sessions and rejects
revoked accounts. Services also reject disabled/non-human callers directly.
Tag administration's `tags.manage` capability is the existing
`policy.require_admin` decision. The `tags.assign` capability is derived from the
existing governance policies for the resolved target; it is not a separately
grantable global write permission. No API or MCP grant bypasses target checks.

`authorization.authorize_tag_assignment` resolves target visibility/existence and
then delegates write decisions. Both creation and removal use this entry point:

| Role or authority    | Global definitions | Business Terms / Glossaries / Data Products | Use Cases                                                                | Data Assets                                                |
| -------------------- | ------------------ | ------------------------------------------- | ------------------------------------------------------------------------ | ---------------------------------------------------------- |
| Administrator        | Manage             | Assign/remove globally                      | Assign/remove globally                                                   | Assign/remove globally                                     |
| Data Domain Owner    | Read               | Exact responsible Data Domain               | Exact responsible Data Domain; existing canonical ownership also applies | Exact Source System Data Domain, or existing Asset custody |
| Lead Data Steward    | Read               | Exact responsible Data Domain               | Exact responsible Data Domain                                            | Exact Source System Data Domain, or existing Asset custody |
| Data Steward         | Read               | Exact responsible Data Domain               | Exact responsible Data Domain                                            | Exact Source System Data Domain, or existing Asset custody |
| Data Custodian only  | Read               | No edit authority                           | No edit authority                                                        | Assigned Application Domain and all descendants            |
| Other enabled reader | Read               | Read accessible entities only               | Read only                                                                | Read only                                                  |

Policies reused precisely:

- `policy.can_manage_business_term`: resolves the term's Glossary and its Data Domain.
- `policy.can_manage_glossary` and `policy.can_manage_data_product`: use their
  existing Data Domain responsibilities.
- `policy.can_manage_use_case`: retains its existing domain-governance and
  canonical functional-owner paths.
- `assets.access.can_manage_asset`: follows the persisted Source System and
  `application_domain_id` through `writable_source_ids` and
  `application_domains.scope.custodian_domain_ids`.
- `policy.can_manage_catalog_domain`: authorizes Tag-only Asset metadata through
  the persisted Source System’s exact Data Domain. This does not grant other Asset
  edits or derive authority from linked Data Products.
- `glossaries.repository.restrict_to_visible`: retains private Glossary and term
  visibility in SQL, including reverse-lookup counts and pagination.

Data Domain responsibilities (`data_domain_owner`, `lead_data_steward`, `steward`)
are exact-domain checks in `authorization.domain_scope`; parent Data Domain
responsibilities confer no child rights. The canonical Domain owner is normally
synchronized into its owner responsibility by existing workflows. Tagging adds no
fallback that repairs or bypasses inconsistent responsibility records.

Application Domain custody deliberately has different semantics. Existing
`descendant_domain_ids` expands the Custodian's assigned roots downward to every
descendant. Banking therefore includes Payments, SEPA and Lending; Payments includes
SEPA and excludes Banking, Lending and unrelated roots. Tagging reuses that resolver,
with no new traversal. A missing Source System or NULL Application Domain denies
custodian writes. Enterprise sharing, Source System application ownership, personal
Asset ownership, or a NULL Application Domain alone never grants custodian writes.
Administrators retain their existing global path. A separate valid Data Domain
responsibility on the Source System permits Tag assignment even without custody.
An Asset may expose both valid paths; the single global assignment is unchanged.
Missing both established paths denies access. General Asset editing still requires
its existing custody/administrator policy. External agents have no new Tag endpoints
or MCP tools; their independent grants are not converted into human privileges.

All enabled humans retain existing catalogue reads, except private Glossaries and
their terms. Private reads require administrator, Glossary ownership or exact-domain
governance. Hidden and missing entities both return 404. Reverse lookups join target
models and apply the same visibility before computing totals and selecting a page;
stale references are excluded. Entity names and counts cannot reveal private targets.

## Filtering

Existing list routes `/business-terms`, `/glossaries`, `/use-cases`, `/data-products`,
`/data-products/discovery` and `/assets` accept `tag_ids=1,2&tag_match=all`.
Repeated parameters (`tag_ids=1&tag_ids=2`) are also supported. At most 100 positive
IDs are accepted and duplicates are removed. `all` is the default; `any` matches at
least one requested Tag. Unknown Tag IDs match no assignment. Inactive Tags still
participate in historical searches because deactivation preserves assignments.

`filtering.tag_predicate` uses SQL subqueries, grouping and distinct Tag counts for
all-match. It never materializes the catalogue or multiplies entity rows through
joins. Existing authorization predicates, search/sort/pagination and response
shapes remain intact. Paged totals include the Tag predicate; existing Data Product
catalogue-wide facets retain their established global semantics.

## Transactions, cleanup and audit

Assignment services lock the target and Tag definition before writes. Definition
updates lock the Tag, serializing deactivation/deletion against assignment. Unique
constraints remain the final duplicate guard. Coordinating services commit and roll
back; repositories never commit. Database conflicts return sanitized 409 responses.

Polymorphic references cannot have a conventional FK to six different tables.
Existing deletion workflows therefore call `assignment_repository.delete_for_entities`
inside their transaction. It locks targets before removing assignments, coordinating
cleanup with assignment writes:

- `domains.repository.delete_domain_contents`: Business Terms, Glossaries, Use Cases
  and Data Products, including descendant Data Domains.
- `glossaries.service.delete_glossary`: the existing empty-Glossary deletion path.
- `data_products.service.delete_data_product`: the existing administrator deletion path.
- `assets.service.archive_asset`: the existing DELETE archives an Asset and now removes
  its Tag links in the same transaction.

Business Terms and Use Cases have no standalone physical deletion API; their physical
removal occurs through Domain deletion. Other lifecycle changes retain identities and
assignments. Failed deletions roll back cleanup and audit receipts together. Arbitrary
SQL deletion outside these application workflows cannot be protected by polymorphic
FKs; future physical deletion workflows must call this same cleanup primitive. No
background cleanup is used as the consistency mechanism.

The existing `audit.service.set_audit_actor` and ORM/bulk mutation hooks create
`AuditRecord` receipts atomically. Tag create/update/delete use standard operations;
deactivation is an update retaining `is_active=false`. Assignment creation/removal
retain actor, Tag ID, entity type/ID and timestamp in safe governance references.
Explicit assignment deletion during global Tag deletion is audited before the FK
cascade fallback. No separate audit subsystem or duplicate activity feed is added.

## Tags user interface

The client retains its existing Composition API, hash routes, generated OpenAPI
contracts, authenticated request helper, native dialogs and shared controls.
The actual shared design sources are `client/src/styles/tokens.css` and
`themes.css`; a separate `theme.css` was not introduced. There is no generic
`server/app/domains/tags/` tree because `app/domains/` already owns Data Domains.

Shared components live in `client/src/components/tags/`:

- `TagsCard.vue`: assignments, loading/error/empty/read-only states and backend
  capabilities. Present in Data Product, Use Case, Glossary, Business Term and
  Data Asset detail sidebars. Product and Asset cards follow Ownership; the Use
  Case and Business Term cards adapt their existing information rails. Glossary
  keeps its existing filters below a compact ownership/Tags rail.
- `AssignTagsDialog.vue`: paginated active global search, selected pills,
  backend-supplied authorization contexts, one atomic Save, retry and reload.
  Already-assigned inactive Tags remain selected and can be removed.
- `ManageTagsDialog.vue`: the same administrator-only global catalogue dialog
  from Manage Data Domains and Manage Application Domains. Search, status filter,
  pagination, create/edit, activate/deactivate and confirmed global deletion.
- `EditTagDialog.vue`, `TagPill.vue` and the shared
  [MarketplaceDialog](../client/src/components/shared/MarketplaceDialog.vue): validated definitions,
  luminance-based readable text, native focus trapping/restoration and busy states.

`client/src/services/tags.ts` uses the existing request helper and loads every
assignment page before editing. TypeScript models are generated from FastAPI with
`npm run generate:tag-types` while the development API is available. Ordinary
assignment dialogs never create tags. Management changes refresh the catalogue;
assignment saves return the committed selection directly to the card.

The new PATCH body contains `tag_ids` and `expected_tag_ids`. The service locks
the target, definitions and links, checks the complete baseline, validates every
addition, and commits all removals/additions together with existing audit hooks.
A concurrent selection change returns 409 before mutation. Failed saves retain
the draft selection; Reload explicitly replaces it with current server state.
Global name/slug uniqueness and existing 409 responses remain authoritative.

Usage counts are omitted because the existing Tag list response does not provide
them. No domain selectors, availability records, scope columns or hierarchy were
added. This UI extension requires no additional migration.

## Tag Detail and shared discovery

`#tags/{id}` follows Marketplace's existing hash routing, using the stable Tag ID.
The application mounts `SearchResultsPage.vue` with an optional `tagId`; its existing
sidebar, tabs, result rows, compact groups, pagination, URL query state, theme and
responsive behavior remain the implementation for both entry points. No duplicate
Tag search page, search engine, domain catalogue or assignment permission is added.
`TagPill.vue` exposes an opt-in link; all six `TagsCard.vue` callers enable it,
while assignment and administration dialogs retain their existing interactions.

The header retrieves the existing `GET /api/tags/{id}` definition, including
inactive Tags. New `GET /api/tags/{id}/results` returns the existing generated
`SearchResponse` contract. It accepts `entity_type`, repeated `content_types`,
`domain_ids`, `source_system_ids`, `owner_ids`, `statuses`, `offset` and `limit`.
The existing identity-only `/assignments` response is unchanged. No schema or
migration changes are needed, and no handwritten response types are introduced.

`search.service.search_marketplace` accepts an optional internal `tag_id`. It
checks the enabled human reader and definition, limits discovery to the six
assignment target types, and places a correlated assignment existence predicate
inside the shared entity query. Existing private Glossary/Business Term SQL
visibility therefore applies to results, counts and facets before paging. Joins
exclude dangling references; archived Business Terms and Assets are omitted.
Other lifecycle states follow existing catalogue discovery rules. Inactive Tag
assignments remain discoverable. Three previews per type and bounded pages of
20 results prevent materializing every assignment. Tag results sort by updated
timestamp descending, then identity descending for deterministic ties.

Asset Data Domain context uses its persisted Source System's `data_domain_id`.
Business Terms resolve their Glossary; other entities use their existing Domain.
Source System filtering applies only to Assets. Owner filtering follows existing
search support for Products, Terms, Use Cases and Glossaries; Assets have no
owner facet in this search contract. Combining an unsupported filter combination
returns zero results. Facets retain the existing disjunctive search convention:
a facet ignores its own selected values, but retains the Tag, read visibility,
other filters and selected result types. Tab counts retain the existing cross-type
count convention. Clear all resets optional filters and the tab, preserving the
Tag route. Unknown Tags show a not-found state; transient failures offer Retry.
Initial counts are withheld until loaded, and superseded requests are cancelled.

## Critical Data Element tagging

Migration `0070_cde_tag_assignments` extends the existing MySQL entity-type check.
It changes no assignment columns or existing records. Downgrade refuses to proceed
while CDE assignments exist, avoiding silent loss of metadata.

CDEs use the shared entity assignment routes and atomic PATCH selection. Their
permission decision delegates to `critical_data_elements.service.permissions.edit`:
exact designation-domain governance permits owners, Lead Stewards and Stewards;
enterprise designations require administrators. Custody of related technical
Assets grants no CDE permission. Retired designations retain Tags but are read-only.
The dialog displays the actual designation Data Domain from the backend decision.

The CDE detail page reuses `TagsCard` in the information column alongside Ownership
and the shared Classification card. Assignments are
directly attached to the designation, without inheriting its Business Term's Tags.
Clickable pills open the shared Tag Detail/Search Results screen, including its
CDE tab, three-row All preview, filters, facets, deterministic ordering and paging.
The enriched reverse endpoint is `/tags/{id}/results`; `/assignments` remains the
compatible assignment envelope and now resolves a CDE's canonical Business Term
name. Both queries apply Business Term glossary read visibility before counts or
pagination. Archived Terms are excluded from discovery, while historical detail
reads retain their labels, matching existing CDE search behavior.

CDE retirement is the supported lifecycle; there is no CDE DELETE API and the ORM
rejects physical deletion. Retirement preserves assignments. Future authorized
permanent-erasure code must use `assignment_repository.delete_for_entities` in the
same transaction before physical deletion, just as existing entity workflows do.
The helper now accepts CDEs and its rollback behavior is covered by MySQL tests.
Arbitrary external SQL still cannot enforce polymorphic referential integrity.

![Critical Data Element tag assignment showing designation scope](screenshots/cde-tags-assignment.png)
