# Data Use Contract ODCS persistence — Task 1

## Persistence decisions

`data_use_contract_revision` is the only new entity table. It retains the fields
requested for Task 1 and adds `request_context`: the first revision's original
Use Case, purpose, justification, dates, requester and product/approval-owner
identities. Later revisions copy that context so legacy editable fields cannot
erase original consumer intent. Base timestamps are non-null, last in the ORM
column order and use the repository's initialized/auto-update conventions.
Because history is append-only, saved revision timestamps never change.

Revision event types are `requested`, `addendum`, `approval`, `amendment`,
`rejection`; snapshot states are `draft`, `committed`, `approved`, `superseded`.
These are independent of complete-contract status and do not imply a workflow
transition. The immutable boundary is **insertion into the revision table**:
even a saved draft snapshot is immutable. Editable drafts must live outside this
table. A committed addendum or approval always appends a new row. Existing rows
are never changed to approved or superseded; these labels describe the newly
inserted snapshot. ORM hooks and MySQL UPDATE/DELETE triggers prohibit mutation,
including bulk SQL. Restrictive FKs prevent contract/history deletion. A trigger
also prevents changing a revision-bearing contract's requester identity.

Nullable same-contract composite revision pointers distinguish:

- `current_revision_id`: latest saved evidence; updated by append helper.
- `effective_revision_id`: approved complete terms; reserved for a future checked workflow.
- `implemented_revision_id`: actually deployed terms; separate from approval and reserved for future provisioning.

Per-product approvals gain `decision_revision_id` and `approved_scope_hash`.
Existing status, actor, date and override columns are reused. Evidence attachment
requires an already recorded matching decision and actor, and cannot overwrite
an existing attachment. It does not approve a product or change contract status.
All parent, contract-pointer and decision-pointer FKs enforce same-contract
identity. Revision author is exactly one existing user or stable external agent.
The helper additionally requires a first `requested` event by the original
requester, followed only by a latest-parent extension of that same chain.

`append_revision` locks the contract row with `SELECT … FOR UPDATE` before reading
the latest revision using a locking read. The unique `(data_use_contract_id,
revision_number)` key is the database backstop. Allocation and current-pointer
update share the caller's transaction; rollback removes both. A stale supplied
parent raises ValueError; a caller may reload/retry inside its transaction.
Helpers flush but never commit/rollback. They are internal persistence operations:
future callers must supply an authorized context and own transaction boundaries;
they are deliberately not exposed by new API routes in Task 1.

## Structured policies and hashes

`policies.py` defines strict, JSON-compatible Pydantic models stored in revision
`addendums`. The versioned envelope contains shared conditions and distinct
product scopes, each with an author, reason, local conditions and tables. A table
has stable Asset ID, explicit column include/exclude/mask decisions and row
filters. Duplicate products/tables/column decisions are rejected. Omitted columns
have no policy decision in this representation; downstream provisioning must
never infer access from omission. There is no executable SQL field.

A mask stores approved policy ID/version, validated parameters, optional expected
output type, scope and reason. The persistence caller supplies the approved
registry mapping `(policy_id, version)` to a strict Pydantic parameter schema;
unknown entries and schemas that allow extra parameters fail closed. No default
mask catalog, SQL generator, executor or provisioning behavior is introduced.
A future compiler must also verify expected output type against its approved
policy implementation and actual source column type.

A row filter binds a table ID and column IDs to a bounded list of comparisons,
combined with `and` or `or`, named scalar/list parameters, author and reason.
Supported comparisons are eq/ne/lt/le/gt/ge/in/not_in/is_null/is_not_null.
Membership requires nonempty lists; null checks take no parameter. All supplied
parameter names must be referenced. No raw WHERE string is retained. This is
structural validation and catalogue membership checking, not executable SQL or
source-database type compatibility validation.

`canonical_hash` is SHA-256 of sorted-key, compact UTF-8 JSON, with nonfinite
numbers rejected. This is the application's deterministic encoding, not a claim
of RFC 8785 canonicalization: array order and numeric representation are
significant. `content_hash` covers ODCS API version, supplied ODCS document and
structured addendums. It excludes event type, status, revision author and timestamps, so
an approval event can retain an unchanged content hash. ODCS is persisted as
supplied JSON; Task 1 does not generate it or claim full ODCS schema validation.

A product approval fingerprint covers exactly its ProductScope (tables/columns,
masks, filters, local conditions, attribution/reasons) plus shared conditions and
policy schema version. It does not hash other products' scopes or the entire
ODCS document. Applicable shared conditions must be explicitly represented in
the policy envelope; arbitrary ODCS text is not interpreted as an executable
policy. Projection or policy changes require fresh reviewed evidence in later
workflow work; Task 1 does not automatically invalidate approvals.

## Migration and compatibility

The initial checkout had two heads: `0090_agent_message_evidence_refs` and
`0090_data_issue_verification`. Fetching GitHub `main` confirmed commit
`e1a7b88de924dbc83cd63d2fb0566f731df0d43f` still contained that unreconciled graph.
A read-only development check instead found the already applied release
`0093_agent_message_evidence_refs`. The exact deployed migration sources were
recovered from the existing reconciliation snapshot under
`/tmp/marketplace-final-correction/integrated-baseline/server/migrations/versions/`:

```text
0090_data_issue_verification
  → 0091_term_asset_mapping
  → 0092_assistant_investigations
  → 0093_agent_message_evidence_refs
  → 0094_duc_odcs_revisions (pending)
```

The three recovered files are restored byte-for-byte. They replace the duplicate
unreconciled `0087_term_asset_mapping`, `0088_assistant_investigations`,
`0089_merge_asset_integrity_investigations` and `0090_agent_message_evidence_refs`
copies. Their feature DDL is preserved under the actual deployed identities;
the spurious merge is unnecessary because `0090_data_issue_verification` already
includes the Asset and Data Issue branches. This is source-history recovery,
not database stamping or reapplication of those existing changes.

ODCS is a new additive `0094` migration with `down_revision` exactly `0093`.
It creates the revision table first, then adds nullable contract and approval
pointers to close FK cycles. No data backfill, status changes or modifications
to existing approval decisions occur. Historical DUCs have null pointers and no
ODCS revisions. It uses native MySQL JSON and enum columns, named constraints and
indexes. Rollback checks for revision/fingerprint evidence before any DDL and
refuses data loss; empty storage supports downgrade/upgrade.

The application startup safeguard is unchanged. Development remains at `0093`,
so this pending checkout intentionally refuses startup until a separately
scheduled, authorized forward migration to `0094`. No development migration,
reset, seed or stamp is performed by this reconciliation. Databases holding the
retired unreconciled branch IDs are a different history: do not relabel or stamp
them to `0093`; they need a separate reviewed reconciliation. Prior disposable
validation databases using those IDs are not reused for the corrected tests.

The migration account needs DDL and TRIGGER privileges. On binary-logged MySQL,
trigger creation also requires the server's normal trusted-function-creator
configuration or an appropriately privileged migration account. This migration
does not change server-global settings. It probes actual trigger permission before
DUC schema DDL and resumes matching schema objects left by an auto-committed
failure without replacing contract, approval or revision data. These MySQL trigger notes describe the historical migration. Use the [current PostgreSQL migration workflow](../server/migrations/README.md) for Marketplace installation.
The integration fixture requires a database ending in `_test`; the dedicated
migration round trip additionally requires `RUN_DUC_REVISION_MIGRATION_TEST=1`
and initially empty revision storage. Concurrency tests additionally require `RUN_DUC_REVISION_CONCURRENCY_TEST=1`
and a separate database ending in `_duc_concurrency_test`; they leave committed
immutable history there so ordinary catalogue count tests remain isolated.
