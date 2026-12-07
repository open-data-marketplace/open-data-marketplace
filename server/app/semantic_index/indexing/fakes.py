import math
from collections.abc import Sequence

from app.semantic_index.embedding.schemas import (
    EmbeddingBatchResult,
    EmbeddingRequestOptions,
    EmbeddingResult,
    EmbeddingServiceInfo,
)
from app.semantic_index.representations.text import digest
from app.semantic_index.vector_store.schemas import (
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

from .errors import IndexingCode, IndexingError
from .queue import now


class FakeEmbeddingService:
    """Explicit test/development provider, never selected by normal configuration."""

    def __init__(self, dimensions: int = 8, revision: str = "fake-v1"):
        self.info = EmbeddingServiceInfo(
            backend_id="fake",
            model_id="test/fake",
            model_revision=revision,
            dimensions=dimensions,
            max_input_tokens=32768,
            ready=True,
            preprocessing_recipe="fake-v1",
            normalize=True,
            max_batch_size=32,
            preprocessing_version="fake-v1",
            query_instruction_version="fake-v1",
        )
        self.calls: list[tuple[str, ...]] = []

    async def get_info(self) -> EmbeddingServiceInfo:
        return self.info

    async def is_ready(self) -> bool:
        return True

    async def embed_documents(
        self, texts: Sequence[str], *, options: EmbeddingRequestOptions | None = None
    ) -> EmbeddingBatchResult:
        self.calls.append(tuple(texts))
        output: list[EmbeddingResult] = []
        for text in texts:
            raw = tuple(
                (int(digest([text, i])[:8], 16) / 2**32) - 0.5
                for i in range(self.info.dimensions)
            )
            norm = math.hypot(*raw)
            output.append(
                EmbeddingResult(
                    vector=tuple(value / norm for value in raw),
                    token_count=max(1, len(text.split())),
                    truncated=False,
                    dimensions=self.info.dimensions,
                    normalized=True,
                    model_id=self.info.model_id,
                    model_revision=self.info.model_revision or "",
                    backend_id="fake",
                    preprocessing_version=self.info.preprocessing_version,
                )
            )
        return EmbeddingBatchResult(
            embeddings=tuple(output),
            count=len(output),
            model_id=self.info.model_id,
            model_revision=self.info.model_revision or "",
            backend_id="fake",
            preprocessing_version=self.info.preprocessing_version,
        )

    async def embed_query(
        self, text: str, *, options: EmbeddingRequestOptions | None = None
    ) -> EmbeddingResult:
        raise IndexingError(IndexingCode.CONFIGURATION)


class InMemoryVectorStore:
    def __init__(self, specification: VectorCollectionSpecification):
        self.spec = specification
        self.records: dict[str, VectorRecord] = {}
        self.deleted: list[str] = []
        self.upserts = 0
        self.closed = False

    async def ensure_collection(
        self, specification: VectorCollectionSpecification
    ) -> VectorCollectionInfo:
        if specification != self.spec:
            raise IndexingError(IndexingCode.MODEL)
        return VectorCollectionInfo(
            collection_name=self.spec.collection_name,
            dimensions=self.spec.dimensions,
            distance_metric=self.spec.distance_metric,
            points_count=len(self.records),
        )

    async def validate_collection(
        self, specification: VectorCollectionSpecification
    ) -> VectorCollectionValidationResult:
        return VectorCollectionValidationResult(
            valid=specification == self.spec,
            exists=True,
            collection_name=self.spec.collection_name,
        )

    async def is_ready(self) -> bool:
        return not self.closed

    async def get_info(self) -> VectorStoreInfo:
        return VectorStoreInfo(
            ready=not self.closed,
            collection_name=self.spec.collection_name,
            dimensions=self.spec.dimensions,
            distance_metric=self.spec.distance_metric,
            model_id=self.spec.model_id,
            model_revision=self.spec.model_revision,
            preprocessing_version=self.spec.preprocessing_version,
            transport="memory",
            checked_at=now(),
        )

    def _result(self, count: int | None) -> VectorWriteResult:
        return VectorWriteResult(
            requested=count,
            submitted=count,
            acknowledged=True,
            wait=True,
            operation_ids=(),
            statuses=("completed",),
        )

    async def upsert(self, records: Sequence[VectorRecord]) -> VectorWriteResult:
        from app.semantic_index.vector_store.payload import make_payload

        for record in records:
            make_payload(record, self.spec)
        self.records.update((record.point_id, record) for record in records)
        self.upserts += len(records)
        return self._result(len(records))

    async def delete_points(self, point_ids: Sequence[str]) -> VectorWriteResult:
        for point in point_ids:
            self.records.pop(point, None)
            self.deleted.append(point)
        return self._result(len(point_ids))

    async def delete_entity(
        self, request: DeleteEntityVectorsRequest
    ) -> VectorWriteResult:
        ids = [
            key
            for key, value in self.records.items()
            if value.entity_type == request.entity_type
            and value.entity_id == request.entity_id
            and (
                request.embedding_types is None
                or value.embedding_type in request.embedding_types
            )
            and (request.model_id is None or request.model_id == value.model_id)
            and (
                request.model_revision is None
                or request.model_revision == value.model_revision
            )
            and (
                request.preprocessing_version is None
                or request.preprocessing_version == value.preprocessing_version
            )
        ]
        return await self.delete_points(ids)

    async def get_points(
        self, point_ids: Sequence[str], *, include_vectors: bool = False
    ) -> tuple[VectorPoint, ...]:
        return tuple(
            VectorPoint(
                point_id=value.point_id,
                entity_type=value.entity_type,
                entity_id=value.entity_id,
                embedding_type=value.embedding_type,
                content_hash=value.content_hash,
                model_id=value.model_id,
                model_revision=value.model_revision,
                preprocessing_version=value.preprocessing_version,
                metadata=value.metadata,
                vector=value.vector if include_vectors else None,
            )
            for key in point_ids
            if (value := self.records.get(key)) is not None
        )

    async def search(self, request: VectorSearchRequest) -> VectorSearchResult:
        raise NotImplementedError("The worker fake is not a retrieval provider")

    async def scroll(self, request: VectorScrollRequest) -> VectorScrollResult:
        raise NotImplementedError("The worker fake is not an export provider")

    async def close(self) -> None:
        self.closed = True


class FakeVectorStores:
    prefix = "test_semantic"
    backend_id = "memory"

    def __init__(self) -> None:
        self.stores: dict[str, InMemoryVectorStore] = {}

    def get(self, specification: VectorCollectionSpecification) -> InMemoryVectorStore:
        name = specification.collection_name
        if name not in self.stores:
            self.stores[name] = InMemoryVectorStore(specification)
        return self.stores[name]

    async def close(self) -> None:
        for store in self.stores.values():
            await store.close()
