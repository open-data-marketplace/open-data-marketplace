# Source scan concurrency and recovery

See [Unity Catalog scan execution and recovery](unity-catalog.md#scan-execution-and-recovery)
for durable staging and [monitoring and tuning](unity-catalog.md#monitor-and-tune-scans)
for the connector's settings.

## Queue and configuration boundary

All trusted triggers serialize queue acceptance on the Source System row inside `enqueue_source_sync`; callers commit the queue row. UI/API requests and due scheduled jobs now persist distinct queued requests while an earlier Source scan is active. Same-Source execution remains FIFO and serialized, including parked staged parents. See [Durable scan requests](scan-request-queue.md) for idempotency, status, cancellation, requester revalidation, rollout and the deliberately deferred admission controls. A locked source can be skipped and rechecked on its next scheduler tick. Different sources have independent ownership.

Queue creation pins the immutable source-policy ID, mapping-group policy versions/effective scope and domain grants, source-domain default, Import lineage flag and validated provider input. Grant snapshot reads use locking reads so the queued request captures current grants. Draft policy edits remain possible; publication, delegation/grant changes, lineage settings, connection/credential changes and source-domain changes wait until active jobs finish. An administrator receives 409 rather than silently changing an in-flight job. The later scan pins the newly published configuration. Schedule cadence may change for future triggers.

Revocation is deliberately not an asynchronous rewrite of a running job: an active valid run blocks the mutation. Cancel it, finish it, or recover its expired ownership first, then revoke. Revoked/disabled delegations retain their existing hold behavior and cannot broaden source-default inclusion. A stale live worker cannot undo revocation/publication after recovery.

## Durable ownership and fencing

The PostgreSQL baseline schema includes a monotonic Source System execution generation and private run token, generation and lease expiry fields. Claims lock source then run, advance the generation and create an independent UUID token. The PostgreSQL clock in UTC determines expiry, independent of worker clocks. Private tokens are not exposed through configuration/results APIs; the run's effective scope reports generation and lease duration for diagnosis.

Claims skip a currently locked source and defer its queued job instead of waiting until a lock timeout terminates the worker. The short claim transaction uses the existing READ COMMITTED convention: after locking the source, it reads other active jobs without a range lock. The source mutex preserves exclusivity while avoiding cross-source running-status index locks and stale repeatable-read snapshots.

Every metadata transaction, lineage page/result/coverage update, heartbeat and finalization validates ownership under the source-first row lock. A before-commit check closes the validation-to-write gap. Expired/replaced ownership cannot commit uncommitted work, report completion, reconcile missing Assets or overwrite a newer policy's applied decisions. Recovery revokes the token and advances the source generation. A still-live process may finish an outstanding source read, but it cannot persist the result after takeover.

Database row locks and durable lease fields govern scan writes at short transaction boundaries. No repository transaction spans connector I/O.

## Heartbeats, bounded units and retries

`SYNC_STALE_RUN_SECONDS` remains the lease duration (default 900 seconds, minimum 60). Successful safe units renew heartbeat/expiry; an independent daemon renews during discovery/staging every min(30 seconds, lease duration/3). Worker polls, scheduler ticks and busy-worker heartbeats perform stale recovery, in bounded batches of 100 with locked rechecks. Recovery requires a reachable PostgreSQL server and at least one running updated worker/scheduler; maintenance cadence, transaction contention and backlog affect latency after expiry.

A heartbeat that encounters a retryable PostgreSQL transaction error rolls back that renewal and retries on the next scheduled heartbeat. A live metadata batch may hold the same Source System lock. Contention does not itself revoke ownership or extend an expired lease: every write and commit still checks the current generation, token and database-time expiry. Other heartbeat failures stop further work.

Metadata batches and lineage pages commit independently with counters. Each lineage page records partial progress so a hard crash cannot lose the record of valid committed evidence. Final missing detection is an atomic fenced transaction using existing completed-scope eligibility rules. Failed/cancelled/ownership-lost executions do not finalize. Partially succeeded discovery retains the existing per-scope completeness contract: a healthy, fully enumerated scope can reconcile independently from an inaccessible sibling. Lineage remains additive.

PostgreSQL SQLSTATE `55P03` (lock unavailable), `40P01` (deadlock) and `40001` (serialization failure) cause a retry of the rolled-back metadata or finalization unit, with at most three attempts and fresh fence validation. Connection errors or ambiguous commit outcomes are not automatically replayed. Explicit source identities, Contains keys and identity-bound evidence make a later new-run retry idempotent; governance remains on the original Asset IDs.

## Crashes and cancellation

A crash stops renewal. Once expiry is observed, recovery marks the original run failed with `stale_worker`, preserves its committed progress/history, and revokes ownership. Recovery does not run missing detection, delete Assets or retire lineage. The existing retry convention remains explicit: enqueue a new run; no speculative resume from an unknown connector cursor is attempted.

SIGTERM/SIGINT uses the existing worker stop flag. Polling stops, connector cancellation is checked where supported, and stop validation at safe transaction/commit boundaries rolls back an uncommitted unit. Valid earlier commits remain; missing reconciliation cannot commit after cancellation is observed. A finalization that already won its boundary may finish. A hard kill instead follows lease-expiry recovery. The Source System progress dialog supports authorized cancellation through `POST /source-systems/{system_id}/sync-runs/{run_id}/cancel`. The queue has a separate [waiting-request cancellation action](scan-request-queue.md).

All job/recovery/retry messages use fixed codes and run/source IDs. Driver/provider exception text, passwords, connection strings and credentials are not logged.

Quality mapping exclusions additionally emit `scan.quality_mapping_unresolved`
warnings through the same structlog console/JSON projection. They include bounded
physical catalog/database/table/column identifiers, provider identities and a fixed
reason code, without retaining raw checks, definitions or results. Unity Catalog
schemas are exposed as `database_name` in this operational mapping context.

## Migration/deployment

The PostgreSQL schema stores leases alongside immutable scan inputs and run history. Follow the [deployment migration and activation procedure](deployment.md) when upgrading the API and scan workers.

Actual process tests are in [test_scan_execution_process_mysql.py](../server/tests/source_systems/test_scan_execution_process_mysql.py): independent processes race manual/scheduled/API triggers, contend for ownership, run separate sources, receive SIGKILL/SIGTERM, cross a real 60-second recovery window, simulate takeover and verify governance/idempotency. Additional tests exercise real lock timeout retries, long-I/O heartbeat renewal, peer recovery, lineage-page fencing and cancellation after staged missing updates.

## Live progress and activity

Unity Catalog visibility limits are informational, not metadata-retrieval warnings.
A scan that successfully reads all visible metadata can finish as Succeeded while
its inventory remains unverified (`inventory_complete: false`). Its activity explains:
“The source may only show metadata visible to the scan account. Assets not seen in
visibility-limited areas are kept and are not marked as missing.” Permission errors,
timeouts, malformed metadata and other retrieval problems still produce warnings.
This applies to both legacy and staged scans. Historical activity is not rewritten.

The PostgreSQL baseline schema includes nullable `source_system_sync_run.progress_json`. Existing rows keep their status and counters without invented historical activity. New runs retain the latest 100 timestamped, monotonically numbered milestones. Queue acceptance, worker claim, remote batch reading, received object kinds, committed batch changes, enumeration outcomes, optional lineage checking, reconciliation and terminal outcomes use the existing pipeline. Activity contains fixed, sanitized messages rather than connection settings, provider exceptions or per-column events.

Batch change messages and cumulative counters commit together under the existing execution fence. Rolled-back units cannot announce saved changes. Separate milestone transactions also validate ownership and use the existing bounded transaction-retry policy. Closing a browser cannot affect worker execution or reconciliation.

Unity Catalog received-batch, saved-batch and container-enumeration activity names the catalog and, when available, schema from normalized discovery identities. Empty-schema enumeration also retains its names. Batches spanning multiple scopes list up to three distinct scopes with bounded display text; long names are truncated and control characters escaped. Generic next-batch reading and root enumeration messages remain unnamed because no specific catalog or schema is known at those boundaries. Existing historical activity is not rewritten.

Source managers may read `GET /source-systems/{source}/sync-runs/{run}/progress` or follow `GET /source-systems/{source}/sync-runs/{run}/events` through the existing authenticated browser session. SSE uses short PostgreSQL reads across processes, checks current source authority and account/session revocation on every observation, and releases database connections between reads. It sends an initial bounded snapshot, sequence-keyed replay and keepalives until terminal status or disconnect, without a two-minute observation deadline. No scan is queued by either GET endpoint. Connection loss is an observation failure, not proof that the worker failed. Reconnect replaces the bounded snapshot without duplicating activity.

The detail-page action opens a native Marketplace dialog immediately with Queueing, then Queued — waiting for worker. In Progress remains clickable and reopens the same run. A restored active run is followed silently. Final progress stays in an open dialog, while a closed dialog remains closed. An indeterminate indicator and real counters describe metadata work; no percentage or table-row processing is implied.

Validation uses controlled browser API/SSE fixtures and separate spawned worker processes against isolated PostgreSQL test data. No live connector scan or development fixture write is needed.

## Automatic metadata worker startup

The API supervises one separate `python -m scripts.sync_worker` child by default, using its own Python environment and server configuration. Manual scan requests keep the same authorization, durable queue, pinned policy snapshots and execution leases. An idle worker picks up accepted requests on the next poll (`SYNC_WORKER_POLL_SECONDS`, default 10 seconds); existing queued requests are also consumed. Workers continue draining available jobs without an idle wait. Clicking or reconnecting does not create additional worker processes.

Unexpected worker exit or launch failure causes a bounded, interruptible restart delay. Recovery logs contain fixed event names and process IDs, without connection configuration or private exception details. API shutdown/reload sends the child SIGTERM, using the worker's existing safe-boundary cancellation. A child that does not stop within 30 seconds is terminated forcibly and follows the established stale-lease recovery rules. Scan data and progress remain durable in PostgreSQL.

Each continuous scan worker also runs an independent scheduler thread. Long scans do not delay due-schedule polling. Scheduling uses `SYNC_SCHEDULER_POLL_SECONDS` (default 10 seconds); starting the worker does not enable any saved schedule. Scheduler-thread failure requests safe worker shutdown and produces an unsuccessful exit so supervision restarts both roles. Worker `--once` preserves bounded consumption without starting scheduling.

At the default `INFO` log level, metadata workers log actual scan starts and outcomes, not routine polls. Use `LOG_LEVEL=DEBUG` to see polling and idle diagnostics.

Set `SYNC_WORKER_AUTOSTART=false` when workers are managed independently of API instances, then run `uv run python -m scripts.sync_worker` under the deployment's process manager; it includes scheduling. A standalone `scripts.sync_scheduler` remains optional. Multiple API/worker/scheduler instances still coordinate through the existing database claims and fencing.

`test_metadata_worker_supervisor.py` covers startup, restart, external supervision and shutdown races. [test_metadata_worker_startup_mysql.py](../server/tests/source_systems/test_metadata_worker_startup_mysql.py) starts the worker CLI through the API lifespan and verifies manual and scheduled scans against a controlled HTTP source in an isolated PostgreSQL schema. The test switches the child to production settings, which require a verified PostgreSQL TLS connection and an egress allowlist entry for the fixture’s exact loopback host and port. Ordinary HTTP/unit tests disable automatic worker startup so they cannot consume development jobs.
