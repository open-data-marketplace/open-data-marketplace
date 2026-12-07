import asyncio
import logging
import signal
from collections.abc import Callable
from typing import Protocol

from sqlalchemy.exc import DBAPIError

from app.semantic_index import repository
from app.semantic_index.embedding.contracts import EmbeddingService

from .errors import IndexingCode, IndexingError
from .metrics import IndexingMetrics, NoopMetrics
from .processor import SessionFactory, transient_database_error, validate_model
from .providers import VectorStores, active_spec
from .queue import recover
from .resources import offload
from .settings import WorkerSettings

logger = logging.getLogger(__name__)


class JobProcessor(Protocol):
    async def process(self, job_id: int) -> None: ...


async def health(
    sessions: SessionFactory, embedding: EmbeddingService, stores: VectorStores
) -> None:
    info = await embedding.get_info()

    def model_check() -> None:
        with sessions() as db, db.begin():
            validate_model(repository.get_active_model_configuration(db), info)

    await offload(model_check)
    if not await stores.get(active_spec(info, stores)).is_ready():
        raise IndexingError(IndexingCode.WRITE)


class SemanticIndexWorker:
    def __init__(
        self,
        settings: WorkerSettings,
        sessions: SessionFactory,
        processor: JobProcessor,
        *,
        metrics: IndexingMetrics | None = None,
    ):
        self.settings, self.sessions, self.processor = settings, sessions, processor
        self.stopped = asyncio.Event()
        self.metrics = metrics if metrics is not None else NoopMetrics()

    def stop(self) -> None:
        self.stopped.set()
        logger.info(
            "event=semantic_shutdown_requested worker_id=%s", self.settings.worker_id
        )

    def _claim(self) -> list[int]:
        with self.sessions() as db, db.begin():
            # Avoid next-key locks while competing workers update the queue index.
            db.connection(execution_options={"isolation_level": "READ COMMITTED"})
            jobs = repository.claim_next_jobs(
                db,
                claimed_by=self.settings.worker_id,
                batch_size=self.settings.worker_batch_size,
            )
            return [job.id for job in jobs]

    def _recover(self) -> int:
        with self.sessions() as db, db.begin():
            db.connection(execution_options={"isolation_level": "READ COMMITTED"})
            return recover(db, self.settings)

    async def tick(self) -> bool:
        if self.stopped.is_set():
            return False
        ids = await offload(self._claim)
        self.metrics.record("claimed", len(ids))
        logger.info(
            "event=semantic_claimed worker_id=%s count=%s",
            self.settings.worker_id,
            len(ids),
        )
        if not ids:
            return False
        semaphore = asyncio.Semaphore(self.settings.worker_concurrency)

        async def execute(identifier: int) -> None:
            async with semaphore:
                if not self.stopped.is_set():
                    try:
                        await self.processor.process(identifier)
                    except Exception:
                        # A resource-release fault must not abandon the rest of a batch.
                        logger.error(
                            "event=semantic_processor_failed worker_id=%s job_id=%s",
                            self.settings.worker_id,
                            identifier,
                        )

        batch = asyncio.gather(*(execute(identifier) for identifier in ids))
        shutdown = asyncio.create_task(self.stopped.wait())
        try:
            done, _ = await asyncio.wait(
                {batch, shutdown}, return_when=asyncio.FIRST_COMPLETED
            )
            if batch in done:
                await batch
            else:
                try:
                    async with asyncio.timeout(
                        self.settings.worker_shutdown_timeout_seconds
                    ):
                        await asyncio.shield(batch)
                except TimeoutError:
                    batch.cancel()
                    await asyncio.gather(batch, return_exceptions=True)
                    logger.warning(
                        "event=semantic_shutdown_interrupted worker_id=%s",
                        self.settings.worker_id,
                    )
        finally:
            shutdown.cancel()
            await asyncio.gather(shutdown, return_exceptions=True)
            if not batch.done():
                batch.cancel()
                await asyncio.gather(batch, return_exceptions=True)
        return True

    async def run(
        self, *, once: bool = False, idle_interval_seconds: float | None = None
    ) -> None:
        if not self.settings.indexing_enabled:
            raise IndexingError(IndexingCode.CONFIGURATION)
        logger.info(
            "event=semantic_worker_started worker_id=%s", self.settings.worker_id
        )
        last_recovery = 0.0
        try:
            while not self.stopped.is_set():
                clock = asyncio.get_running_loop().time()
                try:
                    if clock - last_recovery >= min(
                        60, self.settings.worker_claim_timeout_seconds / 2
                    ):
                        count = await offload(self._recover)
                        self.metrics.record("recovered", count)
                        last_recovery = clock
                    processed = await self.tick()
                except DBAPIError as error:
                    if once or not transient_database_error(error):
                        raise
                    logger.warning(
                        "event=semantic_queue_retry worker_id=%s",
                        self.settings.worker_id,
                    )
                    processed = False
                if once:
                    return
                if not processed:
                    # The API's hourly service drains due batches, then sleeps without delaying shutdown.
                    try:
                        await asyncio.wait_for(
                            self.stopped.wait(),
                            self.settings.worker_poll_interval_seconds
                            if idle_interval_seconds is None
                            else idle_interval_seconds,
                        )
                    except TimeoutError:
                        pass
        finally:
            logger.info(
                "event=semantic_worker_stopped worker_id=%s", self.settings.worker_id
            )


def install_signals(worker: SemanticIndexWorker) -> Callable[[], None]:
    loop = asyncio.get_running_loop()
    signals = (signal.SIGTERM, signal.SIGINT)
    previous = {sig: signal.getsignal(sig) for sig in signals}
    for sig in signals:
        loop.add_signal_handler(sig, worker.stop)

    def restore() -> None:
        for sig in signals:
            loop.remove_signal_handler(sig)
            signal.signal(sig, previous[sig])

    return restore


def main() -> int:
    import sys

    from .cli import main as cli

    return cli(["worker", *sys.argv[1:]])


if __name__ == "__main__":
    raise SystemExit(main())
