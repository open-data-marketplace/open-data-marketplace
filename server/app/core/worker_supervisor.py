"""Own durable worker processes without moving queued work into the API."""

import asyncio
import logging
import os
import sys
from pathlib import Path
from secrets import token_hex

from app.core.config import application_environment
from app.core.log_transport import (
    DRAIN_SECONDS,
    FRAME_ENV,
    MAX_FRAME_BYTES,
    RecordWriter,
    enable_writer,
    forward_worker_records,
)

logger = logging.getLogger(__name__)
SERVER_DIRECTORY = Path(__file__).resolve().parents[2]


class WorkerSupervisor:
    """Restart one worker child and stop only that child when the API closes."""

    def __init__(self, module: str, *, name: str, poll_seconds: float) -> None:
        self.module = module
        self.name = name
        self.poll_seconds = poll_seconds
        self.process: asyncio.subprocess.Process | None = None
        self.task: asyncio.Task[None] | None = None
        self.stopped = asyncio.Event()
        self.started = asyncio.Event()
        self.log_writer: RecordWriter | None = None

    async def start(self) -> None:
        # Application readiness waits for the first launch attempt, not for queued work to finish.
        if self.task is None:
            self.log_writer = enable_writer(sys.__stdout__ or sys.stdout)
            self.task = asyncio.create_task(self._supervise())
        await self.started.wait()

    async def _supervise(self) -> None:
        # Children inherit the API's interpreter and deployment configuration.
        while not self.stopped.is_set():
            tag = token_hex(16)
            production = application_environment() == "PRODUCTION"
            try:
                self.process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    self.module,
                    cwd=SERVER_DIRECTORY,
                    stdout=asyncio.subprocess.PIPE,
                    limit=MAX_FRAME_BYTES,
                    env={**os.environ, FRAME_ENV: tag},
                )
            except OSError:
                logger.error("event=%s_worker_start_failed", self.name)
            else:
                process = self.process
                reader = asyncio.create_task(
                    self._forward_output(process, tag, production)
                )
                self.started.set()
                logger.info(
                    "event=%s_worker_started pid=%s", self.name, self.process.pid
                )
                # Shutdown can race the spawn itself; a late child must not become orphaned.
                if self.stopped.is_set() and self.process.returncode is None:
                    try:
                        self.process.terminate()
                    except ProcessLookupError:
                        pass
                await process.wait()
                try:
                    # Bound forwarding after the worker and its stdout pipe have closed.
                    await asyncio.wait_for(reader, DRAIN_SECONDS)
                except TimeoutError:
                    logger.warning("event=worker_log_drain_timeout")
                self.process = None
                if not self.stopped.is_set():
                    logger.warning("event=%s_worker_exited restarting=true", self.name)
            self.started.set()
            if not self.stopped.is_set():
                # Interruptible backoff prevents database or startup failures from causing a respawn loop.
                try:
                    await asyncio.wait_for(
                        self.stopped.wait(),
                        timeout=min(5, max(1, self.poll_seconds)),
                    )
                except TimeoutError:
                    pass

    async def _forward_output(
        self, process: asyncio.subprocess.Process, tag: str, production: bool
    ) -> None:
        # The reader runs independently of process readiness, stop signals and restart decisions.
        if process.stdout is None or self.log_writer is None:
            return
        try:
            rejected = await forward_worker_records(
                process.stdout,
                self.log_writer,
                tag=tag,
                production=production,
                draining=lambda: (
                    self.stopped.is_set() or process.returncode is not None
                ),
            )
            if rejected:
                logger.warning("event=worker_log_frames_rejected count=%d", rejected)
        except (ValueError, OSError, RuntimeError):
            # Transport failure has its own diagnosis and never changes the worker exit status.
            logger.warning("event=worker_log_read_failed")

    async def close(self) -> None:
        # Workers stop at their existing safe boundaries; committed queue state remains durable.
        self.stopped.set()
        if self.process is not None and self.process.returncode is None:
            try:
                self.process.terminate()
            except ProcessLookupError:
                pass
        if self.task is None:
            return
        try:
            await asyncio.wait_for(asyncio.shield(self.task), timeout=30)
        except TimeoutError:
            # Forced termination leaves abandoned jobs for the worker's existing recovery path.
            logger.warning("event=%s_worker_shutdown_timeout", self.name)
            if self.process is not None and self.process.returncode is None:
                try:
                    self.process.kill()
                except ProcessLookupError:
                    pass
            await asyncio.wait_for(self.task, timeout=5)
        finally:
            if self.log_writer is not None:
                await asyncio.to_thread(self.log_writer.flush)
