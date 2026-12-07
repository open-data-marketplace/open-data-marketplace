import asyncio

from pydantic import ValidationError

from app.semantic_index.embedding.contracts import EmbeddingService
from app.semantic_index.embedding.errors import (
    EmbeddingErrorCode,
    EmbeddingServiceError,
)
from app.semantic_index.embedding.schemas import EmbeddingServiceInfo
from app.semantic_index.embedding.vectors import validate_vector
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.vector_store.contracts import SemanticVectorStore
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.semantic_index.vector_store.schemas import VectorSearchRequest

from .errors import Code, RetrievalError
from .schemas import Candidate, RetrievalPlan, VectorEvidence


class VectorCandidateRetriever:
    def __init__(
        self, embedding: EmbeddingService | None, store: SemanticVectorStore | None
    ):
        self.embedding, self.store = embedding, store

    async def information(self) -> EmbeddingServiceInfo:
        """Check the pinned vector recipe without loading weights or issuing a query."""
        if self.embedding is None or self.store is None:
            raise RetrievalError(Code.CONFIGURATION)
        info = await self.embedding.get_info()
        store_info = await self.store.get_info()
        if (
            not info.model_revision
            or not info.normalize
            or (
                store_info.model_id,
                store_info.model_revision,
                store_info.dimensions,
                store_info.preprocessing_version,
                store_info.distance_metric,
            )
            != (
                info.model_id,
                info.model_revision,
                info.dimensions,
                info.preprocessing_version,
                "cosine",
            )
        ):
            raise RetrievalError(Code.CONFIGURATION)
        return info

    async def retrieve(
        self, query: str, plan: RetrievalPlan
    ) -> tuple[tuple[Candidate, ...], EmbeddingServiceInfo]:
        """Embed once and preserve independent bounded core/context rank lists."""
        if self.embedding is None or self.store is None:
            raise RetrievalError(Code.CONFIGURATION)
        try:
            info = await self.information()
            result = await self.embedding.embed_query(query)
            if (
                not info.model_revision
                or not info.normalize
                or (
                    result.model_id,
                    result.model_revision,
                    result.dimensions,
                    result.preprocessing_version,
                    result.normalized,
                )
                != (
                    info.model_id,
                    info.model_revision,
                    info.dimensions,
                    info.preprocessing_version,
                    True,
                )
            ):
                raise RetrievalError(Code.VECTOR)
            validate_vector(result.vector, info.dimensions)
            filters = plan.filters
            store = self.store

            async def search(kind: Kind) -> tuple[Candidate, ...]:
                response = await store.search(
                    VectorSearchRequest(
                        query_vector=result.vector,
                        limit=plan.vector_candidate_limit,
                        entity_types=filters.entity_types,
                        embedding_types=(kind,),
                        domain_ids=filters.domain_ids,
                        statuses=filters.statuses,
                        entity_ids=filters.entity_ids,
                        include_vector=False,
                    )
                )
                if (
                    (response.model_id, response.model_revision)
                    != (info.model_id, info.model_revision)
                    or response.count != len(response.hits)
                    or response.count > plan.vector_candidate_limit
                ):
                    raise RetrievalError(Code.VECTOR)
                candidates: list[Candidate] = []
                seen: set[tuple] = set()
                for rank, hit in enumerate(response.hits, 1):
                    if (
                        hit.model_id,
                        hit.model_revision,
                        hit.preprocessing_version,
                        hit.embedding_type,
                    ) != (
                        info.model_id,
                        info.model_revision,
                        info.preprocessing_version,
                        kind,
                    ):
                        raise RetrievalError(Code.VECTOR)
                    identity = hit.entity_type, hit.entity_id
                    if identity in seen:
                        continue
                    seen.add(identity)
                    candidates.append(
                        Candidate(
                            entity_type=hit.entity_type,
                            entity_id=hit.entity_id,
                            vector_matches=(
                                VectorEvidence(
                                    embedding_type=kind,
                                    rank=rank,
                                    score=hit.score,
                                    point_id=hit.point_id,
                                    content_hash=hit.content_hash,
                                ),
                            ),
                        )
                    )
                return tuple(candidates)

            async with asyncio.TaskGroup() as group:
                tasks = [
                    group.create_task(search(kind)) for kind in plan.embedding_types
                ]
            return tuple(
                candidate for task in tasks for candidate in task.result()
            ), info
        except ExceptionGroup as error:
            # TaskGroup cleanup is complete before exposing one safe stage failure.
            for cause in error.exceptions:
                if isinstance(cause, RetrievalError):
                    raise cause from error
                if isinstance(cause, VectorStoreError):
                    raise self.vector_error(cause) from error
            raise RetrievalError(Code.VECTOR) from error
        except VectorStoreError as error:
            raise self.vector_error(error) from error
        except EmbeddingServiceError as error:
            raise RetrievalError(
                Code.VECTOR,
                transient=error.code
                in {
                    EmbeddingErrorCode.CAPACITY,
                    EmbeddingErrorCode.BACKEND,
                    EmbeddingErrorCode.MODEL_NOT_READY,
                },
            ) from error
        except (ValidationError, ValueError) as error:
            raise RetrievalError(Code.VECTOR) from error

    @staticmethod
    def vector_error(error: VectorStoreError) -> RetrievalError:
        return RetrievalError(
            Code.CONFIGURATION
            if error.code
            in {
                VectorErrorCode.CONFIGURATION,
                VectorErrorCode.INCOMPATIBLE,
                VectorErrorCode.NOT_FOUND,
            }
            else Code.VECTOR,
            transient=error.code
            in {
                VectorErrorCode.TIMEOUT,
                VectorErrorCode.CONNECTION,
                VectorErrorCode.UNAVAILABLE,
            },
        )
