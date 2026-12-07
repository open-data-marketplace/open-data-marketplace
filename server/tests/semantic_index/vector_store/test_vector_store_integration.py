"""Explicitly enabled tests against a real, separately managed Qdrant service."""

import asyncio
import os
import re
from uuid import uuid4

import pytest
from qdrant_client import AsyncQdrantClient, models

from app.semantic_index.model import SemanticEmbeddingType, SemanticEntityType
from app.semantic_index.vector_store import cli
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.semantic_index.vector_store.qdrant import QdrantVectorStore
from app.semantic_index.vector_store.schemas import (
    DeleteEntityVectorsRequest,
    EntityReference,
    VectorScrollRequest,
    VectorSearchRequest,
)
from app.semantic_index.vector_store.settings import QdrantSettings
from tests.semantic_index.vector_store.test_vector_store import record, specification

pytestmark = pytest.mark.skipif(
    not os.getenv("QDRANT_TEST_URL") or not os.getenv("QDRANT_TEST_PREFIX"),
    reason="explicit isolated Qdrant endpoint and test_ prefix required",
)


@pytest.mark.parametrize("grpc", [False, True])
def test_real_qdrant_contract_and_similarity(grpc: bool) -> None:
    async def scenario() -> None:
        prefix = os.environ["QDRANT_TEST_PREFIX"]
        assert re.fullmatch(r"test_[a-z0-9_]{1,20}", prefix), (
            "test-only prefix required"
        )
        prefix = f"{prefix}_{uuid4().hex[:8]}"
        spec = specification(prefix)
        settings = QdrantSettings(
            url=os.environ["QDRANT_TEST_URL"],
            collection_prefix=prefix,
            prefer_grpc=grpc,
            grpc_port=int(os.getenv("QDRANT_TEST_GRPC_PORT", "6334")),
            create_collections=True,
            max_upsert_batch_size=2,
        )
        store = QdrantVectorStore(settings, spec)
        cleanup = AsyncQdrantClient(url=settings.url, check_compatibility=False)
        # Never delete/adopt a pre-existing collection, even with a test-like name.
        assert not await cleanup.collection_exists(spec.collection_name)
        try:
            assert not await store.is_ready()
            peer = QdrantVectorStore(settings, spec)
            try:
                outcomes = await asyncio.gather(
                    store.ensure_collection(spec),
                    peer.ensure_collection(spec),
                    return_exceptions=True,
                )
                for outcome in outcomes:
                    if isinstance(outcome, BaseException):
                        raise outcome
            finally:
                await peer.close()
            assert (await store.validate_collection(spec)).valid
            assert await store.is_ready()
            info = await cleanup.get_collection(spec.collection_name)
            assert info.config.metadata == {"marketplace": spec.model_dump(mode="json")}
            assert info.config.params.vectors == models.VectorParams(
                size=3, distance=models.Distance.COSINE
            )
            items = [
                record(spec, 1, vector=(1.0, 0.0, 0.0)),
                record(
                    spec,
                    1,
                    embedding_type=SemanticEmbeddingType.CONTEXT,
                    vector=(0.8, 0.6, 0.0),
                ),
                record(
                    spec,
                    2,
                    entity_type=SemanticEntityType.BUSINESS_TERM,
                    vector=(0.0, 1.0, 0.0),
                ),
                record(
                    spec,
                    3,
                    entity_type=SemanticEntityType.USE_CASE,
                    vector=(0.0, 0.0, 1.0),
                ),
            ]
            assert (await store.upsert(items)).acknowledged
            await store.upsert(list(reversed(items)))
            assert (
                await cleanup.get_collection(spec.collection_name)
            ).points_count == 4
            changed = items[0].model_copy(update={"content_hash": "b" * 64})
            await store.upsert([changed])
            assert (await store.get_points([changed.point_id]))[
                0
            ].content_hash == "b" * 64
            result = await store.search(
                VectorSearchRequest(query_vector=(1.0, 0.0, 0.0))
            )
            assert result.count == 4 and result.hits[0].point_id == items[0].point_id
            scores = [hit.score for hit in result.hits]
            assert scores == sorted(scores, reverse=True)
            assert result.hits[0].embedding_type == SemanticEmbeddingType.CORE
            assert result.hits[1].embedding_type == SemanticEmbeddingType.CONTEXT
            for filters, count in (
                ({"entity_types": ("business_term",)}, 1),
                ({"embedding_types": ("context",)}, 1),
                ({"domain_ids": (1,), "statuses": ("published",)}, 4),
                ({"classifications": ("internal",)}, 4),
                ({"domain_ids": (99,)}, 0),
                (
                    {
                        "exclude_entity_ids": (
                            EntityReference(
                                entity_type=SemanticEntityType.DATA_PRODUCT, entity_id=1
                            ),
                        )
                    },
                    2,
                ),
            ):
                request = VectorSearchRequest.model_validate(
                    {"query_vector": (1.0, 0.0, 0.0), **filters}
                )
                filtered = await store.search(request)
                assert filtered.count == count
                if "entity_types" in filters:
                    assert filtered.hits[0].point_id != items[0].point_id
            retrieved = await store.get_points([item.point_id for item in items])
            assert len(retrieved) == 4 and all(
                point.vector is None for point in retrieved
            )
            assert (await store.get_points([items[0].point_id], include_vectors=True))[
                0
            ].vector == items[0].vector
            ids: list[str] = []
            cursor = None
            while True:
                page = await store.scroll(VectorScrollRequest(limit=1, cursor=cursor))
                ids.extend(point.point_id for point in page.points)
                assert all(point.vector is None for point in page.points)
                cursor = page.cursor
                if cursor is None:
                    break
            assert len(ids) == 4 and len(set(ids)) == 4
            assert (
                len(
                    (
                        await store.scroll(VectorScrollRequest(statuses=("published",)))
                    ).points
                )
                == 4
            )
            await store.delete_entity(
                DeleteEntityVectorsRequest(
                    entity_type=SemanticEntityType.DATA_PRODUCT,
                    entity_id=1,
                    embedding_types=(SemanticEmbeddingType.CONTEXT,),
                    model_revision=spec.model_revision,
                )
            )
            assert not await store.get_points([items[1].point_id])
            assert await store.get_points([items[0].point_id])
            await store.delete_entity(
                DeleteEntityVectorsRequest(
                    entity_type=SemanticEntityType.DATA_PRODUCT, entity_id=1
                )
            )
            await store.delete_entity(
                DeleteEntityVectorsRequest(
                    entity_type=SemanticEntityType.DATA_PRODUCT, entity_id=1
                )
            )
            assert not await store.get_points([items[0].point_id])
            assert (
                await store.search(VectorSearchRequest(query_vector=(1.0, 0.0, 0.0)))
            ).count == 2
            await store.delete_points([items[2].point_id])
            await store.delete_points([items[2].point_id])
            assert not await store.get_points([items[2].point_id])
            with pytest.raises(VectorStoreError) as caught:
                await store.ensure_collection(spec.model_copy(update={"dimensions": 4}))
            assert caught.value.code == VectorErrorCode.INCOMPATIBLE
            # A same-named externally changed collection must fail closed too.
            await cleanup.update_collection(
                spec.collection_name, metadata={"marketplace": {"schema": "wrong"}}
            )
            assert not (await store.validate_collection(spec)).valid
            assert not await store.is_ready()
        finally:
            await store.close()
            assert re.fullmatch(
                re.escape(prefix) + r"_[a-z0-9_]{1,100}", spec.collection_name
            )
            await cleanup.delete_collection(spec.collection_name)
            await cleanup.close()

    asyncio.run(scenario())


def test_real_cli_read_only_and_explicit_provisioning(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    prefix = os.environ["QDRANT_TEST_PREFIX"]
    assert re.fullmatch(r"test_[a-z0-9_]{1,20}", prefix)
    prefix = f"{prefix}_{uuid4().hex[:8]}"
    monkeypatch.setenv("QDRANT_URL", os.environ["QDRANT_TEST_URL"])
    monkeypatch.setenv("QDRANT_COLLECTION_PREFIX", prefix)
    monkeypatch.setenv("QDRANT_CREATE_COLLECTIONS", "false")
    monkeypatch.setenv("QDRANT_PREFER_GRPC", "false")
    monkeypatch.setenv("QDRANT_VERIFY_TLS", "true")
    monkeypatch.setenv("QDRANT_ENABLE_DESTRUCTIVE_ADMIN_OPERATIONS", "false")
    monkeypatch.setenv("EMBEDDING_MODEL_REVISION", "a" * 40)
    assert cli.main(["status"]) == 1
    status = json.loads(capsys.readouterr().out)
    name = status["collection_name"]
    assert status["last_error_code"] == VectorErrorCode.NOT_FOUND
    assert re.fullmatch(re.escape(prefix) + r"_[a-z0-9_]{1,100}", name)
    assert cli.main(["validate-collection"]) == 1
    capsys.readouterr()
    assert cli.main(["ensure-collection"]) == 1
    assert "vector_collection_creation_disabled" in capsys.readouterr().out

    async def cleanup(*, delete: bool) -> None:
        client = AsyncQdrantClient(
            url=os.environ["QDRANT_TEST_URL"], check_compatibility=False
        )
        try:
            if delete:
                await client.delete_collection(name)
            else:
                assert not await client.collection_exists(name)
        finally:
            await client.close()

    asyncio.run(cleanup(delete=False))
    monkeypatch.setenv("QDRANT_CREATE_COLLECTIONS", "true")
    try:
        assert cli.main(["ensure-collection"]) == 0
        assert json.loads(capsys.readouterr().out)["dimensions"] == 1024
        for command in ("validate-collection", "status"):
            assert cli.main([command]) == 0
            output = json.loads(capsys.readouterr().out)
            assert output["collection_name"] == name
    finally:
        asyncio.run(cleanup(delete=True))
