# Data Quality consistency and Data Issue versions

## Consistent quality state and issue history

Quality evidence, assessment and issue history have separate purposes.
Evidence records observations. An assessment summarizes the current governed
state. An Issue version preserves the state reviewed at a particular point
in its lifecycle.

### Transaction and lock policy

Quality writers acquire all Asset IDs in ascending order before mutable checks,
execution/result evidence and current assessment rows. Ingestion also locks its
external execution identity after Assets. Issue condition/issue effects follow
quality evidence mutation, within the same transaction. Issue-only commands
lock the issue before children; they never acquire quality Asset locks.
No intermediate commits or global isolation changes are permitted.

Flush validated changes before refreshing evidence. Current reads must also
refresh identity-map objects; flushing first prevents refresh discarding local
changes. Historical result payloads are not edited; supersession only changes
the current/archive marker. Assessments are retained and superseded, not
silently corrected in place.

Issue snapshots retain existing explicit column/ordered child conventions,
stable subject/action/evidence IDs and result references. Compare normalized
business values centrally, excluding timestamps, ORM tokens, revision pointers
and external sync metadata. Discussion stays in its own immutable activity
records; it does not create business revisions. Technical index writes likewise
do not call the business version recorder.

Lifecycle navigation preserves the original NEW reporting revision and completed
verification outcome semantics. Other completed stages use the highest matching
revision number, including same-status edits. Existing reopening boundaries
invalidate later stages from previous visits. History compares the selected
version and immediate predecessor, never today's issue.

No automatic deadlock retry is added: existing operations report database errors
and roll back. Tests must report deadlocks rather than hide them. Any future
bounded retry must repeat the complete transaction from fresh state.

## Operations and verification

Reconciliation must be an explicit command, dry-run by default, with a bounded
ID batch and resume cursor. It uses the same Asset serialization/current reads
as normal writes and appends an audited replacement only when counts, score,
coverage, status or evidence identity differ. Historical payloads stay intact.
Operators should retain dry-run output and validate named Assets, not the most
recent global row. Never reconcile at startup or rewrite historical evidence
in a migration. A rollback of a correction means another audited recalculation,
not deletion of the replacement/history.

Performance evidence must include query count and elapsed time on the local
test dataset, concurrency outcomes and representative snapshot size. These are
correctness costs, not a claim of production throughput improvement.

### Explicit reconciliation runbook

Run from `server/`, with the normal environment pointing at the intended
database. First review the dry-run JSON for explicitly named Assets:

```bash
uv run python -m scripts.reconcile_quality_assessments --asset-id 123 --asset-id 456
```

Only after reviewing the differences, apply that bounded batch:

```bash
uv run python -m scripts.reconcile_quality_assessments --asset-id 123 --asset-id 456 --apply
```

For a catalogue review, use an ordered batch and resume using the returned
`next_after_id`, not an offset:

```bash
uv run python -m scripts.reconcile_quality_assessments --after-id 0 --limit 100
uv run python -m scripts.reconcile_quality_assessments --after-id 100 --limit 100
```

The second command is illustrative: substitute the actual cursor from the first
report. Each invocation uses a fresh transaction; batch sizes are 1–500.
Dry-run acquires the same locks as apply, but rolls back and persists nothing.
Apply commits replacements and their `internal-maintenance` audit receipts
together. Missing Assets fail explicitly. Score and coverage values in reports
are decimal strings, preserving exact values and audit metadata compatibility.
Repeated apply with identical evidence is a no-op. Both modes can briefly block
concurrent writers to the same Assets; schedule small batches accordingly.

There is no new schema migration. Use the existing Alembic upgrade workflow;
0086 creates the immutable revision schema and one honest current-state baseline
for legacy issues. It does not invent past revisions from incomplete events.
Do not downgrade 0086 as an application rollback: that would discard history.
An application rollback must retain revision/evidence tables and pointers.

### Version triggers and compatibility

The full issue snapshot is the shared source for meaningful-change detection:
description, ownership, severity/priority, lifecycle state, plan dates and text,
ordered subjects, remediation actions, evidence and links are business state.
Creation/update timestamps, concurrency tokens, revision pointers and external
sync metadata are excluded recursively. Surrounding whitespace and absent/empty
text are equivalent. Semantic changes to nested actions or evidence do create
versions; identical submissions do not. Existing action completion instants and
unchanged planning calendar dates are preserved rather than rewritten.

The first automated failure snapshot pins the exact immutable result that
triggered the issue. Repeat/passing observations may remain timeline activity
without a new business revision. Discussion remains separate activity. No
mutable assessment payload is embedded into issue history.

No endpoint or request/response schema was added or renamed, so generated client
types remain unchanged. The existing optimistic `version` token stays opaque;
business revision numbers remain sequential and independently navigable. A
stale editor receives 409 and must reload rather than overwrite newer work.
Quality arithmetic, role checks and status-transition permissions are retained;
PLANNED-to-PLANNED full-form editing is the intentional new behavior.
