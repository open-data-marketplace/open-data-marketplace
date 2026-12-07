import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, current_thread
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.core.config import job_settings
from app.source_systems.schedule_service import next_occurrence
from app.source_systems.schemas import SourceSystemSyncScheduleCreate


@pytest.mark.parametrize("role", ["sync_worker", "sync_scheduler"])
def test_standalone_job_entrypoints_load_complete_model_registry(role) -> None:
    # Supervised processes start without the API's imports; both must load all relationships before polling.
    result = subprocess.run(
        [sys.executable, "-m", f"scripts.{role}", "--help"],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode()
    assert b"--once" in result.stdout


def occurrence(after: str, cron: str = "30 2 * * *", zone: str = "Europe/Amsterdam"):
    return next_occurrence(
        after=datetime.fromisoformat(after),
        interval_minutes=None,
        cron_expression=cron,
        timezone=zone,
    )


def test_interval_uses_elapsed_utc_time() -> None:
    assert next_occurrence(
        after=datetime(2026, 3, 29, 0, 30, tzinfo=UTC),
        interval_minutes=60,
        cron_expression=None,
        timezone="Europe/Amsterdam",
    ) == datetime.fromisoformat("2026-03-29T01:30:00")


def test_cron_skips_nonexistent_spring_time_instead_of_shifting_it() -> None:
    assert occurrence("2026-03-28T02:00:00") == datetime.fromisoformat(
        "2026-03-30T00:30:00"
    )


def test_cron_repeated_autumn_wall_time_runs_only_first_occurrence() -> None:
    assert occurrence("2026-10-24T02:00:00") == datetime.fromisoformat(
        "2026-10-25T00:30:00"
    )
    assert occurrence("2026-10-25T00:30:00") == datetime.fromisoformat(
        "2026-10-26T01:30:00"
    )
    assert occurrence("2026-10-25T01:15:00") == datetime.fromisoformat(
        "2026-10-26T01:30:00"
    )


def test_next_occurrence_is_strictly_after_and_coalesces_missed_ticks() -> None:
    assert occurrence(
        "2026-10-15T12:30:00", "*/10 * * * *", "UTC"
    ) == datetime.fromisoformat("2026-10-15T12:40:00")


def test_leap_day_cron_skips_non_leap_years() -> None:
    assert occurrence(
        "2026-01-01T00:00:00", "0 0 29 2 *", "UTC"
    ) == datetime.fromisoformat("2028-02-29T00:00:00")


def test_cron_day_of_month_and_day_of_week_use_standard_or_semantics() -> None:
    assert occurrence(
        "2026-06-02T00:00:00", "0 0 1 * MON", "UTC"
    ) == datetime.fromisoformat("2026-06-08T00:00:00")


@pytest.mark.parametrize(
    "expression", ["bad", "* * * * * *", "@daily", "60 * * * *", "0 0 31 2 *"]
)
def test_invalid_or_unreachable_cron_is_rejected(expression) -> None:
    with pytest.raises(ValidationError):
        SourceSystemSyncScheduleCreate(is_enabled=True, cron_expression=expression)


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("SYNC_WORKER_POLL_SECONDS", "0"),
        ("SYNC_SCHEDULER_POLL_SECONDS", "nan"),
        ("SYNC_STALE_RUN_SECONDS", "1"),
        ("SYNC_BATCH_SIZE", "1001"),
        ("SYNC_CONNECTION_TIMEOUT_SECONDS", "0"),
    ],
)
def test_invalid_job_configuration_is_safe(monkeypatch, variable, value) -> None:
    monkeypatch.setenv(variable, value)
    with pytest.raises(RuntimeError, match="Invalid SYNC"):
        job_settings()


def test_job_configuration_from_existing_environment(monkeypatch) -> None:
    monkeypatch.setenv("SYNC_BATCH_SIZE", "17")
    monkeypatch.setenv("SYNC_WORKER_POLL_SECONDS", "0.5")
    assert job_settings().batch_size == 17
    assert job_settings().worker_poll_seconds == 0.5


def test_sigterm_stops_loop_without_claiming_more_jobs(monkeypatch) -> None:
    import signal

    from scripts import sync_worker

    handlers = {}

    def register(sig, handler):
        old = handlers.get(sig)
        handlers[sig] = handler
        return old

    monkeypatch.setattr(signal, "signal", register)
    monkeypatch.setattr("sys.argv", ["sync_worker"])
    tick = MagicMock()

    def stop(settings, stopped):
        assert not stopped()
        handlers[signal.SIGTERM](signal.SIGTERM, None)
        assert stopped()
        return True

    tick.side_effect = stop
    sync_worker.run_loop("worker", tick)
    tick.assert_called_once()


def test_worker_schedules_during_busy_scan_and_joins_on_sigterm(monkeypatch):
    # Due schedules keep advancing even while a scan occupies the worker thread.
    import signal

    from app.core.config import JobSettings
    from scripts import sync_scheduler, sync_worker

    handlers = {}
    scan_started, polled_during_scan = Event(), Event()
    scheduler_threads = []

    def register(sig, handler):
        old = handlers.get(sig)
        handlers[sig] = handler
        return old

    def schedule(settings, stopped):
        scheduler_threads.append(current_thread())
        assert scan_started.wait(3)
        assert not stopped()
        polled_during_scan.set()
        return True

    def scan(**kwargs):
        scan_started.set()
        assert polled_during_scan.wait(3)
        handlers[signal.SIGTERM](signal.SIGTERM, None)
        assert kwargs["should_stop"]()
        return True

    monkeypatch.setattr(signal, "signal", register)
    monkeypatch.setattr(sys, "argv", ["sync_worker"])
    monkeypatch.setattr(sync_scheduler, "tick", schedule)
    monkeypatch.setattr(sync_worker, "process_next_sync", scan)
    monkeypatch.setattr(
        sync_worker, "job_settings", lambda: JobSettings(scheduler_poll_seconds=300)
    )
    sync_worker.main()
    assert scheduler_threads
    assert all(thread is not current_thread() for thread in scheduler_threads)
    assert all(not thread.is_alive() for thread in scheduler_threads)


def test_scheduler_failure_stops_worker_with_sanitized_error(monkeypatch, caplog):
    # Supervision can restart the combined worker instead of leaving a dead scheduler unnoticed.
    from scripts import sync_scheduler, sync_worker

    scan_started = Event()

    def schedule(settings, stopped):
        assert scan_started.wait(3)
        raise RuntimeError("private-database-details")

    def scan(**kwargs):
        scan_started.set()
        deadline = Event()
        for _ in range(300):
            if kwargs["should_stop"]():
                return False
            deadline.wait(0.01)
        pytest.fail("Scheduler failure did not stop the scan")

    monkeypatch.setattr(sys, "argv", ["sync_worker"])
    monkeypatch.setattr(sync_scheduler, "tick", schedule)
    monkeypatch.setattr(sync_worker, "process_next_sync", scan)
    with pytest.raises(SystemExit) as error:
        sync_worker.main()
    assert error.value.code == 1
    assert "event=scheduler_failed" in caplog.text
    assert "private-database-details" not in caplog.text


def test_scheduler_keeps_its_own_poll_interval(monkeypatch):
    # Scan polling overrides must not change when due schedules are checked.
    from app.core.config import JobSettings
    from scripts import sync_worker

    stopped, failed = Event(), Event()
    waits = []

    def wait(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            stopped.set()
        return stopped.is_set()

    monkeypatch.setattr(stopped, "wait", wait)
    tick = MagicMock(return_value=False)
    sync_worker._run_scheduler(
        JobSettings(worker_poll_seconds=2),
        stopped,
        failed,
        tick,
    )
    assert waits == [10, 10]
    assert tick.call_count == 2
    assert not failed.is_set()


@pytest.mark.parametrize("role", ["sync_worker", "sync_scheduler", "ai_mapping_worker"])
def test_one_shot_worker_does_not_start_scheduler_thread(monkeypatch, role):
    # Explicit bounded commands must not introduce background scheduling or change other worker roles.
    from scripts import ai_mapping_worker, sync_scheduler, sync_worker

    modules = {
        "sync_worker": sync_worker,
        "sync_scheduler": sync_scheduler,
        "ai_mapping_worker": ai_mapping_worker,
    }
    worker = MagicMock(return_value=False)
    scheduler = MagicMock(return_value=False)
    mapper = MagicMock(return_value=False)
    thread = MagicMock(side_effect=AssertionError("Unexpected scheduler thread"))
    monkeypatch.setattr(sys, "argv", [role, "--once"])
    monkeypatch.setattr(sync_worker, "Thread", thread)
    monkeypatch.setattr(sync_worker, "process_next_sync", worker)
    monkeypatch.setattr(sync_scheduler, "tick", scheduler)
    monkeypatch.setattr(ai_mapping_worker, "process_next_mapping", mapper)
    modules[role].main()
    assert worker.call_count == int(role == "sync_worker")
    assert scheduler.call_count == int(role == "sync_scheduler")
    assert mapper.call_count == int(role == "ai_mapping_worker")
