"""Own automatic indexing in the API without spawning another Python process."""

import asyncio
import logging

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.semantic_index import repository
from app.semantic_index.administration import presence
from app.semantic_index.embedding.contracts import EmbeddingService
from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.registration import register_hosted_model, register_model
from app.semantic_index.representations.builder import MarketplaceRepresentationBuilder
from app.semantic_index.vector_store.factory import (
    create_vector_store,
    specification_from_embedding,
)
from app.semantic_index.vector_store.settings import vector_store_settings

from .errors import IndexingCode, IndexingError
from .processor import SemanticIndexJobProcessor, validate_model
from .providers import ConfiguredVectorStores
from .resources import acquire_lease, offload
from .settings import WorkerSettings
from .worker import SemanticIndexWorker, health

logger = logging.getLogger(__name__)


class BackgroundSemanticIndexing:
    """Share the API's embedding runtime while retaining durable job ownership."""

    def __init__(
        self,
        sessions: sessionmaker[Session],
        engine: Engine,
        embedding: EmbeddingService,
        settings: WorkerSettings,
        *,
        manager: EmbeddingModelManager,
    ) -> None:
        self.sessions, self.engine, self.embedding, self.settings = (
            sessions,
            engine,
            embedding,
            settings,
        )
        self.manager = manager
        self.task: asyncio.Task[None] | None = None
        self.worker: SemanticIndexWorker | None = None
        self.stopped = asyncio.Event()
        self.wake = asyncio.Event()
        self.error: str | None = None

    def start(self) -> None:
        # Explicit deployment opt-outs remain authoritative.
        if (
            self.settings.indexing_enabled
            and self.settings.background_enabled
            and self.task is None
        ):
            self.task = asyncio.create_task(self._run())

    def request_run(self) -> None:
        # Administrator retries wake the same service rather than launching a competing child.
        self.start()
        self.wake.set()

    async def _prepare(self) -> None:
        # Share the administrator's lease so concurrent startups cannot race model selection.
        info = await self.embedding.get_info()
        if not info.model_revision:
            raise IndexingError(IndexingCode.NOT_CONFIGURED)
        configured = vector_store_settings()
        if configured is None:
            raise IndexingError(IndexingCode.NOT_CONFIGURED)
        lease = await offload(lambda: acquire_lease(self.engine, "model_setup", 0))
        try:

            def check_active() -> bool:
                with self.sessions() as db:
                    model = repository.get_active_model_configuration(db)
                    if model is not None:
                        # A deployment change still requires explicit administrator approval.
                        validate_model(model, info)
                        provider = (
                            info.backend_id
                            if info.backend_id == "azure_openai"
                            else self.manager.settings.runtime
                        )
                        if model.provider != provider:
                            raise IndexingError(IndexingCode.MODEL)
                    return model is not None

            registered = await offload(check_active)
            if info.backend_id != "azure_openai":
                artifact = await offload(
                    lambda: self.manager.validator.inspect(validate_runtime=False)
                )
                if not artifact.valid:
                    raise IndexingError(IndexingCode.CONFIGURATION)
            specification = specification_from_embedding(
                info, configured.collection_prefix
            )
            store = create_vector_store(
                configured.model_copy(update={"create_collections": True}), info
            )
            try:
                await store.ensure_collection(specification)
            finally:
                await store.close()
            if not registered:

                def register() -> None:
                    with self.sessions() as db, db.begin():
                        lease.require_owner()
                        if info.backend_id == "azure_openai":
                            register_hosted_model(db, info)
                        else:
                            register_model(db, self.manager.settings)

                await offload(register)
            logger.info("event=semantic_background_prepared")
        finally:
            await offload(lease.close)

    async def _serve(self) -> None:
        # Each attempt validates the configured model and collection before reserving any work.
        await self._prepare()
        configured = vector_store_settings()
        if configured is None:
            raise IndexingError(IndexingCode.NOT_CONFIGURED)
        stores = ConfiguredVectorStores(configured)
        try:
            await health(self.sessions, self.embedding, stores)
            if self.stopped.is_set():
                return
            worker_id = await offload(lambda: presence.reserve_start(self.sessions))
            if worker_id is None:
                # Another API or externally supervised worker already owns healthy service presence.
                return
            settings = self.settings.model_copy(update={"worker_id": worker_id})
            async with presence.worker_presence(self.sessions, worker_id):
                self.worker = SemanticIndexWorker(
                    settings,
                    self.sessions,
                    SemanticIndexJobProcessor(
                        self.sessions,
                        self.engine,
                        settings,
                        self.embedding,
                        stores,
                        MarketplaceRepresentationBuilder(settings),
                    ),
                )
                if self.stopped.is_set():
                    self.worker.stop()
                self.error = None
                await self.worker.run(
                    idle_interval_seconds=settings.background_interval_seconds
                )
        finally:
            self.worker = None
            await stores.close()

    async def _run(self) -> None:
        # A failed optional service must be observable and retryable without taking HTTP offline.
        logger.info("event=semantic_background_started")
        try:
            while not self.stopped.is_set():
                self.wake.clear()
                retry_interval: float | None = self.settings.background_interval_seconds
                try:
                    await self._serve()
                except Exception as error:
                    if (
                        isinstance(error, IndexingError)
                        and error.code == IndexingCode.NOT_CONFIGURED
                    ):
                        # Missing deployment settings do not become available through polling.
                        self.error = None
                        retry_interval = None
                    else:
                        logger.error(
                            "event=semantic_background_failed category=%s error_code=%s",
                            type(error).__name__,
                            error.code
                            if isinstance(error, IndexingError)
                            else "dependency",
                        )
                        self.error = "Automatic indexing failed. Check the active model, vector store and server logs; it will retry automatically."
                        # Configured dependencies may recover without operator intervention.
                        retry_interval = min(
                            30, self.settings.background_interval_seconds
                        )
                if not self.stopped.is_set():
                    try:
                        await asyncio.wait_for(self.wake.wait(), retry_interval)
                    except TimeoutError:
                        pass
        finally:
            logger.info("event=semantic_background_stopped")

    async def close(self) -> None:
        # Stop indexing before the API releases the shared embedding model and database resources.
        self.stopped.set()
        self.wake.set()
        if self.worker is not None:
            self.worker.stop()
        if self.task is not None:
            try:
                await asyncio.wait_for(
                    asyncio.shield(self.task),
                    self.settings.worker_shutdown_timeout_seconds + 5,
                )
            except TimeoutError:
                logger.warning("event=semantic_background_shutdown_timeout")
                self.task.cancel()
                await asyncio.gather(self.task, return_exceptions=True)
