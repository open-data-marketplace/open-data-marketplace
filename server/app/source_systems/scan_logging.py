"""Carry operational scan identity across the existing execution boundaries."""

import logging
from os import getpid
from time import monotonic
from typing import TYPE_CHECKING, Literal, TypedDict
from uuid import UUID, uuid4, uuid5

from structlog.contextvars import bound_contextvars

from app.audit.request_scope import current_scope
from app.core.logging import safe_exception_evidence

if TYPE_CHECKING:
    from app.source_systems.model import SourceSystemSyncRun

logger = logging.getLogger(__name__)

# Keep historical run identities stable across deployments and worker restarts.
HISTORICAL_SCAN_NAMESPACE = UUID("c78df894-f15e-48a8-8eb9-1b2994324c64")
ScanWorkerRole = Literal["scanner", "catalog", "heartbeat", "recovery"]


def new_scan_correlation_id() -> str:
    # The audit scope shares the trusted HTTP ID. A worker's operational context is independent.
    request = current_scope()
    return (request.request_id if request else None) or uuid4().hex


def scan_log_context(
    run_id: int,
    source_id: int,
    stored_id: str | None,
    role: ScanWorkerRole,
    *,
    child_id: int | None = None,
    generation: int | None = None,
):
    # Override all scan fields, including absent child identity, during nested peer recovery.
    return bound_contextvars(
        correlation_id=stored_id or uuid5(HISTORICAL_SCAN_NAMESPACE, str(run_id)).hex,
        scan_job_id=run_id,
        source_system_id=source_id,
        worker_id=f"{role}:{getpid()}",
        catalog_work_id=child_id,
        execution_generation=generation,
    )


class ScanIdentity(TypedDict):
    # Detached scan keys are the only fields shared by post-commit request owners.
    scan_job_id: int
    source_system_id: int
    correlation_id: str


def scan_identity(run: "SourceSystemSyncRun") -> ScanIdentity:
    # Snapshot loaded scalars before commit, so an expired ORM instance cannot trigger a query.
    return {
        "scan_job_id": run.id,
        "source_system_id": run.source_system_id,
        "correlation_id": run.log_correlation_id
        or uuid5(HISTORICAL_SCAN_NAMESPACE, str(run.id)).hex,
    }


def emit_scan(
    event: str,
    level: int = logging.INFO,
    *,
    error: BaseException | None = None,
    **fields: object,
) -> None:
    # Operational output must not turn an acknowledged commit into an application failure.
    try:
        if not logger.isEnabledFor(level):
            return
        trace = safe_exception_evidence(error) if error is not None else None
        logger.log(level, event, extra={"scan_fields": fields, "scan_trace": trace})
    except Exception:
        # A handler or formatter failure cannot affect scanning or the transaction owner.
        pass


class ScanProgressLog:
    """Sample committed Asset batches without polling or retaining Asset metadata."""

    def __init__(self) -> None:
        # Time budgets are per parent execution. Catalog quanta do not produce progress samples.
        self.last_progress = monotonic()
        self.last_batch = float("-inf")
        self.committed = 0

    def batch(self, counts: dict[str, int], started: float) -> None:
        # Counts come from the acknowledged application unit, not staged provider receipts.
        if not (
            committed := sum(
                counts[key]
                for key in ("assets_created", "assets_updated", "assets_unchanged")
            )
        ):
            return
        self.committed += committed
        now = monotonic()
        if logger.isEnabledFor(logging.DEBUG) and now - self.last_batch >= 30:
            self.last_batch = now
            emit_scan(
                "scan.batch_completed",
                logging.DEBUG,
                phase="application",
                duration_ms=(now - started) * 1000,
                assets_committed=committed,
                assets_created=counts["assets_created"],
                assets_updated=counts["assets_updated"],
                assets_unchanged=counts["assets_unchanged"],
            )
        elapsed = now - self.last_progress
        if elapsed >= 30:
            emit_scan(
                "scan.progress",
                phase="application",
                duration_ms=elapsed * 1000,
                assets_committed=self.committed,
                assets_per_second=self.committed / elapsed,
            )
            self.last_progress, self.committed = now, 0
