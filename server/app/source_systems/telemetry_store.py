"""Best-effort cumulative telemetry, independent of receipts and execution authority."""

import atexit
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from threading import Event, Lock, RLock, Thread
from typing import TYPE_CHECKING
from uuid import uuid4

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

if TYPE_CHECKING:
    from app.source_systems.telemetry import ScanTelemetry

logger = logging.getLogger(__name__)


def combine(target: dict[str, object], value: object) -> None:
    # Only numeric aggregates and fixed nested dimensions merge; snapshots never add unique Asset counters.
    if not isinstance(value, dict):
        return
    for key, child in value.items():
        if not isinstance(key, str):
            continue
        if isinstance(child, dict):
            nested = target.setdefault(key, {})
            if isinstance(nested, dict):
                combine(nested, child)
        elif isinstance(child, (int, float)) and not isinstance(child, bool):
            previous = key in target
            old = target.get(key, 0)
            if isinstance(old, (int, float)):
                target[key] = (
                    max(old, child)
                    if key.startswith("max_") or "peak_" in key
                    else min(old, child)
                    if key.startswith("min_") and previous
                    else child
                    if key.startswith("min_")
                    else old + child
                )


def numeric_snapshot(measurement: "ScanTelemetry") -> dict[str, object]:
    # Identifiers, provider content and potentially duplicated observation counters stay out of additive metrics.
    snapshot = measurement.snapshot()
    return {
        key: snapshot[key]
        for key in (
            "worker_seconds",
            "resources",
            "database",
            "coordination",
            "phases",
            "remote",
            "application_batches",
        )
    }


class TelemetryCollector:
    def __init__(self) -> None:
        # One producer incarnation makes cumulative UPSERT retry safe after a lost acknowledgement.
        self.producers: dict[int, str] = {}
        self.contracts: dict[int, dict[str, dict]] = {}
        self.lock = RLock()
        self.delivery_lock = Lock()
        self.completed: dict[int, dict[str, object]] = {}
        self.active: dict[int, ScanTelemetry] = {}
        self.dirty: set[int] = set()
        self.wake = Event()
        self.thread: Thread | None = None

    def begin(self, measurement: "ScanTelemetry") -> None:
        # Ordinary connectors and observers never enter this Unity-only persistence path.
        with self.lock:
            self.producers.setdefault(measurement.run_id, str(uuid4()))
            self.active[id(measurement)] = measurement
            self.dirty.add(measurement.run_id)

    def capture_contract(self, measurement: "ScanTelemetry") -> None:
        # At most eight actual execution contracts expose caller overrides without unbounded labels.
        from app.source_systems.scan_performance import digest

        contract = measurement.comparison.get("execution_settings")
        if isinstance(contract, dict):
            contracts = self.contracts.setdefault(measurement.run_id, {})
            key = digest(contract)
            if len(contracts) < 8 or key in contracts:
                contracts[key] = contract

    def finish(self, measurement: "ScanTelemetry") -> None:
        # Moving a live measurement to completed totals is atomic with respect to periodic snapshots.
        with self.lock:
            if self.active.pop(id(measurement), None) is None:
                return
            self.capture_contract(measurement)
            roles = self.completed.setdefault(measurement.run_id, {})
            role = roles.setdefault(measurement.role, {})
            assert isinstance(role, dict)
            combine(role, numeric_snapshot(measurement))
            self.dirty.add(measurement.run_id)
            if measurement.status in {
                "succeeded",
                "failed",
                "partially_succeeded",
                "cancelled",
            }:
                self.wake.set()

    def flush(self, factory: Callable[[], Session]) -> None:
        # Terminal/shutdown delivery cannot let an older slow snapshot overwrite a newer one.
        with self.delivery_lock:
            self._flush(factory)

    def _flush(self, factory: Callable[[], Session]) -> None:
        # No source/run authority locks are taken: diagnostic delivery cannot authorize or delay correctness commits.
        from app.source_systems.telemetry_model import ScanTelemetryRecord

        with self.lock:
            run_ids = set(self.dirty) | {m.run_id for m in self.active.values()}
            snapshots = {}
            for run_id in run_ids:
                roles = json.loads(json.dumps(self.completed.get(run_id, {})))
                for m in list(self.active.values()):
                    if m.run_id == run_id:
                        self.capture_contract(m)
                        role = roles.setdefault(m.role, {})
                        combine(role, numeric_snapshot(m))
                from app.source_systems.scan_performance import (
                    artifact_digest,
                    revision,
                )

                snapshots[run_id] = {
                    "commit_revision": revision(),
                    "code_digest": artifact_digest(),
                    "version": 2,
                    "execution_contracts": list(
                        self.contracts.get(run_id, {}).values()
                    ),
                    "phase_timer_mode": "completed spans; unfinished spans may be unavailable after a hard crash",
                    "captured_at": datetime.now(UTC).isoformat(),
                    "roles": roles,
                }
            self.dirty.difference_update(run_ids)
        if not snapshots and not self.completed:
            return
        try:
            with factory() as db, db.begin():
                from sqlalchemy import select

                from app.source_systems.model import SourceSystemSyncRun

                present = set(
                    db.scalars(
                        select(SourceSystemSyncRun.id).where(
                            SourceSystemSyncRun.id.in_(list(snapshots))
                        )
                    )
                )
                for run_id, summary in snapshots.items():
                    if run_id not in present:
                        with self.lock:
                            self.completed.pop(run_id, None)
                            self.producers.pop(run_id, None)
                            self.contracts.pop(run_id, None)
                        continue
                    statement = insert(ScanTelemetryRecord).values(
                        run_id=run_id, producer=self.producers[run_id], summary=summary
                    )
                    db.execute(
                        statement.on_conflict_do_update(
                            index_elements=["run_id", "producer"],
                            set_={"summary": statement.excluded.summary},
                        )
                    )
                terminal = list(
                    db.scalars(
                        select(SourceSystemSyncRun.id).where(
                            SourceSystemSyncRun.id.in_(list(self.completed)),
                            SourceSystemSyncRun.status.not_in(("queued", "running")),
                        )
                    )
                )
            with self.lock:
                active_runs = {m.run_id for m in self.active.values()}
                for run_id in terminal:
                    if run_id not in active_runs and run_id not in self.dirty:
                        self.completed.pop(run_id, None)
                        self.producers.pop(run_id, None)
                        self.contracts.pop(run_id, None)

        except Exception:
            # Fixed diagnostics exclude database errors/parameters; retry replaces totals instead of incrementing them.
            logger.warning("event=scan_telemetry_delivery_failed evidence=partial")
            with self.lock:
                self.dirty.update(run_ids)

    def start(self) -> None:
        # Stable workers flush at most once every five seconds, with prompt terminal/shutdown delivery.
        with self.lock:
            if self.thread is not None:
                return

            def writer() -> None:
                from app.audit.scan_activity import scan_session
                from app.core.database.session import SessionLocal

                while True:
                    self.wake.wait(5)
                    self.wake.clear()
                    try:
                        from app.source_systems.telemetry import measure_scan

                        with measure_scan(0, role="telemetry"):
                            self.flush(lambda: scan_session(SessionLocal))
                    except Exception:
                        logger.warning(
                            "event=scan_telemetry_snapshot_failed evidence=partial"
                        )

            self.thread = Thread(target=writer, name="scan-telemetry", daemon=True)
            self.thread.start()

            def shutdown() -> None:
                from app.audit.scan_activity import scan_session
                from app.core.database.session import SessionLocal

                self.flush(lambda: scan_session(SessionLocal))

            atexit.register(shutdown)


collector = TelemetryCollector()


def register(measurement: "ScanTelemetry") -> None:
    # Integration fixtures disable the automatic sink and exercise explicit isolated collectors instead.
    from app.core.config import unity_staging_settings

    if unity_staging_settings().telemetry_persist:
        collector.begin(measurement)
        collector.start()
