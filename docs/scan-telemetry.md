# Scan configuration, telemetry and automatic benchmark analysis

Unity uses the existing PostgreSQL queue, catalog workers, durable staging, serialized Asset application and bounded finalization. These changes add measurement and a Unity connection option; they do not create another scanner or monitoring platform. Smaller connectors retain their existing execution path and log instrumentation without the Unity background persistence sink.

## Request configuration and authority

Source managers/admins use **Source system → Settings → Edit source system → Back to connection → Advanced request limits**. `connection_options_json.request_starts_per_second` accepts a finite JSON number from **0.1 to 1000**. Empty/null inherits `UNITY_STAGING_PROVIDER_REQUESTS_PER_SECOND`, initially **10**. The existing authorized connection PATCH/PUT services validate inputs and reject edits while a source job is queued/running. The value is pinned with the selected scope before the enqueue flush; manual, scheduled and external-application scans use the same boundary. Existing jobs without a snapshot initialize it once when claimed. PostgreSQL rejects subsequent snapshot changes, including after a resume.

This is a **request-start allowance**, separate from simultaneous HTTP requests. Catalog global/source/run concurrency and physical worker-process count remain validated operator controls. Discovery stays sequential within each worker quantum. The virtual-slot burst is one; there is no new burst control. OS/database scheduling can delay a reserved start, so this is not a hard real-time wire-spacing or provider-capacity guarantee. Higher limits can increase provider throttling and database pressure. Very low rates may exhaust the existing bounded HTTP-operation deadline; limits never extend retries indefinitely.

The budget is shared in `unity_provider_quota` by SHA-256 of protocol/normalized hostname/port, or the existing explicit case-sensitive `quota_group` for aliases. Source registration, credentials, run ID and API replica are not independent budgets. Among queued/running participants in one quota scope, the stricter pinned request rate wins. Reservations and shared Retry-After cooldown remain database-coordinated across real processes; rebooking does not charge the same HTTP attempt twice. Live authority/cancellation is rechecked before HTTP and before any page/application commit. A reservation never authorizes a metadata commit.

The limit applies to **staged Unity scan discovery**. The controlled legacy Unity comparison path and immediate setup/catalog browsing retain their prior behavior; snapshots expose `quota_enforced=false` for legacy execution. Do not interpret a legacy configured rate as proof that requests were throttled. Smaller database connectors are unchanged. Worker/admission settings require the normal homogeneous supervised-worker deployment; this feature does not support arbitrary live worker-config edits.

## Recorded execution contract

`source_system_sync_run.performance_settings` stores a small immutable snapshot: telemetry schema version 2, source ID, commit revision when available, engine artifact digest, scope/policy/lineage digests, policy ID/version, collection-option and endpoint digests, collection flags, page/batch sizes, execution modes, worker/admission settings, request rate, quota scope, lease/effective heartbeat cadence, and validated nonsecret operator/HTTP/database execution settings. It contains no credentials or raw endpoint/group names. Commit revision alone does not identify a dirty development build, so a digest of `source_systems/*.py` and `connectors/unity_catalog/*.py` is also retained. This digest does not cover unrelated backend modules or frontend files; full build provenance still needs the recorded revision and a frozen checkout.

Worker preparation additionally records bounded actual execution contracts. This makes explicitly supplied worker settings visible instead of pretending they always equal enqueue-time defaults. At most eight distinct contracts per producer/run are retained. The API summary shows pinned settings; benchmark JSON retains the actual contracts and uses them in comparison matching.

## Timing and counting boundaries

All times are seconds. Run timestamps are UTC; process interval timers use a monotonic clock.

| Measurement | Boundary and overlap contract |
|---|---|
| Elapsed wall time | Durable queue creation/accepted submission → terminal completion, or database now while active. It excludes client network/validation before the queue row exists. |
| Execution wall time | First committed claim (`started_at`) → terminal completion. |
| Queue wait | Durable queue creation → first claim; unavailable until claimed. Recovery keeps the original start, never adds this value repeatedly. |
| Scheduling/slot wait | Sum of each queued child's last ready timestamp → its claim. **Upper bound** for capacity delay: also includes dispatch, polling and lock delay. It is not occupied worker time and overlaps sibling waits. Expired-running-owner intervals are not falsely reported as ready-queue waiting. Pure capacity-only delay is unavailable. |
| Worker time | Sum of execution-context lifetimes, including remote/quota waiting. Concurrent workers overlap, so this is not wall time or CPU busy time. Successful claims have a separate run-attributed role. |
| Inclusive quota/retry wait | Budget admission, coordination and actual sleep before HTTP, local retry backoff, and shared cooldown publication. Final failed-attempt cooldown publication is counted even when no further request starts. |
| Provider cooldown | Actual shared-cooldown/local 429/503 waiting; a component of inclusive quota/retry time. |
| Quota database time | Reservation, preflight and shared cooldown coordination, including connection/authority/lock/commit work. A component of inclusive quota/retry time, not pure driver SQL. |
| Actual HTTP | Transport start through response streaming/validation/close or transport failure. Excludes quota/backoff and shared cooldown database publication. Attempts, retry attempts, consumed response-body bytes, numeric statuses/transport errors, maxima and fixed latency buckets are retained. Headers and unread error bodies are not wire-byte measurements; their full wire size is unavailable. |
| Preparation/claim/checkpoint | Existing preparation phase, successful claim role/interval and coordination counters; page receipts/checkpoints remain atomic correctness state, never debounced. Empty admission polling stays background. |
| Processing phases | Discovery, staging, staging statistics, fingerprinting, identity validation, comparison/verification, replay, application/context/observations, reconciliation, coverage, lineage and compatibility. **Inclusive and nested**; phase SQL/time must not be added together. |
| SQL | Existing SQLAlchemy cursor executions and elapsed driver time. Leading-WITH writes use PostgreSQL command tags. Driver-internal BEGIN/pre-ping traffic is not guaranteed to appear. No SQL text/parameters are retained. |
| Commit | Session `before_commit` → `after_commit`, including before-commit fences/flush hooks. This overlaps SQL/fence/application time and is **not pure wire COMMIT latency**. Failed attempts/rollbacks do not become successful commits. |
| Lock/pool | Ownership-lock and connection-acquisition intervals are upper bounds including round trips/ping/setup. Pure lock/pool wait is unavailable. Activity samples can miss short waits. |
| CPU/RSS | Process CPU counters can overlap heartbeat/writer threads; do not sum role CPU as physical CPU consumption. `/proc` peak RSS is unavailable on macOS; the benchmark's sampled `ps` RSS/CPU and connection/wait snapshots provide contextual resources. |

Do not add inclusive quota wait to its cooldown/database components. Do not add phase durations or plot them as an additive percentage of wall time. Faster elapsed time does not imply fewer requests. Unique Asset counters come from committed run/receipt evidence, never from summing retried telemetry observations.

## Durable delivery, recovery and retention

The catalogue baseline includes nullable settings JSON and `source_scan_telemetry`; the protection baseline enforces settings immutability. Telemetry stores one cumulative aggregate per run/producer segment with normal non-null `created_at`/`updated_at` timestamps. A single diagnostic writer per worker flushes every **five seconds**, promptly on terminal outcome, and on orderly shutdown. It uses short independent transactions and bounded aggregates, not per-Asset writes or request traces. SQLAlchemy hook reinitialization replaces this module's own listener registrations instead of multiplying counters; it leaves other hooks/fences intact.

Delivery is best effort. The UI explicitly labels partial availability. A crash can lose the last delivery interval, a failed-delivery interval and an unfinished HTTP/phase span (phase timers describe completed spans). Missing values are unavailable, not zero. Durable scan receipts/counters/checkpoints remain authoritative and are never conditional on diagnostic delivery. Writer errors use a fixed sanitized event without database parameters/provider errors. A serialized cumulative UPSERT prevents lost-acknowledgement replay and older slow delivery from doubling or overwriting newer totals. Resuming a terminal run in the same warm worker starts a new producer segment, retaining prior-attempt costs.

Ordinary Unity scans retain the summary and expose it through the authorized progress/SSE API and the **Performance** tab of the scan dialog. Disconnecting a browser does not cancel work. Periodic telemetry does not increment semantic activity sequences; existing SSE payload comparison can deliver changed summaries at the same sequence. The new table is operational evidence excluded from semantic audit. It does not acquire execution authority or replace source/run/child fences. Run deletion cascades its metrics; ordinary terminal staging retention leaves run metrics/history intact. This intentionally retains small summaries for the existing run-history lifetime rather than introducing a new retention scheduler. Actual contracts and fixed operation/phase/status/bucket dimensions bound per-row size; terminal buffers are released from worker memory.

API summaries combine known scanner, heartbeat and successful-claim contexts. Other admission/idle polling, maintenance, telemetry writer and observer traffic are separate roles. Best-effort DB summaries can omit failed/unregistered pre-claim work; benchmark structured-log ingestion supplements those boundaries. Complete source-attributed SQL cannot be inferred from whole-database counters. CPU/worker wall time in nested contexts overlaps. The raw log artifact and delivery availability are part of interpreting any count.

## Scan dialog and processed scopes

The scan dialog separates **Performance**, **Processed scopes**, and read-only
**Settings**. Its body owns vertical scrolling; the header and action footer
remain available. Unknown total work uses an indeterminate indicator, never an
estimated percentage. Phase bars compare each duration with the longest measured
phase; timers overlap and are not portions of a total.
Quota/retry wait, provider cooldown, quota coordination database time, and the
observed shared request ceiling remain available through the progress API but
are not shown in the dialog.

New Unity scans retain structured scope outcomes in the existing run
`progress_json.scope_progress` journal. Canonical source-qualified locators
identify catalog-only and catalog/schema rows; names are decoded from those
validated identifiers, never extracted from technical messages. Each Asset's
Created, Updated or Unchanged outcome updates the scope in the same transaction
as its run counters and existing replay receipt. Retried staged application
receipts cannot count again, and repeated browser snapshots replace rows rather
than adding deltas. A scope completes only after its explicit enumeration has
committed; table-level completion cannot complete a schema. Warnings and failures
remain visible even when the scope has no changed Assets.

Scope counts describe committed application outcomes, not provider preflight
observations. Catalog-only rows count the catalog Asset itself and exclude child
schemas, so these rows and their schema rows do not overlap. Durations span
committed processing from the first observed outcome to the completion boundary,
not the earlier remote discovery time. Run failure/cancellation never turns an
unfinished scope into a completed one.

The authorized `GET /source-systems/{system_id}/sync-runs/{run_id}/scopes`
endpoint supports `search`, `scope_status`, `changes_only`, `offset`, and
`limit` (1–100, default 50). Search covers catalog/schema names; changes-only
retains warnings and failed scopes regardless of counts. The event stream carries
only `current_scope`, `scope_details_available`, `scope_revision`, and UTC run
timestamps alongside its existing totals, not the whole scope list. Scope pages
remain available after refresh and completion, independently of eviction from
the 100-entry technical activity journal.

Older runs, including runs with committed Assets before scope reporting was
introduced, keep the explicit legacy fallback. They are not backfilled from log
messages or misleading partial totals. Collapsed **Technical activity** remains
available in Performance and scan-history details. History loads the existing
authorized progress endpoint only when the disclosure opens, with explicit retry
on errors; diagnostics share the modal's body scroll instead of nesting a scroller.
Closing the dialog only closes observation UI; cancellation remains
a separate authorized action.

## One benchmark workflow

After local services use the same code/migrations and configuration, the controlled unchanged-rate workflow is:

```bash
cd server
DB_NAME=marketplace_test uv run python -m scripts.benchmark_unity \
  --source 13 --reference-run 23 --rates 10,25,50 --repeats 3 \
  --storage-state /private/tmp/marketplace-phase2b-auth.json \
  --worker-log ../test-results/unity-coordination/logs/marketplace-server.log \
  --output ../test-results/scan-performance/NEW-CAMPAIGN
```

Use a new output directory. The authenticated storage state stays outside evidence. Verify that this is the intended **local provider fixture**, not a remote production registration. The command restricts the application database/API and saved provider host to loopback local development, changes only the local source's request option and restores the original option in `finally`. Production/operator defaults are unchanged. Existing staging capacity may require explicitly selecting a terminal task-owned run with `--retain-run RUN_ID`; that run is exported, every compressed file is verified, and bounded normal retention executes only for that ID. Original run histories and baseline files remain intact. The command archives its own successful trial staging before the next trial to respect the existing cap. Failed evidence remains retained.

Rates rotate by repetition (10/25/50, 25/50/10, 50/10/25). Worker count, page/batch sizes, scope/policy, modes and database settings stay fixed. No cache/statistics reset or manual maintenance is performed. Every run records before/after cluster context, the same two-second operational observer, process/connection samples, existing structured worker logs and exact semantic row streams. Logs are filtered to numeric telemetry rather than copying arbitrary application log lines. Writer SQL/commits are counted separately. WAL/global counters include unrelated/background activity and are not scanner-only costs.

Exact validation compares normalized identities, all source/ownership/assignment/lifecycle fields, attributes, all incident relationships, immutable releases and Product compatibility facts. Excluded fields are operational Asset `last_seen_at`, `assignment_resolved_at`, technical `updated_at` and Product assessment clocks; semantic metadata timestamps remain included. Accepted staged semantic claims compare provider identity, locator, matched Asset ID, classification/reason, fingerprint version/content **with duplicate multiplicity**. Run-local receipt IDs are deliberately not cross-scan identities. A mismatch stops submission before higher load; original failed evidence is not rewritten. Any 429/503, failed scan, deadlock, excess temporary-file activity or excessive sampled worker memory stops further load. Scan/validation/retention overhead is included in suite time, separately from individual run wall times.

Reports are generated automatically after each run and include original/latest comparable runs, incompatible dimensions, throughput, requests/wait/HTTP, SQL/commits, phases, raw evidence, exact validity, available resources and measurement gaps. Different request rates are intentionally incompatible for identical-configuration regression comparisons; suite rate groups are a controlled experiment. Original legacy baseline artifacts are copied unchanged and linked with common measurements, explicitly without inventing missing modern manifests/role attribution. Results never trigger automatic tuning or code changes.

For existing initial/incremental/recovery E2E orchestration, keep its existing setup and exact-validity oracle, then use the same analyzer:

```bash
uv run python -m scripts.analyze_scan RUN_ID OUTPUT/performance \
  --dataset DATASET_DIGEST --scenario unchanged \
  --validity EXACT_VALIDITY_JSON --raw-evidence OUTPUT/RUN
```

Other scenario values are `initial`, `incremental`, `recovery` and `cancelled`. The repository E2E prompt now requires this for each scan. Existing terminal `scripts.capture_unity_concurrency` captures automatically produce an analysis companion; the existing bounded fixture benchmark also writes analysis companions when its output option is enabled. Ordinary application scans never launch extra scans/load tests or generate benchmark campaigns automatically.

Comparison requires matching dataset, scenario, case-sensitive scope digest, policy/delegation and lineage digests, effective settings/flags and observed execution contracts. Canonical captures add PostgreSQL settings/version context. Missing historical fields prevent direct comparison and remain readable. JSON/Markdown reports retain raw links and confidence-qualified bottleneck findings; no overlapping timer percentages or request-count inference from elapsed time is used. Fixed HTTP latency bins are non-cumulative upper-bound bins, plus `over_300`; aggregate maxima/minima use max/min rather than sums.

## Enablement and validation

Apply `cd server && uv run alembic upgrade head`, gracefully stop the existing supervised pool, and restart all workers with the same artifact and operator settings. Local API development remains `uv run uvicorn app.main:app --reload`; do not edit Python files while measuring or running the browser validation. Generated contracts use `npm run generate:source-progress` and the existing connection-schema generator. `UNITY_STAGING_TELEMETRY_PERSIST` defaults true; isolated integration fixtures disable the automatic global sink and test explicit fixture-owned collectors to prevent cross-schema writes. This is diagnostic control, not a way to bypass receipts, audit or authorization.

## Statistics refresh and identity safety

The staged identity barrier records planner-statistics maintenance separately as `staging_statistics` (nested inside identity validation). Large populations reuse available run-selectivity statistics when sufficient; otherwise they sample only identity lookup columns, excluding provider payload and lineage documents. Refresh runs inside a SAVEPOINT under the existing statement/lock budgets. A refresh timeout is recorded as `staging_statistics_deferred`; mandatory identity validation still runs and any validation error still fails the scan. This does not certify partial or conflicting observations. A real PostgreSQL regression holds a conflicting maintenance lock and forces a statement timeout, then verifies both conflicting identities are withheld and the outer transaction remains usable.

Automatic analysis reads existing sibling campaign `*/performance/run-*.json` reports (the newest 2,000 candidates) plus every explicitly supplied baseline. Only chronologically prior, successful, exactly validated and manifest-matching results can be selected. Original/latest comparable reports include full metrics/resources; unknown legacy fields and null validity remain unavailable. Explicit original baselines bypass the automatic history bound. Regenerating an early report cannot select a later scan as its baseline. JSON report schema version 2 remains compatible with reading older artifacts.

The progress UI labels the pinned source ceiling separately from observed shared minimum/maximum ceilings: another queued/running registration can impose a stricter shared budget. Catalog progress counts reservations, while the performance panel counts actual HTTP attempts.


## Enumeration receipt groups

Committed `application_batches.enumeration` now records `populations` and
`max_populations` separately from Asset `rows` (which remain zero for receipt-only
work). These metrics are emitted only by the successful commit hook: rollback or
an already-advanced checkpoint cannot inflate them. Each population still has an
individual `application_enumeration` receipt; fewer transactions do not mean
fewer accepted identities, receipts or provider requests.

`coordination.enumeration_replay_yield_count`, `_bytes`, `_time`, `_boundary` and
`_input_end` count **offered attempts** and can include retries. They describe the
first observed stopping limit, not independently additive work or unique receipts.
Existing benchmark analysis includes the committed application-batch dictionaries
in JSON/Markdown automatically. Old evidence without population fields remains
unavailable, not a measured zero. The pinned count/byte/time settings and
`enumeration_replay_excluded_catalogs` flag are configuration comparison keys.

The older `coordination.enumeration_receipt_rows` counter records insert attempts
before COMMIT and can repeat after rollback. Use durable individual receipt rows
and committed `application_batches.enumeration.populations` for exact outcomes.

Compact staged progress records bounded `compact_scope_rows`,
`enumeration_evidence_reads` and `enumeration_evidence_rows` coordination metrics.
These measure attempted work, including retries, and are not unique Asset
counters. Existing committed receipt/counter telemetry remains authoritative.
The same automatic benchmark report includes the pinned `compact_progress`
setting; comparisons with a different format/configuration are labelled as such.
No inventory-sized progress list is emitted. Display rows/JSON bytes and Python
serialization-entry counts can additionally be measured by the isolated opt-in
`test_compact_scan_progress.py::test_repeatable_compact_progress_benchmark` using
`UNITY_COMPACT_BENCHMARK_OUTPUT` under project-root `test-results/`. The fixture
resumes validation quanta on the same run instead of enqueueing duplicates. Its
outer SQL/elapsed measurements span resumptions; numeric worker summaries are
merged with the existing telemetry combiner without adding Asset counters. A
final worker summary alone must not be described as all-attempt telemetry.
