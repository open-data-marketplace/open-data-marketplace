from collections.abc import Sequence
from contextlib import AbstractContextManager
from typing import Protocol

from .schemas import (
    BackendCapabilities,
    BackendEmbedding,
    EmbeddingBatchResult,
    EmbeddingRequestOptions,
    EmbeddingResult,
    EmbeddingServiceInfo,
    ResolvedEmbeddingOptions,
)


class EmbeddingService(Protocol):
    async def embed_documents(
        self,
        texts: Sequence[str],
        *,
        options: EmbeddingRequestOptions | None = None,
    ) -> EmbeddingBatchResult: ...
    async def embed_query(
        self,
        text: str,
        *,
        options: EmbeddingRequestOptions | None = None,
    ) -> EmbeddingResult: ...
    async def get_info(self) -> EmbeddingServiceInfo: ...
    async def is_ready(self) -> bool: ...


class EmbeddingSession(Protocol):
    """A worker-thread lease keeps identity stable across all internal batches."""

    @property
    def capabilities(self) -> BackendCapabilities: ...
    def encode_documents(
        self,
        texts: Sequence[str],
        options: ResolvedEmbeddingOptions,
    ) -> tuple[BackendEmbedding, ...]: ...
    def encode_query(
        self,
        text: str,
        options: ResolvedEmbeddingOptions,
    ) -> BackendEmbedding: ...


class EmbeddingBackend(Protocol):
    def get_capabilities(self) -> BackendCapabilities: ...
    def session(self) -> AbstractContextManager[EmbeddingSession]: ...
