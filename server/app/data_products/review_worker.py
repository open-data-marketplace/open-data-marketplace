"""Supervise the Product review queue independently of time-sensitive mapping jobs."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.agent.settings import agent_settings
from app.core.config import job_settings, product_review_worker_autostart
from app.core.worker_supervisor import WorkerSupervisor


@asynccontextmanager
async def product_review_worker_lifespan() -> AsyncIterator[None]:
    # A disabled provider leaves submitted revisions queued until generation is configured.
    if not product_review_worker_autostart() or not agent_settings().ready:
        yield
        return
    supervisor = WorkerSupervisor(
        "scripts.product_review_worker",
        name="product_review",
        poll_seconds=job_settings().worker_poll_seconds,
    )
    try:
        await supervisor.start()
        yield
    finally:
        await supervisor.close()
