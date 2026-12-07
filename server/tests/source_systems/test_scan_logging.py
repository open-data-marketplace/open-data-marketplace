"""Verify isolated worker identity and nested peer recovery context."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid5

import pytest
from structlog.contextvars import bound_contextvars, get_contextvars

from app.source_systems.scan_logging import HISTORICAL_SCAN_NAMESPACE, scan_log_context


def test_peer_recovery_restores_catalog_and_request_context_after_failure():
    # An old peer has no persisted ID and must neither inherit nor clear the active catalog claim.
    with bound_contextvars(correlation_id="a" * 32):
        with (
            pytest.raises(RuntimeError),
            scan_log_context(1, 2, "b" * 32, "catalog", child_id=3),
        ):
            with scan_log_context(4, 5, None, "recovery"):
                context = get_contextvars()
                assert (
                    context["correlation_id"]
                    == uuid5(HISTORICAL_SCAN_NAMESPACE, "4").hex
                )
                assert context["scan_job_id"] == 4
                assert context["catalog_work_id"] is None
            assert get_contextvars()["catalog_work_id"] == 3
            raise RuntimeError
        assert get_contextvars() == {"correlation_id": "a" * 32}
    assert get_contextvars() == {}


def test_concurrent_workers_keep_separate_identity():
    # Synchronize overlapping contexts and assert the thread is clean after execution.
    gate = Barrier(2, timeout=5)

    def work(run_id: int) -> str:
        with scan_log_context(run_id, 7, None, "scanner"):
            gate.wait()
            assert get_contextvars()["scan_job_id"] == run_id
            correlation_id = get_contextvars()["correlation_id"]
        assert get_contextvars() == {}
        return correlation_id

    with ThreadPoolExecutor(2) as pool:
        assert len(set(pool.map(work, [10, 11]))) == 2
