# Audit history and retention

The `audit_record` table is the durable history of successful Marketplace
changes. It is separate from editable personal activity, conversations, job
history, contract decision attribution and MCP invocation receipts.

## Required events

Authenticated human creates, updates and deletes of Marketplace records are
recorded, including:

- User creation, profile edits, platform roles, domain responsibilities,
  suspension/re-enabling, password replacement and session revocation.
- Application Domain creation, edits, parent moves, ownership transfers and Data
  Custodian assignments/removals; Source System creation, edits and deactivation,
  including automatic Application Domain assignment and explicit domain reassignment.
- Assignment, replacement and removal of ownership of domains, glossaries,
  Business Terms, Data Products, Use Cases, Assets and Source Systems.
- External agent identities, roles, tool grants, credential issuance, rotation,
  expiry, revocation and removal; source connection configuration and credentials.
- Catalogue creation, edits, association changes, publication, archival,
  retirement, draft discard, domain deletion and explicit bulk cleanup.
- Activity edits/deletes, conversation creation/updates/deletion (including clear
  all), source sync requests and schedule administration, and contract changes.

A receipt stores a UTC timestamp, actor kind, stable user ID (or independent
external agent ID), operation, object type, object ID and a generated description
containing changed field names. Self-registration is attributed to the newly
created User. Actor IDs and object IDs deliberately have no foreign keys: deleting
an account or object cannot erase or reassign historical attribution. Names and
email addresses are not copied. Existing contract decisions and MCP receipts
continue to retain their existing attribution.

Source System Data Domain and Application Domain associations, parent Application
Domain references and source references in connection/schedule records retain safe
numeric before/after values. This includes the compatibility lineage source-scope
endpoint, which changes the canonical Source System association. NULL association
values retain their normal meaning: Enterprise Shared Capability for Data Domain,
and No Application Domain for Application Domain.

Only numeric ownership/user/domain/agent references, controlled roles and tool grants, and account/access flags retain before/after values. These allow deleted responsibilities and former ownership to remain understandable. Other changed values are never copied. This excludes plaintext or hashed passwords,
bearer credentials and their digests, encrypted credentials, connection options,
SSO state and tokens, user-provided names/descriptions, prompts, responses, tool
arguments and error contents. A password change says which credential object and
field changed, without recording its old or new value.

Reads do not generate audit records. Page-view/open/search-click activity receipts,
MCP read receipts, OIDC flow housekeeping and derived semantic indexing state are
excluded. Read endpoints that only load data produce no receipts. Scheduled and
worker operations without a human initiating session retain their own operational
history; they do not invent a human actor. Database-enforced cascades are part of
the audited parent deletion; explicitly issued child deletes/updates also have
individual receipts.

## Structured events (schema version 2)

Revision `0108_audit_structured_events` extends `audit_record`; it adds no second
audit table. All new columns are nullable, so legacy receipts are preserved
unchanged and never backfilled with invented actors, request IDs or values. The API
reports a missing `schema_version` as 1 and leaves other structured fields `null`.

| Column | Purpose |
| --- | --- |
| `event_id`, `schema_version`, `event_category` | Globally unique UUID, contract version (2 for the central writer; 1 for automatic listener receipts), and `mutation`/`business`/`security`/`operational`. |
| `subject_type`, `subject_id` | Primary logical subject (see below); a stable string with no foreign key. |
| `changes`, `event_metadata` | Bounded JSON field differences and contextual metadata. |
| `request_id`, `correlation_id`, `operation_id`, `transaction_id`, `sequence_no` | Correlation and ordering. Events written in one database transaction share `transaction_id` and are numbered in order. |
| `source`, `outcome` | `api`/`mcp`/`import`/`worker`/`system` and `success`/`failure`/`denied`. Mutation events must be `success`. |
| `on_behalf_of_user_id`, `credential_id` | Verified human initiator of a delegated action and the credential record ID (never token material). Actor identity itself stays in `actor_kind`, `user_id`, `agent_id` and `application_id`. |
| `data_domain_id`, `application_domain_id` | Historical attribution snapshots without foreign keys. |

Operations are `create`, `update`, `delete`, `import`, `publish`, `approve`,
`reject`, `assign`, `unassign`, `enable`, `disable`, `revoke` and `restore`. The
operation is separate from the category. Callers cannot supply other values, and
MySQL check constraints enforce the category, outcome, source and subject
vocabularies. A version 2 row must carry its event ID, category, subject and outcome.

### Canonical subjects

The 14 subject types are `user`, `data_domain`, `application_domain`,
`data_product`, `use_case`, `data_use_contract`, `business_term`, `glossary`,
`data_asset`, `critical_data_element`, `data_issue`, `data_quality`,
`classification` and `tag`. They are logical categories: several physical models
(for example Use Case strategy and business-value rows) belong to one subject.

`audit_record` keeps the primary subject in `subject_type`/`subject_id` for
timestamp-ordered primary history (`ix_audit_record_subject`). The
`audit_record_subject` table links an event to every subject it concerns, with
`primary`, `related` or `affected` relationships, so related-subject history is one
index range scan and no event payload is duplicated. A unique key prevents the same
subject twice per event; a unique generated column allows at most one primary
subject per event; the writer requires exactly one and mirrors it in `audit_record`.
Neither table has a foreign key to subjects, so history survives their deletion.
The association's foreign key to `audit_record` cascades solely for separately
authorized retention operations; application guards reject deleting or updating
either table.

### Field changes and sensitive values

`changes` maps each field to `{"before": state, "after": state}`. A state is
`{"present": true, "type": ..., "value": ...}` (types: `string`, `boolean`,
`integer`, `decimal` as an exact string, `enum`, `date`, UTC `datetime` ending in
`Z`, `null`, `reference`, `revision`, `json`) or `{"present": false, "reason":
"missing"}` / `"not_captured"`. Missing, NULL, empty string and not-captured values
are therefore distinct, and old values are never inferred from new state. Naive
datetimes, floats, ORM objects, oversized values and over-deep JSON are rejected
rather than stored or truncated, so a failed serialization never yields a success
event.

`app/audit/policy.py` holds the retention policy per physical model. `capture`
fields keep values; `redact` fields keep only `{"changed": true, "value_policy":
"redacted"}`; `reference_only` fields (content held in immutable revisions such as
Business Term, Data Use Contract ODCS, Data Product release and Data Issue
revisions, or Comment bodies) accept only revision references. Unlisted fields of a
registered model default to `redact`, field names that look like passwords, tokens,
keys, credentials, prompts, evidence or hashes are redacted unless explicitly
reviewed, and models without a registered policy are rejected. JSON keys that look
secret are masked, even in metadata. Later phases register each model of the 14
subjects.

### Writing events

`app.audit.writer.write_audit_event` validates an `AuditEvent`, applies the policy
and inserts the record with its associations on the caller's session. It never
commits and opens no session. An insert failure rolls back the whole transaction and
raises `AuditWriteError`, so a caller that swallows it still cannot commit the
business change. The ORM and bulk listeners write version 2 events through the same writer (see
Automatic auditing). Glossary Excel import also writes an explicit `business`
`import` event on its `glossary` subject.

## Automatic auditing

* **Coverage registry** (`app.audit.coverage`): every mapped table is classified as
  audited, child, specialized (revision-held content, references only), maintenance
  (reference data changeable only by `internal-maintenance`/`seed-loader`) or
  excluded with a written reason. A test fails for any unclassified table and
  requires all 14 subjects to be reachable.
* **Listeners** (`app.audit.service`): `before_flush` loads preimages with
  `SELECT ... FOR UPDATE` and resolves subjects before deletion;
  `after_flush_postexec` writes events in the same transaction; rollbacks and
  savepoint rollbacks discard pending events. `do_orm_execute` audits single-table
  ORM UPDATE/DELETE (literal values give after-values, SQL expressions are marked
  not captured, no-ops produce nothing) and one-row literal INSERT.
* **Actor context** (`app.audit.context.AuditContext`): immutable, bound to the
  Session by trusted code. Humans, agents (credential ID, scopes), external
  applications, the assistant (with the verified initiating user) and named system
  identities are distinguished. A covered write without context is rejected and the
  transaction rolled back. A session cannot change actor while writes are pending.
* **Boundary**: raw `text()` DML, multi-row/upsert INSERT, multi-table DML and
  parameter-set DML on covered tables are rejected. Connection-level Core DML
  (`db.connection().execute`, engine connections, Alembic migrations), database
  cascades and triggers, and in-place nested JSON mutation are not observable by
  Session events and are controlled by code review and the migration process.
* **High volume**: system and import writes are compact (row-level events without
  field values); technical DQ results and scan telemetry stay in their own tables.

## Production hardening still required

Independent failed-security-event persistence, off-database archival and
database-level append-only privileges are not part of this phase.

Existing append-only enforcement is unchanged and extended to
`audit_record_subject`. These guards are application-level; they do not make the
database tamper-proof.

## Durability and access

ORM writes and application bulk updates/deletes share the audit hooks. Services
bind their checked caller before any writes, including direct service entry
points and the separate conversation sessions. Audit inserts participate in the
business transaction: rollback removes both the change and its receipts, and an
audit insert failure prevents committing the change. Failed/denied attempts do
not represent changes and are not stored in this table.

There is no public audit write, update or delete endpoint. ORM and bulk SQL
attempts to edit/delete audit receipts are rejected by the application. Database
operators must restrict the application's audit table privileges to INSERT and
SELECT, using a separate migration/maintenance account for DDL and approved
maintenance. Direct SQL and privileged database access are outside these
application hooks and require database/operator controls. No production grants
are changed by this migration. Alembic downgrade deliberately retains the independent audit table and its rows; upgrading again reuses it.

## Retention rules

These rules describe the supported lifecycle. No automatic expiry, purge worker,
new legal retention period or production maintenance operation is introduced.

| Record | Retention and deletion rule |
| --- | --- |
| Marketplace activity | Personal interaction history, retained until the user/admin edits or deletes it, or catalogue cleanup removes it. Existing foreign-key restrictions still apply to account deletion. It is never evidence of administrative changes. |
| Catalogue Comments and revisions | Normal moderation soft-deletes a Comment, retaining its identity, replies and private historical content; ordinary projections mask deleted bodies. No automatic expiry or public history/purge API. Approved erasure requires the separate reviewed maintenance path, including revision redaction and applicable holds/backups. Required author/editor references restrict account deletion. |
| Conversations and turns | Retained until the owner explicitly deletes one/all conversations or the owning account is deleted; conversation deletion cascades to turns. Deletion receipts contain IDs and field names only, never conversation content. |
| Source sync job history | Retain queued/running jobs until terminal, and retain terminal history for operational diagnosis. Source System deletion follows its existing foreign-key lifecycle. No new age-based deletion is enabled. |
| Semantic job history | Keep existing queue/retry/deduplication lifecycle; derived jobs are operational records, not an audit trail. No new age-based deletion is enabled. |
| Human/agent change audit | Retain append-only across actor, credential, conversation and catalogue deletion. No user-facing deletion or automatic age-based purge. |
| MCP invocation receipts and contract decisions | Preserve their existing durable attribution and lifecycle; this change introduces no purge. |

Before enabling time-based retention, the product/data owner must select the
periods and handling of any holds, and approve a separate maintenance migration
or job. Cleanup must not remove active jobs, resurrect deleted conversations, or
cascade from personal history into audit records. Backups must follow the same
approved retention policy; deleting live content alone does not purge backups.

## Administrator audit view

Open the profile menu → **Settings → Audit log**. The read-only table shows each
UTC-backed timestamp in the browser’s local timezone, action (Create, Update or
Delete), changed record and human or external-agent identity. Expand **View change
details** for the existing content-free receipt description. **Filters** opens
action and actor-type selectors plus a literal, case-insensitive search across
current usernames, emails and agent names. Numeric searches also match exact
retained User or Agent IDs. **Apply filters** starts at the first matching page;
**Reset** returns to the full history. Each page contains at most 100 entries.

`GET /admin/audit-log` requires an administrator browser session and returns
`items`, the filtered `total`, `offset` and `limit`. It accepts optional
`operation=create|update|delete`, `actor_kind=user|agent` and `actor_search` (up to
255 characters), with `offset >= 0` and `1 <= limit <= 100` (default 100). Records
sort by timestamp descending, then ID descending for equal timestamps. Filtering
and counting happen before pagination. Responses use `Cache-Control: no-store`.

Names and emails are resolved from current profiles, never copied into retained
receipts. Renames change those display labels; after deletion the view retains the
actor’s stable ID and can still be searched by that ID. This view shows successful
change receipts, not page views, failed attempts or the separate MCP invocation
log. Reading it produces no new audit record. It adds no schema change and requires
the existing `0056_audit_records` migration.

## Security events and operational metrics

Refused access (failed login, invalid/expired/revoked agent or application credentials, HTTP 401/403, attempts to rewrite audit records) is recorded as an `event_category='security'` audit record. It is written from its own short transaction so it survives the rollback of the refused request. It is best effort: if it cannot be stored, only the exception class is logged and the HTTP response is unchanged. Unauthenticated callers use the `anonymous` actor kind with no actor ID. Submitted usernames, passwords, tokens, headers and URLs with identifiers are never stored; only the route template and method are kept. Events are throttled to 20 per minute per reason, actor and source.

`app/audit/metrics.py` exposes in-process counters (`events_written`, `writer_failures`, `missing_context`, `unsupported_dml`, `security_events_recorded`, `security_event_failures`, `security_events_throttled`, `serialization_failures`, `payload_size_violations`). Alerting counters also emit an `event=audit_metric` log line; alert on any non-zero `writer_failures`, `missing_context` or `security_event_failures`.

Still required before production: DB privilege separation (runtime user INSERT/SELECT only on audit tables), archive/immutable storage, retention policy, and explicit business events for publication, ownership transfer and credential lifecycle.
