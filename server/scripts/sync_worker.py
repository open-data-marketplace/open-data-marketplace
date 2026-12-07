"""Run durable metadata scans with independent scheduling in the same process."""

import argparse
import logging
import math
import os
import signal
from collections.abc import Callable
from threading import Event, Thread
from time import monotonic

from app.core.config import JobSettings, job_settings
from app.core.container_runtime import record_worker_progress
from app.core.database import model_registry  # noqa: F401
from app.core.log_transport import FRAME_ENV
from app.core.logging import configure_logging
from app.source_systems.jobs import process_next_sync

logger = logging.getLogger(__name__)


def _run_scheduler(
    settings: JobSettings,
    stopped: Event,
    failed: Event,
    tick: Callable[[JobSettings, Callable[[], bool]], bool],
) -> None:
    # Scheduling must continue while a long scan occupies the worker's main thread.
    logger.debug(
        "event=scheduler_started poll_seconds=%s",
        settings.scheduler_poll_seconds,
    )
    try:
        while not stopped.is_set():
            processed = tick(settings, stopped.is_set)
            if processed:
                logger.debug("event=scheduler_poll_completed processed=%s", processed)
            stopped.wait(settings.scheduler_poll_seconds)
    except Exception:  # noqa: BLE001 -- never log database/driver exception details
        # A dead scheduler must restart the supervised worker, not leave schedules silently idle.
        logger.error("event=scheduler_failed")
        failed.set()
        stopped.set()
    finally:
        logger.debug("event=scheduler_stopped")


def run_loop(
    role: str,
    tick: Callable[[JobSettings, Callable[[], bool]], bool],
    *,
    scheduler_tick: Callable[[JobSettings, Callable[[], bool]], bool] | None = None,
) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--once", action="store_true", help="Process at most one queued run"
    )
    parser.add_argument("--poll-seconds", type=float)
    args = parser.parse_args()
    try:
        settings = job_settings()
    except RuntimeError:
        parser.error("Invalid SYNC job configuration")
    poll = (
        args.poll_seconds
        if args.poll_seconds is not None
        else (
            settings.worker_poll_seconds
            if role != "scheduler"
            else settings.scheduler_poll_seconds
        )
    )
    if not math.isfinite(poll) or not 0 < poll <= 300:
        parser.error("--poll-seconds must be positive")
    # Metadata processes inherit the API's output policy; the shared AI CLI keeps its existing sink.
    if role in {"worker", "scheduler"} or os.getenv(FRAME_ENV):
        configure_logging()
    else:
        logging.basicConfig(level=logging.INFO)
    stopped = Event()

    def stop(signum, frame):
        logger.debug("event=shutdown_requested role=%s", role)
        stopped.set()

    previous = {
        sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT)
    }
    logger.debug("event=process_started role=%s poll_seconds=%s", role, poll)
    retry_until = 0.0
    scheduler: Thread | None = None
    scheduler_failed = Event()
    try:
        # One-shot commands retain their existing contract: consume work without enqueueing schedules.
        if scheduler_tick is not None and not args.once:
            scheduler = Thread(
                target=_run_scheduler,
                args=(settings, stopped, scheduler_failed, scheduler_tick),
                name="metadata-scheduler",
            )
            scheduler.start()
        while not stopped.is_set():
            try:
                processed = tick(settings, stopped.is_set)
                if role == "worker":
                    record_worker_progress()
            except Exception:  # noqa: BLE001 -- never log database/driver exception details
                logger.error("event=process_failed role=%s", role)
                raise SystemExit(1) from None
            # Scan starts are logged only after ownership is acquired, not by the polling loop.
            logger.debug(
                "event=poll_completed role=%s processed=%s",
                role,
                processed,
            )
            if args.once:
                return
            if role == "scheduler":
                stopped.wait(poll)
            elif not processed:
                # Only metadata workers can shorten the idle wait using a Unity admission hint.
                if role != "worker":
                    stopped.wait(poll)
                    continue
                from app.source_systems.worker_activity import state, trace
                from app.unity_catalog.sync.concurrency import dispatch_delay

                delay, hint = poll, dispatch_delay.get()
                if hint is not None:
                    now = monotonic()
                    if retry_until == 0:
                        retry_until = now + min(0.5, poll)
                    if now < retry_until:
                        delay = min(poll, hint)
                    else:
                        retry_until = 0
                else:
                    retry_until = 0
                with (
                    trace(0, "idle"),
                    state("dispatch_backoff" if delay < poll else "idle"),
                ):
                    stopped.wait(delay)
            else:
                retry_until = 0
        if scheduler_failed.is_set():
            raise SystemExit(1)
    finally:
        # Both roles finish at their safe boundaries before this process can be restarted.
        stopped.set()
        if scheduler is not None and scheduler.ident is not None:
            scheduler.join()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        logger.debug("event=process_stopped role=%s", role)


def main() -> None:
    # Reuse the standalone scheduler's recovery/enqueue tick without another child process.
    from scripts.sync_scheduler import tick

    run_loop(
        "worker",
        lambda settings, stopped: process_next_sync(
            settings=settings,
            should_stop=stopped,
        ),
        scheduler_tick=tick,
    )


if __name__ == "__main__":
    main()
