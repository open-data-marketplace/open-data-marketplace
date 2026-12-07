"""A scheduling hint changes only bounded metadata-worker backoff, never authority."""

import sys

import pytest
from pydantic import ValidationError

from app.core.config import JobSettings, UnityStagingSettings
from app.unity_catalog.sync.concurrency import dispatch_delay
from scripts import sync_worker


@pytest.mark.parametrize("value", [0, -0.1, 1.01, float("nan"), float("inf")])
def test_contention_retry_setting_is_bounded(value):
    # Invalid operator values cannot turn source contention into unbounded or busy-spin polling.
    with pytest.raises(ValidationError):
        UnityStagingSettings(discovery_contention_retry_seconds=value)
    assert UnityStagingSettings().discovery_contention_retry_seconds is None


@pytest.mark.parametrize(
    "role,hint,poll",
    [("worker", 0.1, None), ("worker", None, None), ("ai-mapping", 0.1, 2)],
)
def test_retry_window_yields_and_other_loops_preserve_polling(
    monkeypatch, role, hint, poll
):
    # The simulated monotonic clock proves fallback without sleeping or connecting to a provider.
    now, delays = [0.0], []

    class Stopped:
        def __init__(self):
            # Only the fixture owns this stop signal.
            self.stopped = False

        def is_set(self):
            # The loop uses the same termination condition as the real worker.
            return self.stopped

        def set(self):
            # Signals terminate at the next bounded wait or safe transaction boundary.
            self.stopped = True

        def wait(self, delay):
            # Advance time deterministically and end after the first fallback cycle.
            delays.append(delay)
            now[0] += delay
            self.stopped = len(delays) >= 7
            return self.stopped

    def tick(settings, stopped):
        # This is a scheduling hint, not a lease or a successful work claim.
        dispatch_delay.set(hint)
        return False

    argv = ["worker"] if poll is None else ["worker", "--poll-seconds", str(poll)]
    monkeypatch.setattr(sys, "argv", argv)
    monkeypatch.setattr(sync_worker, "Event", Stopped)
    monkeypatch.setattr(sync_worker, "monotonic", lambda: now[0])
    monkeypatch.setattr(sync_worker, "job_settings", lambda: JobSettings())
    token = dispatch_delay.set(None)
    try:
        sync_worker.run_loop(role, tick)
    finally:
        dispatch_delay.reset(token)
    if role == "worker" and hint is not None:
        assert delays[:5] == [0.1] * 5
        assert delays[5] == 10
    else:
        assert delays == [10 if poll is None else poll] * 7
