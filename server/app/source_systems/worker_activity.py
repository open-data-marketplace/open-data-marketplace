"""Bounded exclusive worker intervals complement inclusive scan phase totals."""

import json
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from statistics import median
from time import perf_counter
from uuid import uuid4

logger = logging.getLogger("app.source_systems.telemetry")
STATES = frozenset(
    {
        "worker",
        "claim",
        "preparation",
        "catalog_quantum",
        "staging",
        "application",
        "comparison",
        "identity_validation",
        "reconciliation",
        "finalization",
        "lineage",
        "compatibility",
        "quota_wait",
        "quota_database",
        "http",
        "idle",
        "dispatch_backoff",
    }
)


@dataclass
class Activity:
    # Only fixed states and opaque execution identifiers are recorded; names, SQL and payloads never enter this stream.
    run_id: int
    role: str
    key: str = field(default_factory=lambda: uuid4().hex)
    anchor: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    start: float = field(default_factory=perf_counter)
    last: float = field(default_factory=perf_counter)
    state: str = "worker"
    spans: list[tuple[float, float, str]] = field(default_factory=list)
    sequence: int = 0
    child_id: int | None = None
    source_id: int | None = None
    attempt: int | None = None
    runnable_wait_upper_seconds: float | None = None

    def transition(self, state: str) -> None:
        # Leaf intervals partition occupancy; inclusive quota/database/phase totals remain a separate contract.
        now = perf_counter()
        self.spans.append((self.last - self.start, now - self.start, self.state))
        self.last, self.state = now, state
        if len(self.spans) >= 128:
            self.flush(False)

    def flush(self, terminal: bool) -> None:
        # Flush a bounded chunk without database writes; missing terminal chunks explicitly indicate partial evidence.
        row = dict(
            child_id=self.child_id,
            source_id=self.source_id,
            attempt=self.attempt,
            runnable_wait_upper_seconds=self.runnable_wait_upper_seconds,
            version=1,
            trace=self.key,
            run_id=self.run_id,
            pid=os.getpid(),
            role=self.role,
            anchor=self.anchor,
            sequence=self.sequence,
            terminal=terminal,
            intervals=self.spans,
        )
        logger.log(
            logging.INFO if self.role == "scanner" else logging.DEBUG,
            "event=scan_worker_activity %s",
            json.dumps(row, separators=(",", ":")),
            extra={"scan_worker_activity": row},
        )
        self.sequence += 1
        self.spans = []


current: ContextVar[Activity | None] = ContextVar("scan_worker_activity", default=None)


@contextmanager
def trace(run_id: int, role: str) -> Iterator[None]:
    # Only actual scanner and dispatch measurements need intervals; observer and heartbeat traffic stays numeric.
    if role not in {"scanner", "claim", "idle"} or (
        role != "scanner" and not logger.isEnabledFor(logging.DEBUG)
    ):
        yield
        return
    # Start records survive process loss; all other evidence is diagnostic and never authorizes work.
    activity = Activity(run_id, role, state="claim" if role == "claim" else "worker")
    token = current.set(activity)
    activity.flush(False)
    try:
        yield
    finally:
        activity.transition("worker")
        activity.flush(True)
        current.reset(token)


@contextmanager
def state(name: str) -> Iterator[None]:
    # Unknown or fine-grained phases do not create per-Asset events.
    activity = current.get()
    if activity is None or name not in STATES or name == activity.state:
        yield
        return
    previous = activity.state
    activity.transition(name)
    try:
        yield
    finally:
        activity.transition(previous)


def summarize(rows: list[dict]) -> dict:
    # Offline analysis deduplicates log chunks and sweeps interval edges; nested timers are never added as wall time.
    seen, traces, edges = set(), {}, []
    seconds: dict[str, float] = {}
    child_seconds: dict[tuple[int, int], float] = {}
    admission: dict[tuple[int, int, int], float] = {}
    for row in rows:
        key = (row["trace"], row["sequence"])
        if key in seen or row["role"] not in {"scanner", "claim", "idle"}:
            continue
        seen.add(key)
        trace_info = traces.setdefault(
            row["trace"], {"terminal": False, "sequences": set()}
        )
        trace_info["terminal"] |= row["terminal"]
        trace_info["sequences"].add(row["sequence"])
        anchor = datetime.fromisoformat(row["anchor"]).timestamp()
        child_id, attempt, wait = (
            row.get("child_id"),
            row.get("attempt"),
            row.get("runnable_wait_upper_seconds"),
        )
        if child_id is not None and attempt is not None and wait is not None:
            admission[(row["run_id"], child_id, attempt)] = wait
        for start, end, name in row["intervals"]:
            if end < start or name not in STATES:
                raise ValueError("Invalid worker interval")
            seconds[name] = seconds.get(name, 0) + end - start
            if row["role"] == "scanner" and child_id is not None:
                key = (row["run_id"], child_id)
                child_seconds[key] = child_seconds.get(key, 0) + end - start
            if row["role"] != "idle":
                edges.extend(((anchor + start, 1), (anchor + end, -1)))
    occupancy: dict[str, float] = {}
    active, previous = 0, None
    for at, change in sorted(edges):
        if previous is not None:
            label = str(active)
            occupancy[label] = occupancy.get(label, 0) + at - previous
        active += change
        previous = at
    incomplete = sum(
        not t["terminal"] or t["sequences"] != set(range(max(t["sequences"]) + 1))
        for t in traces.values()
    )
    return dict(
        available=bool(rows),
        traces=len(traces),
        incomplete_traces=incomplete,
        exclusive_worker_seconds=seconds,
        catalog_skew={
            "catalogs": len(child_seconds),
            "max_worker_seconds": max(child_seconds.values(), default=None),
            "median_worker_seconds": median(child_seconds.values())
            if child_seconds
            else None,
        },
        runnable_admission_upper_bound={
            "attempts": len(admission),
            "max_seconds": max(admission.values(), default=None),
            "median_seconds": median(admission.values()) if admission else None,
            "contract": "queued-to-claim includes quota/capacity/other work; pure runnable/blocked latency unavailable",
        },
        occupied_wall_seconds_by_claim_count=occupancy,
        clock="same-host UTC anchor plus monotonic offsets; cross-host skew unavailable",
        gaps="Zero active traces includes idle, dispatch and unavailable events; it is not proof of runnable work.",
    )


def bind_claim(
    run_id: int, source_id: int, child_id: int | None, attempt: int, wait: float | None
) -> None:
    # Opaque child identity permits catalog-skew/admission analysis without catalog-name metric labels.
    activity = current.get()
    if activity is not None:
        activity.run_id, activity.source_id, activity.child_id = (
            run_id,
            source_id,
            child_id,
        )
        activity.attempt, activity.runnable_wait_upper_seconds = attempt, wait
