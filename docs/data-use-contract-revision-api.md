# Data Use Contract revision and policy APIs — Task 2

These APIs add checked reads, semantic comparisons, policy validation and immutable
draft snapshots to the [Task 1 persistence model](data-use-contract-odcs-persistence.md).
The existing DUC create/update and individual approval/rejection APIs retain their
behavior. Draft creation does not approve a product, promote an effective revision,
mark access implemented, generate ODCS, or provision source-system access.

## Inspection and service boundaries

The implementation reuses the DUC router, browser-session authentication,
`read_data_use_contract`, copied approval owner checks, contract-row locking,
Task 1 persistence helpers, Asset `contains` relationships, explicit Product–Asset
mappings, the effective classification resolver and shared transactional audit
receipts. The current Product owner, Asset Data Owner, Source System owner and
Data Domain responsibilities do not replace the copied approval assignment.
No new administration override or independent-agent REST permission is introduced.
Existing human catalogue read rights also apply to revision history. An agent can
appear as a historical revision author, but these REST routes use the existing
human `CurrentUser` dependency.

Responsibilities are organized within `server/app/data_use_contracts/`:

| Responsibility | Implementation |
| --- | --- |
| Revision service | `revision_service.py`: checked reads, validation, draft transactions and idempotency. |
| Revision diff service | `revision_diff.py`: immutable snapshot comparisons grouped by stable entity IDs. |
| Access policy validation | `policy_validation.py`, `filter_predicates.py`: catalogue membership, approved mask schemas, classification and safe previews. |
| Official validation interface | `odcs_validation.py`: `ODCSValidationService` and real `PinnedODCSValidator`. |
| Contract scope authorization | `scope_authorization.py`: requester capture and copied-owner scope checks. |
| HTTP contracts | `revision_schemas.py`, `revision_router.py`: typed Pydantic v2 bodies, responses and error shapes. |

Routing functions perform HTTP orchestration only. Business services check enabled
human identity even for direct, non-HTTP calls. No schema migration is needed for
Task 2: validated snapshot bindings and request receipts fit the existing revision
`request_context` JSON; actual access policies remain in `addendums` JSON.

## Routes

Existing `/api` aliases apply to every route below. All require the same signed-in
browser session as the original DUC APIs; existing CSRF protections also apply.

| Method and path | Result |
| --- | --- |
| `GET /data-use-contracts/{id}/revisions?offset=0&limit=25` | Descending revision-number history, total and pagination; limit 1–100. |
| `GET /data-use-contracts/{id}/revisions/{revision_id}` | Revision metadata and product-specific changes against its parent. |
| `GET /data-use-contracts/{id}/revisions/current` | The explicit current pointer; 404 when absent. |
| `GET /data-use-contracts/{id}/revisions/effective` | The explicit approved effective pointer; 404 when absent, 409 for an invalid non-approved pointer. |
| `GET /data-use-contracts/{id}/revisions/{revision_id}/odcs` | Complete, unchanged stored ODCS JSON. |
| `GET /data-use-contracts/{id}/odcs` | Complete ODCS JSON from the current revision, with no approved/effective fallback. |
| `GET /data-use-contracts/{id}/revisions/compare?from_revision_id=41&to_revision_id=44` | Semantic comparison of two revisions belonging to that DUC, including reverse comparisons. |
| `POST /data-use-contracts/{id}/revisions/validate` | Official and Marketplace validation, without persisting anything. |
| `POST /data-use-contracts/{id}/access-policies/validate` | Policy-only validation against the current bound projection, with parameterized WHERE previews. |
| `POST /data-use-contracts/{id}/revisions/drafts` | Append one validated immutable draft; 201 for creation, 200 for an identical replay or unchanged scope. |

Add `include_document=true` to revision detail/current/effective reads to include
ODCS, the typed policy document and bindings. Metadata includes revision ID/number,
parent, event type, snapshot state, user/agent author identity, UTC timestamps,
validation status, current/effective indicators, summary, content hash and grouped
product changes. A legacy row without a validation receipt is `not_validated`;
its content is never silently labelled valid because it happens to parse.
`valid` means validated at capture, not continuously revalidated against today's
catalogue. Stored approval state and ODCS's own `status` field are separate concepts.

A historical DUC without revisions returns an empty list and 404 for current,
effective and ODCS. No historical schema is synthesized.

## Official schema and Marketplace bindings

Task 2 enabled real official-schema validation. Task 3 now automatically captures
new submissions using v3.2.0 and a validated portable policy extension; see
[initial generation](data-use-contract-generation.md). The retained legacy pin
validates [ODCS v3.1.0 at immutable release commit
`b9d3ffc5aabe9e058afe4469cabe5a218fe9946d`](https://github.com/bitol-io/open-data-contract-standard/blob/b9d3ffc5aabe9e058afe4469cabe5a218fe9946d/schema/odcs-json-schema-v3.1.0.json).
The unmodified schema and its Apache 2.0 license are bundled under
`server/app/data_use_contracts/odcs/`. Its SHA-256 is
`2cb7dd6fe43344d2233e0406438622681dc3ebadcf8f0d606a15b40c8f6752c0`.
The adapter uses the already locked `jsonschema` and `referencing` packages,
now declared directly in the project manifest. An offline lock refresh preserved
every existing package version; no dependency installation or upgrade occurred.
It verifies schema integrity, checks formats and prevents remote schema retrieval.
The installed JSON Schema library lacks optional URI/date-time format extras,
so existing Pydantic URL and timezone-aware datetime validators provide those
checks, with strict textual guards to reject silent whitespace/percent/date
normalization. The built-in date checker remains active. The service interface
also drives Task 3's automatic generation and semantic validation. A missing official validator returns
503; it never accepts a document through a placeholder. Read APIs do not require
an active validator.

The API wrapper uses `odcs_api_version`, but the standard document retains
`apiVersion`, `kind`, `schema`, `physicalName`, `logicalType`, `physicalType` and
other official spellings. The wrapper version and document `apiVersion` must both
agree: v3.2.0 for generated submissions, or retained v3.1.0 for existing revisions,
despite the standard schema's broader backward-compatible version enum.
Malformed or incorrectly renamed standard fields return official-layer errors.

Marketplace `bindings` live alongside ODCS, not as invented standard fields.
They join each ODCS schema object's stable string `id` to a Data Product and table
Asset, and each property's `id` to a column Asset. Every object/property must be
bound exactly once. Table IDs, property IDs and policy decisions cannot be
ambiguous duplicates within their Product/table scope. The supported catalogue target is a flat table/view and
column projection; nested object/array property mappings are rejected explicitly.
Limits include a 2 MB ODCS document, 500 bound tables and 2000 total bound columns.

Each binding supplies the catalogue's exact current `external_qualified_name`
and the effective inherited classification code. Missing qualified names remain
explicit nulls; no path is invented. `UNCLASSIFIED` is not automatically Public.
Physical names must match the bound catalogue Asset. Where a `native_type`
attribute exists, ODCS `physicalType` must match it. The official schema validates
logical type vocabulary; no unknown native type or source value is fabricated.
These checks read metadata only, not source data or connection credentials.

## Initial capture and draft request

New submissions now automatically capture committed requested Revision 1 as
described in the generation guide. The manual draft example below describes
explicit capture for a historical unversioned Proposed DUC: it requires the
original human requester and all product approvals still Pending.
Explicit null `expected_revision_id` means there
is no current revision; the field must not be omitted. The initial snapshot is a
`requested` event in `draft` state. It establishes the immutable original consumer
projection. It does not invent an ODCS schema for an already approved historical
contract.

This is an illustrative request for catalogue identities and paths that must
actually exist in the caller's contract:

```json
{
  "expected_revision_id": null,
  "idempotency_key": "9d7b4ff2-b85c-4ec4-ab55-6fcd0a5cd231",
  "odcs_api_version": "v3.1.0",
  "odcs_document": {
    "apiVersion": "v3.1.0",
    "kind": "DataContract",
    "id": "consumer-request-123",
    "version": "1.0.0",
    "status": "draft",
    "schema": [{
      "id": "orders",
      "name": "Orders",
      "physicalName": "orders",
      "physicalType": "table",
      "logicalType": "object",
      "properties": [{
        "id": "country",
        "name": "Country",
        "physicalName": "country",
        "logicalType": "string",
        "physicalType": "varchar(2)"
      }]
    }]
  },
  "bindings": [{
    "data_product_id": 7,
    "table_asset_id": 10,
    "odcs_object_id": "orders",
    "canonical_location": "mysql://source/warehouse/orders",
    "classification_code": "CONFIDENTIAL",
    "columns": [{
      "column_asset_id": 11,
      "odcs_property_id": "country",
      "canonical_location": "mysql://source/warehouse/orders/country",
      "classification_code": "CONFIDENTIAL"
    }]
  }],
  "policies": {
    "target": "mysql",
    "columns": [{
      "data_product_id": 7,
      "table_asset_id": 10,
      "column_asset_id": 11,
      "action": "include",
      "reason": "Required for the consumer's regional analysis"
    }],
    "row_filters": [],
    "product_conditions": [{"data_product_id": 7, "conditions": []}],
    "shared_conditions": []
  },
  "change_summary": "Capture the original reviewed consumer request"
}
```

For validation, send the same body without `idempotency_key` to
`/revisions/validate`. Every later draft supplies the current revision ID, a fresh
idempotency UUID, the complete current ODCS/bindings/policy snapshot and only the
intended owned-scope changes. Keep other products and shared terms unchanged.
Arrays are complete snapshots, not patch lists or deletion-by-omission shortcuts.

## Column exclusion

An assigned owner can replace their requested column's policy with:

```json
{
  "data_product_id": 7,
  "table_asset_id": 10,
  "column_asset_id": 11,
  "action": "exclude",
  "reason": "This use does not require the country identifier"
}
```

The owner can restrict a requested column but cannot include/mask a column that
the original consumer did not request for access. Tables/columns outside the
original request cannot be added by an owner. Original consumer masking, row
restrictions and product conditions cannot be weakened or replaced. Owners may
revise their own additional restrictions inside that original boundary; for
example, an owner-added mask on an originally included column can later return to
Include in a new draft. No permission is granted merely by saving that draft.

## Column masking

A mask carries only an approved identifier/version, validated data parameters,
required output type where the approved definition specifies one, and reason:

```json
{
  "data_product_id": 7,
  "table_asset_id": 10,
  "column_asset_id": 11,
  "action": "mask",
  "masking_policy_id": "approved-prefix",
  "masking_policy_version": "1",
  "parameters": {"visible_prefix": 2},
  "expected_output_type": "string",
  "reason": "Only the approved prefix is needed for analysis"
}
```

This example requires an actual trusted runtime definition; it is not a bundled
approved policy. Task 3 adds the reviewed `redact` version `1` registry entry;
unknown masks remain rejected. This legacy prefix example requires explicit
trusted registration and is not an available default policy.
`ApprovedMaskingPolicy` binds a policy/version to a strict Pydantic parameter
schema and declared output type. Parameter defaults/coercions are validated and
normalized before persistence. Neither the request object nor another product's
stored scope is modified in place. The existing Task 1 mask `scope` is generated
from product/table identities. No owner-provided masking SQL or implementation is
accepted, persisted as trusted policy, or executed.

## Row filtering and readable previews

`mysql` is the only current preview profile. Supported operators are
`eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `is_null`, `is_not_null`,
`and` and `or`. Older stored flat predicates using `ge`/`le` remain readable;
new API requests use `gte`/`lte`. Filters have at most 100 nodes and 8 levels.
Comparisons use stable column IDs and named parameter data, not user SQL.
Membership requires a nonempty list; null checks take no parameter. The declared
column ID list must exactly match the predicate's referenced set.

```json
{
  "filter_id": "a3f3992d-043b-452d-ab8e-d0e5fc621faf",
  "data_product_id": 7,
  "table_asset_id": 10,
  "predicate": {
    "op": "and",
    "arguments": [
      {"op": "eq", "column_asset_id": 11, "parameter": "region"},
      {"op": "gte", "column_asset_id": 12, "parameter": "minimum"}
    ]
  },
  "referenced_column_asset_ids": [11, 12],
  "parameters": {"region": "NL", "minimum": 100},
  "reason": "Restrict use to the reviewed regional population"
}
```

Use the existing `filter_id` when modifying a filter. Removing or changing an
owner-added filter is distinguishable from adding a new one. A policy-only
request has `expected_revision_id` and the complete `policies` object. Its result
sets `official_status` to `not_run` because it does not validate a new document.
A preview for the example above is:

```json
{
  "filter_id": "a3f3992d-043b-452d-ab8e-d0e5fc621faf",
  "data_product_id": 7,
  "table_asset_id": 10,
  "where_preview": "WHERE (`country` = :p0 AND `amount` >= :p1)",
  "parameters": {"p0": "NL", "p1": 100}
}
```

Names come from validated catalogue Assets and are quoted with escaped backticks.
Parameter slots are generated by the backend. Literal values are returned as
separate data and never inserted as SQL fragments. Preview generation requires a
MySQL Source System and checks the actual table/column graph. There is no raw
WHERE input or trusted executable SQL output: the structured AST is the policy;
the WHERE string is display-only. A later provisioner needs its own checked
compiler and execution authority.

## Comparison example

```text
GET /data-use-contracts/123/revisions/compare?from_revision_id=41&to_revision_id=44
```

An exclusion appears under stable IDs, rather than an array index:

```json
{
  "data_product_id": 7,
  "tables": [{
    "table_asset_id": 10,
    "changes": [],
    "columns": [{
      "column_asset_id": 11,
      "changes": [{
        "change_type": "include_to_exclude",
        "field": "access_policy",
        "before": {"action": "include"},
        "after": {"action": "exclude"},
        "actor": {"user_id": 8, "agent_id": null},
        "reason": "This use does not require the country identifier"
      }]
    }]
  }]
}
```

The snippet abbreviates the complete before/after policy objects returned by the
API. Comparisons detect table/column additions/removals, logical and physical
types, canonical locations, access-action transitions, masking definitions and
parameters, filter additions/removals/modifications, usage conditions and captured
classification obligations. Results are ordered by Product/Table/Column IDs and
field names. Array reordering alone produces no change; JSON Boolean and numeric
parameter types remain distinct. Filter UUIDs identify modifications.

For non-adjacent comparisons, product changes use the retained product-scope
author/reason where available, not the last unrelated DUC event's actor. Unknown
removed-scope or shared-field provenance is null rather than guessed. Legacy
revisions without validated bindings return `complete: false` and limitations;
only known policy changes and an explicitly unmapped schema change can be
reported. Missing historical type/location/classification metadata is never
presented as an actual removal or filled from today's catalogue. An unchanged
approval event can therefore have no content changes even if its comparison is
partial.

## Product-scope authorization and errors

An owner assigned Product 7 in the DUC can change Product 7's pending scope. Owning
Product 7 today, being a Data Domain Owner, being the requester of another scope,
or being an administrator is not an implicit override. An unrelated signed-in
person can read this history under the existing catalogue rule but receives 403
for a mutation. Completed approvals and implemented contracts cannot receive
these owner draft changes. A rejection elsewhere never becomes an approval
because another owner saved a draft.

Checks cover enabled actor, DUC visibility, copied assignment, table membership,
column membership, allowed operation and expected current revision. Shared ODCS
metadata/conditions and other products' content must be retained. Actual asset
mapping/containment joins establish target membership; names alone never do.

| Status | Meaning |
| --- | --- |
| 401 | Existing browser authentication failed. |
| 403 | Unassigned owner, forbidden product/shared change, disabled service actor or unauthorized request expansion. |
| 404 | Missing contract/revision or absent current/effective pointer. |
| 409 | Stale/inconsistent current revision, reused idempotency key with a different body, or an invalid effective pointer. |
| 422 | Official-schema violation or actionable Marketplace target, binding, classification, mask or filter error. |
| 503 | No usable official validator; no document or draft is accepted. |

Official and Marketplace errors include `layer`, `code`, `path` and `message` in
`detail`; transport validation retains FastAPI's `loc`/`type`/`msg` shape. Messages
do not echo rejected parameter/document values. OpenAPI documents these error
forms and all typed request/response models.

## Transactions, retries and audit

The service locks the DUC before selecting current history with a locking read.
Approval assignments are also refreshed using locking reads, so a waiting draft
cannot rely on a Pending decision from an older MySQL transaction snapshot.
The supplied expected ID must equal both the actual latest row and the DUC's
current pointer. An identical retry finds its actor/contract-bound receipt under
the same lock and returns the original revision even if the expected parent is
now historical. It rechecks current actor/assignment/operation authority. Reusing
the key for a different normalized request returns 409. Different requests racing
on one parent cannot both write: one succeeds and the other is stale.

A new request whose semantic content is unchanged returns the current revision
instead of appending an accidental duplicate. Such an unchanged result creates
no receipt or key reservation; a later retry against changed state must refresh
its expected revision. Drafts are immutable after insert;
all changes append another snapshot. Idempotency keys, payload hashes, validation
receipts and scope bindings are written before the immutable row is flushed.
Receipts are event-specific and are not inherited by a later persistence helper
call. Revision allocation, policy/context storage, current pointer and shared
audit receipts commit together; failure rolls the transaction back. No effective,
implemented or individual decision pointers are advanced by these APIs.

Task 1 fingerprints remain compatible for legacy policies: newly optional stored
column reasons and grouped-filter fields are omitted when absent, preserving the
old JSON encoding. New grouped filters retain their stable UUID, AST, parameter
data, reason and server-supplied author alongside the original flat format.

## Task 4 activation

[Revisioned owner review](data-use-contract-owner-workflow.md) now commits
Product-scoped addendums and extends existing approval/rejection/admin-override
resources with expected revision IDs and idempotency keys. Approvals also confirm
the Product fingerprint. Approval creates its own immutable event; the final
required approval event itself becomes effective. The previous Task 2 boundaries
in this document describe the original draft/read implementation; the linked
workflow defines the current committed review behavior.

## Detail UI capabilities and exports

`GET /data-use-contracts/{id}` adds `data_products[].can_edit_scope` (default false).
The detail service computes this capability with the existing copied-assignment
authorization policy, a pending Product approval, proposed Contract and current
ODCS revision. The catalogue Product's replacement owner acquires no authority.
The UI additionally requires the selected revision to be current; historical
snapshots are read-only. Existing mutation authorization remains authoritative.

The UI consumes revision list/detail/compare and policy validation/commit APIs
through the generated OpenAPI types and `ducRevisions.ts`. It serializes the full
selected persisted `odcs_document` to read-only YAML for viewing, copy and download;
there is no new live-metadata regeneration endpoint or executable SQL input.
Structured validation field paths/messages are displayed without echoing rejected
inputs. See [the UI API examples](data-use-contract-ui.md#components-and-api-use).

## Immutable YAML and server-managed document metadata

Detailed revision responses (`include_document=true`) include `odcs_yaml`, the stored YAML used by the UI viewer and exports. Summary responses omit the artifact. A missing legacy artifact is unavailable rather than regenerated by the client. Apply migration `0105_duc_stored_yaml` before the updated application.

New revisions set ODCS `version` to the allocated revision number as a string. Status maps to `draft`, `proposed`, `rejected` or approved `active`; these fields are server-owned. Full-snapshot drafts and consumer amendments must retain the current document's version/status when submitting proposed changes. The server rejects attempts to change those labels directly and assigns the next labels only after checked validation. Retry the exact original body/key for an idempotent replay; fetch current metadata before a new request.

Fingerprint version 3 excludes only these managed labels from access terms. Existing version-2 decisions remain verifiable against their original immutable scope. Each successful new event has a distinct document/hash/YAML artifact, even when its operational policy comparison has no differences. Same-family Asset sharing preserves separate Product-scoped bindings and owner decisions.
