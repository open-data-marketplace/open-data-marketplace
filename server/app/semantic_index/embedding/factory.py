from typing import Annotated

from fastapi import Depends, Request

from app.semantic_index.model_runtime.manager import EmbeddingModelManager

from .azure_openai import AzureOpenAIEmbeddingBackend, azure_embedding_settings
from .contracts import EmbeddingBackend, EmbeddingService
from .errors import EmbeddingErrorCode, EmbeddingServiceError
from .qwen import Qwen3LocalEmbeddingBackend
from .service import LocalEmbeddingService
from .settings import EmbeddingServiceSettings


def _required(manager: EmbeddingModelManager | None) -> EmbeddingModelManager:
    # The local backend cannot run without its model manager.
    if manager is None:
        raise EmbeddingServiceError(EmbeddingErrorCode.CONFIGURATION)
    return manager


def create_embedding_service(
    settings: EmbeddingServiceSettings,
    model_manager: EmbeddingModelManager | None,
    *,
    backend: EmbeddingBackend | None = None,
) -> EmbeddingService:
    """The single composition point keeps callers independent of the chosen runtime."""
    selected = backend
    if selected is None:
        # EMBEDDING_SERVICE_BACKEND chooses between the local model and the hosted deployment.
        selected = (
            AzureOpenAIEmbeddingBackend(azure_embedding_settings())
            if settings.backend == "azure_openai"
            else Qwen3LocalEmbeddingBackend(_required(model_manager), settings)
        )
    return LocalEmbeddingService(selected, settings)


def get_embedding_service(request: Request) -> EmbeddingService:
    return request.app.state.embedding_service


EmbeddingServiceDependency = Annotated[EmbeddingService, Depends(get_embedding_service)]
