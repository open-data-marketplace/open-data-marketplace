"""Opt-in complete MySQL + real Qdrant path with deterministic query embeddings."""
# ruff: noqa: F811

import asyncio
import os
import re
from uuid import uuid4

import pytest
from qdrant_client import AsyncQdrantClient
from sqlalchemy import delete

from app.core.database.session import SessionLocal
from app.data_products.model import (
    DataProduct,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.glossaries.model import Glossary
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.retrieval.fakes import SyntheticEmbedding
from app.semantic_index.retrieval.repository import MarketplaceRepository
from app.semantic_index.retrieval.schemas import (
    Mode,
    RelatedEntitiesRequest,
    RetrievalContext,
    RetrievalRequest,
)
from app.semantic_index.retrieval.service import HybridRetrievalService
from app.semantic_index.retrieval.settings import RetrievalSettings
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.semantic_index.vector_store.factory import specification_from_embedding
from app.semantic_index.vector_store.identity import point_id
from app.semantic_index.vector_store.qdrant import QdrantVectorStore
from app.semantic_index.vector_store.settings import QdrantSettings
from tests.semantic_index.indexing.test_semantic_worker_mysql import World, world  # noqa: F401
from tests.semantic_index.retrieval.test_retrieval_mysql import (  # noqa: F401
    reader,
    records_for_world,
)

pytestmark = pytest.mark.skipif(
    not os.getenv("QDRANT_TEST_URL")
    or not os.getenv("QDRANT_TEST_PREFIX")
    or not os.getenv("DB_NAME", "").endswith("_test"),
    reason="explicit isolated PostgreSQL *_test and Qdrant test_ endpoint/prefix required",
)


def test_complete_retrieval_mysql_qdrant_contract(
    world: World, reader: int, monkeypatch
) -> None:
    async def scenario():
        prefix = os.environ["QDRANT_TEST_PREFIX"]
        assert re.fullmatch(r"test_[a-z0-9_]{1,20}", prefix)
        prefix += "_" + uuid4().hex[:8]
        settings = RetrievalSettings(timeout_seconds=15, stage_timeout_seconds=10)
        embedding = SyntheticEmbedding()
        spec = specification_from_embedding(embedding.info, prefix)
        adapter_settings = QdrantSettings(
            url=os.environ["QDRANT_TEST_URL"],
            collection_prefix=prefix,
            create_collections=True,
            grpc_port=int(os.getenv("QDRANT_TEST_GRPC_PORT", "6334")),
        )
        store = QdrantVectorStore(adapter_settings, spec)
        cleanup = AsyncQdrantClient(url=adapter_settings.url, check_compatibility=False)
        assert not await cleanup.collection_exists(spec.collection_name)
        created = False
        try:
            await store.ensure_collection(spec)
            created = True
            records = await records_for_world(world, embedding)
            # A stale external point is a candidate, never authoritative entity existence.
            first = records[0]
            stale_id = 2147483647
            stale = first.model_copy(
                update={
                    "entity_id": stale_id,
                    "point_id": point_id(
                        first.entity_type,
                        stale_id,
                        first.embedding_type,
                        first.model_id,
                        first.model_revision,
                        first.preprocessing_version,
                    ),
                }
            )
            await store.upsert((*records, stale))
            repository = MarketplaceRepository(SessionLocal, settings)
            service = HybridRetrievalService(settings, repository, embedding, store)
            context = RetrievalContext(
                principal_id=reader, authorized_domain_ids=frozenset({world.domain})
            )
            for mode in Mode:
                request = RetrievalRequest(query="Customer 360", search_mode=mode)
                response = await service.search(request, context)
                assert response.results and all(
                    item.entity_id != stale_id for item in response.results
                )
                if mode != Mode.VECTOR:
                    assert response.results[0].name == "Customer 360"
                if mode != Mode.KEYWORD:
                    product = next(
                        item
                        for item in response.results
                        if item.entity_type == Entity.DATA_PRODUCT
                    )
                    assert len(product.matched_embedding_types) == 2
                assert (
                    response.results == (await service.search(request, context)).results
                )
            related = await service.find_related(
                RelatedEntitiesRequest(
                    entity_type=Entity.USE_CASE,
                    entity_id=world.use_case,
                    target_entity_types=(Entity.BUSINESS_TERM,),
                ),
                context,
            )
            assert (
                related.returned_count == 1
                and related.results[0].name == "Policyholder"
            )
            expanded = await service.search(
                RetrievalRequest(query="Policyholder", search_mode=Mode.KEYWORD),
                context,
            )
            assert any(item.relationship_only for item in expanded.results)
            assert not (
                await service.search(
                    RetrievalRequest(query="Customer", domain_ids=(2147483647,)),
                    context,
                )
            ).results
            with SessionLocal() as db, db.begin():
                db.get_one(
                    DataProduct, world.product
                ).name = "Renamed authoritative product"
                db.get_one(Glossary, world.glossary).status = "private"
            current = await service.search(
                RetrievalRequest(query="Customer", search_mode=Mode.VECTOR), context
            )
            assert any(
                item.name == "Renamed authoritative product" for item in current.results
            )
            assert all(
                item.entity_type != Entity.BUSINESS_TERM for item in current.results
            )
            assert not (
                await service.search(
                    RetrievalRequest(query="Policyholder", search_mode=Mode.KEYWORD),
                    context,
                )
            ).results
            original = store.search

            async def unavailable(request):
                raise VectorStoreError(VectorErrorCode.UNAVAILABLE)

            monkeypatch.setattr(store, "search", unavailable)
            degraded = await service.search(
                RetrievalRequest(query="Customer Retention"), context
            )
            assert degraded.degraded and degraded.results
            monkeypatch.setattr(store, "search", original)
            with SessionLocal() as db, db.begin():
                db.execute(
                    delete(DataProductUseCase).where(
                        DataProductUseCase.data_product_id == world.product
                    )
                )
                db.execute(
                    delete(DataProductBusinessTerm).where(
                        DataProductBusinessTerm.data_product_id == world.product
                    )
                )
                db.execute(delete(DataProduct).where(DataProduct.id == world.product))
            deleted = await service.search(
                RetrievalRequest(query="Customer", search_mode=Mode.VECTOR), context
            )
            assert all(
                item.entity_type != Entity.DATA_PRODUCT for item in deleted.results
            )
        finally:
            await store.close()
            if created:
                await cleanup.delete_collection(spec.collection_name)
            await cleanup.close()

    asyncio.run(scenario())
