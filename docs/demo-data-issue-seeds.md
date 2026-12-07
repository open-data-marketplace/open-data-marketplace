# Full-lifecycle Data Issue seed

The existing `scripts.seed_data_issues` command creates a fictional operational
cohort using real catalogue identities. It preserves the original **60-issue**
cohort and adds 48 country Issues: **108 total**, six per canonical Data Domain,
with independent lifecycle,
severity, priority and affected-entity distributions.

| Stage | Fresh cohort |
| --- | ---: |
| NEW | 18 |
| TRIAGE | 18 |
| PLANNED | 18 |
| IN_PROGRESS | 20 |
| VERIFICATION | 16 |
| CLOSED | 18 |

Every country contributes one Issue in each lifecycle state, linked to its own
Products, Terms, Assets or monitoring evidence. Original Issue identities,
events and immutable revisions are unchanged. Country concerns follow their
fictional consent, policy, reporting, reconciliation, claims, renewal, matching
and service-channel scenarios.

All concerns use the implemented Quality category and quality dimensions.
Examples cover identifiers, duplicate events, reconciliation, effective-date
definitions, delayed publication and referential integrity. Business Term and
Glossary reports concern inconsistent interpretation; Use Case reports concern
unavailable reporting inputs. Monitoring reports use their actual Check's rule
and retained observations, rather than assigning an unrelated scenario.

## Prerequisites and commands

Use only a PostgreSQL development or isolated test database. Apply the repository's Alembic
migrations first. Provision the reference catalogue, Application Domains/DAPs,
technical Assets, domain Products and Term associations, and domain Data Quality
history in the order documented in the [demo phase reference](demo-data.md#phase-reference).

From `server/`, explicitly select and acknowledge the database:

```bash
DB_NAME=marketplace_test ENV=test uv run python -m scripts.seed_data_issues \
  --database-name marketplace_test --dry-run
DB_NAME=marketplace_test ENV=test uv run python -m scripts.seed_data_issues \
  --database-name marketplace_test --confirm
DB_NAME=marketplace_test ENV=test uv run python -m scripts.seed_data_issues \
  --database-name marketplace_test --verify-only
```

`--database-name` acknowledges `DB_NAME`; it does not select the connection.
Production mode is rejected. An optional timezone-aware `--reference-time`
anchors the cohort; future timestamps and a different rerun anchor are rejected.
The reference-data runner's optional `--with-data-issues` phase invokes this
same command only after its independently provisioned DAP/DQ prerequisites exist.

The allocated quality Assets must already have saved assessments matching their
current check/execution/result evidence. The seed takes sorted Asset locks,
flushes, and validates all authoritative assessment fields with current reads
before inserting issues. It never silently repairs prerequisite assessments.
If validation fails, run the normal quality seed or review and explicitly apply
[assessment reconciliation](data-quality-consistency-versioning.md#explicit-reconciliation-runbook)
before retrying.

## Lifecycle content

NEW records contain reporting information, but no confirmed owner, actions,
target date or plan. TRIAGE records contain refined scope, observed and expected
outcomes and classification, without pretending planning has finished.
Ownership is confirmed during Planning, not intake.

The planning form also offers **Generate actions with AI** next to manual action
creation. This is separate from demo seeding and runs only on request. It returns
2–4 distinct, editable action titles, replacing unsaved drafts (including the
starter examples) while retaining saved actions. Each suggestion includes an
optional eligible owner and an estimated working-day target. Owners and dates
remain editable; nothing is persisted until the planner saves the plan.

The authenticated `POST /data-issues/{issue_id}/suggest-actions` endpoint accepts
only `expected_version` and checks current visibility, planning authority and
Triage/Planned status. It uses the configured generation provider and the existing
expensive-request throttle. Its response contains 2–4 action objects with
`title`, nullable `assigned_to_id` and locally resolved `assigned_to_name`,
`estimated_working_days`, and `target_date` (an ISO calendar date).
Unavailable providers, invalid output and stale versions return explicit errors
without replacing the current drafts.

The provider receives up to 20 eligible owner ID/role options from the governing
Data Domain responsibility roster, ordered by ID/role rather than by person name.
Roles are limited to Steward, Lead Data Steward and Data Domain Owner. Returned
IDs must match offered options; an empty roster permits only unassigned actions.
These roles support investigation, coordination and governance suggestions but
do not imply technical implementation skills. The server resolves display names
after generation; they are never part of the provider prompt.

Scheduling uses today's server UTC date and an integer estimate of 1–365 working
days from that date for each action, independently. Marketplace computes target
dates by advancing beyond today over Monday–Friday; weekends are skipped, public
holidays are not. Estimates do not represent commitments, actual availability,
or an automatically sequenced plan.

**Privacy boundary:** the outbound request is constructed server-side from an
allowlist of validated issue category, applicable quality dimension or
non-quality subtype, primary subject type, offered owner IDs with controlled
roles, and today's UTC date. Domain names/descriptions, issue
titles and narratives, observed/expected values, impact, root cause, remediation
approach, planning notes, dependencies, existing action text, evidence/files/URLs,
catalogue names, SQL/check definitions, people/team names, issue/catalogue IDs
and existing plan dates are never sent by this action-suggestion workflow.
No free-text summarization or heuristic
redaction is used. Suggestions are deliberately general because the provider
does not receive the actual concern or records. This boundary does not change or
certify the separate intake context-drafting or other existing AI workflows.

Forty issues have agreed plans and issue-specific actions: 2–4 initial actions
per issue, plus one additional action following a failed review. There are
**121 actions** in a fresh cohort. IN_PROGRESS records mix completed, underway,
open and blocked work, including scope corrections and revised accountability.

Eight VERIFICATION records have completed actions and acceptance context but
no final Resolution summary or Resolved at/by. This historical import does not
call the legacy submission command, whose handoff-summary requirement is
unchanged. The current verification-completion form accepts an explicit final
summary when the verifier records Passed.

Ten CLOSED records have Passed verification, a method, concrete review notes,
an implemented correction distinct from the proposed approach, and real
verifier/closure User references. Existing `closed_at` and `closed_by` storage
provides the UI's Resolved at/by; no duplicate resolution fields are added.
One issue failed its first review, returned to remediation, gained an archive
repair action, and passed its second review.

Discussion is stored as **133 real Data Issue comments**, with distinct reporting,
scope-review, remediation and verification updates. Evidence uses notes and real
Term revisions or retained DQ results; there are no fake uploaded files or URLs.
Real quality observations are never rewritten to manufacture a successful check.

## Immutable history and reruns

Every meaningful business change has a linked `DataIssueRevision`, using the
same production serializer, contiguous revision numbers, parent/event links and
strictly increasing timestamps. Activity without a normalized business change
does not manufacture a version. Explicit evolving issue/action state contains
only information available at that moment; historical JSON is not copied from
the final current snapshot. Actions start open with stable IDs and no future
completion, including the later retry action.

Fifty histories refine the description during Triage. Forty refine the
remediation approach, target date and action wording while remaining Planned.
The historical stage reader selects the final same-stage decision, while New
retains its original report. Monitoring reports pin their opening failed result
as investigation evidence even when a later passing result supports closure.

The PostgreSQL baseline preserves microseconds in issue, action, evidence,
event and revision timestamps. Evidence must not predate its referenced Term
revision, including when that revision was published within the same second.
Demo deadlines use whole seconds, but historical ordering retains database
precision. Immutable history is never rewritten on a rerun.

The immutable `DEMO_SEED_MANIFEST` retains the same technical key namespace.
New manifests include `lifecycle_version: 3` and the historical end timestamp.
Incompatible v1/v2 cohorts are **rejected before issue writes**, not relabelled,
overwritten or duplicated. Genuine records, immutable events and human edits
remain untouched. To inspect generation 3, provision a separate empty isolated
development/test database, apply `alembic upgrade head`, and reseed prerequisites
in the documented installation order before running the commands above.
Do not clear an existing development catalogue merely to retry.

One transaction and a session-scoped PostgreSQL advisory lock on the same
physical connection protect insertion. Missing
prerequisites, ambiguous identities, partial cohorts and integrity errors stop
the seed. Existing records are fingerprinted before and after insertion;
unexpected modifications abort the transaction. A rerun creates zero issues,
actions, revisions or comments.

When the import switches between reporters, action owners and commenters, it
flushes pending rows under the previous participant's audit identity first.
These flushes do not commit: the entire cohort still succeeds or rolls back
together. `The audit actor cannot change while writes are pending` is a seed
transaction-boundary bug, not an environment-variable or permission setting.
After deploying the corrected seed, rerun the same command; do not reset the
database or disable auditing. If using `scripts.seed_demo`, rerun that runner so
the deferred ODCS contract phase also executes after Data Issues succeed.
