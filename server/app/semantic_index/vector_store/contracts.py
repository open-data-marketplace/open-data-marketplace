from collections.abc import Awaitable, Sequence
from typing import Protocol

from .schemas import (
    DeleteEntityVectorsRequest,
    VectorCollectionInfo,
    VectorCollectionSpecification,
    VectorCollectionValidationResult,
    VectorPoint,
    VectorRecord,
    VectorScrollRequest,
    VectorScrollResult,
    VectorSearchRequest,
    VectorSearchResult,
    VectorStoreInfo,
    VectorWriteResult,
)


class SemanticVectorStore(Protocol):
    def ensure_collection(
        self, specification: VectorCollectionSpecification
    ) -> Awaitable[VectorCollectionInfo]: ...
    def validate_collection(
        self, specification: VectorCollectionSpecification
    ) -> Awaitable[VectorCollectionValidationResult]: ...
    def upsert(
        self, records: Sequence[VectorRecord]
    ) -> Awaitable[VectorWriteResult]: ...
    def search(self, request: VectorSearchRequest) -> Awaitable[VectorSearchResult]: ...
    def delete_entity(
        self, request: DeleteEntityVectorsRequest
    ) -> Awaitable[VectorWriteResult]: ...
    def delete_points(
        self, point_ids: Sequence[str]
    ) -> Awaitable[VectorWriteResult]: ...
    def get_points(
        self, point_ids: Sequence[str], *, include_vectors: bool = False
    ) -> Awaitable[tuple[VectorPoint, ...]]: ...
    def scroll(self, request: VectorScrollRequest) -> Awaitable[VectorScrollResult]: ...
    def get_info(self) -> Awaitable[VectorStoreInfo]: ...
    def is_ready(self) -> Awaitable[bool]: ...
    def close(self) -> Awaitable[None]: ...
