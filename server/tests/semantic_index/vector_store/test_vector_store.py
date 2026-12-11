import asyncio
import base64
import json
import logging
import math
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import grpc
import httpx
import pytest
from dotenv import dotenv_values
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from qdrant_client import AsyncQdrantClient, models
from qdrant_client.http import models as rest
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from app.semantic_index.embedding.schemas import EmbeddingServiceInfo
from app.semantic_index.model import SemanticEmbeddingType, SemanticEntityType
from app.semantic_index.vector_store import cli
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.semantic_index.vector_store.factory import (
    create_vector_store,
    specification_from_embedding,
)
from app.semantic_index.vector_store.filters import INDEXES, translate_filters
from app.semantic_index.vector_store.identity import collection_name, point_id
from app.semantic_index.vector_store.payload import make_payload
from app.semantic_index.vector_store.qdrant import QdrantVectorStore
from app.semantic_index.vector_store.schemas import (
    DeleteEntityVectorsRequest,
    EntityReference,
    VectorCollectionSpecification,
    VectorFilters,
    VectorMetadataFilter,
    VectorRecord,
    VectorScrollRequest,
    VectorSearchRequest,
)
from app.semantic_index.vector_store.settings import (
    QdrantSettings,
    vector_store_settings,
)


def specification(
    prefix: str = "test_vectors", dimensions: int = 3
) -> VectorCollectionSpecification:
    return VectorCollectionSpecification(
        collection_name=collection_name(
            prefix, "test/model", "a" * 40, dimensions, "v1:test"
        ),
        model_id="test/model",
        model_revision="a" * 40,
        dimensions=dimensions,
        preprocessing_version="v1:test",
    )


def record(
    spec: VectorCollectionSpecification,
    entity_id: int = 1,
    *,
    entity_type: SemanticEntityType = SemanticEntityType.DATA_PRODUCT,
    embedding_type: SemanticEmbeddingType = SemanticEmbeddingType.CORE,
    vector: tuple[float, ...] | None = None,
) -> VectorRecord:
    return VectorRecord(
        point_id=point_id(
            entity_type,
            entity_id,
            embedding_type,
            spec.model_id,
            spec.model_revision,
            spec.preprocessing_version,
        ),
        vector=vector
        if vector is not None
        else (1.0,) + (0.0,) * (spec.dimensions - 1),
        entity_type=entity_type,
        entity_id=entity_id,
        embedding_type=embedding_type,
        model_id=spec.model_id,
        model_revision=spec.model_revision,
        dimensions=spec.dimensions,
        preprocessing_version=spec.preprocessing_version,
        builder_id="test.core",
        builder_version="v1",
        content_hash="a" * 64,
        source_updated_at=datetime(2026, 1, 1, tzinfo=UTC),
        indexed_at=datetime.now(UTC),
        metadata={"domain_id": 1, "status": "published", "classification": "internal"},
    )


def collection_info(
    spec: VectorCollectionSpecification, *, indexes: bool = True
) -> models.CollectionInfo:
    return models.CollectionInfo.model_validate(
        {
            "status": "green",
            "optimizer_status": "ok",
            "segments_count": 1,
            "points_count": 0,
            "config": {
                "params": {"vectors": {"size": spec.dimensions, "distance": "Cosine"}},
                "hnsw_config": {
                    "m": 16,
                    "ef_construct": 100,
                    "full_scan_threshold": 10000,
                },
                "optimizer_config": {
                    "default_segment_number": 1,
                    "flush_interval_sec": 5,
                },
                "metadata": {"marketplace": spec.model_dump(mode="json")},
            },
            "payload_schema": {
                key: {"data_type": value, "points": 0} for key, value in INDEXES.items()
            }
            if indexes
            else {},
        }
    )


def response_error(status: int) -> UnexpectedResponse:
    return UnexpectedResponse(
        status_code=status,
        reason_phrase="test",
        content=b"secret payload",
        headers=httpx.Headers(),
    )


def fake_store(**changes: object) -> tuple[QdrantVectorStore, MagicMock]:
    settings = QdrantSettings.model_validate(
        {
            "url": "http://127.0.0.1:6333",
            "collection_prefix": "test_vectors",
            "retry_backoff_seconds": 0,
            **changes,
        }
    )
    spec = specification()
    client = MagicMock(spec=AsyncQdrantClient)
    client.get_collection = AsyncMock(return_value=collection_info(spec))
    client.upsert = AsyncMock(
        return_value=models.UpdateResult(
            status=models.UpdateStatus.COMPLETED, operation_id=1
        )
    )
    client.delete = AsyncMock(
        return_value=models.UpdateResult(
            status=models.UpdateStatus.COMPLETED, operation_id=2
        )
    )
    client.create_collection = AsyncMock(return_value=True)
    client.create_payload_index = AsyncMock(
        return_value=models.UpdateResult(status=models.UpdateStatus.COMPLETED)
    )
    client.query_points = AsyncMock(return_value=rest.QueryResponse(points=[]))
    client.retrieve = AsyncMock(return_value=[])
    client.scroll = AsyncMock(return_value=([], None))
    client.close = AsyncMock()
    return QdrantVectorStore(settings, spec, client=client), client


def test_identity_golden_and_compatibility_dimensions() -> None:
    identity = ("data_product", 1, "core", "test/model", "a" * 40, "v1:test")
    assert point_id(*identity) == "689de965-6460-5795-be00-da15cd02d26c"
    assert point_id(*identity) == record(specification()).point_id
    for changed in (
        ("business_term", *identity[1:]),
        (identity[0], 2, *identity[2:]),
        (*identity[:2], "context", *identity[3:]),
        (*identity[:4], "b" * 40, identity[5]),
        (*identity[:5], "v2"),
    ):
        assert point_id(*changed) != point_id(*identity)
    for model in ("x" * 255, "模型/!!! Model", "same/model", "same-model"):
        name = collection_name("test_vectors", model, "a" * 40, 1024, "v1")
        assert len(name) <= 128
        assert name == collection_name("test_vectors", model, "a" * 40, 1024, "v1")
    assert collection_name("test", "same/model", "a", 3, "v1") != collection_name(
        "test", "same-model", "a", 3, "v1"
    )
    names = {
        collection_name("test", "m", revision, dims, version)
        for revision, dims, version in (
            ("a", 3, "v1"),
            ("b", 3, "v1"),
            ("a", 4, "v1"),
            ("a", 3, "v2"),
        )
    }
    assert len(names) == 4


@pytest.mark.parametrize(
    "values",
    [
        {"url": ""},
        {"url": "file:///tmp/qdrant"},
        {"url": "http://user:pass@host"},
        {"url": "http://host/path"},
        {"url": "http://host?key=secret"},
        {"request_timeout_seconds": 0},
        {"max_upsert_batch_size": 0},
        {"max_search_limit": 1},
        {"verify_tls": False},
        {"api_key": "secret"},
        {"url": "http://host:bad"},
        {"url": "http://bad host"},
        {"url": "http://host\n"},
        {"enable_destructive_admin_operations": True},
        {"operation_timeout_seconds": float("nan")},
        {"collection_timeout_seconds": 0},
        {"collection_timeout_seconds": float("nan")},
    ],
)
def test_invalid_configuration(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        QdrantSettings.model_validate({"url": "http://localhost:6333", **values})


def test_optional_configuration_and_safe_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("QDRANT_URL", raising=False)
    assert vector_store_settings() is None
    monkeypatch.setenv("QDRANT_URL", "not a URL")
    with pytest.raises(VectorStoreError) as caught:
        vector_store_settings()
    assert caught.value.code == VectorErrorCode.CONFIGURATION
    assert "not a URL" not in str(caught.value)
    settings = QdrantSettings(url="https://host", api_key=SecretStr("secret_value"))
    assert "secret_value" not in repr(settings)


def test_environment_boolean_policies(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QDRANT_URL", "http://localhost:6333")
    monkeypatch.setenv("QDRANT_VERIFY_TLS", "true")
    monkeypatch.setenv("QDRANT_ENABLE_DESTRUCTIVE_ADMIN_OPERATIONS", "false")
    monkeypatch.setenv("QDRANT_PREFER_GRPC", "false")
    monkeypatch.setenv("QDRANT_CREATE_COLLECTIONS", "true")
    settings = vector_store_settings()
    assert (
        settings
        and settings.verify_tls
        and not settings.enable_destructive_admin_operations
    )
    assert not settings.prefer_grpc and settings.create_collections
    monkeypatch.setenv("QDRANT_VERIFY_TLS", "false")
    with pytest.raises(VectorStoreError):
        vector_store_settings()
    monkeypatch.delenv("QDRANT_URL")
    monkeypatch.setenv("VECTOR_STORE_BACKEND", "unsupported")
    with pytest.raises(VectorStoreError):
        vector_store_settings()


def test_documented_environment_parses(monkeypatch: pytest.MonkeyPatch) -> None:
    # Documented defaults must not inherit a developer's locally configured vector service.
    for field in QdrantSettings.model_fields:
        monkeypatch.delenv(f"QDRANT_{field.upper()}", raising=False)
    monkeypatch.delenv("VECTOR_STORE_BACKEND", raising=False)
    values = dotenv_values(Path(__file__).resolve().parents[3] / ".env.example")
    for key, value in values.items():
        if key.startswith("QDRANT_") and value is not None:
            monkeypatch.setenv(key, value)
    monkeypatch.setenv("QDRANT_URL", "http://localhost:6333")
    assert vector_store_settings() == QdrantSettings(url="http://localhost:6333")


@pytest.mark.parametrize(
    "status, code, retry",
    [
        (grpc.StatusCode.UNAUTHENTICATED, VectorErrorCode.AUTHENTICATION, False),
        (grpc.StatusCode.PERMISSION_DENIED, VectorErrorCode.AUTHENTICATION, False),
        (grpc.StatusCode.NOT_FOUND, VectorErrorCode.NOT_FOUND, False),
        (grpc.StatusCode.ALREADY_EXISTS, VectorErrorCode.INCOMPATIBLE, False),
        (grpc.StatusCode.FAILED_PRECONDITION, VectorErrorCode.INCOMPATIBLE, False),
        (grpc.StatusCode.INVALID_ARGUMENT, VectorErrorCode.INPUT, False),
        (grpc.StatusCode.DEADLINE_EXCEEDED, VectorErrorCode.TIMEOUT, True),
        (grpc.StatusCode.UNAVAILABLE, VectorErrorCode.UNAVAILABLE, True),
        (grpc.StatusCode.RESOURCE_EXHAUSTED, VectorErrorCode.UNAVAILABLE, True),
    ],
)
def test_grpc_error_translation(
    status: grpc.StatusCode, code: VectorErrorCode, retry: bool
) -> None:
    error = MagicMock(spec=grpc.aio.AioRpcError)
    error.code.return_value = status
    assert QdrantVectorStore._transport_error(error) == (code, retry)


@pytest.mark.parametrize(
    "source, code, retry",
    [
        (httpx.ReadTimeout("private"), VectorErrorCode.TIMEOUT, True),
        (httpx.ConnectError("private"), VectorErrorCode.CONNECTION, True),
        (ValueError("private"), VectorErrorCode.OUTPUT, False),
    ],
)
def test_wrapped_transport_error_translation(
    source: Exception, code: VectorErrorCode, retry: bool
) -> None:
    assert QdrantVectorStore._transport_error(ResponseHandlingException(source)) == (
        code,
        retry,
    )


@pytest.mark.parametrize(
    "vector",
    [
        (),
        (1.0,),
        (0.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (float("nan"), 0.0, 1.0),
        (float("inf"), 0.0, 1.0),
        (-float("inf"), 0.0, 1.0),
    ],
)
def test_invalid_vectors(vector: tuple[float, ...]) -> None:
    spec = specification()
    with pytest.raises((VectorStoreError, ValidationError)):
        make_payload(record(spec).model_copy(update={"vector": vector}), spec)


@pytest.mark.parametrize(
    "metadata",
    [
        {"text": "secret"},
        {"entity_id": 2},
        {"domain_id": True},
        {"domain_id": "1"},
        {"status": "x" * 129},
        {"status": ["published"]},
        {"status": {"nested": {"data": 1}}},
        {"classification": " internal "},
    ],
)
def test_payload_allowlist(metadata: dict[str, object]) -> None:
    spec = specification()
    with pytest.raises((VectorStoreError, ValidationError)):
        make_payload(record(spec).model_copy(update={"metadata": metadata}), spec)


def test_record_contract_and_1024_dimensions() -> None:
    spec = specification(dimensions=1024)
    item = record(spec)
    assert len(item.vector) == 1024
    payload = make_payload(item, spec)
    assert payload["entity_id"] == 1
    assert (
        not {"vector", "point_id", "metadata", "text", "description"} & payload.keys()
    )
    for update in (
        {"model_revision": "b"},
        {"content_hash": "invalid"},
        {"point_id": "wrong"},
        {"normalized": False},
        {"source_updated_at": datetime(2026, 1, 1)},
        {"entity_id": True},
    ):
        with pytest.raises((VectorStoreError, ValidationError)):
            make_payload(item.model_copy(update=update), spec)
    assert item.model_copy(update={"content_hash": "b" * 64}).point_id == item.point_id


@pytest.mark.parametrize(
    "attribute, values",
    [
        ("entity_types", ("data_product",)),
        ("embedding_types", ("core",)),
        ("entity_ids", (1,)),
        ("domain_ids", (2,)),
        ("statuses", ("published",)),
        ("classifications", ("internal",)),
    ],
)
def test_filter_translation(attribute: str, values: tuple[object, ...]) -> None:
    request = VectorFilters.model_validate({attribute: values})
    converted = translate_filters(request).model_dump(mode="json", exclude_none=True)
    assert converted["must"]
    assert converted["must_not"] == [{"key": "is_deleted", "match": {"value": True}}]


@pytest.mark.parametrize(
    "operation", ["equals", "not_equals", "in", "not_in", "exists"]
)
def test_metadata_filter_operators(operation: str) -> None:
    item = VectorMetadataFilter.model_validate(
        {
            "field": "status",
            "operation": operation,
            "values": () if operation == "exists" else ("published",),
        }
    )
    result = translate_filters(VectorFilters(metadata_filters=(item,)))
    assert result.must or (
        isinstance(result.must_not, list) and len(result.must_not) > 1
    )


def test_invalid_filters_and_paired_exclusion() -> None:
    for request in (
        VectorFilters(entity_ids=()),
        VectorFilters.model_construct(domain_ids=(-1,)),
        VectorFilters(
            metadata_filters=(VectorMetadataFilter(field="status", operation="equals"),)
        ),
        VectorFilters(
            metadata_filters=(
                VectorMetadataFilter(field="status", operation="exists", values=("a",)),
            )
        ),
    ):
        with pytest.raises(VectorStoreError):
            translate_filters(request)
    for values in (
        {"metadata_filters": [{"field": "text", "operation": "exists"}]},
        {"entity_ids": list(range(101))},
    ):
        with pytest.raises(ValidationError):
            VectorFilters.model_validate(values)
    result = translate_filters(
        VectorFilters(
            exclude_entity_ids=(
                EntityReference(entity_type=SemanticEntityType.USE_CASE, entity_id=1),
            )
        )
    )
    assert isinstance(result.must_not, list) and len(result.must_not) == 2
    assert isinstance(result.must_not[-1], models.Filter)
    assert (
        isinstance(result.must_not[-1].must, list)
        and len(result.must_not[-1].must) == 2
    )


def test_collection_create_disabled_and_read_only_status() -> None:
    async def scenario() -> None:
        store, client = fake_store()
        client.get_collection.side_effect = response_error(404)
        assert not (await store.validate_collection(store.spec)).exists
        assert not await store.is_ready()
        with pytest.raises(VectorStoreError) as caught:
            await store.ensure_collection(store.spec)
        assert caught.value.code == VectorErrorCode.CREATION_DISABLED
        client.create_collection.assert_not_called()
        client.create_payload_index.assert_not_called()

    asyncio.run(scenario())


def test_unhealthy_collection_is_not_ready() -> None:
    async def scenario() -> None:
        store, client = fake_store()
        info = collection_info(store.spec)
        info.status = models.CollectionStatus.RED
        client.get_collection.return_value = info
        result = await store.get_info()
        assert (
            not result.ready and result.last_error_code == VectorErrorCode.UNAVAILABLE
        )
        client.upsert.assert_not_called()
        client.query_points.assert_not_called()

    asyncio.run(scenario())


@pytest.mark.parametrize("race", [None, 409, 400])
def test_collection_creation_and_index_repair(race: int | None) -> None:
    async def scenario() -> None:
        store, client = fake_store(create_collections=True)
        client.get_collection.side_effect = [
            response_error(404),
            collection_info(store.spec, indexes=False),
            collection_info(store.spec),
        ]
        if race:
            client.create_collection.side_effect = response_error(race)
        await store.ensure_collection(store.spec)
        assert client.create_collection.await_count == 1
        assert client.create_payload_index.await_count == len(INDEXES)
        assert client.create_collection.call_args.kwargs["metadata"] == {
            "marketplace": store.spec.model_dump(mode="json")
        }
        client.delete_collection.assert_not_called()

    asyncio.run(scenario())


@pytest.mark.parametrize("mismatch", ["dimensions", "metric", "metadata", "index"])
def test_incompatible_collections_never_mutated(mismatch: str) -> None:
    async def scenario() -> None:
        store, client = fake_store(create_collections=True)
        info = collection_info(store.spec)
        if mismatch == "dimensions":
            info.config.params.vectors = models.VectorParams(
                size=2, distance=models.Distance.COSINE
            )
        elif mismatch == "metric":
            info.config.params.vectors = models.VectorParams(
                size=3, distance=models.Distance.DOT
            )
        elif mismatch == "metadata":
            info.config.metadata = {}
        else:
            info.payload_schema["entity_id"] = models.PayloadIndexInfo(
                data_type=models.PayloadSchemaType.KEYWORD, points=0
            )
        client.get_collection.return_value = info
        assert not (await store.validate_collection(store.spec)).valid
        with pytest.raises(VectorStoreError) as caught:
            await store.ensure_collection(store.spec)
        assert caught.value.code == VectorErrorCode.INCOMPATIBLE
        client.create_collection.assert_not_called()
        client.create_payload_index.assert_not_called()
        client.delete_collection.assert_not_called()

    asyncio.run(scenario())


@pytest.mark.parametrize("collection_timeout", [1, 0.04])
def test_collection_setup_has_a_separate_bounded_deadline(collection_timeout) -> None:
    async def scenario() -> None:
        # Durable index creation can outlast an ordinary search/write operation.
        store, client = fake_store(
            operation_timeout_seconds=0.04,
            collection_timeout_seconds=collection_timeout,
            create_collections=True,
        )
        client.get_collection.side_effect = [
            response_error(404),
            collection_info(store.spec, indexes=False),
            collection_info(store.spec),
        ]

        async def create_index(**_kwargs):
            await asyncio.sleep(0.02)
            return models.UpdateResult(status=models.UpdateStatus.COMPLETED)

        client.create_payload_index.side_effect = create_index
        started = asyncio.get_running_loop().time()
        if collection_timeout == 1:
            await store.ensure_collection(store.spec)
            assert asyncio.get_running_loop().time() - started > 0.04
            assert client.create_payload_index.await_count == len(INDEXES)
        else:
            with pytest.raises(VectorStoreError) as caught:
                await store.ensure_collection(store.spec)
            assert caught.value.code == VectorErrorCode.TIMEOUT
            assert asyncio.get_running_loop().time() - started < 0.2
        client.delete_collection.assert_not_called()

    asyncio.run(scenario())


def test_upsert_batches_all_inputs_validated_and_partial_counts() -> None:
    async def scenario() -> None:
        store, client = fake_store(max_upsert_batch_size=2)
        records = [record(store.spec, n) for n in range(1, 6)]
        result = await store.upsert(records)
        assert result.requested == result.submitted == 5 and result.acknowledged
        assert [
            len(call.kwargs["points"]) for call in client.upsert.call_args_list
        ] == [2, 2, 1]
        assert all(call.kwargs["wait"] for call in client.upsert.call_args_list)
        client.upsert.reset_mock()
        with pytest.raises(VectorStoreError):
            await store.upsert(
                [records[0], records[1].model_copy(update={"vector": (0.0,)})]
            )
        client.upsert.assert_not_called()
        client.upsert.side_effect = [
            models.UpdateResult(status=models.UpdateStatus.COMPLETED, operation_id=1),
            response_error(401),
        ]
        with pytest.raises(VectorStoreError) as caught:
            await store.upsert(records)
        assert caught.value.submitted == 2 and caught.value.failed_batch == 1
        assert caught.value.code == VectorErrorCode.AUTHENTICATION

    asyncio.run(scenario())


@pytest.mark.parametrize("wait", [True, False])
def test_acknowledgement_and_idempotent_identity(wait: bool) -> None:
    async def scenario() -> None:
        store, client = fake_store(write_wait=wait)
        item = record(store.spec)
        await store.upsert([item])
        await store.upsert([item.model_copy(update={"content_hash": "b" * 64})])
        first, second = [
            call.kwargs["points"][0] for call in client.upsert.call_args_list
        ]
        assert (
            first.id == second.id
            and first.payload["content_hash"] != second.payload["content_hash"]
        )
        client.upsert.return_value = models.UpdateResult(
            status=models.UpdateStatus.ACKNOWLEDGED
        )
        if wait:
            with pytest.raises(VectorStoreError) as caught:
                await store.upsert([item])
            assert caught.value.code == VectorErrorCode.UPSERT
        else:
            assert not (await store.upsert([item])).acknowledged

    asyncio.run(scenario())


def scored(item: VectorRecord, score: float) -> models.ScoredPoint:
    spec = specification()
    return models.ScoredPoint(
        id=item.point_id,
        version=1,
        score=score,
        payload=make_payload(item, spec),
        vector=list(item.vector),
    )


def test_search_mapping_order_threshold_and_optional_fields() -> None:
    async def scenario() -> None:
        store, client = fake_store()
        items = [record(store.spec, 2), record(store.spec, 1)]
        client.query_points.return_value = rest.QueryResponse(
            points=[scored(items[0], 0.9), scored(items[1], 0.5)]
        )
        result = await store.search(
            VectorSearchRequest(
                query_vector=(1.0, 0.0, 0.0), score_threshold=0.4, include_payload=False
            )
        )
        assert [hit.entity_id for hit in result.hits] == [2, 1]
        assert [hit.score for hit in result.hits] == [0.9, 0.5]
        assert all(hit.vector is None and hit.metadata == {} for hit in result.hits)
        assert client.query_points.call_args.kwargs["with_vectors"] is False
        assert client.query_points.call_args.kwargs["score_threshold"] == 0.4
        result = await store.search(
            VectorSearchRequest(query_vector=(1.0, 0.0, 0.0), include_vector=True)
        )
        assert result.hits[0].vector == items[0].vector
        assert result.hits[0].metadata["domain_id"] == 1
        with pytest.raises(VectorStoreError):
            await store.search(
                VectorSearchRequest(query_vector=(1.0, 0.0, 0.0), limit=101)
            )

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "corruption",
    ["missing", "schema", "identity", "revision", "text", "deleted", "score", "vector"],
)
def test_malformed_search_output_fails_whole_response(corruption: str) -> None:
    async def scenario() -> None:
        store, client = fake_store()
        point = scored(record(store.spec), 0.9)
        assert point.payload is not None
        if corruption == "missing":
            del point.payload["model_id"]
        elif corruption == "schema":
            point.payload["payload_schema_version"] = "v2"
        elif corruption == "identity":
            point.payload["entity_id"] = 99
        elif corruption == "revision":
            point.payload["model_revision"] = "b"
        elif corruption == "text":
            point.payload["text"] = "private text"
        elif corruption == "deleted":
            point.payload["is_deleted"] = True
        elif corruption == "score":
            point.score = math.inf
        else:
            point.vector = [0.0, 0.0, 0.0]
        client.query_points.return_value = rest.QueryResponse(points=[point])
        with pytest.raises(VectorStoreError) as caught:
            await store.search(
                VectorSearchRequest(query_vector=(1.0, 0.0, 0.0), include_vector=True)
            )
        assert caught.value.code == VectorErrorCode.OUTPUT

    asyncio.run(scenario())


def test_delete_retrieve_and_bounds() -> None:
    async def scenario() -> None:
        store, client = fake_store()
        item = record(store.spec)
        client.retrieve.return_value = [
            models.Record(id=item.point_id, payload=make_payload(item, store.spec))
        ]
        points = await store.get_points([item.point_id])
        assert points[0].point_id == item.point_id and points[0].vector is None
        await store.delete_points([item.point_id])
        await store.delete_entity(
            DeleteEntityVectorsRequest(
                entity_type=item.entity_type,
                entity_id=1,
                embedding_types=(item.embedding_type,),
            )
        )
        selector = client.delete.call_args.kwargs["points_selector"]
        assert isinstance(selector, models.FilterSelector)
        assert isinstance(selector.filter.must, list) and len(selector.filter.must) == 3
        client.delete_collection.assert_not_called()
        for ids in ([], ["bad"], [item.point_id] * 1025):
            with pytest.raises(VectorStoreError):
                await store.delete_points(ids)
        with pytest.raises(VectorStoreError):
            await store.delete_entity(
                DeleteEntityVectorsRequest(
                    entity_type=item.entity_type, entity_id=1, model_revision="wrong"
                )
            )
        with pytest.raises(ValidationError):
            DeleteEntityVectorsRequest.model_validate({})

    asyncio.run(scenario())


def test_scroll_cursor_scope_and_vector_defaults() -> None:
    async def scenario() -> None:
        store, client = fake_store()
        item = record(store.spec)
        point = models.Record(id=item.point_id, payload=make_payload(item, store.spec))
        client.scroll.return_value = ([point], item.point_id)
        result = await store.scroll(VectorScrollRequest(limit=1))
        assert result.points[0].vector is None and result.cursor
        client.scroll.return_value = ([point], None)
        final = await store.scroll(VectorScrollRequest(limit=1, cursor=result.cursor))
        assert final.cursor is None
        assert client.scroll.call_args.kwargs["offset"] == item.point_id
        for request in (
            VectorScrollRequest(limit=251),
            VectorScrollRequest(cursor="invalid"),
            VectorScrollRequest(limit=1, cursor=result.cursor, statuses=("different",)),
            VectorScrollRequest(limit=2, cursor=result.cursor),
            VectorScrollRequest(
                cursor=base64.urlsafe_b64encode(json.dumps({"v": 1}).encode()).decode()
            ),
        ):
            with pytest.raises(VectorStoreError):
                await store.scroll(request)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "status, attempts, code",
    [
        (401, 1, VectorErrorCode.AUTHENTICATION),
        (403, 1, VectorErrorCode.AUTHENTICATION),
        (404, 1, VectorErrorCode.NOT_FOUND),
        (400, 1, VectorErrorCode.INPUT),
        (503, 3, VectorErrorCode.UNAVAILABLE),
        (500, 3, VectorErrorCode.UNAVAILABLE),
        (429, 3, VectorErrorCode.UNAVAILABLE),
    ],
)
def test_bounded_retry_and_safe_errors(
    status: int, attempts: int, code: VectorErrorCode, caplog: pytest.LogCaptureFixture
) -> None:
    async def scenario() -> None:
        store, client = fake_store()
        client.upsert.side_effect = response_error(status)
        with caplog.at_level(logging.INFO), pytest.raises(VectorStoreError) as caught:
            await store.upsert([record(store.spec)])
        assert caught.value.code == code
        assert client.upsert.await_count == attempts
        assert caught.value.__cause__ is not None
        assert "secret payload" not in str(caught.value) + caplog.text
        assert "published" not in caplog.text and "query_vector" not in caplog.text

    asyncio.run(scenario())


def test_transient_retry_success_and_whole_operation_deadline() -> None:
    async def scenario() -> None:
        store, client = fake_store(operation_timeout_seconds=0.04)
        client.upsert.side_effect = [
            httpx.ConnectError("secret"),
            models.UpdateResult(status=models.UpdateStatus.COMPLETED),
        ]
        assert (await store.upsert([record(store.spec)])).acknowledged
        assert client.upsert.await_count == 2

        async def slow() -> models.CollectionInfo:
            await asyncio.sleep(0.03)
            return collection_info(store.spec)

        async def slow_write(**kwargs: object) -> models.UpdateResult:
            await asyncio.sleep(0.03)
            return models.UpdateResult(status=models.UpdateStatus.COMPLETED)

        client.get_collection.side_effect = lambda *args, **kwargs: slow()

        # AsyncMock awaits an async side effect, not an awaitable returned by a lambda.
        async def slow_collection(
            *args: object, **kwargs: object
        ) -> models.CollectionInfo:
            return await slow()

        client.get_collection.side_effect = slow_collection
        client.upsert.side_effect = slow_write
        started = asyncio.get_running_loop().time()
        with pytest.raises(VectorStoreError) as caught:
            await store.upsert([record(store.spec)])
        assert caught.value.code == VectorErrorCode.TIMEOUT
        assert asyncio.get_running_loop().time() - started < 0.15

    asyncio.run(scenario())


def test_timeout_retains_completed_batch_counts() -> None:
    async def scenario() -> None:
        store, client = fake_store(
            operation_timeout_seconds=0.05, max_upsert_batch_size=1
        )

        async def write(**kwargs: object) -> models.UpdateResult:
            if client.upsert.await_count > 1:
                await asyncio.sleep(1)
            return models.UpdateResult(status=models.UpdateStatus.COMPLETED)

        client.upsert.side_effect = write
        with pytest.raises(VectorStoreError) as caught:
            await store.upsert([record(store.spec, 1), record(store.spec, 2)])
        assert caught.value.code == VectorErrorCode.TIMEOUT
        assert caught.value.submitted == 1 and caught.value.failed_batch == 1

    asyncio.run(scenario())


def test_configured_default_search_limit_and_timeout_retry() -> None:
    async def scenario() -> None:
        store, client = fake_store(default_search_limit=7)
        request = VectorSearchRequest(query_vector=(1.0, 0.0, 0.0))
        await store.search(request)
        assert client.query_points.call_args.kwargs["limit"] == 7
        await store.search(request.model_copy(update={"limit": 10}))
        assert client.query_points.call_args.kwargs["limit"] == 10
        client.upsert.side_effect = [
            httpx.ReadTimeout("private server detail"),
            models.UpdateResult(status=models.UpdateStatus.COMPLETED),
        ]
        await store.upsert([record(store.spec)])
        assert client.upsert.await_count == 2

    asyncio.run(scenario())


def test_factory_has_no_network_and_uses_embedding_identity() -> None:
    info = EmbeddingServiceInfo(
        backend_id="test",
        model_id="test/model",
        model_revision="a" * 40,
        dimensions=3,
        max_input_tokens=32,
        ready=False,
        preprocessing_recipe="recipe",
        normalize=True,
        max_batch_size=32,
        preprocessing_version="v1:test",
        query_instruction_version="v1",
    )
    settings = QdrantSettings(url="http://localhost:6333")
    spec = specification_from_embedding(info, settings.collection_prefix)
    assert (
        spec.model_revision == info.model_revision
        and spec.preprocessing_version == info.preprocessing_version
    )
    store = create_vector_store(settings, info)

    async def close() -> None:
        await store.close()

    asyncio.run(close())
    with pytest.raises(VectorStoreError):
        specification_from_embedding(
            info.model_copy(update={"model_revision": None}), settings.collection_prefix
        )


def test_cli_sanitized_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("QDRANT_URL", "http://bad:password@host")
    assert cli.main(["status"]) == 1
    output = capsys.readouterr().out
    assert "vector_configuration" in output and "password" not in output


def test_cli_reports_embedding_configuration_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("EMBEDDING_SERVICE_QUERY_INSTRUCTION", "invalid\nmultiline")
    assert cli.main(["status"]) == 1
    assert "embedding_configuration" in capsys.readouterr().out


def test_client_transport_policy_and_connection_phase_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.semantic_index.vector_store import qdrant

    constructor = MagicMock()
    monkeypatch.setattr(qdrant, "AsyncQdrantClient", constructor)
    QdrantVectorStore(
        QdrantSettings(
            url="https://qdrant.example",
            api_key=SecretStr("test-key"),
            collection_prefix="test_vectors",
        ),
        specification(),
    )
    options = constructor.call_args.kwargs
    assert options["verify"] is True and options["api_key"] == "test-key"
    assert options["check_compatibility"] is False
    assert options["grpc_options"]["grpc.enable_retries"] == 0
    request = httpx.Request("GET", "https://qdrant.example")
    request.extensions["timeout"] = {"connect": 10, "read": 10}
    asyncio.run(options["event_hooks"]["request"][0](request))
    assert request.extensions["timeout"] == {"connect": 5, "read": 10}


@pytest.mark.parametrize("startup_failure", [False, True])
def test_lifespan_constructs_once_closes_and_never_provisions(
    monkeypatch: pytest.MonkeyPatch,
    startup_failure: bool,
) -> None:
    from collections.abc import AsyncIterator
    from contextlib import asynccontextmanager

    from app.semantic_index.model_runtime import lifecycle
    from app.semantic_index.model_runtime.manager import EmbeddingModelManager
    from app.semantic_index.model_runtime.settings import EmbeddingModelSettings

    store, client = fake_store()
    monkeypatch.setenv("QDRANT_URL", "http://localhost:6333")
    monkeypatch.setattr(lifecycle, "create_vector_store", lambda *args: store)
    manager = EmbeddingModelManager(
        EmbeddingModelSettings(revision="a" * 40, download_on_startup=False)
    )

    @asynccontextmanager
    async def existing(app: FastAPI) -> AsyncIterator[None]:
        if startup_failure:
            raise RuntimeError("existing lifespan failed")
        yield

    app = FastAPI(lifespan=lifecycle.model_lifespan(existing, lambda: manager))
    if startup_failure:
        with (
            pytest.raises(RuntimeError, match="existing lifespan failed"),
            TestClient(app),
        ):
            pass
    else:
        with TestClient(app):
            assert app.state.semantic_vector_store is store
    client.get_collection.assert_not_called()
    client.create_collection.assert_not_called()
    client.close.assert_awaited_once()


@pytest.mark.parametrize(
    "url,key",
    [
        ("http://qdrant.example:6333", None),
        ("https://qdrant.example:6333", None),
        ("https://qdrant.example:6333", " "),
        ("http://localhost:6333", None),
    ],
)
def test_production_vector_transport_fails_closed(monkeypatch, url, key):
    # Production indexing cannot silently use a cleartext or unauthenticated remote service.
    monkeypatch.setenv("ENV", "PRODUCTION")
    with pytest.raises(ValidationError):
        QdrantSettings(url=url, api_key=SecretStr(key) if key else None)


def test_production_vector_transport_accepts_authenticated_https(monkeypatch):
    # Explicit remote authentication and verified HTTPS retain the supported production path.
    monkeypatch.setenv("ENV", "PRODUCTION")
    assert QdrantSettings(
        url="https://qdrant.example", api_key=SecretStr("test")
    ).verify_tls
