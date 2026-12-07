"""Keep the existing metadata worker available for manual scans without operator startup."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app.core.config import JobSettings, job_settings
from app.core.worker_supervisor import WorkerSupervisor


class MetadataWorkerSupervisor(WorkerSupervisor):
    """Own one child process; the durable MySQL queue remains the work coordination mechanism."""

    def __init__(self, settings: JobSettings) -> None:
        self.settings = settings
        super().__init__(
            "scripts.sync_worker",
            name="metadata",
            poll_seconds=settings.worker_poll_seconds,
        )


@asynccontextmanager
async def metadata_worker_lifespan(
    settings: JobSettings | None = None,
) -> AsyncIterator[MetadataWorkerSupervisor | None]:
    """Local/default API startup includes a worker; externally supervised deployments opt out explicitly."""
    resolved = settings or job_settings()
    if not resolved.worker_autostart:
        yield None
        return
    from app.core.config import unity_staging_settings

    if unity_staging_settings().concurrent_catalogs:
        raise RuntimeError(
            "Concurrent catalog discovery requires SYNC_WORKER_AUTOSTART=false and scripts.sync_workers supervision independent of API replicas"
        )
    supervisor = MetadataWorkerSupervisor(resolved)
    try:
        await supervisor.start()
        yield supervisor
    finally:
        await supervisor.close()
