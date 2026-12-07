"""Deterministic synthetic providers for tests/evaluation, never production fallbacks."""

import asyncio
import hashlib
import math
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from app.semantic_index.embedding.schemas import (
    EmbeddingRequestOptions,
    EmbeddingResult,
)
from app.semantic_index.indexing.fakes import FakeEmbeddingService, InMemoryVectorStore
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.vector_store.factory import specification_from_embedding
from app.semantic_index.vector_store.identity import point_id
from app.semantic_index.vector_store.schemas import (
    VectorRecord,
    VectorSearchHit,
    VectorSearchRequest,
    VectorSearchResult,
)

from .errors import Code
from .repository import Identity, Link
from .schemas import (
    AuthorizedRetrievalFilters,
    Candidate,
    KeywordEvidence,
    LoadedEntity,
    RetrievalContext,
)
from .settings import RetrievalSettings


class SyntheticEmbedding(FakeEmbeddingService):
    def __init__(self):
        super().__init__(dimensions=32)
        self.query_calls: list[str] = []

    async def embed_documents(
        self, texts: Sequence[str], *, options: EmbeddingRequestOptions | None = None
    ):
        batch = await super().embed_documents(texts, options=options)
        vectors = []
        for text, item in zip(texts, batch.embeddings, strict=True):
            raw = [0.0] * self.info.dimensions
            for token in re.findall(r"\w+", text.casefold()):
                index = int(hashlib.sha256(token.encode()).hexdigest()[:8], 16) % len(
                    raw
                )
                raw[index] += 1
            if not any(raw):
                raw[0] = 1
            norm = math.hypot(*raw)
            vectors.append(
                item.model_copy(update={"vector": tuple(value / norm for value in raw)})
            )
        return batch.model_copy(update={"embeddings": tuple(vectors)})

    async def embed_query(
        self, text: str, *, options: EmbeddingRequestOptions | None = None
    ) -> EmbeddingResult:
        self.query_calls.append(text)
        return (await self.embed_documents((text,), options=options)).embeddings[0]


class SyntheticVectorStore(InMemoryVectorStore):
    def __init__(self, specification):
        super().__init__(specification)
        self.searches: list[VectorSearchRequest] = []

    async def search(self, request: VectorSearchRequest) -> VectorSearchResult:
        self.searches.append(request)
        hits: list[VectorSearchHit] = []
        for item in self.records.values():
            if any(
                values is not None and value not in values
                for value, values in (
                    (item.entity_type, request.entity_types),
                    (item.embedding_type, request.embedding_types),
                    (item.entity_id, request.entity_ids),
                    (item.metadata.get("domain_id"), request.domain_ids),
                    (item.metadata.get("status"), request.statuses),
                )
            ):
                continue
            score = sum(
                left * right
                for left, right in zip(item.vector, request.query_vector, strict=True)
            )
            hits.append(
                VectorSearchHit(
                    **item.model_dump(
                        exclude={
                            "vector",
                            "dimensions",
                            "normalized",
                            "builder_id",
                            "builder_version",
                            "source_updated_at",
                            "indexed_at",
                        }
                    ),
                    score=score,
                )
            )
        hits.sort(
            key=lambda hit: (-hit.score, hit.entity_type, hit.entity_id, hit.point_id)
        )
        selected = tuple(hits[: request.limit])
        return VectorSearchResult(
            hits=selected,
            count=len(selected),
            collection_name=self.spec.collection_name,
            model_id=self.spec.model_id,
            model_revision=self.spec.model_revision,
            elapsed_ms=0,
        )


class SyntheticRepository:
    def finalize(self, identities, seeds, filters, context, limit, types=None):
        entities = self.load(identities, filters, context)
        links = self.relationships(
            tuple(seed for seed in seeds if seed in entities),
            filters,
            context,
            limit,
            types,
        )
        return entities, tuple(link for link in links if link.target in entities)

    def __init__(
        self,
        entities: Sequence[LoadedEntity],
        links: Sequence[Link] = (),
        *,
        hidden: frozenset[Identity] = frozenset(),
    ):
        self.entities = {(item.entity_type, item.entity_id): item for item in entities}
        self.links = tuple(links)
        self.hidden = hidden
        self.loads: list[tuple[Identity, ...]] = []

    def allowed(self, identity: Identity, filters: AuthorizedRetrievalFilters) -> bool:
        entity = self.entities.get(identity)
        return bool(
            entity
            and identity not in self.hidden
            and identity[0] in filters.entity_types
            and (
                filters.domain_ids is None
                or entity.domain
                and entity.domain.id in filters.domain_ids
            )
            and (filters.statuses is None or entity.status in filters.statuses)
            and (filters.entity_ids is None or identity[1] in filters.entity_ids)
        )

    def keyword(
        self,
        text: str,
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        limit: int,
    ) -> tuple[Candidate, ...]:
        found = []
        for identity, entity in self.entities.items():
            if not self.allowed(identity, filters):
                continue
            name = entity.name.casefold()
            query = text.casefold()
            synonyms = tuple(value.casefold() for value in entity.synonyms)
            content = name + " " + (entity.description or "").casefold()
            overlap = sum(token in content for token in query.split())
            if not overlap and query not in synonyms:
                continue
            match, strength = (
                ("exact_name", 1000)
                if name == query
                else ("exact_synonym", 900)
                if query in synonyms
                else ("prefix", 800)
                if name.startswith(query)
                else ("phrase", 700)
                if query in content
                else ("token_overlap", overlap)
            )
            found.append((-strength, name, identity, match))
        return tuple(
            Candidate(
                entity_type=identity[0],
                entity_id=identity[1],
                keyword_matches=(
                    KeywordEvidence(
                        rank=rank,
                        score=-strength,
                        match_type=match,
                        matched_fields=("name",)
                        if match == "exact_name"
                        else ("approved_text",),
                    ),
                ),
            )
            for rank, (strength, _, identity, match) in enumerate(
                sorted(found)[:limit], 1
            )
        )

    def load(
        self,
        identities: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
    ) -> dict[Identity, LoadedEntity]:
        self.loads.append(tuple(identities))
        return {
            identity: self.entities[identity]
            for identity in identities
            if self.allowed(identity, filters)
        }

    def relationships(
        self,
        seeds: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        limit: int,
        types: tuple[str, ...] | None = None,
    ) -> tuple[Link, ...]:
        ranks = {identity: rank for rank, identity in enumerate(seeds, 1)}
        return tuple(
            Link(
                link.target,
                link.evidence.model_copy(
                    update={
                        "seed_rank": ranks[
                            (
                                link.evidence.source_entity_type,
                                link.evidence.source_entity_id,
                            )
                        ],
                    }
                ),
            )
            for link in self.links
            if (link.evidence.source_entity_type, link.evidence.source_entity_id)
            in seeds
            and (link.evidence.source_entity_type, link.evidence.source_entity_id)
            not in self.hidden
            and self.allowed(link.target, filters)
            and (types is None or link.evidence.relationship_type in types)
        )[:limit]

    def ready(self) -> bool:
        return True

    async def call[T](self, function: Callable[[], T], code: Code) -> T:
        await asyncio.sleep(0)
        return function()


async def synthetic_service(
    entities: Sequence[LoadedEntity],
    links: Sequence[Link] = (),
    *,
    hidden: frozenset[Identity] = frozenset(),
    settings: RetrievalSettings | None = None,
):
    from .service import HybridRetrievalService

    embedding = SyntheticEmbedding()
    store = SyntheticVectorStore(
        specification_from_embedding(embedding.info, "test_retrieval")
    )
    for entity in entities:
        for kind in Kind:
            text = entity.name + " " + (entity.description or "")
            encoded = await embedding.embed_query(text)
            await store.upsert(
                (
                    VectorRecord(
                        point_id=point_id(
                            entity.entity_type,
                            entity.entity_id,
                            kind,
                            encoded.model_id,
                            encoded.model_revision,
                            encoded.preprocessing_version,
                        ),
                        entity_type=entity.entity_type,
                        entity_id=entity.entity_id,
                        embedding_type=kind,
                        model_id=encoded.model_id,
                        model_revision=encoded.model_revision,
                        dimensions=encoded.dimensions,
                        preprocessing_version=encoded.preprocessing_version,
                        builder_id="synthetic",
                        builder_version="v1",
                        content_hash=hashlib.sha256(text.encode()).hexdigest(),
                        source_updated_at=datetime.now(UTC),
                        indexed_at=datetime.now(UTC),
                        metadata={
                            "domain_id": entity.domain.id if entity.domain else None,
                            "status": entity.status,
                        },
                        vector=encoded.vector,
                    ),
                )
            )
    embedding.query_calls.clear()
    return HybridRetrievalService(
        settings or RetrievalSettings(),
        SyntheticRepository(entities, links, hidden=hidden),
        embedding,
        store,
    )
