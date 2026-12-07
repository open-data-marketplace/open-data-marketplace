"""Supervise an explicit metadata process pool independently of API replica count."""

import asyncio
import signal

from app.core.config import job_settings
from app.core.logging import configure_logging
from app.core.worker_supervisor import WorkerSupervisor


async def supervise() -> None:
    # All processes consume the same PostgreSQL queue; process count never creates extra scans.
    configure_logging()
    settings = job_settings()
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopped.set)
    workers = [
        WorkerSupervisor(
            "scripts.sync_worker",
            name=f"metadata-{i}",
            poll_seconds=settings.worker_poll_seconds,
        )
        for i in range(settings.worker_processes)
    ]
    try:
        await asyncio.gather(*(worker.start() for worker in workers))
        await stopped.wait()
    finally:
        await asyncio.gather(*(worker.close() for worker in workers))


if __name__ == "__main__":
    asyncio.run(supervise())
