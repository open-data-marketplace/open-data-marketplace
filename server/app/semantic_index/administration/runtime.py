"""Explicitly supervise local starts while preserving the existing standalone worker."""

import asyncio
import logging
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

from fastapi import HTTPException
from sqlalchemy.orm import Session, sessionmaker

from app.authorization.policy import require_admin
from app.semantic_index.embedding.contracts import EmbeddingService
from app.semantic_index.indexing.background import BackgroundSemanticIndexing
from app.semantic_index.indexing.resources import offload
from app.semantic_index.indexing.settings import WorkerSettings
from app.semantic_index.model_runtime.exceptions import ModelError
from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.vector_store.contracts import SemanticVectorStore
from app.users.model import User

from . import presence
from .schemas import SemanticServicesStatus, SemanticServiceStatus
from .statistics import read_status

logger = logging.getLogger(__name__)


class SemanticServiceController:
    # One controller owns only starts requested through this API process's settings UI.
    def __init__(
        self,
        sessions: sessionmaker[Session],
        manager: EmbeddingModelManager,
        embedding: EmbeddingService,
        vectors: SemanticVectorStore | None,
        settings: WorkerSettings,
        *,
        background: BackgroundSemanticIndexing | None = None,
    ):
        self.sessions, self.manager, self.embedding, self.vectors, self.settings = (
            sessions,
            manager,
            embedding,
            vectors,
            settings,
        )
        self.embedding_task: asyncio.Task[None] | None = None
        self.embedding_error: str | None = None
        self.worker_error: str | None = None
        self.processes: dict[str, asyncio.subprocess.Process] = {}
        self.watchers: set[asyncio.Task[None]] = set()
        self.start_lock = asyncio.Lock()
        self.background = background

    async def status(self, actor: User) -> SemanticServicesStatus:
        # Authentication and admin authority apply to operational information as well as starts.
        require_admin(actor)

        def snapshot():
            # Release SQL resources before asking external services about readiness.
            with self.sessions() as db:
                return read_status(db)

        database = await offload(snapshot)
        info = await self.embedding.get_info()
        compatible = database.model_id is None or (
            database.model_id == info.model_id
            and database.revision == info.model_revision
            and database.dimensions == info.dimensions
        )
        # Configuration and downloaded artifacts are independent of any process's model allocation.
        hosted = info.backend_id == "azure_openai"
        artifact = (
            await offload(
                lambda: self.manager.validator.inspect(validate_runtime=False)
            )
            if info.model_revision and not hosted
            else None
        )
        # A hosted provider has no local files; its readiness comes from its configuration.
        configured = info.ready if hosted else artifact is not None and artifact.valid
        loaded_in_api = self.manager.is_loaded()
        starting = self.embedding_task is not None and not self.embedding_task.done()
        detail = "Qwen is configured and its model files are available locally. Each Python process loads its own instance."
        if hosted:
            detail = "Azure OpenAI embeddings run in the cloud. No local model needs to be loaded."
        elif not info.model_revision:
            detail = "No pinned Qwen model revision is configured. Configure the embedding model and download its files."
        elif not configured:
            detail = "Qwen is configured, but its local model files are missing, incomplete or do not match the configuration."
        elif self.embedding_error:
            detail += " The last attempt to load the model in this API process failed."
        embedding = SemanticServiceStatus(
            state="configured"
            if configured
            else "not_configured"
            if not info.model_revision
            else "unavailable",
            live=configured,
            can_start=configured
            and not hosted
            and not loaded_in_api
            and not starting
            and compatible,
            detail=detail,
        )
        # A bounded vector check must not turn the settings page into an unbounded health request.
        vectors_ready = False
        if self.vectors is not None:
            try:
                async with asyncio.timeout(3):
                    vectors_ready = await self.vectors.is_ready()
            except Exception as error:
                logger.warning(
                    "event=semantic_admin_vector_unavailable category=%s",
                    type(error).__name__,
                )
        configuration_detail = None
        if not self.settings.indexing_enabled:
            configuration_detail = "Indexing is disabled in server configuration. Set SEMANTIC_INDEXING_ENABLED=true to enable it."
        elif not info.model_revision:
            configuration_detail = (
                "Configure an embedding model revision before starting indexing."
            )
        elif self.vectors is None:
            configuration_detail = "Configure Qdrant before starting indexing."
        can_index = (
            configuration_detail is None
            and database.model_id is not None
            and compatible
            and vectors_ready
        )
        indexing_live = database.workers > 0
        # A fresh worker heartbeat reports process liveness independently of API model loading or Qdrant health.
        indexing_detail = "Indexing workers are live and available to process queued catalogue changes."
        if not indexing_live:
            indexing_detail = (
                (self.background.error if self.background is not None else None)
                or self.worker_error
                or "The indexing worker is stopped."
            )
            if database.starting:
                indexing_detail = (
                    "Starting the indexing worker and checking its dependencies."
                )
        if configuration_detail is not None and not indexing_live:
            indexing_detail = configuration_detail
        elif database.model_id is None:
            indexing_detail = "Select and provision an active semantic model before starting indexing."
        elif not compatible:
            indexing_detail = (
                "The deployed embedding model must match the active semantic model."
            )
        elif not vectors_ready:
            indexing_detail = (
                "The configured vector store or its collection is unavailable."
            )
        indexing = SemanticServiceStatus(
            state="running"
            if indexing_live
            else "not_configured"
            if configuration_detail is not None
            else "starting"
            if database.starting
            else "failed"
            if self.worker_error or (self.background and self.background.error)
            else "unavailable"
            if not can_index
            else "stopped",
            live=indexing_live,
            can_start=can_index and not indexing_live and not database.starting,
            detail=indexing_detail,
        )
        return SemanticServicesStatus(
            checked_at=datetime.now(UTC),
            embedding=embedding,
            embedding_backend="azure_openai" if hosted else "qwen3_local",
            embedding_loaded_in_api=loaded_in_api,
            indexing=indexing,
            statistics=database.statistics,
            active_model=database.model_id,
            model_revision=database.revision,
            active_workers=database.workers,
            last_heartbeat_at=database.last_heartbeat,
            vector_store_ready=vectors_ready,
        )

    async def start_embedding(self, actor: User) -> None:
        # Scheduling makes model loading observable without holding a long HTTP request open.
        require_admin(actor)
        async with self.start_lock:
            current = await self.status(actor)
            if self.manager.is_ready() or (
                self.embedding_task is not None and not self.embedding_task.done()
            ):
                return
            if not current.embedding.can_start:
                raise HTTPException(status_code=409, detail=current.embedding.detail)
            self.embedding_error = None

            async def load() -> None:
                # Existing model policy still controls local artifacts and optional downloads.
                try:
                    await self.manager.load()
                except ModelError as error:
                    self.embedding_error = str(error)
                except Exception as error:
                    logger.error(
                        "event=semantic_admin_embedding_failed category=%s",
                        type(error).__name__,
                    )
                    self.embedding_error = "Embedding startup failed. Check the server configuration and model artifact."

            self.embedding_task = asyncio.create_task(load())

    async def start_indexing(self, actor: User) -> None:
        # Only the fixed existing worker command can be started; clients supply no shell or arguments.
        require_admin(actor)
        async with self.start_lock:
            current = await self.status(actor)
            if current.indexing.live or current.indexing.state == "starting":
                return
            if not current.indexing.can_start:
                raise HTTPException(status_code=409, detail=current.indexing.detail)
            if self.background is not None and self.settings.background_enabled:
                self.background.request_run()
                return
            worker_id = await offload(lambda: presence.reserve_start(self.sessions))
            if worker_id is None:
                return
            self.worker_error = None
            try:
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "app.semantic_index.indexing.worker",
                    cwd=Path(__file__).resolve().parents[3],
                    env={**os.environ, "SEMANTIC_WORKER_ID": worker_id},
                )
            except OSError:
                await offload(
                    lambda: presence.publish(self.sessions, worker_id, "failed")
                )
                raise HTTPException(
                    status_code=503, detail="The indexing worker could not be started."
                ) from None
            self.processes[worker_id] = process
            task = asyncio.create_task(self._watch_worker(worker_id, process))
            self.watchers.add(task)
            task.add_done_callback(self.watchers.discard)

    async def _watch_worker(
        self, worker_id: str, process: asyncio.subprocess.Process
    ) -> None:
        # Refresh launch reservations only until the child publishes its first healthy heartbeat.
        waiter = asyncio.create_task(process.wait())
        started = monotonic()
        try:
            while not waiter.done():
                try:
                    await asyncio.wait_for(
                        asyncio.shield(waiter), presence.HEARTBEAT_SECONDS
                    )
                except TimeoutError:
                    pending = await offload(
                        lambda: presence.refresh_start(self.sessions, worker_id)
                    )
                    if not pending:
                        await waiter
                    elif monotonic() - started >= 120:
                        self.worker_error = "Indexing startup timed out. Check the model artifact and server logs."
                        await self._stop_worker(process)
            code = await waiter
            if code != 0:
                self.worker_error = "The indexing worker stopped unexpectedly. Check the model artifact, vector store and server logs."
            await offload(
                lambda: presence.publish(
                    self.sessions, worker_id, "failed" if code else "stopped"
                )
            )
        except Exception as error:
            logger.error(
                "event=semantic_admin_worker_supervision_failed category=%s",
                type(error).__name__,
            )
            self.worker_error = (
                "Worker supervision failed. Check server logs before retrying."
            )
            await self._stop_worker(process)
        finally:
            self.processes.pop(worker_id, None)
            if not waiter.done():
                await waiter

    async def _stop_worker(self, process: asyncio.subprocess.Process) -> None:
        # Allow the worker's existing graceful shutdown before applying a bounded forced stop.
        if process.returncode is not None:
            return
        try:
            process.terminate()
            await asyncio.wait_for(
                process.wait(), self.settings.worker_shutdown_timeout_seconds + 5
            )
        except TimeoutError:
            process.kill()
            await process.wait()
        except ProcessLookupError:
            await process.wait()

    async def close(self) -> None:
        # Shutdown affects only this controller's children, never externally supervised workers.
        if self.background is not None:
            await self.background.close()
        if self.embedding_task is not None:
            await self.embedding_task
        await asyncio.gather(
            *(self._stop_worker(process) for process in tuple(self.processes.values()))
        )
        await asyncio.gather(*tuple(self.watchers), return_exceptions=True)
