"""Transient heartbeat contention must not abandon an otherwise owned scan."""

from threading import Event, current_thread
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from structlog.contextvars import get_contextvars

from app.source_systems import execution_lease, jobs
from app.source_systems.execution_lease import RunLease, maintain_lease
from app.source_systems.model import SourceSystemSyncRun


@pytest.mark.parametrize("sqlstate", ["55P03", "40P01", "40001"])
def test_heartbeat_retries_contention_without_abandoning_owned_scan(
    monkeypatch: pytest.MonkeyPatch, sqlstate: str
) -> None:
    # A batch can temporarily own the Source lock without losing its generation or claim token.
    # Advance the heartbeat schedule quickly while preserving the valid sixty-second lease setting.
    class HeartbeatEvent(Event):
        def wait(self, timeout: float | None = None) -> bool:
            # Only renewal scheduling is accelerated; ownership checks remain unchanged.
            return super().wait(min(timeout, 0.01) if timeout is not None else None)

    monkeypatch.setattr(execution_lease, "Event", HeartbeatEvent)
    monkeypatch.setenv("SYNC_STALE_RUN_SECONDS", "900")
    renewed = Event()
    attempts = 0
    driver_error = MagicMock()
    driver_error.sqlstate = sqlstate

    def renew(db: Session, lease: RunLease) -> SourceSystemSyncRun:
        # Only the background renewal encounters contention; the next safe boundary stays owned.
        nonlocal attempts
        if current_thread().name == "source-scan-heartbeat":
            # Heartbeat context is explicitly initialized inside its independent thread.
            context = get_contextvars()
            assert context["correlation_id"] == "a" * 32
            assert context["scan_job_id"] == 1
            assert context["worker_id"].startswith("heartbeat:")
            attempts += 1
            if attempts == 1:
                raise DBAPIError("heartbeat", {}, driver_error)
            renewed.set()
        return MagicMock(spec=SourceSystemSyncRun)

    monkeypatch.setattr(execution_lease, "fenced_run", renew)
    monkeypatch.setattr(jobs, "fail_stale_syncs", MagicMock(return_value=0))
    lease = RunLease(
        1, 1, 1, "synthetic-claim", 60, lambda: False, log_correlation_id="a" * 32
    )
    with maintain_lease(lease, MagicMock()) as check:
        assert renewed.wait(timeout=5), (
            "Heartbeat did not retry transient lock contention"
        )
        check()
    assert attempts >= 2
    # Peer recovery retains the generic fallback; this short lease is not a policy for other connectors.
    assert jobs.fail_stale_syncs.call_args.args[0].stale_run_seconds == 900
