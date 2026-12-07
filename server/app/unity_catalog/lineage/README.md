# Standalone Unity Catalog lineage

Lineage is an independent operation on an existing Unity Catalog Source system.
It shares the Source's connection, published mappings, Filter Groups, retained
Assets, queue, worker lease and history. It does not run structural discovery or
require a metadata rescan each time dependencies are refreshed.

Metadata scanning establishes identities first. Operators can then test and run
lineage separately, and can give it its own schedule. A metadata scan does not
implicitly collect lineage. SQL metadata enrichment remains a separate operation
as well; the SQL lineage adapter shares its Statement API client and extraction
infrastructure without running INFORMATION_SCHEMA enrichment or provider audit.

## Provider mechanisms

| Mechanism                           | Configuration                                                                              | Evidence                                                              |
| ----------------------------------- | ------------------------------------------------------------------------------------------ | --------------------------------------------------------------------- |
| Declared Unity Catalog dependencies | Source `import_lineage` and saved lineage provider settings                                | Explicit provider table/view dependencies; no inference from SQL text |
| Databricks runtime lineage          | Connection `import_runtime_lineage`, required warehouse ID, selected table/column switches | Observed table and/or column events from Databricks system tables     |

The two mechanisms can be selected independently or together. OSS Unity Catalog
has no Databricks warehouse requirement for declared dependencies. Runtime
lineage requires a supported Databricks HTTPS/bearer connection and SQL warehouse
access. A configured fixture remains explicit test evidence, not a claim that the
provider reported those relationships.

Both endpoints of a relationship must resolve to existing eligible Assets in the
same Source. Published Include/Exclude rules, delegated exclusions and requested
scope still apply. An unresolved or excluded endpoint is not permission to import
another object. Positive observations can support a shared Data Flow edge while
retaining separate provider evidence. Missing/partial observations do not delete
existing edges or manual relationships.

## Operator workflow

1. Register/test the Source, publish its catalog mappings and run metadata
   scanning so the relevant Assets exist.
2. Select the configured declared and/or runtime lineage mechanisms. Runtime
   collection can select table events, column events or both.
3. Use the independent lineage test. Runtime testing checks the actual SQL
   lineage queries for the selected table and/or column mechanisms. A REST
   transport check explicitly says that it does not prove
   declared dependency visibility; the provider can connect successfully while
   returning no dependency evidence.
4. Run lineage extraction. The API returns `202` and a durable Source run with
   `job_kind=lineage`; the existing worker performs provider reads afterward.
5. Inspect progress, selected-mechanism outcomes and the retained graph. A
   successful empty system-table query is not evidence that no dependencies
   exist. A live import test needs a known event and the matching visible edge.
   If a declared dependency run saves or refreshes relationships before an
   incomplete provider result, the run is **Partially succeeded**. The mechanism
   still shows incomplete coverage and a safe connector category when available
   (for example, rate limited or request timeout).
6. Optionally enable an independent lineage schedule. Saving the schedule does
   not immediately enqueue a run or change metadata scan timing.

Browser navigation stops local polling only; it does not revoke a running
worker's Source lease. Cancellation uses the ordinary Source job cancellation
operation.

## Independent scheduling

`LineageSchedule` persists in `unity_lineage_schedule` with one row per Source:

- `is_enabled`, default false;
- `interval_minutes`, default 60, permitted range 1–10080;
- `next_run_at` and `last_enqueued_at`;
- shared non-null `created_at` and `updated_at` lifecycle timestamps.

The existing scheduler process calls `schedule_due_lineage()` in addition to
metadata scheduling on every tick. A truthy metadata scheduling result does not
short-circuit lineage scheduling. No independent task queue, worker supervisor
or scheduler process is introduced.

Acceptance takes a Source-first row lock, then a schedule lock. The due boundary
advance and job enqueue commit together, so concurrent ticks accept one due
occurrence. Each accepted request uses the same `enqueue_source_sync` mechanism,
published policy snapshot and Source serialization as other jobs. A busy Source
can have pending lineage work without cancelling its current metadata job.

An inactive Source, disabled connection or no-longer-configured lineage mechanism
skips that occurrence and advances timing; missed occurrences do not accumulate
as a catch-up burst. The metadata schedule is not changed. Re-enabling provider
configuration permits future occurrences to run. Disabling lineage timing is
allowed even after its provider flags have been turned off.

## API contracts

All paths use the normal `/api` prefix and Source-management authorization:

| Method/path                                 | Contract                                                                                                 |
| ------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `GET /source-systems/{id}/lineage/schedule` | `LineageScheduleRead`; an absent row returns a disabled 60-minute default without writing                |
| `PUT /source-systems/{id}/lineage/schedule` | `LineageScheduleWrite` containing `is_enabled` and `interval_minutes`; saving does not enqueue work      |
| `POST /source-systems/{id}/lineage/extract` | `202` with the existing `SourceSystemSyncRunRead`, `job_kind=lineage`                                    |
| `POST /source-systems/{id}/lineage/test`    | Secret-free `RuntimeLineageTestResult`, including the REST dependency-visibility caveat where applicable |

Enabling timing, extracting or testing requires an active Unity Catalog Source,
an enabled valid connection with its required saved credentials, and at least
one configured declared/runtime lineage mechanism. Reading and disabling timing
remain possible when provider flags are off. Non-Unity Sources are rejected.

The existing run/progress/cancellation/history APIs remain authoritative for the
job lifecycle. Operational history identifies this work as `lineage_extraction`
rather than a metadata scan. Tokens and raw provider error messages are not
returned.

## SQL windows and safety

The shared extraction runner uses the existing Statement Execution client,
warehouse serialization, cancellation and commit-time ownership fencing. SQL
lineage runs selected system-table phases only, rather than metadata enrichment,
file inventory or audit extraction. Existing Source scopes and Asset identities
remain the acceptance boundary.

Initial runtime lookback uses the configured lineage lookback. Completed windows
advance scope-qualified checkpoints with an ingestion-lag boundary and overlap.
Evidence, receipt and checkpoint commit atomically. Incomplete chunks, provider
failure or lost authority cannot advance coverage. A complete empty result can
advance a window but cannot remove any retained relationship. See the
[SQL extraction guide](../sql_warehouse/README.md) for transport/chunk safeguards
and minimized context handling.

## Persistence and compatibility

The PostgreSQL baseline creates independent lineage schedule storage and
permits `lineage_extraction` in the operational-history kind constraint. See
the [baseline installation guide](../../../migrations/README.md) for
installation and database compatibility.

The provider-specific code is organized here:

| File                  | Responsibility                                                   |
| --------------------- | ---------------------------------------------------------------- |
| `rest.py`             | Explicit Unity declared dependency adapter                       |
| `runtime.py`          | Runtime lineage SQL query/result adapters                        |
| `service.py`          | Independent lineage execution in the existing worker lifecycle   |
| `model.py`            | Independent schedule persistence                                 |
| `schemas.py`          | Schedule read/write contracts                                    |
| `schedule_service.py` | Source authorization, saved tests, enqueueing and due scheduling |
| `router.py`           | Independent Source lineage HTTP endpoints                        |

Compatibility exports retain existing imports while implementation ownership
moves to this lineage package. The shared SQL statement transport remains
provider-neutral within the Unity integration; it does not require a Spark
cluster or read business-table rows.

## Validation

The focused schedule tests cover defaults, no immediate job on save, metadata
schedule preservation, interval/role validation, accepted lineage jobs,
concurrent tick idempotency, unavailable-source behavior, the REST test caveat,
and migration round trips. Execution tests separately cover configured provider
mechanisms, retained identities and relationships, failures and replay.

From `server/`, use an isolated PostgreSQL test database:

```bash
DB_NAME=marketplace_test uv run pytest tests/unity_catalog/test_lineage_schedule.py tests/unity_catalog/test_lineage_schedule_migration.py
uv run ruff check .
uv run ruff format --check .
uv run pyright
```

Use the repository's established environment and never point resetting test
fixtures at the development application or production database. Live provider
validation must be reported separately from controlled tests, especially when the
source returns no qualifying runtime events.
