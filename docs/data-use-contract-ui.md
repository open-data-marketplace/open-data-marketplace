# Data Use Contract ODCS workspace

Open a Data Use Contract to review the Use Case, requested Data Products
and approval state. Use **View contract scope** to read the saved scope.
From **Revisions**, open a retained revision and use **Changes** to compare
the recorded YAML with a previous version. Use **My tasks** when you need
to review and decide an assigned owner approval.

![Data Use Contracts overview](screenshots/data-use-contracts-overview.png)

## Review and authorization

The detail API now returns `data_products[].can_edit_scope`, defaulting to false.
The service computes it from the copied per-product approval assignment using the
existing authorization policy, a pending approval, a proposed contract and a
captured current revision. A Product's current catalogue owner is never substituted
for its assigned approver. Matching the frontend session is insufficient.

The UI enables an editor only when that capability is true **and** the selected
snapshot is the current revision. Other products and all historical snapshots are
read-only. The server independently authorizes every mutation and validates Asset
membership, requested boundaries, policies, predicates and revision concurrency.
Administrators may edit each assigned Product scope through the same validated addendum
service. The detail API exposes `can_admin_approve` separately from the owner's
`can_review` capability: an administrator approves through the explicit override
confirmation, with a mandatory reason, rather than impersonating the owner.
The copied owner remains unchanged; addendum revisions and approval provenance
identify the actual administrator. Single-Product boundaries, stale revision
checks and invalidation of affected approval fingerprints apply equally to administrators.

Both the My tasks usage-review dialog and the administrator's **Approve data
product usage?** dialog use `--usage-review-dialog-width` (70rem), capped to the
viewport with internal scrolling. The administrator dialog exposes Include /
Exclude / Mask dropdowns, the approved masking-policy picker and table-level
structured row filters when `can_edit_scope` is true. Selections and the
**Reason for changes or rejection** form the addendum. **Approve usage** saves
that addendum and approval atomically; there is no separate Save addendum button.
Scope edits require a motivation before approval is enabled. **Validate policies**
is an optional, read-only preview; approval always validates on the server.
Closing asks before discarding unsaved changes.
The administrator dialog has a top-right close icon matching Settings. It uses
the same discard protection as Cancel and Escape and is disabled while approval
is being saved. Its content scrolls inside the rounded outer shell so native
scrollbars do not square off the right-hand corners.
The **Administrator approval reason (required)** field appears only for
administrators and remains separate from the addendum motivation. Normal assigned
owners can also open the Overview approval dialog through their pending status,
without an administrator reason. The selected revision and fingerprint are refreshed after saving. Historical
contracts without captured ODCS revisions explain why policy controls are unavailable;
the UI does not invent an original requested schema. The test environment must run
matching client/API code and have applied its Alembic head before using these controls.

Every product card shows its domain, full expandable description, copied owner,
approval state, table/column counts and captured addendum count. Requested schema
objects stay visible after exclusion. Stable binding IDs resolve their original
names, descriptions, logical/physical types, classifications and physical location
from the selected ODCS; the explorer never regenerates schema from live metadata.
Source-qualified locations remain visible alongside the captured physical name.
Table expansion, product disclosure, search and projection filtering are local view
state and survive normal saves. Owner editors remain mounted during current
snapshot refreshes and are disabled until revision consistency is restored; a
confirmed departure releases the draft rather than retaining discarded edits in
a hidden section. Other owners' tables start collapsed.

Column decisions are Include, Exclude or Mask. Exclude table output changes its
requested descendants without touching catalogue Assets. Masks come only from the
server catalog. Currently that registry supports reviewed `redact` version `1`
with a replacement parameter and string output. The UI does not advertise
unsupported tokenization, email masking or hashing and accepts no executable SQL.

Row restrictions remain attached to tables. The existing typed predicate editor
supports backend-allowlisted operators, AND/OR and nested groups. A requested column
excluded from output can still be used in a predicate. Validate policies requests
the backend preview; the displayed WHERE clause and parameter values are read-only,
never an executable input. Validation errors display field paths/messages while
omitting rejected inputs and private exception context.

Approving staged scope changes requires a reason and successful server validation.
The server creates one immutable approval snapshot containing the addendum and its
before/after evidence, in the same transaction as the decision. Only
actually edited policy explanations acquire the new reason; unchanged columns
retain their previous provenance. Approval is disabled while scope edits lack a
motivation. The baseline revision and fingerprint protect against stale writes;
the saved approval fingerprint covers the resulting, server-validated selections.
Unchanged owner approvals do not require a motivation or administrator reason.
Rejection requires a reason. The existing My tasks decision
dialog retains pending-owner decisions after another Product rejects; editing
addendums in this workspace is limited to a proposed Contract. Stale writes retain the local
edit and ask for an explicit refresh/review; refresh or navigation protects unsaved
work using the existing confirmation guard. Confirmed navigation discard releases
the owner editor so a hidden retained page cannot resurrect its discarded policy
draft. A refreshed scope that observes another owner's newer revision also
synchronizes the consolidated history and approval capabilities before editing
continues.

## History, comparison and lifecycle

Current, approved effective and implemented revision pointers are distinct. Before
final approval, approved output counts remain zero. An approved ODCS with no
implemented pointer is labeled **Not provisioned**. During amendment review the
previous effective specification remains separately accessible.

History shows persisted revision numbers, event types, actor identity, timestamps
and summaries. Known requesters/owners receive their contract-participant names;
other recorded actors retain explicit User/Agent IDs. Missing provenance is not
invented. Pagination exposes older revisions rather than truncating history. The original request, effective and implemented pointers remain available independently of the first history page.

Comparison calls the backend for any selected pair, grouping the returned changes
by Product, table and column IDs. Before is red, After is green, excluded output
remains red, and masking changes use amber with readable labels. Structured values
remain available in a disclosure. Added/removed/modified row filters, schema/type/
location/classification changes and usage conditions follow the server result;
Vue does not calculate an authoritative diff. Unchanged approval events can report
no semantic changes, and incomplete historical mappings are labeled explicitly.
Requested vs Approved uses the effective pointer; Previous vs Current uses persisted
revision numbers. Load older history when a desired pair predates the loaded page.

## Complete YAML

View as ODCS opens a large native modal with a dimmed background, revision selector,
ODCS version/validation badges, comparison action, search, escaped syntax coloring,
line numbers and internal scrolling. It is read-only. Switching revision fetches its
persisted document and disables exports while loading. Failure offers retry without
retaining a stale document under a new revision label.

The persisted representation includes both the ODCS JSON document and its immutable
`odcs_yaml` artifact. The viewer, copy and download controls return the exact stored
YAML for the selected revision rather than reserializing JSON. Missing artifacts
show an explicit unavailable message and disabled exports. New documents use the
revision number as their ODCS version and become `active` only when approved.
Older historical metadata stays unchanged; neither viewing nor approving rewrites
a previous declaration.

## Components and API use

| Component/service | Responsibility |
| --- | --- |
| `DataUseContractDetailPage.vue` | Existing page shell, four section links, overview and administrator override |
| `OdcsContractWorkspace.vue` | Snapshot/history loading, lifecycle pointers, metrics, product groups and review rail |
| `OdcsSchemaExplorer.vue` | Bound table/column presentation, disclosure, search and decision controls |
| `OwnerScopeReview.vue` | Existing validated owner draft, optional review-rail target, confirmations and writes |
| `OwnerPredicateEditor.vue` | Existing typed table predicate tree and parameters |
| `OdcsRevisionComparison.vue` | Server semantic changes and revision pair selection |
| `OdcsYamlDialog.vue` | Immutable YAML selection, viewing, search, copy/download and modal lifetime |
| `ducRevisions.ts` | Authenticated revision/history/comparison/policy calls and field diagnostic presentation |
| `odcsPresentation.ts` | Stable binding lookup and lossless selected-document YAML serialization |

Examples of the existing API calls used by this UI:

```text
GET /data-use-contracts/42
GET /data-use-contracts/42/revisions?offset=0&limit=25
GET /data-use-contracts/42/revisions/current?include_document=true
GET /data-use-contracts/42/revisions/2?include_document=true
GET /data-use-contracts/42/revisions/compare?from_revision_id=1&to_revision_id=5
GET /data-use-contracts/42/access-policies/masking-catalog
GET /data-use-contracts/42/data-products/10/approval-scope
POST /data-use-contracts/42/access-policies/validate
POST /data-use-contracts/42/data-products/10/addendums
POST /data-use-contracts/42/data-products/10/approve
```

Generated request/response types remain sourced from FastAPI OpenAPI. The existing
`npm run generate:duc-revision-types` command now includes revision pages and
comparison envelopes. It accepts `OPENAPI_SCHEMA_PATH` for a schema exported from
the application without starting a database-backed server.

## ODCS review overview

The signed-in overview reuses the existing hash routes (`#data-use-contracts`,
`#admin/data-use-contracts` and the personal `#requests` alias), request creation
flow, header, breadcrumb, search field, selects, product previews, semantic status
badges, table surface and pagination. `DataUseContractsOverview.vue` owns URL-backed
view/filter state and ignores stale responses; the service serializes API requests.
`DataUseContractProductChips` supports three visible products in this overview while
retaining its two-product default elsewhere. Approval details expand with a native
keyboard-accessible disclosure. The existing ODCS workspace validates review-product
capabilities before focusing the requested editor.

- **KPI cards:** Total is the visible contract population. Awaiting review is the
  `proposed` lifecycle bucket. Approved means `approved` only, excluding
  `implemented`. Implemented and Rejected are their separate lifecycle buckets.
  These four lifecycle counts partition Total; validity never constitutes approval.
- **My reviews:** distinct contracts with a pending copied-owner assignment for the
  signed-in human, in Proposed or Rejected lifecycle, with no uncommitted current
  draft. Rejected contracts may still have another owner's undecided assignment.
  Administrator override is a separate explicit detail action and never creates
  ordinary personal assignments. Multiple assigned products count once per contract.
- **My requests:** exact `requested_by_user_id`, independently of role. Agent
  requesters never become requests by their credential issuer. Tab counts describe
  the full authorized population, independently of search and toolbar filters.
- **Approved tab:** exactly Approved, excluding Implemented; its status control is
  fixed. Search, product domain and ODCS filters combine with this scope. Tabs,
  filters, sort and pagination use hash-route query parameters and browser history.
- **Domain:** any participating Data Product's exact Data Domain, retaining all
  products in matching rows. It is not the Use Case domain and does not roll up
  child domains. EXISTS filtering prevents duplicate contracts.
- **ODCS workflow:** missing history has no ODCS state. A different current/effective
  pointer or a current draft is Under amendment; otherwise the lifecycle determines
  Approved/Implemented, an initial requested revision is Requested, and remaining
  review snapshots are Awaiting approval. A rejected contract with no pending owner
  decisions is Rejected, rather than awaiting a nonexistent approval. This is a
  derived read projection.
- **Scope:** current is the latest requested/proposed revision; effective is the
  retained approved authorization; implemented is the separately stored deployed
  pointer. The effective projection is displayed first when available and a different
  current revision is explicitly shown alongside it. No action provisions access.
  Table counts deduplicate stable table Asset IDs in persisted snapshot bindings.
  Column counts deduplicate included or masked output column Asset IDs; exclusions
  do not count. Row predicates do not change schema counts. Partial or malformed
  historical bindings yield unavailable counts, never invented zeros.
- **Validation:** the immutable revision's persisted official validation result,
  shown as Valid, Invalid or Unknown. It is independent of business approval and
  does not rerun remote validation for every row.
- **Addendums:** committed, non-draft revisions with type `addendum`, counted once
  per revision rather than once per changed column or policy.
- **Progress:** distinct copied owners. An owner is Approved only when all assigned
  products are approved; any rejection marks that owner Rejected, otherwise pending
  products mark Pending. Expanded details retain each product, owner, decision date
  and reopened state. Reapproval is indicated when a pending product was present
  in the retained effective scope, since reopening clears its old decision pointer.
- **Last activity:** greatest persisted contract creation/update timestamp, revision
  creation timestamp and product decision timestamp, serialized in UTC. Relative
  labels are presentation only. This includes saved amendments and implementation
  updates; no personal browsing event is used as contract activity.

The header action intentionally uses the existing darker orange filled-action
color for white-text contrast. NN orange `#EA650D` is reused from the shared
publication-accent token for row attention, active tabs, progress and review borders.
No global navigation, homepage styles, lifecycle mutations or provisioning behavior
are changed. See `artifacts/duc-overview/` for before/after browser evidence.

The detail response's `can_review` is distinct from `can_edit_scope`. Pending
owners can still decide after another owner rejects, with scope editing disabled.
The review-product URL parameter only focuses an already-authorized panel; it
never grants review or editing rights. Historic contracts without a current ODCS
snapshot open their existing Data Products section instead of a missing editor.
