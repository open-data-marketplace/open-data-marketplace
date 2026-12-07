"""Run the metadata scheduler as a separate supervised process."""

from collections.abc import Callable

from app.core.config import JobSettings
from app.core.database import model_registry  # noqa: F401
from app.source_systems.jobs import fail_stale_syncs
from app.source_systems.scheduler import schedule_due_syncs
from app.unity_catalog.lineage.schedule_service import schedule_due_lineage
from scripts.sync_worker import run_loop


def tick(settings: JobSettings, stopped: Callable[[], bool]) -> bool:
    # Separate scheduler maintenance recovers crashed scans even when all live workers are busy.
    if stopped():
        return False
    recovered = fail_stale_syncs(settings)
    scheduled_metadata = schedule_due_syncs()
    # Always poll independent lineage timing, even when metadata work was also accepted.
    scheduled_lineage = schedule_due_lineage()
    return bool(scheduled_metadata or scheduled_lineage or recovered)


def main() -> None:
    # Both supervised roles use the existing signal-aware process loop.
    run_loop("scheduler", tick)


if __name__ == "__main__":
    main()
