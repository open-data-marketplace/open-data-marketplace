"""The API keeps an ordinary child worker available; scans stay in the durable queue."""

import asyncio
import sys
from unittest.mock import AsyncMock

import pytest

from app.core.config import JobSettings, job_settings
from app.source_systems.worker_supervisor import (
    MetadataWorkerSupervisor,
    metadata_worker_lifespan,
)


class Worker:
    """A deterministic process stand-in exercises lifecycle races without source/database access."""

    def __init__(self):
        # The event represents process completion rather than a scan notification channel.
        self.pid = 42
        self.stdout = None
        self.returncode: int | None = None
        self.finished = asyncio.Event()
        self.terminations = 0

    async def wait(self):
        # A worker can finish independently while its owner is waiting.
        await self.finished.wait()
        return self.returncode

    def terminate(self):
        # Graceful shutdown reaches the same completion path as process exit.
        self.terminations += 1
        self.returncode = 0
        self.finished.set()

    def kill(self):
        # Bounded forced shutdown remains available when a child ignores graceful termination.
        self.terminate()


def test_default_worker_autostart_and_external_worker_opt_out(monkeypatch):
    # An ordinary deployment needs no new manual setup, while supervised production can opt out.
    monkeypatch.delenv("SYNC_WORKER_AUTOSTART", raising=False)
    assert job_settings().worker_autostart
    monkeypatch.setenv("SYNC_WORKER_AUTOSTART", "false")
    assert not job_settings().worker_autostart
    monkeypatch.setenv("SYNC_WORKER_AUTOSTART", "invalid")
    with pytest.raises(RuntimeError, match="Invalid SYNC job configuration"):
        job_settings()


def test_lifespan_starts_existing_worker_once_and_stops_only_its_child(monkeypatch):
    # Repeated readiness checks must not spawn another scanner or execute jobs in the API process.
    async def scenario():
        worker = Worker()
        spawn = AsyncMock(return_value=worker)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        async with metadata_worker_lifespan(JobSettings()) as owner:
            assert owner is not None
            await owner.start()
            assert owner.process is worker
            assert spawn.await_count == 1
            assert spawn.call_args.args == (sys.executable, "-m", "scripts.sync_worker")
        assert worker.terminations == 1
        assert owner.task is not None and owner.task.done()

    asyncio.run(scenario())


def test_external_worker_mode_never_spawns_or_stops_processes(monkeypatch):
    # A separately managed worker retains its independent lifecycle.
    async def scenario():
        spawn = AsyncMock()
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        async with metadata_worker_lifespan(
            JobSettings(worker_autostart=False)
        ) as owner:
            assert owner is None
        spawn.assert_not_called()

    asyncio.run(scenario())


def test_unexpected_exit_restarts_worker_without_requeueing_jobs(monkeypatch):
    # Restarting consumption leaves source/run coordination to the existing MySQL queue and leases.
    async def scenario():
        first, second = Worker(), Worker()
        spawn = AsyncMock(side_effect=[first, second])
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        async with metadata_worker_lifespan(
            JobSettings(worker_poll_seconds=0.01)
        ) as owner:
            first.returncode = 1
            first.finished.set()
            async with asyncio.timeout(3):
                while spawn.await_count < 2:
                    await asyncio.sleep(0.01)
            assert owner is not None and owner.process is second
        assert first.terminations == 0 and second.terminations == 1

    asyncio.run(scenario())


def test_launch_failure_is_sanitized_and_retried(monkeypatch, caplog):
    # Infrastructure errors must not expose inherited connection settings or private exception text.
    async def scenario():
        worker = Worker()
        spawn = AsyncMock(side_effect=[OSError("private-environment-value"), worker])
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        async with metadata_worker_lifespan(
            JobSettings(worker_poll_seconds=0.01)
        ) as owner:
            async with asyncio.timeout(3):
                while spawn.await_count < 2:
                    await asyncio.sleep(0.01)
            assert owner is not None and owner.process is worker
        assert "private-environment-value" not in caplog.text
        assert "metadata_worker_start_failed" in caplog.text

    asyncio.run(scenario())


def test_shutdown_during_spawn_does_not_orphan_a_worker(monkeypatch):
    # API reload can interrupt startup; a late child is still owned and stopped.
    async def scenario():
        entered, release = asyncio.Event(), asyncio.Event()
        worker = Worker()

        async def spawn(*_args, **_kwargs):
            # Pause the actual spawn boundary so shutdown deterministically wins the race.
            entered.set()
            await release.wait()
            return worker

        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        owner = MetadataWorkerSupervisor(JobSettings())
        starting = asyncio.create_task(owner.start())
        await entered.wait()
        closing = asyncio.create_task(owner.close())
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(starting, closing)
        assert worker.terminations == 1
        assert owner.process is None

    asyncio.run(scenario())


def test_concurrent_discovery_requires_api_independent_supervision(monkeypatch):
    # API replicas must not silently multiply the operator's configured discovery process pool.
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")

    async def start_api_worker():
        async with metadata_worker_lifespan(JobSettings(worker_autostart=True)):
            pytest.fail("Concurrent discovery must use dedicated worker supervision")

    with pytest.raises(RuntimeError, match="independent of API replicas"):
        asyncio.run(start_api_worker())
