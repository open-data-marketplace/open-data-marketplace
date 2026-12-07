"""API startup owns the shared mapper without consuming real analyses in unit tests."""

import asyncio
import logging
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.config import ai_mapping_worker_autostart
from app.core.log_transport import FRAME_ENV, MAX_FRAME_BYTES
from app.core.worker_supervisor import SERVER_DIRECTORY, WorkerSupervisor
from app.glossaries.ai_mapping.worker_supervisor import ai_mapping_worker_lifespan
from app.main import app
from scripts import ai_mapping_worker, sync_worker


class Worker:
    """A child stand-in waits until its owning supervisor requests shutdown."""

    def __init__(self) -> None:
        self.pid = 42
        self.stdout = None
        self.returncode: int | None = None
        self.finished = asyncio.Event()
        self.terminations = 0
        self.kills = 0

    async def wait(self) -> int | None:
        await self.finished.wait()
        return self.returncode

    def terminate(self) -> None:
        self.terminations += 1
        self.returncode = 0
        self.finished.set()

    def kill(self) -> None:
        self.kills += 1
        self.returncode = -9
        self.finished.set()


@pytest.mark.parametrize(
    "value,enabled",
    [
        (None, True),
        ("", True),
        ("true", True),
        ("1", True),
        ("false", False),
        ("0", False),
    ],
)
def test_mapping_worker_autostart_defaults_and_opt_out(monkeypatch, value, enabled):
    if value is None:
        monkeypatch.delenv("AI_MAPPING_WORKER_AUTOSTART")
    else:
        monkeypatch.setenv("AI_MAPPING_WORKER_AUTOSTART", value)
    assert ai_mapping_worker_autostart() is enabled


def test_invalid_opt_out_is_explicit_and_never_spawns(monkeypatch):
    async def scenario():
        monkeypatch.setenv("AI_MAPPING_WORKER_AUTOSTART", "invalid")
        spawn = AsyncMock()
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        with pytest.raises(RuntimeError, match="Invalid AI_MAPPING_WORKER_AUTOSTART"):
            async with ai_mapping_worker_lifespan():
                pytest.fail("Invalid configuration must abort startup")
        spawn.assert_not_called()

    asyncio.run(scenario())


@pytest.mark.parametrize("mapping_enabled", [False, True])
@pytest.mark.parametrize("metadata_enabled", [False, True])
def test_api_supervises_workers_with_independent_opt_outs(
    monkeypatch, mapping_enabled, metadata_enabled
):
    # Startup, reload and shutdown own only explicitly enabled children, not external workers.
    monkeypatch.setenv("AI_MAPPING_WORKER_AUTOSTART", str(mapping_enabled))
    monkeypatch.setenv("SYNC_WORKER_AUTOSTART", str(metadata_enabled))
    children: dict[str, Worker] = {}

    async def spawn(*args, **kwargs):
        assert args[:2] == (sys.executable, "-m")
        assert kwargs["cwd"] == SERVER_DIRECTORY
        assert kwargs["stdout"] == asyncio.subprocess.PIPE
        assert kwargs["limit"] == MAX_FRAME_BYTES
        assert len(kwargs["env"][FRAME_ENV]) == 32
        assert args[2] not in children
        children[args[2]] = Worker()
        return children[args[2]]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    with TestClient(app):
        mapper = app.state.ai_mapping_worker_supervisor
        metadata = app.state.metadata_worker_supervisor
        assert (mapper is not None) is mapping_enabled
        assert (metadata is not None) is metadata_enabled
        if mapper is not None:
            assert mapper.process is children["scripts.ai_mapping_worker"]
        if metadata is not None:
            assert metadata.process is children["scripts.sync_worker"]
    assert len(children) == int(mapping_enabled) + int(metadata_enabled)
    assert all(child.terminations == 1 for child in children.values())
    assert all(child.kills == 0 for child in children.values())


def test_mapping_worker_restarts_after_exit_or_launch_failure(monkeypatch, caplog):
    async def scenario():
        monkeypatch.setenv("AI_MAPPING_WORKER_AUTOSTART", "true")
        monkeypatch.setenv("SYNC_WORKER_POLL_SECONDS", "0.01")
        first, second = Worker(), Worker()
        spawn = AsyncMock(
            side_effect=[OSError("private-environment-value"), first, second]
        )
        monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
        async with ai_mapping_worker_lifespan() as owner:
            assert owner is not None
            await owner.start()
            async with asyncio.timeout(5):
                while owner.process is not first:
                    await asyncio.sleep(0.01)
                first.returncode = 1
                first.finished.set()
                while owner.process is not second:
                    await asyncio.sleep(0.01)
            assert spawn.await_count == 3
        assert second.terminations == 1
        assert first.terminations == 0
        assert owner.task is not None and owner.task.done()
        assert "private-environment-value" not in caplog.text
        assert "ai_mapping_worker_start_failed" in caplog.text
        assert "ai_mapping_worker_exited restarting=true" in caplog.text

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "module,name",
    [("scripts.sync_worker", "metadata"), ("scripts.ai_mapping_worker", "ai_mapping")],
)
def test_unresponsive_worker_is_killed_after_shutdown_grace(
    monkeypatch, caplog, module, name
):
    async def scenario():
        worker = Worker()
        monkeypatch.setattr(worker, "terminate", MagicMock())
        monkeypatch.setattr(
            asyncio, "create_subprocess_exec", AsyncMock(return_value=worker)
        )
        original_wait_for = asyncio.wait_for

        async def wait_for(awaitable, timeout):
            # Expire only the shutdown grace, without slowing the test by thirty seconds.
            if timeout == 30:
                awaitable.cancel()
                raise TimeoutError
            return await original_wait_for(awaitable, timeout)

        monkeypatch.setattr(asyncio, "wait_for", wait_for)
        owner = WorkerSupervisor(module, name=name, poll_seconds=2)
        await owner.start()
        await owner.close()
        assert worker.kills == 1
        assert owner.task is not None and owner.task.done()
        assert f"{name}_worker_shutdown_timeout" in caplog.text

    asyncio.run(scenario())


def test_mapping_poll_logs_identify_the_queue_and_keep_worker_interval(
    monkeypatch, caplog
):
    # The mapper must not inherit the scheduler interval when given a distinct log role.
    tick = MagicMock(return_value=False)
    monkeypatch.setattr(ai_mapping_worker, "process_next_mapping", tick)
    monkeypatch.setattr(sys, "argv", ["ai_mapping_worker", "--once"])
    monkeypatch.setenv("SYNC_WORKER_POLL_SECONDS", "0.25")
    monkeypatch.setenv("SYNC_SCHEDULER_POLL_SECONDS", "5")
    with caplog.at_level(logging.DEBUG, logger=sync_worker.__name__):
        ai_mapping_worker.main()
    tick.assert_called_once()
    assert "role=ai-mapping poll_seconds=0.25" in caplog.text
    poll = next(record for record in caplog.records if "poll_completed" in record.msg)
    assert poll.levelno == logging.DEBUG
    assert "role=ai-mapping processed=False" in poll.getMessage()
