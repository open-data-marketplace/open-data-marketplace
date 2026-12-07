# Comments implementation reference

Developer notes for discussion storage, authorization, APIs and revision handling. See [Comments and conversations](comments.md) for the current illustrated user guide. Validation sections below record the original implementation milestones. Migration `0073_cde_comments` subsequently extended the original four targets to include Critical Data Elements; Glossaries remain outside the comment scope.

## Existing architecture and reuse

The backend groups capabilities in packages such as `app/tags/`,
`app/business_values/` and `app/business_terms/`. `app/domains/` owns Data Domains,
so discussions live in `server/app/comments/`, without a nested domains directory.
Root/client/server AGENTS.md, the domain glossary, model registry, User relationships,
revision/versioning patterns, deletion workflows and audit retention were inspected.
No applicable ADR was present. The UI task found that only the preceding models
and persistence existed: there were no Comments routes, response schemas or
checked services to consume. Focused browser APIs were therefore added using the
existing visibility, governance, authentication and audit mechanisms. No new RBAC,
UI framework, dependency, Threads table or independent audit/versioning framework
was introduced.

Comments use the shared declarative `Base`: UTC-naive DATETIME timestamps,
initialized on construction and defaulted by MySQL, with automatic `updated_at`
maintenance. Both new tables end with required `created_at` and `updated_at`.
Comment and revision identities are BIGINT, following shared Tags; User references
are INTEGER to match the existing `users.id` rather than the proposed BIGINT.
The existing model registry supplies metadata to startup and Alembic.

`entity_types.py` derives the five supported strings from the existing
`TagEntityType` vocabulary. It includes `critical_data_element`, intentionally excludes Glossaries and does not
implicitly enable future Tag targets. There is no second independent enum.

Existing Business Term revisions are domain-specific snapshots with publication
states and properties; they cannot represent comment edits directly. Comments
follow their immutable-history pattern with a small dedicated snapshot model.
Versioned writes follow the explicit `row_version` pattern used by Business Values
and Business Terms. Checked HTTP services reuse `check_row_version` and existing
If-Match parsing; repositories themselves do not emit HTTP exceptions. Stale
discussion writes return HTTP 409; missing preconditions return HTTP 428.

## Files and storage

- `models/comment.py`: stable target/parent/author identities, content, moderation
  fields and row version; explicit parent and author relationships use `lazy=raise`
  to prevent unplanned recursive loading.
- `models/comment_revision.py`: previous body, its `revision_number` (the preceding
  Comment row version), editor and standard timestamps. Normal Session flushes and
  ORM/bulk updates/deletes reject modifications to existing revisions.
- `repository.py`: insertion, locked mutation lookup, transactional edit snapshots,
  soft deletion, paginated roots/replies, author projections and counts.
- `revision_repository.py`: internal ordered history reads and staged inserts.
- `entity_types.py` and `validation.py`: shared target vocabulary and plain-text
  validation shared with Pydantic request schemas.
- `migrations/versions/0068_shared_comments.py`: follows `0067_shared_tags`.

The persistence body supports trimmed plain Unicode text with 1–10,000 characters, excluding
unsupported control characters and content consisting only of whitespace or
invisible formatting/combining marks. Newlines and tabs are allowed. At four UTF-8
bytes per character this fits MySQL TEXT. Text is not HTML-sanitized or marked as
safe HTML; clients render/escape it as text. Reasons are optional,
trimmed and limited to 255 characters. Deleted bodies may be NULL for approved
permanent erasure, but active bodies cannot be NULL. The new browser write schemas
and inline composers enforce a stricter 5,000-character limit, preserving existing
stored content and migration history rather than rewriting the database contract.

## Constraints and indexes

| Table             | Enforcement                                                                                                                                                    |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| comments          | BIGINT primary key; required target type/ID and INTEGER author; positive row_version, default 1                                                                |
| comments          | Binary-collated target type plus CHECK restricting it to data_product, business_term, data_asset, use_case, critical_data_element (extended in migration 0073) |
| comments          | Body CHECK requires nonblank text of at most 10,000 characters, or NULL only on a deleted row                                                                  |
| comments          | parent_id → comments.id, ON DELETE RESTRICT; author_id → users.id, ON DELETE RESTRICT                                                                          |
| comments          | deleted_by → users.id, ON DELETE SET NULL, retaining the deletion marker if that moderator is removed                                                          |
| comments          | Index (entity_type, entity_id, parent_id, created_at, id); separate parent_id, author_id and deleted_by indexes                                                |
| comment_revisions | comment_id → comments.id and edited_by → users.id, both ON DELETE RESTRICT                                                                                     |
| comment_revisions | Unique (comment_id, revision_number), covering the comment FK/history lookup; index edited_by                                                                  |
| comment_revisions | Positive revision number and required nonblank TEXT body limited to 10,000 characters                                                                          |

MySQL rejects CHECK(parent_id <> id) because id is AUTO_INCREMENT (error 3818,
verified on isolated MySQL 8.4). The migration therefore omits that unsupported
CHECK. Normal ORM writes reject self-parenting before insertion/update and again
after insertion when a generated ID becomes known; failed flushes roll back.
Existing ORM identities cannot change entity, author or parent, preventing ordinary
reparenting/moves. This does not claim protection against privileged raw SQL.

Polymorphic target references cannot use conventional foreign keys to five target
tables. The parent FK ensures the parent exists, but does not prove it shares the
same target. The schema has no depth limit and no cascade on parent deletion.
Historical revision numbering gives deterministic edit order despite second-level
MySQL timestamp precision.

## Mutation and read contracts

Repositories never commit or roll back. Their callers must authorize first, bind
the existing audit actor and own commit/rollback. `edit_comment` locks/refetches the
current row, compares the mandatory expected row version, rejects deleted content,
stages the previous body/editor/version, updates the body, increments row_version
and flushes the coordinated writes. A normalized identical body is a no-op, not a
new edit. `StaleDataError` signals a competing committed version. A failed flush
requires caller rollback; snapshot and update roll back together.

`soft_delete_comment` uses the same lock/version check, records UTC deletion time,
moderator and optional reason, and increments the version. It preserves the stored
body, identity, parent and replies; editing/deleting it again is rejected. Normal
ORM edits also reject deleted body changes and resurrection. A soft delete does
not create a body revision because it is not a content edit.

`list_comments` returns root comments by default; supplying parent_id returns that
parent's immediate replies, always scoped to the requested target. It runs one
count and one joined page query. Author names are selected without loading User
secrets or responsibility collections. SQL CASE masks deleted bodies before rows
are materialized as immutable `CommentView` projections. Moderation reasons and
revision bodies are absent from those projections. Deleted parents remain as
body-less rows with their reply counts, used as API/UI placeholders.

Pages use offset >= 0 and limits 1–100, ordered by created_at then id ascending.
Totals include tombstones for stable thread pagination. Entity counts default to
active comments across all nesting levels, with an explicit include_deleted
option. Batched immediate-reply counts use GROUP BY parent_id. No recursive tree
load or N+1 author/reply lookup is required.

## Browser API and authorization

The authenticated `/comments` router receives the normal `/api/comments` alias.
All reusable services check enabled human identity and target visibility before
counts, reads or mutations. This preserves private Glossary/Business Term 404
semantics and protects direct Comment-ID requests. The supported operations are:

| Method | Path                                   | Behavior                                                                            |
| ------ | -------------------------------------- | ----------------------------------------------------------------------------------- |
| GET    | `/comments/entities/{type}/{id}`       | Roots, newest first; offset/limit (default 10, maximum 100)                         |
| POST   | `/comments/entities/{type}/{id}`       | Create a root or reply; author comes only from the session                          |
| GET    | `/comments/entities/{type}/{id}/count` | Authorized active count across all depths                                           |
| GET    | `/comments/{id}/replies`               | Immediate replies, oldest first, paginated; deleted parents remain readable         |
| GET    | `/comments/{id}`                       | Refresh a masked saved version after a conflict                                     |
| PATCH  | `/comments/{id}`                       | Author-only body edit, mandatory If-Match, immutable snapshot in the transaction    |
| DELETE | `/comments/{id}`                       | Scoped moderation, mandatory If-Match, optional private reason; returns placeholder |

Roots are the only automatically loaded page. Responses include safe author names,
body or NULL, timestamps, edited state, row_version, immediate reply counts and
server-computed can_edit/can_reply/can_delete actions. A page also supplies checked
viewer identity/name, can_post, root total and active comment_count. This avoids
fetching the current User independently for every Comments section. Snapshot bodies
and moderation reasons never appear in public responses.

Every enabled human who can read an entity may post. Only the original author can
edit its active comments; administrators and moderators cannot rewrite another
person's words. Moderation reuses `tags.authorization.can_assign_target`, which in
turn delegates to the existing catalogue governance and Asset custody policies:

The current `comments.service.can_moderate_target` additionally retains domain
moderation of archived Business Terms and retired CDEs even when their normal
metadata is read-only. CDE scope comes from the designation; enterprise CDEs
require administrator authority, and related Asset custody grants no CDE rights.

| Authority                                            | Moderation scope                                                                                                |
| ---------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| Administrator                                        | Existing global administrative scope                                                                            |
| Data Domain Owner / Lead Data Steward / Data Steward | Exact authorized Data Domain; Business Terms resolve through their Glossary, Assets through their Source System |
| Data Custodian                                       | Data Assets whose Source System is in an assigned Application Domain or its descendants                         |
| Other reader / author alone                          | No deletion authority                                                                                           |

Existing Data Domain responsibilities do not inherit to child Data Domains.
Application Domain custody does inherit downwards. Shared Source Systems and NULL
Application Domain associations do not themselves grant custody. A valid separate
Source System Data Domain responsibility can independently grant moderation.
General Asset metadata edit permissions are not widened.

Creation locks the target, validates same-target parent membership, rejects a
deleted direct parent and checks the ancestor chain iteratively for corruption or
cycles. New children cannot move existing comments. Editing and moderation use the
same target-first lock order before checking versions. Body and identity update
schemas reject author/target/parent injection. Target existence and permissions are
rechecked server-side regardless of displayed controls.

The database still cannot enforce polymorphic target FKs or same-target parenting.
Internal repository functions are not authorized public entry points and require
checked callers. Existing target deletion/archival services retain their previous
behavior in this UI extension; discussion history can remain stored for a removed
target, but every public read/mutation is then inaccessible (404). A permanent
history-erasure policy remains a separately reviewed maintenance concern.

## Client composition and interactions

`client/src/components/comments/CommentsSection.vue` is mounted at the bottom of
the primary Overview column for Data Assets, Data Products, Business Terms and Use
Cases. Asset Comments follow Columns. The existing Tags components and sidebar
positions are unchanged; no Comments tab or navigation redesign was added.

The client retains Composition API, existing hash routing, the CSRF-aware request
helper, generated OpenAPI types, InitialsAvatar and the existing native dialog
shell used by Tags. Shared design tokens remain in tokens.css/themes.css; new
Comments CSS is scoped by feature class names and uses the existing palette,
spacing, borders and typography.

- `CommentsSection.vue`: count, bounded root pages, Add action, inline new composer
  and loading/empty/error/success states.
- `CommentThread.vue`: author/time/body, backend-allowed actions, recursive lazy
  child pages, deleted placeholders and moderation confirmation. The component
  combines item/thread/actions rather than creating empty or purely forwarding
  wrappers. Indentation stops increasing beyond three levels and shrinks on mobile.
- `CommentComposer.vue`: one create/reply/edit form with focused textarea,
  5,000-character Unicode count/validation, busy and cancel states, retained drafts
  and explicit stale-version recovery. Ordinary conversations never open a modal.
- `composables/useComments.ts`: one entity-scoped state owner, abort/generation
  checks, stable-ID merging, expanded-page cache and local mutation reconciliation.
  Reply tails cannot skip older pages; stale reads cannot overwrite newer bodies
  or locally changed counts. Navigating to another entity clears the cache.
- `services/commentsApi.ts`: existing request helper plus generated schema aliases,
  bounded root/reply requests and If-Match writes. Regenerate contracts using
  `npm run generate:comment-types` while the development API is running.

Relative timestamps expose full UTC-based dates through semantic time elements and
accessible labels. Text is interpolated, never rendered as HTML. Inline forms
restore focus on completion/cancel. Moderation uses a keyboard-accessible native
summary disclosure and an existing confirmation shell with initial Cancel focus,
Escape handling and visible trigger/placeholder focus restoration. Reasons remain
private. Soft deletion replaces only the parent row and preserves expanded replies.

## Audit and retention

Existing audit hooks record changes and snapshots within the caller transaction
when `set_audit_actor` has been bound. The safe numeric reference allow-list gains
comment_id, parent_id, author_id, edited_by and deleted_by. Neither comment bodies,
revision content nor moderation reasons are copied into audit receipts. No
separate activity feed or audit table is added.

Normal moderation never physically deletes a discussion or its snapshots.
Required author/editor references use the existing restricted-history convention,
so removing an attributed User is restricted; suspension preserves their content.
There is no automatic expiry, new legal retention period or public purge API.
Approved permanent erasure must use the separate maintenance/operator path after
holds and retention decisions: clear a deleted current body, redact retained
snapshot text as required, or remove dependents in a reviewed order. Connection-
level SQL and privileged operators are outside ORM immutability hooks, as with
existing audit/revision infrastructure. Backups follow the approved retention
policy. No production privileges or maintenance operations are changed here.
