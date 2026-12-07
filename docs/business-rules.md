# Business Rule API

Business Rules are governed requirements, not executable Data Quality Checks.
Every version belongs to one Data Domain and holds a complete snapshot with its
own explicit Logical Entity, Logical Attribute and Data Quality Check mappings.

## Overview filters and totals

`GET /business-rules` supports independent optional booleans
`has_logical_entities`, `has_logical_attributes` and `has_data_quality_checks`.
Omit for Any, use true for Linked and false for Not linked. Filters combine
with AND and apply **after** resolving the maximum functional version for each
`rule_key`. A published predecessor never reappears when its latest version is
draft, moved to another Domain or has different relationships.

The page's `summary` contains `rule_count`, `domain_count` and
`linked_check_rule_count` for the entire filtered result set, not the requested
page. Summary and page counts use the same predicates and two SELECTs, without
joining association sets into a multiplicative result.

Enabled authenticated people share Data Domain and DQ Check catalogue reads.
Logical browse metadata is published-only: overview counts and presence filters
include explicit links only when the target's model/entity/attribute hierarchy
is published. Hidden logical associations cannot be inferred through a positive
count or Linked filter. Attribute links never imply Entity links. This overview
projection does not change immutable assignments or historical detail behavior.

The client catalogue is `#business-rules` under More. It uses bounded
25-row server pages, URL-preserved filters, a dedicated local decorative teal
SVG and generated OpenAPI contracts. Regenerate those contracts from `client/`
with `npm run generate:business-rule-overview-types`. Domain links use the existing
Domain screen. Authorized rows have right-aligned pencil and trash icon actions,
matching the Glossary table. The pencil opens the existing Rule editor.

The shared light/dark Rule identity tokens add 60 gzip bytes to initial CSS.
The approved sign-in CSS payload budget is 10,100 bytes, increased from 10,000
because the preceding baseline was already 9,996 bytes. The build still enforces
this budget. Discover's JavaScript budget is 100,300 bytes: the new navigation
and route add 243 gzip bytes to its 99,946-byte clean-HEAD baseline.
Sign-in JavaScript and Discover CSS budgets are unchanged.

## Routes

All routes require an enabled browser-session user and are also available through
the existing `/api` alias.

| Method | Route | Request | Response |
| --- | --- | --- | --- |
| GET | `/business-rules` | `BusinessRuleFilters` query parameters | `BusinessRulePage` |
| POST | `/business-rules` | `BusinessRuleCreate` | `BusinessRuleDetail`, 201 |
| GET | `/business-rules/{business_rule_id}` | Positive version-row ID | `BusinessRuleDetail` |
| DELETE | `/business-rules/{business_rule_id}` | Latest never-published draft version-row ID | 204, no body |
| POST | `/business-rules/{business_rule_id}/versions` | `BusinessRuleVersionCreate` | New `BusinessRuleDetail`, 201 |
| GET | `/business-rules/{business_rule_id}/versions` | Version-row ID, `offset`, `limit` | `BusinessRuleVersionPage` |

The overview selects the highest functional `version` for each `rule_key` **before**
filtering. Filters are `search` (name, code, rule key, description), `status`,
`rule_type`, `severity`, `data_domain_id`, `owner_id` and `steward_id`.
Search treats `%` and `_` literally. `sort_by` accepts `name`, `code`, `version`,
`status`, `severity`, `created_at` and `updated_at`; `sort_direction` is `asc` or
`desc`. Default sorting is name ascending with row ID as a stable tiebreaker.
Severity sorting follows low, medium, high, critical.

Both overview and history use `offset=0`, `limit=25`, with a maximum limit of 100.
History is newest first and resolves the entire stable history from any version ID.
Page responses contain `items`, `total`, `offset` and `limit`.
Overview items have Domain/person names and three relationship counts, but no
expression or relationship arrays. Detail includes expressions, direct relationship
summaries and `is_latest_version`, `latest_version_id`, `latest_version`.
History omits expressions and relationship arrays. Catalogue summary names are
read live; historical foreign-key assignments and Rule content remain unchanged.

## Creation and editing

Creation requires `rule_key`, `name`, `code`, `rule_type` and `data_domain_id`.
The caller supplies a trimmed, nonblank rule key of at most 100 characters.
An existing key, including a collation-equivalent MySQL identity, returns 409.
The server assigns version 1, no predecessor, current-user authorship and timestamps.
Creation responses use persisted timestamps so subsequent historical reads retain
the same values and precision.
Status defaults to `draft`, severity to `medium`.

Version creation accepts partial changes to content, code, lifecycle, Domain and
accountability. `rule_key`, version number, predecessor, creator and timestamps
are server-controlled and rejected in request bodies.

The addressed row must still be latest. The service locks that row and performs a
locking latest-version read within the transaction. The unique `(rule_key, version)`
constraint provides final race protection. Stale requests, duplicate versions and
recognized MySQL lock conflicts return 409; they are never retried from a newer
source. Every successful operation inserts a complete row with version N+1 and
`previous_version_id` pointing to N. No historical content or associations are
updated, including for publication, retirement or Domain reassignment.

Optional metadata can be cleared with explicit null. Required fields cannot be
null. Relationship fields have these semantics:

- Omitted: copy the previous version's set.
- Supplied: use exactly that set for the new version.
- `[]`: remove that relationship type from the new version only.

Relationship IDs must be positive, unique and bounded to 1,000 per collection.
Cross-model applicability is allowed. Attribute parents are not implicitly linked.
Copied historical links remain valid if the target later retires; newly supplied
logical sets must satisfy published Model/Entity/Attribute browse rules.
DQ mappings are optional and never create Checks or change their Asset ownership.
An unchanged snapshot/set, including a change reason alone or reordered IDs,
returns 422 rather than creating a duplicate version.

## Authorization and errors

Enabled users share catalogue reads across Domains, consistent with Domain and
governed metadata browsing. Management requires administrator access or an existing
exact-Domain steward, lead steward or Data Domain Owner responsibility. Neither
Rule owner/steward metadata nor Asset custody grants this authority. Reassignment
requires management of both source and destination Domains; hierarchy does not
expand scope.

New owner/steward assignments require existing enabled users. Logical associations
follow published browse visibility. DQ Checks follow existing shared Check/Asset
catalogue visibility; mapping a Check does not require modifying it.

Errors follow the application's `{ "detail": ... }` contract: 401 unauthenticated,
403 insufficient authority, 404 missing/unbrowseable targets, 409 identity/stale
version/reference races, and 422 invalid structure or no material change.
Creation, associations and audit receipts commit or roll back together.
Auditing uses the existing Data Domain subject vocabulary and references the
version snapshot without copying expressions or descriptions into audit content.

## Draft deletion

The trash action permanently removes a Rule's working history only when its latest
version is draft and no version has ever been published. Published and retired
requirements retain their history; use the existing version editor to retire them.
The overview's server-projected `can_delete` defaults to false and requires authority
over every historical Data Domain, not only the current assignment. Unauthorized
rows have no management controls; nondeletable managed rows show a disabled trash
action with an explanatory title.

Deletion requires confirmation naming the draft Rule and explaining removal of all
versions and applicability links. Logical Entities, Attributes and Data Quality
Checks are not deleted. The server locks and revalidates the reviewed latest version,
removes applicability before predecessor references, and retains audit receipts.
Stale or nondeletable versions return 409; missing authority returns 403.
Unexpected reference conflicts roll back the entire deletion. Success refreshes
the filtered totals and moves back a page if the deleted row was its last result.

## Query and client contracts

Overview uses a SQLAlchemy grouped `MAX(version)` join and indexed correlated counts
in the page SELECT. It executes two SELECTs, with one additional bulk deletion-eligibility
query when the page contains drafts, independent of page size.
Detail uses five SELECTs, history three, with no per-relationship/per-person queries.
New relationship IDs and accountability assignments are validated in bulk.

OpenAPI is the contract source. Existing
`client/scripts/generate-domain-type.mjs` can generate these schemas and their
referenced contracts. This backend-only implementation does not add generated
frontend clients, selector endpoints or UI. Existing Domain, owner-option,
published Logical Model/Entity/Attribute and DQ Check endpoints provide selectors.
The API requires the separately implemented `0117_business_rules` migration.

## Evidence links from a Data Quality Check

The Check detail modal shows current linked Business Rules before result history.
Links resolve the latest Rule version before inspecting mappings, so a historical
association never reappears after removal. Anonymous quality browsing shows a
sign-in action rather than exposing authenticated Rule metadata.

- `GET /business-rules/checks/{check_id}` returns a bounded `CheckBusinessRulePage`
  with Rule identity, name, description, Domain, lifecycle, version, and current
  management authority. `offset` defaults to 0 and `limit` to 25 (maximum 100).
- `GET /business-rules/checks/{check_id}/choices` accepts `search`,
  `data_domain_id`, `offset`, and `limit`. It returns latest unlinked Rules only
  in exact Domains the actor can manage. Search uses the existing literal
  name/code/key/description matching contract.
- `POST /business-rules/checks/{check_id}` accepts `target_rule_id` and optional
  `source_rule_id`, both exact reviewed version-row IDs. Omitting the source
  adds a link; supplying it replaces that one link. It returns the first page
  of committed links. Other linked Rules and other Check mappings are retained.

All three routes require an enabled authenticated user. Writes require management
of every affected Rule's Domain. Each affected Rule receives a new immutable
version, with all other content and applicability copied. Replacements commit
both successor snapshots and their audit receipts together, or neither.
Stale versions, already linked targets, missing source mappings and recognized
write conflicts return 409; missing records return 404. Identical source and
target IDs and targets at the 1,000-Check mapping limit return 422. The UI keeps
failed selections open, and requires reloading links after a version conflict.
No Check ownership, result history, or database schema is changed.

## Business Rule detail page

Click a Rule name in `#business-rules` to open `#business-rules/{version_row_id}`.
The read-only detail page presents the selected immutable snapshot's requirement,
expression and language, lifecycle, severity, Domain, accountability, explicit
Logical Entity and Attribute mappings, and implementing Data Quality Checks.
Check names and View check open the existing Check evidence modal. Links from a
Check's Business rules card now open this page rather than the Rule editor.

The page uses the existing authenticated detail, management-Domain and bounded
version-history APIs. Only a latest Rule in a manageable Domain offers Edit rule.
Historical versions have a banner linking to the latest snapshot; the version
selector and paginated history retain exact version-row destinations. A history
or authority lookup failure does not hide a readable Rule. Returning to Business
Rules restores remembered catalogue filters.

Attribute navigation resolves its published parent Model context on demand through
`/logical-entities/{id}/attributes`; it does not require or infer a separate Entity
mapping. No new server endpoint, write behavior, or database migration is required.

### Logical Data Model domain assignment

- Create/import and update require at least one of `data_domain_id` and `application_domain_id`; either alone or both are valid. Legacy unassigned models are preserved until explicitly assigned.
- Stewards, Lead Data Stewards and Data Domain Owners may set only their exact Data Domain links. Application Domain Owners and assigned Data Custodians may set only their exact Application Domain links. Administrators may set either.
- Either responsible team may import updates to model contents, preserving links it cannot change. Changing or removing a link requires authority in its current and replacement domains. Permissions are rechecked at preview and confirmation.
