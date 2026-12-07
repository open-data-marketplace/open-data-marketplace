# Revisioned owner review

Task 4 activates owner review for validated ODCS v3.2.0 contracts. It does not
provision views, execute filters, deploy masking, or mark access implemented.
The initial requested document and every saved snapshot remain immutable.

## Inspection and accountability

The DUC belongs to one Use Case. `data_use_contract_data_product` contains each
participating Product, its **copied** `data_product_owner_id`, decision actor,
comment, time and administrator-override flag. That copied assignment authorizes
owner addendums and decisions; reassignment of the Product's current owner does
not transfer this review. Asset Data ownership and Product ownership are separate
relationships. The actual Product–Asset mapping, typed `contains` graph, canonical
Source System identifiers and effective classification engine remain the
membership/physical/governance authority described in
[the persistence inspection](data-use-contract-odcs-persistence.md) and
[generation inspection](data-use-contract-generation.md).

The previous approval service locked the DUC and approval rows but recorded only
a decision. Its public entry points now delegate revision-bearing contracts to
`OwnerWorkflow`, retaining those locks and the existing administrator permission
check. Routes do not reproduce authorization rules. Historical contracts without
revisions retain their existing decision behavior; no historical ODCS is invented.
The existing audit actor is set before writes; permanent revision snapshots also
capture actual authors and approval provenance. External Agent consumer identities
remain distinct from Users: copied human owners decide an agent's request, without
impersonating its requester. The consumer amendment HTTP resource currently uses
human authentication and authorizes the original human requester only. It grants
no administrator or human access to impersonate an External Agent requester.

## Owner review and finalization

The UI stages restrictions locally and offers **Validate policies** as an optional,
read-only check. **Approve usage** submits those selections and their motivation
(`policies` and `addendum_reason`) together with the reviewed baseline revision and
fingerprint. The server validates ownership, requested boundaries and the resulting
scope, then saves one immutable approval revision containing the addendum's
before/after evidence and the decision in one transaction. Validation failures or
stale requests save neither. The approval fingerprint covers the resulting scope;
identical retries return the existing receipt. There is no separate UI addendum
save. Owners need a motivation only when changing scope; the separate mandatory
administrator approval reason is shown and required only for administrator overrides.

The standalone addendum API remains available for existing integrations:

1. Submission creates committed requested Revision 1 with explicit Include
   policies for every requested column.
2. The assigned owner changes only their Product's policies. The backend keeps
   all standard schema objects and physical bindings, including excluded columns.
3. A committed addendum creates a complete committed snapshot with an `addendum`
   event. It invalidates approvals whose scope fingerprints changed.
4. Each approval appends an `approval` event, even when ODCS content is unchanged.
5. The final required owner's own approval revision is inserted with state
   `approved`; the same transaction sets `effective_revision_id` and DUC status
   `approved`. There is no additional identical finalization revision.

For two owners this gives requested → A addendum → A approval → B addendum → B
approval: **five revisions**. B's changes do not invalidate A's unchanged scope.
A may revise their own approved scope while another required owner is still
reviewing; A must approve again if their fingerprint changes. A rejected Product
remains in the DUC. Committing successive drafts by the same owner compares the
result with the last committed snapshot, so every accumulated change has
committed before/after evidence; the normal parent still points to the latest
immutable draft. Outstanding owners can still record decisions after rejection;
the complete DUC remains rejected while any required Product is rejected.

Every committed event passes the pinned official schema, current catalogue
membership, canonical-location, effective-classification, masking and predicate
validation. Missing validators fail closed. Retained manually captured v3.1
snapshots remain readable but need an explicitly validated v3.2 baseline before
this owner workflow can accept decisions. An unresolved immutable draft blocks
approval. Its author can commit its Product-scoped changes as a new snapshot;
the draft itself is never updated. Another owner's unresolved draft must first be
resolved by its author. Starting a second owner's draft over that active addendum
also returns 409; draft stacking cannot indirectly commit the first owner's
uncommitted changes.

## Access policies

All policy references use stable Product/table/column Asset IDs. An owner cannot
add objects outside the latest consumer-requested review baseline. Original
consumer masking, filtering and usage conditions cannot be weakened by an owner.
An explicit consumer amendment is required for expansion or changing shared terms.

Column exclusion keeps the original property in ODCS, with an explicit projection
decision in `marketplace/contractScope`. Excluding a table means excluding all its
output columns. Underlying Assets and the immutable requested document stay intact.
An empty output projection must never be interpreted as a wildcard by a future
provisioner.

```json
{"data_product_id":10,"table_asset_id":20,"column_asset_id":30,
 "action":"exclude","reason":"Date of birth is unnecessary for this purpose"}
```

The reviewed catalog currently offers only `redact` version `1`, requiring a
string source column and declaring string output. Parameters accept only a bounded
literal `replacement`; the default is `[REDACTED]`. Other policy IDs, versions,
parameter keys, incompatible source types and incorrect output declarations fail
validation. The picker reads the server registry. Partial email masking,
tokenization and hashing are not offered. No masking policy is deployed by this
workflow and no anonymization claim is made.

```json
{"data_product_id":10,"table_asset_id":20,"column_asset_id":31,
 "action":"mask","masking_policy_id":"redact","masking_policy_version":"1",
 "parameters":{"replacement":"[REDACTED]"},"expected_output_type":"string",
 "reason":"Retain the column without exposing email addresses"}
```

Row restrictions belong to a table, independently of output projection. A filter
may reference an excluded output column that was part of the requested schema.
Committed v3.2 snapshots require the `source_system` profile, which selects checks
from each actual Source System. Retained legacy profiles cannot bypass native
type checks in committed owner review. MySQL and Databricks sources support `eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`,
`not_in`, `is_null`, `is_not_null`, and nested `and`/`or`. Values are checked against
the authoritative native column type; booleans support equality/membership and
null checks. Strings resembling SQL remain literal bound parameters, never SQL.
Raw expressions, functions and unknown operators are rejected by typed schemas.

```json
{"filter_id":"91f41d1f-9395-44ba-ad18-a662e414da42",
 "data_product_id":10,"table_asset_id":20,
 "predicate":{"op":"and","arguments":[
   {"op":"eq","column_asset_id":32,"parameter":"country"}]},
 "referenced_column_asset_ids":[32],"parameters":{"country":"NL"},
 "reason":"Dutch customers only"}
```

The backend returns a read-only preview such as
`WHERE (\`country_code\` = :p0)` plus `{"p0":"NL"}`. Column names come from
validated catalogue identities and are quoted; parameters are generated by the
backend. No literal is interpolated. Multiple filters on a table are conjunctive;
OR must be explicit in the predicate tree. A future provisioner must compile the
structured predicate using the appropriate Source System adapter. Display text is
not an executable contract.

## Fingerprints, evidence and concurrency

Version 2 approval fingerprints cover the Product ID, stable tables/columns,
physical and logical types, canonical bindings, classifications, projection,
mask IDs/versions/parameters/output contracts, row predicates/values, Product
usage restrictions and applicable shared contractual terms. Source namespace
entries are limited to this Product's referenced namespaces. Other Product scopes
are excluded. Audit authors/reasons are excluded from the fingerprint; changing
an explanation alone does not change granted access. Earlier persisted
fingerprints are not rewritten.

The approval record stores `approved_scope_hash` and `decision_revision_id`.
Every event's immutable receipt captures decision actors, states, fingerprints,
override flags and reasons. Addendum changes are stored in `addendums.changes`,
with actor, Product, optional table/column target, operation, before/after values,
reason and timestamp. Their containing revision supplies the resulting revision
ID; storing the identity in that containing row avoids a mutable post-insert JSON
update. Prior evidence remains in history when a current approval is reopened.

Mutations lock the durable DUC before the latest revision and approval records.
All mutations require the expected current revision. Approval also requires the
reviewed Product fingerprint. Stale state returns 409; unauthorized scope returns
403; invalid policy relationships/types return actionable 422 errors. Idempotency
keys are bound to actor, DUC, operation and exact request payload. The receipt is
checked before stale-state validation so a network retry can return its original
result. Reusing a key for another payload returns 409. Failed validation rolls back
the entire event and any approval changes. Readers use unchanged existing DUC
visibility rules.

## API

Paths below also have the application's normal `/api` prefix.

| Resource | Purpose |
| --- | --- |
| `GET /data-use-contracts/{id}/data-products/{product}/approval-scope` | Reviewed revision ID and Product fingerprint; assigned owner or explicit admin review |
| `GET /data-use-contracts/{id}/access-policies/masking-catalog` | Reviewed masking IDs, versions, output type and parameter schemas |
| `POST /data-use-contracts/{id}/data-products/{product}/addendums` | Commit complete policies with `expected_revision_id`, UUID `idempotency_key`, `policies` and `reason` |
| `POST /data-use-contracts/{id}/data-products/{product}/approve` | Existing endpoint, now confirming revision and fingerprint |
| `POST /data-use-contracts/{id}/data-products/{product}/reject` | Existing endpoint; expected revision/key and required rejection reason |
| `POST /data-use-contracts/{id}/data-products/{product}/admin-approve` | Explicit admin override with reason and the same revision/fingerprint checks |
| `POST /data-use-contracts/{id}/revisions/amendments` | Original consumer's new validated requested baseline after approval |

Revision-bearing approve/admin-approve bodies require:

```json
{"expected_revision_id":123,"approved_scope_hash":"<64 lowercase hex characters>",
 "idempotency_key":"d26ebbe0-8022-4315-8a72-f77c521ba916",
 "approval_comment":"Reviewed this exact Product projection"}
```

Use the existing list/detail/current/effective/document and semantic comparison
resources from [the revision API](data-use-contract-revision-api.md). For example,
`GET /data-use-contracts/42/revisions/compare?from_revision_id=100&to_revision_id=104`
groups table/column policies and conditions by stable Product/table/column IDs.
Transport types are generated from FastAPI OpenAPI; input/output suffixes and
recursive predicates are supported by the existing domain-type generator.

## Consumer amendments and deployed access

A consumer amendment supplies a complete validated `ProposedRevision` plus a UUID
idempotency key, starting from the effective approved document. Its expected ID
must still match current evidence. Participating Products and copied owners remain
fixed. A new `requested` revision becomes the review baseline, without modifying
earlier requested or approved evidence. Only changed Product fingerprints reopen
approvals; shared contractual changes reopen every affected approval. The previous
effective pointer remains valid during review, as does the implemented pointer.
Final approval moves only the effective pointer. A later approved specification
is never falsely marked implemented. Legacy in-place edits are rejected for
revision-bearing contracts; use the explicit amendment resource.

## Owner scope in the decision dialog

Open the request in **My tasks**. Review the Product scope, choose the
applicable column access, filters and usage conditions, then inspect the
preview before submitting a decision. Edits invalidate the previous
confirmation. An administrator reviewing an override sees the scope before
confirming.

![Review a proposed governed access policy](screenshots/governed-access-claims-policy-preview.png)

The Marketplace revision ID, number and content hash identify immutable review
snapshots. Newly stored ODCS documents use `version: "<revision_number>"`; each
approval therefore has a distinct document version even when access terms do not
change. Server-owned `status` is `draft` for saved drafts, `proposed` while review
is pending, `rejected` after rejection, and `active` only for an approved revision.
The pinned standard `apiVersion` remains unchanged. Full-snapshot callers retain
the version/status from the revision they read; they cannot assign the next label
or self-declare approval. Approval authority still requires the effective pointer
and matching per-Product decisions. Active means formal approved contract terms,
not deployed source access.

Fingerprint version 3 excludes server-managed version/status labels from access
obligations. Existing version-2 approvals are verified against their recorded
decision scope and remain valid only when the current access terms match; their
historical signatures are never rewritten. Unrelated owner events do not reopen
valid approvals merely because the document version advanced.

Migration `0105_duc_stored_yaml` persists a YAML artifact for every new revision
and backfills historical text from immutable JSON without rewriting old versions,
statuses, hashes, decisions or timestamps. Reads/copy/download return that stored
artifact. Missing historical evidence is explicit and is not fabricated.

## Unity Catalog view deployment

An administrator selects the **Within-domain catalog** and **Cross-domain catalog**
for each Data Domain on the Unity Catalog Source system's **Marketplace catalogs**
tab. Both selectors search the catalogs returned by that registration. A catalog
must already exist and the saved connection must be able to create views in it.
The deployment worker uses `duc__<use_case_name>__<activity_name>` for all
contracts of the same Use Case Activity in a destination catalog. If the name
belongs to another Activity, it appends `_<activity_id>`. Each view is named
`vw_<table_name>_<duc_id>`; approved column names only affect the projection
inside the view. Other contracts for the Activity add their own views to the
same schema. Names are normalized to lower-case identifiers and
shortened to 255 characters without dropping the IDs. Duplicate outputs or
names occupied by objects with unverified ownership block deployment.

For Databricks, configure a SQL warehouse ID on the Source system connection. The
saved credential must be able to use that warehouse, read the approved source
tables, and create views in the destination.

The Use Case's Data Domain determines the row. Within-domain sharing requires
the requester and all requested Data Products to belong to that Data Domain.
For a human requester, the domain roster includes functional ownership and
recorded Data Domain responsibilities. For an agent, Marketplace uses the
agent's configured domain. All other requests use the cross-domain selection.
Each physical table is projected on the Unity Catalog registration that owns
its approved binding. A missing assignment on any required registration
leaves the revision approved and awaiting deployment.

The effective revision advances when every product approval matches the reviewed
scope. The API's background worker deploys and verifies its views before advancing
the implemented revision. A pending amendment leaves the last effective
definition in place. When an approved amendment changes destinations, the worker
verifies the new views before retiring superseded views it manages. The
worker rechecks ownership before deleting a changed view, then creates it
without an overwrite clause. Databricks creates it with SQL `CREATE VIEW` on the
saved warehouse; standalone Unity Catalog uses REST. The worker verifies the
published definition and revision before marking the contract implemented.
Shared schemas and other contracts' views are not removed during cleanup.
An updated view can be briefly unavailable between deletion and recreation.
Marketplace serializes its own deployments, but Unity Catalog does not provide
an atomic ownership-checked delete. Avoid changing these objects manually
while a deployment is in progress.

Each view selects explicitly approved columns from the bound physical table.
Structured row predicates and the reviewed `redact` version `1` mask apply at
query time. Consumer grants, identity-dependent masks, expiry and contract
deletion cleanup are outside this deployment workflow. The standalone server
stores view definitions. Querying those definitions requires a compatible SQL
engine connected to the catalogs.

On an implemented contract, hover over or focus **Views deployed** (or select it on
a touch screen) to see the recorded destination catalog and Activity schema.
Marketplace reads Unity Catalog on demand and lists only views carrying that
contract's implemented revision marker. Other contracts' views in the shared
schema are not shown. If Unity Catalog cannot be reached, the popover reports
that verification is unavailable without changing the deployment status.
