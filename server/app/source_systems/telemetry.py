"""Bounded scan measurements retain costs, never provider content or SQL payloads."""

import json
import logging
from _thread import LockType
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path
from threading import Lock
from time import perf_counter, process_time

from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine import ExceptionContext
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
PHASES = frozenset(
    {
        "catalog_quantum",
        "preparation",
        "discovery",
        "staging",
        "application",
        "application_context",
        "application_statistics",
        "application_observations",
        "reconciliation",
        "coverage",
        "ownership_lock",
        "lineage",
        "compatibility",
        "identity_validation",
        "staging_statistics",
        "replay",
        "finalization",
        "comparison",
        "comparison_verification",
        "readiness_verification",
        "source_fingerprinting",
        "tags",
    }
)
OPERATIONS = frozenset(
    {
        "catalogs",
        "schemas",
        "tables",
        "volumes",
        "volume_details",
        "directories",
        "table_details",
        "entity_tags",
        "comment_write",
    }
)


@dataclass
class RemoteMeasurements:
    """Fixed aggregate fields bound memory even when a provider returns millions of objects."""

    requests: int = 0
    bytes: int = 0
    seconds: float = 0.0
    max_seconds: float = 0.0
    retries: int = 0
    status_codes: dict[str, int] = field(default_factory=dict)
    latency_buckets: dict[str, int] = field(default_factory=dict)


@dataclass
class ApplicationBatchMeasurements:
    # Fixed aggregate dimensions describe committed units without retaining per-Asset or per-transaction records.
    transactions: int = 0
    # Receipt populations are not Asset rows and must not inflate unique inventory counters.
    populations: int = 0
    max_populations: int = 0
    rows: int = 0
    payload_bytes: int = 0
    max_rows: int = 0
    max_payload_bytes: int = 0
    seconds: float = 0
    max_seconds: float = 0
    commits: int = 0
    commit_seconds: float = 0
    queries: float = 0
    write_statements: float = 0
    write_rows: float = 0
    query_seconds: float = 0
    row_buckets: dict[str, int] = field(default_factory=dict)
    payload_buckets: dict[str, int] = field(default_factory=dict)
    duration_buckets: dict[str, int] = field(default_factory=dict)


@dataclass
class ScanTelemetry:
    """One worker execution owns aggregate measurements with fixed operation and phase names."""

    run_id: int
    role: str = "scanner"
    coordination: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    started: float = field(default_factory=perf_counter)
    cpu_started: float = field(default_factory=process_time)
    phases: dict[str, dict[str, float]] = field(default_factory=dict)
    requests: dict[str, RemoteMeasurements] = field(default_factory=dict)
    _remote_lock: LockType = field(default_factory=Lock, repr=False)
    database: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    assets: dict[str, int] = field(default_factory=dict)
    application_batches: dict[str, ApplicationBatchMeasurements] = field(
        default_factory=dict
    )
    comparison: dict[str, object] = field(default_factory=dict)
    queue_seconds: float | None = None
    execution_seconds: float | None = None
    status: str = "unknown"

    def remote(
        self,
        operation: str,
        status: int | None,
        size: int,
        elapsed: float,
        *,
        retry: bool,
    ) -> None:
        # Unknown operation names cannot introduce object names or URLs into metric dimensions.
        if operation not in OPERATIONS:
            raise ValueError("Unknown scan operation")
        with self._remote_lock:
            metrics = self.requests.setdefault(operation, RemoteMeasurements())
            metrics.requests += 1
            metrics.bytes += size
            metrics.seconds += elapsed
            metrics.retries += int(retry)
            metrics.max_seconds = max(metrics.max_seconds, elapsed)
            # Only numeric HTTP status codes are retained, never upstream exception messages.
            # Fixed latency buckets retain distributions without storing individual request traces.
            bucket = next(
                (
                    limit
                    for limit in (0.01, 0.05, 0.1, 0.5, 1, 5, 30, 300)
                    if elapsed <= limit
                ),
                None,
            )
            label = str(bucket) if bucket is not None else "over_300"
            metrics.latency_buckets[label] = metrics.latency_buckets.get(label, 0) + 1
            key = (
                str(status)
                if status is not None and 100 <= status <= 599
                else "transport_error"
            )
            metrics.status_codes[key] = metrics.status_codes.get(key, 0) + 1

    def snapshot(self) -> dict[str, object]:
        # Elapsed worker time includes application overhead absent from driver-only SQL timings.
        peak_rss_kib = None
        try:
            for line in Path("/proc/self/status").read_text().splitlines():
                if line.startswith("VmHWM:"):
                    peak_rss_kib = int(line.split()[1])
                    break
        except OSError:
            # Non-Linux runtimes retain timing evidence without inventing unavailable memory measurements.
            pass
        return {
            "version": 2,
            "run_id": self.run_id,
            "role": self.role,
            "captured_at": datetime.now(UTC).isoformat(),
            "coordination": dict(self.coordination),
            "status": self.status,
            "worker_seconds": perf_counter() - self.started,
            "resources": {
                "worker_cpu_seconds": process_time() - self.cpu_started,
                "process_peak_rss_kib": peak_rss_kib,
            },
            "queue_seconds": self.queue_seconds,
            "execution_seconds": self.execution_seconds,
            "phases": {key: dict(value) for key, value in list(self.phases.items())},
            "remote": {name: asdict(metric) for name, metric in self.requests.items()},
            "database": dict(self.database),
            "assets": self.assets,
            "application_batches": {
                kind: asdict(metric)
                for kind, metric in self.application_batches.items()
            },
            "comparison": self.comparison,
        }


current_scan: ContextVar[ScanTelemetry | None] = ContextVar(
    "scan_telemetry", default=None
)


@contextmanager
def measure_scan(run_id: int, *, role: str = "scanner") -> Iterator[ScanTelemetry]:
    # Thread-local context excludes unrelated API traffic and lease-maintenance threads from SQL attribution.
    measurement = ScanTelemetry(run_id, role=role)
    token = current_scan.set(measurement)
    from app.source_systems.worker_activity import trace

    try:
        with trace(run_id, role):
            yield measurement
    finally:
        from app.source_systems.telemetry_store import collector

        try:
            collector.finish(measurement)
        except Exception:
            logger.warning("event=scan_telemetry_snapshot_failed evidence=partial")
        current_scan.reset(token)
        # Unattributed polling remains available for benchmarks without filling the normal console.
        level = logging.INFO if measurement.run_id else logging.DEBUG
        if logger.isEnabledFor(level):
            summary = measurement.snapshot()
            logger.log(
                level,
                "event=scan_telemetry %s",
                json.dumps(summary, separators=(",", ":")),
                extra={"scan_telemetry": summary},
            )


_COORDINATION = frozenset(
    {
        "renewal",
        "fence",
        "commit_fence",
        "owner_check",
        "heartbeat",
        "authorization",
        "prepare",
        "progress",
        "quota",
        "checkpoint",
        "application",
        "queue",
        "claim",
        "observer",
    }
)
coordination_purpose: ContextVar[str] = ContextVar(
    "scan_coordination_purpose", default="other"
)


def coordination_metric(name: str, value: float = 1) -> None:
    # Callers supply fixed metric names; payloads, identifiers and lease tokens are never metric dimensions.
    measurement = current_scan.get()
    if measurement is not None:
        measurement.coordination[name] += value


@contextmanager
def coordination(name: str) -> Iterator[None]:
    # One bounded purpose separates authority checks from lease renewal and user-visible observations.
    if name not in _COORDINATION:
        raise ValueError("Unknown coordination purpose")
    token = coordination_purpose.set(name)
    started = perf_counter()
    coordination_metric(name + "_attempts")
    try:
        yield
    except BaseException:
        coordination_metric(name + "_failures")
        raise
    else:
        coordination_metric(name + "_successes")
    finally:
        coordination_metric(name + "_seconds", perf_counter() - started)
        coordination_purpose.reset(token)


def coordinated[**P, R](name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    # The decorator observes existing calls without changing transactions, authority or return values.
    def decorate(function: Callable[P, R]) -> Callable[P, R]:
        # Preserve signatures for domain callers and failure-injection tests.
        @wraps(function)
        def measured(*args: P.args, **kwargs: P.kwargs) -> R:
            # Failure counts include vetoes; they are operational attempts, not committed business counters.
            with coordination(name):
                return function(*args, **kwargs)

        return measured

    return decorate


@contextmanager
def phase(name: str) -> Iterator[None]:
    # Phase totals are explicitly inclusive; nested staging must not be added to discovery as exclusive work.
    if name not in PHASES:
        raise ValueError("Unknown scan phase")
    measurement = current_scan.get()
    started = perf_counter()
    counters = (
        "queries",
        "write_statements",
        "write_rows",
        "failed_queries",
        "lock_timeouts",
    )
    before = (
        {key: measurement.database.get(key, 0) for key in counters}
        if measurement
        else {}
    )
    from app.source_systems.worker_activity import state

    try:
        with state(name):
            yield
    finally:
        if measurement is not None:
            metric = measurement.phases.setdefault(name, {"calls": 0, "seconds": 0.0})
            metric["calls"] += 1
            metric["seconds"] += perf_counter() - started
            # Inclusive per-phase SQL costs make bounded finalization and staging overhead independently reviewable.
            for key in counters:
                metric[key] = (
                    metric.get(key, 0) + measurement.database.get(key, 0) - before[key]
                )


def measured_phase[**P, R](name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    # Wrapping ordinary synchronous phases leaves their transaction and failure behavior unchanged.
    def decorate(function: Callable[P, R]) -> Callable[P, R]:
        # Preserve the function signature for tests, diagnostics and existing service callers.
        @wraps(function)
        def measured(*args: P.args, **kwargs: P.kwargs) -> R:
            # A single bounded aggregate covers every invocation without per-Asset logging.
            with phase(name):
                return function(*args, **kwargs)

        return measured

    return decorate


def listen_once[**P, R](
    target: type[Engine] | type[Session], name: str
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    # Reinitialization replaces this module's own hooks, preventing multiplied SQL and commit counts.
    def register(function: Callable[P, R]) -> Callable[P, R]:
        registry = getattr(target, "_marketplace_scan_telemetry_hooks", None)
        if registry is None:
            registry = {}
            attribute_name = "_marketplace_scan_telemetry_hooks"
            setattr(target, attribute_name, registry)
        key = name + ":" + function.__name__
        previous = registry.get(key)
        if previous is not None and event.contains(target, name, previous):
            event.remove(target, name, previous)
        event.listen(target, name, function)
        registry[key] = function
        return function

    return register


@listen_once(Engine, "before_cursor_execute")
def _before_statement(
    connection: Connection,
    cursor: DBAPICursor,
    statement: str,
    parameters: object,
    context: ExecutionContext,
    executemany: bool,
) -> None:
    # Keep only the timer and write classification, without retaining statement text or parameters.
    measurement = current_scan.get()
    if measurement is not None:
        connection.info["scan_sql_timer"] = (measurement, perf_counter())
        measurement.database["queries"] += 1
        normalized = " ".join(statement.lower().split())
        if (
            normalized.startswith("select ")
            and " from source_system_sync_run" in normalized
        ):
            full = all(
                "source_system_sync_run." + field in normalized.partition(" from ")[0]
                for field in ("scope_json", "mapping_snapshot", "progress_json")
            )
            measurement.coordination[
                "run_reads_full" if full else "run_reads_narrow"
            ] += 1
        measurement.database["write_statements"] += int(
            statement.lstrip().split(None, 1)[0].upper()
            in {"INSERT", "UPDATE", "DELETE"}
        )


def _finish_statement(connection: Connection) -> None:
    # Failed statements contribute their elapsed driver time just like successful statements.
    timer = connection.info.pop("scan_sql_timer", None)
    if timer is not None:
        measurement, started = timer
        measurement.database["query_seconds"] += perf_counter() - started


@listen_once(Engine, "after_cursor_execute")
def _after_statement(
    connection: Connection,
    cursor: DBAPICursor,
    statement: str,
    parameters: object,
    context: ExecutionContext,
    executemany: bool,
) -> None:
    # Result materialization remains part of application time, not cursor execution time.
    _finish_statement(connection)
    measurement = current_scan.get()
    command = str(getattr(cursor, "statusmessage", "")).split(" ", 1)[0]
    if measurement is not None and command in {"INSERT", "UPDATE", "DELETE"}:
        # PostgreSQL's command tag includes set-based WITH writes without retaining SQL or bound values.
        measurement.database["write_rows"] += max(cursor.rowcount, 0)
        # Successful CTE writes count as executions too; before-cursor classification covers plain DML only.
        if statement.lstrip().split(None, 1)[0].upper() not in {
            "INSERT",
            "UPDATE",
            "DELETE",
        }:
            measurement.database["write_statements"] += 1
        normalized = " ".join(statement.lower().split())
        if normalized.startswith(
            "update source_system_sync_run set "
        ) or normalized.startswith("update source_staged_catalog_work set "):
            fields = normalized.partition(" where ")[0]
            if "heartbeat_at" in fields or "lease_expires_at" in fields:
                measurement.coordination[
                    "lease_writes_" + coordination_purpose.get()
                ] += 1
            if "progress_json" in fields:
                measurement.coordination["progress_writes"] += 1
        if any(
            table in normalized
            for table in (
                "source_staged_page",
                "source_staged_observation",
                "source_staged_change",
                "source_staged_finalization_receipt",
                "source_staged_population",
            )
        ):
            measurement.coordination["checkpoint_receipt_writes"] += 1
        # Fixed operational dimensions expose unchanged-path costs without logging SQL or Asset identifiers.
        normalized = statement.lower()
        if normalized.startswith("update asset set "):
            assignments = normalized.partition(" where ")[0]
            for field in ("assignment_resolved_at", "last_seen_at"):
                if field in assignments:
                    kind = "batch" if "asset.id in (" in normalized else "individual"
                    key = field + "_" + kind
                    measurement.database[key + "_executions"] += 1
                    measurement.database[key + "_rows"] += max(cursor.rowcount, 0)


@listen_once(Engine, "handle_error")
def _failed_statement(context: ExceptionContext) -> None:
    # A sanitized failure count does not disclose failed SQL or provider credentials.
    if (
        context.connection is not None
        and not context.connection.closed
        and not context.connection.invalidated
    ):
        _finish_statement(context.connection)
    measurement = current_scan.get()
    if measurement is not None:
        measurement.database["failed_queries"] += 1
        if getattr(context.original_exception, "sqlstate", None) == "55P03":
            measurement.database["lock_timeouts"] += 1


@listen_once(Session, "before_flush")
def _before_flush(session: Session, flush_context: object, instances: object) -> None:
    # ORM flush timing includes all validated scan writes; operational scans create no audit receipts.
    measurement = current_scan.get()
    if measurement is not None:
        session.info["scan_flush_timer"] = (measurement, perf_counter())


@listen_once(Session, "after_flush_postexec")
def _after_flush(session: Session, flush_context: object) -> None:
    # One aggregate replaces per-Asset timing logs, keeping telemetry size independent of inventory size.
    timer = session.info.pop("scan_flush_timer", None)
    if timer is not None:
        measurement, started = timer
        measurement.database["flushes"] += 1
        measurement.database["flush_seconds"] += perf_counter() - started


@listen_once(Session, "before_commit")
def _before_commit(session: Session) -> None:
    # SAVEPOINT release and outer transaction commit remain separate operational costs.
    measurement = current_scan.get()
    if measurement is not None:
        session.info["scan_commit_timer"] = (
            measurement,
            perf_counter(),
            session.in_nested_transaction(),
            session.info.get("scan_commit_purpose", coordination_purpose.get()),
        )


def _application_commit(
    session: Session, measurement: ScanTelemetry, elapsed_commit: float
) -> None:
    # Committed batch distributions are numeric and bounded; rollback/replay cannot inflate unique Asset counters.
    batch = session.info.pop("unity_application_batch", None)
    if not isinstance(batch, dict):
        return
    kind = batch["kind"]
    metric = measurement.application_batches.setdefault(
        kind, ApplicationBatchMeasurements()
    )
    transaction = session.info.get("scan_transaction_timer")
    elapsed = perf_counter() - transaction[1] if transaction is not None else None
    values = {
        "transactions": 1,
        "populations": batch.get("populations", 0),
        "rows": batch["rows"],
        "payload_bytes": batch["payload_bytes"],
        "commits": 1,
        "commit_seconds": elapsed_commit,
    }
    if elapsed is not None:
        values["seconds"] = elapsed
    before = batch["before"]
    for key in ("queries", "write_statements", "write_rows", "query_seconds"):
        values[key] = measurement.database.get(key, 0) - before.get(key, 0)
    for key, value in values.items():
        setattr(metric, key, getattr(metric, key) + value)
    metric.max_populations = max(metric.max_populations, batch.get("populations", 0))
    for key in ("rows", "payload_bytes"):
        setattr(metric, "max_" + key, max(getattr(metric, "max_" + key), batch[key]))
    if elapsed is not None:
        metric.max_seconds = max(metric.max_seconds, elapsed)
    for name, value, limits in (
        ("row_buckets", batch["rows"], (0, 1, 100, 500, 1000)),
        (
            "payload_buckets",
            batch["payload_bytes"],
            (1024, 16384, 65536, 262144, 1048576, 4194304, 8388608),
        ),
        (
            "duration_buckets",
            elapsed,
            (0.01, 0.05, 0.1, 0.25, 0.5, 1, 1.5, 2.5, 5, 10, 30),
        ),
    ):
        if value is None:
            continue
        buckets = getattr(metric, name)
        label = next((str(limit) for limit in limits if value <= limit), "over")
        buckets[label] = buckets.get(label, 0) + 1


@listen_once(Session, "after_commit")
def _after_commit(session: Session) -> None:
    # Commit duration includes any mandatory final flush; it overlaps phase and flush totals.
    timer = session.info.pop("scan_commit_timer", None)
    if timer is not None:
        measurement, started, nested, purpose = timer
        kind = "savepoint" if nested else "commit"
        measurement.database[kind + "s"] += 1
        measurement.database[kind + "_seconds"] += perf_counter() - started
        if not nested:
            try:
                _application_commit(session, measurement, perf_counter() - started)
            except Exception:
                # Diagnostic failure cannot turn an acknowledged domain commit into an uncertain application outcome.
                measurement.coordination["application_telemetry_failures"] += 1
                logger.warning(
                    "event=scan_application_telemetry_failed evidence=partial"
                )
            measurement.coordination["commits_" + purpose] += 1
            measurement.coordination["commit_seconds_" + purpose] += (
                perf_counter() - started
            )


@listen_once(Session, "after_begin")
def _transaction_started(
    session: Session, transaction: object, connection: Connection
) -> None:
    # Database transaction duration excludes provider I/O and includes any source/authority lock wait.
    measurement = current_scan.get()
    if measurement is not None and not session.in_nested_transaction():
        session.info["scan_transaction_timer"] = (measurement, perf_counter())


@listen_once(Session, "after_transaction_end")
def _transaction_ended(session: Session, transaction: object) -> None:
    # Only the outer boundary closes this timer; ORM flush subtransactions are not separate database transactions.
    if getattr(transaction, "parent", None) is not None:
        return
    # Failed or unmeasured work cannot attach stale batch evidence to a later semantic transaction on this Session.
    pending = session.info.pop("unity_application_batch", None)
    if pending is not None and (measurement := current_scan.get()) is not None:
        measurement.coordination["application_uncommitted_attempts"] += 1
    timer = session.info.pop("scan_transaction_timer", None)
    if timer is not None:
        measurement, started = timer
        elapsed = perf_counter() - started
        measurement.coordination["transactions"] += 1
        measurement.coordination["transaction_seconds"] += elapsed
        measurement.coordination["max_transaction_seconds"] = max(
            measurement.coordination.get("max_transaction_seconds", 0), elapsed
        )


def measured_cost[**P, R](name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    # Fixed execution boundaries retain totals/maxima without adding database listeners or request payloads.
    if name not in {"quota_database", "quota_wait_inclusive"}:
        raise ValueError("Unknown cost boundary")

    def decorate(function: Callable[P, R]) -> Callable[P, R]:
        @wraps(function)
        def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
            started = perf_counter()
            from app.source_systems.worker_activity import state

            try:
                with state("quota_wait" if name == "quota_wait_inclusive" else name):
                    return function(*args, **kwargs)
            finally:
                elapsed = perf_counter() - started
                coordination_metric(name + "_seconds", elapsed)
                measurement = current_scan.get()
                if measurement is not None:
                    key = "max_" + name + "_seconds"
                    measurement.coordination[key] = max(
                        measurement.coordination.get(key, 0), elapsed
                    )

        return wrapped

    return decorate
