import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from anyio import create_task_group
from fastapi import FastAPI

from app.semantic_index.embedding.factory import create_embedding_service
from app.semantic_index.embedding.settings import embedding_service_settings
from app.semantic_index.vector_store.factory import create_vector_store
from app.semantic_index.vector_store.settings import vector_store_settings

from .exceptions import ModelError
from .manager import EmbeddingModelManager
from .settings import embedding_model_settings

logger = logging.getLogger(__name__)


async def _acquire_in_background(manager: EmbeddingModelManager) -> None:
    """Keep the API usable on acquisition failure; the manager retains diagnostics."""
    try:
        await manager.ensure_model_available()
    except ModelError as error:
        logger.error("event=model_startup_download_failed error_code=%s", error.code)


def model_lifespan(
    existing_lifespan: Callable[[FastAPI], AbstractAsyncContextManager[object]],
    manager_factory: Callable[[], EmbeddingModelManager] | None = None,
) -> Callable[[FastAPI], AbstractAsyncContextManager[None]]:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Acquire in the background, or strictly load before serving in eager mode."""
        manager = (
            manager_factory()
            if manager_factory is not None
            else EmbeddingModelManager(embedding_model_settings())
        )
        app.state.embedding_model_manager = manager
        service_settings = embedding_service_settings()
        app.state.embedding_service = create_embedding_service(
            service_settings, manager
        )
        app.state.semantic_vector_store = None
        try:
            settings = vector_store_settings()
            if settings is not None:
                info = await app.state.embedding_service.get_info()
                # A vector endpoint without an embedding revision cannot identify a collection yet.
                if info.model_revision:
                    app.state.semantic_vector_store = create_vector_store(
                        settings, info
                    )
            async with existing_lifespan(app):
                if service_settings.backend != "qwen3_local":
                    # A hosted provider has no local model to download or load.
                    yield
                elif manager.settings.load_on_startup:
                    await manager.load()
                    yield
                else:
                    async with create_task_group() as tasks:
                        if (
                            manager.settings.download_on_startup
                            and manager.settings.download_enabled
                            and not manager.settings.local_files_only
                        ):
                            tasks.start_soon(_acquire_in_background, manager)
                        yield
        finally:
            # Join acquisition before releasing runtime resources; do not abandon
            # a worker thread that may still publish an artifact.
            try:
                if app.state.semantic_vector_store is not None:
                    await app.state.semantic_vector_store.close()
            finally:
                await manager.unload()

    return lifespan
