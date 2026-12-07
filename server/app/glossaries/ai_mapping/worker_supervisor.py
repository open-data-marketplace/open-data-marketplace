"""Keep all three AI mapping queues available without a separate startup step."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.core.config import ai_mapping_worker_autostart, job_settings
from app.core.worker_supervisor import WorkerSupervisor


@asynccontextmanager
async def ai_mapping_worker_lifespan() -> AsyncIterator[WorkerSupervisor | None]:
    """One mapper process serves Term-Asset, Collection-Logical and Logical-Asset analyses."""
    if not ai_mapping_worker_autostart():
        yield None
        return
    supervisor = WorkerSupervisor(
        "scripts.ai_mapping_worker",
        name="ai_mapping",
        poll_seconds=job_settings().worker_poll_seconds,
    )
    try:
        await supervisor.start()
        yield supervisor
    finally:
        await supervisor.close()
