# Durable scan requests — first slice

UI scans, authenticated engineer API calls, and due scheduled jobs use the existing
`source_system_sync_run` PostgreSQL queue. One run row is one execution request; equivalent unstarted work can have several
logical submissions. Resumable attempts retain the execution ID. No second queue,
message broker, or scanner implementation is introduced.

## Acceptance and status

`POST /source-systems/{id}/sync` returns 202 with the durable run ID, including
when this Source already has work. The optional existing DiscoveryScope body
narrows catalogs/schemas. Exact-table selection is not supported in this slice;
use a catalog/schema containing the intended table. A scope override remains
administrator-only. `?trigger=api` identifies an engineer API submission;
`manual` is the default and callers cannot impersonate a scheduled trigger.
All existing Source-operation and configuration-readiness permissions remain.

An optional `Idempotency-Key` header accepts 1–128 ASCII letters/digits or
`_.:-`. Keys are scoped to the Source and authenticated user, retained with the
request, and reused after completion as well as while queued. The same key and
original scope/job kind/trigger/actor return the same ID. Different intent with
the same key returns 409. Distinct keys (or omission) represent distinct logical submissions, which can share
one equivalent, never-started queued execution.
The UI retains a key after a transport failure and uses a new key for a deliberate
new request; page reload does not persist an unresolved browser key.

The existing history, progress, SSE/reconnect and cancellation endpoints follow
the same ID. A queued activity explains whether the request initially waited for
another Source scan or worker capacity. It is timestamped history, not a promise
of current queue position or estimated start time. The primary In Progress action
reopens observation; Queue another scan deliberately submits another intention; an equivalent queued
request can be reused and the dialog explains that outcome.

## Ordering, ownership and recovery

Three workers may consume different Sources or catalog children. Within a Source,
the smallest nonterminal run ID must finish before another request starts. A
parked queued Unity parent still owns its place while its children run. The
ordinary queue selector, authoritative source-first claim, and child scheduler
all enforce this rule. Waiting same-Source requests cannot prevent their
predecessor's child work from being dispatched. Existing cross-Source fairness,
provider quotas, leases and before-commit fences remain unchanged.

Metadata queue acceptance pins the existing immutable policy, mapping, lineage and
performance snapshots. This first slice deliberately preserves that contract:
configuration/policy writers may still reject changes while requests are pending.
Worker admission rechecks a human requester's enabled account and live Source
operation authority. Revocation fails that request explicitly before discovery;
existing execution-time Source, configuration, external-application and ownership
checks continue. Historical/system jobs without a human requester remain trusted
internal submissions. Changing to admission-time policy pinning is deferred.

Manual Soda scans and application quality scans use these same FIFO workers,
submission receipts, leases and cancellation fences. Quality jobs do not create
metadata Scan Policies or automatic schedules. Their saved Soda selections are
revalidated against existing canonical Assets during collection and commit.
Human Soda requesters must retain administrator authority at admission.
Administrator API submissions retain their human requester and use the same
mapped selection. Token submissions without an application scope are rejected.
Application quality scopes retain the exact catalog, datasource UUID, credential,
original Data Domain and authorization revision; these fields are not discovery
filters and cannot be discarded during normalization or coalescing.

Cancelling an unstarted queued request does not advance the Source generation or
revoke another run's lease. Cancelling a started/resumable run retains the existing
fencing behavior. Acceptance and its request identity commit together; rollback
leaves no reserved key. A lost acknowledgement is resolved by retrying the same
key. No checkpoint, receipt or scanner algorithm was replaced.

## Scheduled requests and future admission controls

A due schedule creates a request even if a manual scan is queued/running. The
Source and schedule locks serialize scheduler processes; next occurrence and
request commit together. Uninitialized schedules initialize without a catch-up
scan. Disabled/inactive/unready Sources retain their existing skip behavior.
Missed occurrences still use the existing next-occurrence calculation, rather
than creating one request for every elapsed interval. Pending scheduled requests
are not merged with manual/engineer requests.

Hourly/day admission limits, backlog caps, priorities, estimated starts,
persistent browser retry keys are deferred. Queued-only coalescing is described below.
Do not confuse scan-start limits with the shared provider request-start quota.
External-application token scan endpoints also benefit from queued acceptance, while
retaining their independent authorization and idempotent request-receipt contracts;
this change does not broaden their catalog/domain scope.

## Scan queue overview

Administrators open **Metadata Configuration → Scan queue**, beside Source Systems
(`#admin/technical-metadata/scan-queue`). This uses existing requests and includes
manual, scheduled and API submissions, failures and cancelled history.

Summaries cover all Sources regardless of filters. “Today” means UTC completion
date. Already-started Unity parents parked between worker quanta appear Running.
These counts describe requests, not active worker utilization. Missing historical
requester attribution is shown explicitly, not inferred from current settings.

Search Source names/codes or an exact request ID; filter Source, status, trigger
and submission period. Server pagination shows eight requests per page, newest
first. Filters/page survive reload. Visible views refresh every five seconds;
hidden views pause polling. Errors retain previous results with a stale warning.
Details reuse the existing progress dialog.

`GET /api/source-scan-queue` returns narrow page projections, exact totals and
summaries. `GET /api/source-scan-queue/sources` searches at most 50 Source options.
Neither loads complete scope/progress JSON into the application. Administrator
permission is checked before global data is returned; Source management alone
does not grant this global overview.

Cancellation requires confirmation and
`POST /api/source-scan-queue/{run_id}/cancel`. The server locks Source then request,
rechecks that execution never started, and uses existing cancellation logic.
If a worker started first, HTTP 409 preserves it and asks for refresh. Cancelled
requests remain in history; there is no DELETE operation. Running scans retain
their existing Source-specific cancellation behavior.

The overview itself adds no migration or scanner configuration. It requires the preceding
scan-request queue migration described above.


## Queued-only request coalescing

`pg_0012_scan_coalescing` adds a compact equivalence digest on runs, a partial
(Source, digest, ID) index for `status = queued AND started_at IS NULL`, and the
`source_scan_submission` ledger. No historical run is backfilled or made eligible
without proof. The ledger adds one small INSERT per deliberate submission, not
per Asset/page. It uses the shared timestamp trigger and an indexed run/ID cursor.
Hash keys and authority/configuration digests remain private.

All submissions lock Source first, like worker claims and cancellation. Selection
then locks the matching never-started run. A running scan, a parked Unity parent
with started_at, or a terminal run is never joined. Cancellation/claim races
therefore have a single transactionally ordered outcome. No worker, quota,
checkpoint, application, finalization, lease or execution-time authority contract
changes. The Source FIFO still orders **executions**, not ledger rows.

Matching requires the same Source; normalized, case-sensitive catalog/database/
schema selections and every discovery option; job kind; lineage settings;
published Source policy ID and delegated group revisions; actual Source and
connection configuration/credential version; effective operator/performance
settings; Domain/Application Domain revision; and requester authority. Name lists
are sorted, without changing case or treating empty lists as unrestricted. Saved
scope (`null`) and an explicit scope stay separate. Full Source and schema-only
requests never merge. Operational Source.updated_at is not a configuration
revision: Source settings themselves, immutable policy IDs and credential/group
revisions are included directly. Connection-test/user/profile edits may
conservatively prevent reuse. No revision cache is introduced.

UI and API requests by the **same human** may share work, but different humans
cannot. Their individual manual/API origins remain in the ledger. Scheduled
occurrences share only other equivalent scheduled requests; they never borrow a
human's authority. Unattributed internal callers are not automatically coalesced.
External Applications additionally require the same application, credential,
original Domain, catalog identity, scope revision and complete authorization
inputs. Different credentials intentionally stay separate because their live
revocation boundaries differ. Existing live authorization is still checked on
submission, replay and execution; matching is not permission to execute.

Each new key (or unkeyed deliberate submission) has its own immutable identity,
requester/application/credential attribution, original scope, origin and received
created_at. It points to the existing execution when coalesced. The original run's
requester/trigger/time and application execution receipt are never overwritten.
A same-key retry returns that original logical submission, including after
completion/cancellation, and adds no ledger row or execution. Changed intent with
the same key returns 409, after authorization checks. Historical keys retain their
existing contract. Application aliases preserve the original public UUID and one
execution-authorization receipt per run.

Submission responses add `submission_id`, `submission_outcome` (`created`,
`coalesced`, `replayed`) and `submission_message`. For example: “An equivalent
scan is already queued — request #123.” Ordinary history reads have no submission
feedback. Global queue/history counts remain execution counts. Authorized Source
history readers can inspect attribution using
`GET /source-systems/{id}/sync-runs/{run_id}/submissions?after_id=0&limit=50`.
It returns at most 100 items, with a next_after_id cursor, and never returns keys,
credentials or authorization digests.

There is no new hourly/day admission policy in this slice. Future logical
admission accounting must charge the deduplicated submission identity **after**
key resolution, in the same transaction. Existing transport/anti-abuse HTTP rate
limits still count network requests, including retries; bypassing those with an
unverified key would weaken protection. They are separate from logical scan
admission and provider request quotas.

Acceptance/alias persistence is atomic with the run and original application
receipt. A failed transaction reserves nothing. An uncertain acknowledgement is
resolved through the same key. A coalesced caller cancelling the shared request
cancels the execution for **all** its submissions; existing Source-admin
cancellation permissions still apply. Detaching one subscriber is not supported.
Submission/key tombstones survive explicit run/Source deletion with a cleared run
reference and retained original Source ID. Application aliases also retain their
canonical public receipt reference, so deletion cannot make a consumed key fresh
again. There is no automatic cleanup or independent TTL.

### Deployment and rollback

Drain/pause owned submissions and workers, then run `cd server && uv run alembic
upgrade head` against the intended database after reviewing unapplied ancestors.
Restart API/workers from matching code. The migration is additive: one small
partial run index, one new table, two ledger indexes and timestamp trigger. Index
creation briefly requires normal PostgreSQL DDL locks; use a quiet local window.
No provider fixture, scanner throughput default or protected history changes.

Keep the additive schema on rollback. A populated ledger deliberately blocks
`alembic downgrade`: retry aliases/caller history must not be erased. Older code
cannot honor new aliases; pause new submissions rather than reverting to an
older binary that silently forgets them. Never delete evidence to force reversal.
Empty isolated schemas support the normal downgrade/upgrade round trip.

## Local staged Unity recovery configuration

`SYNC_UNITY_LEASE_SECONDS` optionally overrides the generic
`SYNC_STALE_RUN_SECONDS` lease for **staged Unity metadata work only**. It accepts
60–3,600 seconds; absent means the existing generic lease (900 seconds by
default). Other connectors and legacy execution retain their generic lease.
New submissions pin the override in immutable performance settings. Already
queued/historical runs without it retain the generic contract; changing an
operator setting cannot shorten a live attempt. Catalog children use the same
pinned duration as their coordinator. No database migration is required.

The local rehearsal uses 90 seconds, with the existing heartbeat cadence capped
at one third of the lease (30 seconds). Healthy independent renewal retains
ownership during remote I/O; the five-second SQL budget and before-commit
Source/run/attempt checks remain unchanged. Death is recovered after database-time
expiry plus worker polling and lock/dispatch delays, rather than by trusting a
PID or manually expiring a lease. This is a recovery bound, not a promise of
90-second completion or permission to commit without a live fence.

Use identical operator configuration for the API, worker supervision and
scheduler. The rehearsal launch manifest supplies the complete allowlisted
`SYNC_*` / `UNITY_STAGING_*` execution environment to scheduler subprocesses;
validate every submitted run's pinned settings before continuing the burst.
Otherwise a separate scheduler may silently pin defaults (10 requests/second,
100 application rows) while API submissions pin 25/500. Request rate and
application batch size are separate controls. The local application settings
use `UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND=25` and
`UNITY_STAGING_APPLICATION_BATCH_SIZE=500`; production defaults remain unchanged.

Roll back the local override by removing `SYNC_UNITY_LEASE_SECONDS` and
restarting owned launchers after draining active work. Do not edit persisted
settings, ownership or checkpoints. Already queued runs keep their submitted
contract, including during takeover. Additive reader support can remain deployed.
