import asyncio
import base64
import hashlib
import json
import logging
import math
from collections.abc import Awaitable, Callable, Coroutine, Sequence
from datetime import UTC, datetime
from functools import wraps
from time import monotonic
from typing import Concatenate, TypeVar

import grpc
import httpx
from pydantic import ValidationError
from qdrant_client import AsyncQdrantClient, models
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

from .errors import MESSAGES, VectorErrorCode, VectorStoreError
from .filters import INDEXES, translate_filters
from .identity import expected_name
from .payload import (
    METADATA_FIELDS,
    make_payload,
    validate_payload,
    validate_uuid,
    validate_vector,
)
from .schemas import (
    DeleteEntityVectorsRequest,
    VectorCollectionInfo,
    VectorCollectionSpecification,
    VectorCollectionValidationResult,
    VectorFilters,
    VectorPayload,
    VectorPoint,
    VectorRecord,
    VectorScrollRequest,
    VectorScrollResult,
    VectorSearchHit,
    VectorSearchRequest,
    VectorSearchResult,
    VectorStoreInfo,
    VectorWriteResult,
)
from .settings import QdrantSettings

logger = logging.getLogger(__name__)
T = TypeVar("T")


def deadline(*, collection: bool = False):
    """Include collection validation, all batches and backoff in one budget."""

    def decorate[**P, R](
        method: Callable[Concatenate["QdrantVectorStore", P], Awaitable[R]],
    ) -> Callable[Concatenate["QdrantVectorStore", P], Coroutine[object, object, R]]:
        @wraps(method)
        async def bounded(
            self: "QdrantVectorStore", *args: P.args, **kwargs: P.kwargs
        ) -> R:
            timeout = (
                self.settings.collection_timeout_seconds
                if collection
                else self.settings.operation_timeout_seconds
            )
            try:
                async with asyncio.timeout(timeout):
                    return await method(self, *args, **kwargs)
            except TimeoutError as error:
                raise VectorStoreError(VectorErrorCode.TIMEOUT) from error

        return bounded

    return decorate


class QdrantVectorStore:
    """One client and one immutable compatible vector space per process composition."""

    def __init__(
        self,
        settings: QdrantSettings,
        specification: VectorCollectionSpecification,
        *,
        client: AsyncQdrantClient | None = None,
    ) -> None:
        if (
            expected_name(settings.collection_prefix, specification)
            != specification.collection_name
        ):
            raise VectorStoreError(VectorErrorCode.CONFIGURATION)
        self.settings = settings
        self.spec = specification

        async def connect_timeout(request: httpx.Request) -> None:
            # Qdrant passes an integer request timeout; override only the
            # HTTP connection phase using the supported HTTPX event hook.
            timeouts = request.extensions.get("timeout")
            if isinstance(timeouts, dict):
                timeouts["connect"] = settings.connect_timeout_seconds

        self.client = (
            client
            if client is not None
            else AsyncQdrantClient(
                url=settings.url,
                api_key=settings.api_key.get_secret_value()
                if settings.api_key
                else None,
                prefer_grpc=settings.prefer_grpc,
                grpc_port=settings.grpc_port,
                timeout=settings.request_timeout_seconds,
                verify=settings.verify_tls,
                event_hooks={"request": [connect_timeout]},
                grpc_options={
                    "grpc.enable_retries": 0,
                    "grpc.min_connect_timeout_ms": settings.connect_timeout_seconds
                    * 1000,
                },
                check_compatibility=False,
            )
        )

    def _specification(self, specification: VectorCollectionSpecification) -> None:
        if specification != self.spec:
            raise VectorStoreError(VectorErrorCode.INCOMPATIBLE)

    @property
    def _metadata(self) -> dict[str, object]:
        return {"marketplace": self.spec.model_dump(mode="json")}

    @staticmethod
    def _transport_error(error: Exception) -> tuple[VectorErrorCode, bool]:
        if isinstance(error, UnexpectedResponse):
            if error.status_code in {401, 403}:
                return VectorErrorCode.AUTHENTICATION, False
            if error.status_code == 404:
                return VectorErrorCode.NOT_FOUND, False
            if error.status_code in {408, 429, 500, 502, 503, 504}:
                return VectorErrorCode.UNAVAILABLE, True
            if error.status_code == 409:
                return VectorErrorCode.INCOMPATIBLE, False
            return VectorErrorCode.INPUT, False
        if isinstance(error, ResponseHandlingException):
            source = error.source
            if isinstance(source, httpx.TimeoutException):
                return VectorErrorCode.TIMEOUT, True
            if isinstance(source, httpx.TransportError):
                return VectorErrorCode.CONNECTION, True
            return VectorErrorCode.OUTPUT, False
        if isinstance(error, grpc.aio.AioRpcError):
            if error.code() in {
                grpc.StatusCode.UNAUTHENTICATED,
                grpc.StatusCode.PERMISSION_DENIED,
            }:
                return VectorErrorCode.AUTHENTICATION, False
            if error.code() == grpc.StatusCode.NOT_FOUND:
                return VectorErrorCode.NOT_FOUND, False
            if error.code() == grpc.StatusCode.ALREADY_EXISTS:
                return VectorErrorCode.INCOMPATIBLE, False
            if error.code() == grpc.StatusCode.DEADLINE_EXCEEDED:
                return VectorErrorCode.TIMEOUT, True
            if error.code() == grpc.StatusCode.INVALID_ARGUMENT:
                return VectorErrorCode.INPUT, False
            if error.code() == grpc.StatusCode.FAILED_PRECONDITION:
                return VectorErrorCode.INCOMPATIBLE, False
            return (
                VectorErrorCode.UNAVAILABLE,
                error.code()
                in {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.RESOURCE_EXHAUSTED},
            )
        if isinstance(error, (TimeoutError, httpx.TimeoutException)):
            return VectorErrorCode.TIMEOUT, True
        return VectorErrorCode.CONNECTION, True

    async def _call(self, operation: str, call: Callable[[], Awaitable[T]]) -> T:
        """Own bounded transport retries; deterministic operations are never retried."""
        started = monotonic()
        try:
            async with asyncio.timeout(self.settings.operation_timeout_seconds):
                for attempt in range(1, self.settings.max_attempts + 1):
                    try:
                        async with asyncio.timeout(
                            self.settings.request_timeout_seconds
                        ):
                            result = await call()
                        logger.info(
                            "event=vector_operation operation=%s collection_name=%s attempt=%s elapsed_ms=%.0f",
                            operation,
                            self.spec.collection_name,
                            attempt,
                            (monotonic() - started) * 1000,
                        )
                        return result
                    except (
                        UnexpectedResponse,
                        ResponseHandlingException,
                        httpx.TransportError,
                        grpc.aio.AioRpcError,
                        TimeoutError,
                    ) as error:
                        code, retry = self._transport_error(error)
                        logger.warning(
                            "event=vector_operation_failed operation=%s attempt=%s error_code=%s",
                            operation,
                            attempt,
                            code,
                        )
                        if not retry or attempt == self.settings.max_attempts:
                            raise VectorStoreError(code) from error
                        await asyncio.sleep(
                            self.settings.retry_backoff_seconds * 2 ** (attempt - 1)
                        )
        except TimeoutError as error:
            raise VectorStoreError(VectorErrorCode.TIMEOUT) from error
        raise VectorStoreError(VectorErrorCode.UNAVAILABLE)

    async def _collection(self) -> models.CollectionInfo:
        info = await self._call(
            "get_collection",
            lambda: self.client.get_collection(self.spec.collection_name),
        )
        if info.status == models.CollectionStatus.RED:
            raise VectorStoreError(VectorErrorCode.UNAVAILABLE)
        return info

    def _validate_info(
        self, info: models.CollectionInfo
    ) -> VectorCollectionValidationResult:
        vectors = info.config.params.vectors
        dimensions = vectors.size if isinstance(vectors, models.VectorParams) else None
        metric = (
            str(vectors.distance).lower()
            if isinstance(vectors, models.VectorParams)
            else None
        )
        missing = tuple(name for name in INDEXES if name not in info.payload_schema)
        incompatible = tuple(
            name
            for name, schema in INDEXES.items()
            if name in info.payload_schema
            and info.payload_schema[name].data_type != schema
        )
        valid = (
            isinstance(vectors, models.VectorParams)
            and dimensions == self.spec.dimensions
            and metric == self.spec.distance_metric
            and info.config.metadata == self._metadata
        )
        return VectorCollectionValidationResult(
            valid=valid and not missing and not incompatible,
            exists=True,
            collection_name=self.spec.collection_name,
            dimensions=dimensions,
            distance_metric=metric,
            missing_indexes=missing,
            incompatible_indexes=incompatible,
            error_code=None
            if valid and not missing and not incompatible
            else VectorErrorCode.INCOMPATIBLE,
        )

    @deadline()
    async def validate_collection(
        self,
        specification: VectorCollectionSpecification,
    ) -> VectorCollectionValidationResult:
        self._specification(specification)
        try:
            return self._validate_info(await self._collection())
        except VectorStoreError as error:
            if error.code != VectorErrorCode.NOT_FOUND:
                raise
            return VectorCollectionValidationResult(
                valid=False,
                exists=False,
                collection_name=self.spec.collection_name,
                error_code=VectorErrorCode.NOT_FOUND,
            )

    @deadline(collection=True)
    async def ensure_collection(
        self,
        specification: VectorCollectionSpecification,
    ) -> VectorCollectionInfo:
        self._specification(specification)
        try:
            info = await self._collection()
        except VectorStoreError as error:
            if error.code != VectorErrorCode.NOT_FOUND:
                raise
            if not self.settings.create_collections:
                raise VectorStoreError(VectorErrorCode.CREATION_DISABLED) from error
            try:
                await self._call(
                    "create_collection",
                    lambda: self.client.create_collection(
                        collection_name=self.spec.collection_name,
                        vectors_config=models.VectorParams(
                            size=self.spec.dimensions, distance=models.Distance.COSINE
                        ),
                        metadata=self._metadata,
                    ),
                )
            except VectorStoreError as create_error:
                if create_error.code not in {
                    VectorErrorCode.INPUT,
                    VectorErrorCode.INCOMPATIBLE,
                    VectorErrorCode.UNAVAILABLE,
                    VectorErrorCode.CONNECTION,
                    VectorErrorCode.TIMEOUT,
                }:
                    raise
                # Qdrant versions can report a create race as HTTP 400 or 409.
                # Confirm the complete desired state instead of parsing server text.
                info = await self._collection()
            else:
                info = await self._collection()
        result = self._validate_info(info)
        if (
            result.dimensions != self.spec.dimensions
            or result.distance_metric != self.spec.distance_metric
            or info.config.metadata != self._metadata
            or result.incompatible_indexes
        ):
            raise VectorStoreError(VectorErrorCode.INCOMPATIBLE)
        for field in result.missing_indexes:
            await self._call(
                "create_payload_index",
                lambda field=field: self.client.create_payload_index(
                    collection_name=self.spec.collection_name,
                    field_name=field,
                    field_schema=INDEXES[field],
                    wait=True,
                ),
            )
        final = await self._collection()
        if not self._validate_info(final).valid:
            raise VectorStoreError(VectorErrorCode.INCOMPATIBLE)
        return VectorCollectionInfo(
            collection_name=self.spec.collection_name,
            dimensions=self.spec.dimensions,
            distance_metric=self.spec.distance_metric,
            points_count=final.points_count,
        )

    async def _require_compatible(self) -> None:
        result = await self.validate_collection(self.spec)
        if not result.valid:
            raise VectorStoreError(
                VectorErrorCode.INCOMPATIBLE
                if result.exists
                else VectorErrorCode.NOT_FOUND
            )

    def _ids(self, ids: Sequence[str]) -> list[str]:
        if (
            isinstance(ids, (str, bytes))
            or not 1 <= len(ids) <= self.settings.max_operation_points
        ):
            raise VectorStoreError(VectorErrorCode.INPUT)
        return [validate_uuid(value) for value in ids]

    def _write_result(
        self,
        results: list[models.UpdateResult],
        requested: int | None,
    ) -> VectorWriteResult:
        return VectorWriteResult(
            requested=requested,
            submitted=requested,
            wait=self.settings.write_wait,
            acknowledged=all(
                result.status == models.UpdateStatus.COMPLETED for result in results
            ),
            operation_ids=tuple(result.operation_id for result in results),
            statuses=tuple(str(result.status) for result in results),
        )

    def _acknowledge(self, result: models.UpdateResult, code: VectorErrorCode) -> None:
        if result.status not in {
            models.UpdateStatus.COMPLETED,
            models.UpdateStatus.ACKNOWLEDGED,
        } or (
            self.settings.write_wait and result.status != models.UpdateStatus.COMPLETED
        ):
            raise VectorStoreError(code)

    async def upsert(self, records: Sequence[VectorRecord]) -> VectorWriteResult:
        if (
            isinstance(records, (str, bytes))
            or not 1 <= len(records) <= self.settings.max_operation_points
        ):
            raise VectorStoreError(VectorErrorCode.INPUT)
        points = [
            models.PointStruct(
                payload=make_payload(record, self.spec),
                id=record.point_id,
                vector=list(record.vector),
            )
            for record in records
        ]
        results: list[models.UpdateResult] = []
        submitted = 0
        batch_index: int | None = None
        try:
            async with asyncio.timeout(self.settings.operation_timeout_seconds):
                await self._require_compatible()
                for batch_index, start in enumerate(
                    range(0, len(points), self.settings.max_upsert_batch_size)
                ):
                    batch = points[start : start + self.settings.max_upsert_batch_size]
                    try:
                        result = await self._call(
                            "upsert",
                            lambda batch=batch: self.client.upsert(
                                collection_name=self.spec.collection_name,
                                points=batch,
                                wait=self.settings.write_wait,
                            ),
                        )
                        self._acknowledge(result, VectorErrorCode.UPSERT)
                    except VectorStoreError as error:
                        raise VectorStoreError(
                            error.code, submitted=submitted, failed_batch=batch_index
                        ) from error
                    submitted += len(batch)
                    results.append(result)
        except TimeoutError as error:
            raise VectorStoreError(
                VectorErrorCode.TIMEOUT, submitted=submitted, failed_batch=batch_index
            ) from error
        return self._write_result(results, len(points))

    def _point(
        self,
        point: models.Record | models.ScoredPoint,
        include_payload: bool,
        include_vectors: bool,
    ) -> VectorPoint:
        """Treat external payloads as untrusted and validate canonical identity again."""
        try:
            payload = dict(point.payload or {})
            if (
                payload.pop("payload_schema_version")
                != self.spec.collection_schema_version
            ):
                raise ValueError("schema")
            if payload.pop("is_deleted") is not False:
                raise ValueError("deleted")
            metadata = {
                name: payload.pop(name) for name in METADATA_FIELDS if name in payload
            }
            vector: tuple[float, ...] | None = None
            if include_vectors:
                if not isinstance(point.vector, list):
                    raise ValueError("vector")
                values: list[float] = []
                for value in point.vector:
                    if not isinstance(value, (int, float)) or isinstance(value, bool):
                        raise ValueError("vector")
                    values.append(float(value))
                vector = tuple(values)
                validate_vector(vector, self.spec)
            record = VectorPayload.model_validate(
                {
                    **payload,
                    "point_id": str(point.id),
                    "metadata": metadata,
                }
            )
            if set(payload) != set(VectorPayload.model_fields) - {
                "point_id",
                "metadata",
            }:
                raise ValueError("payload fields")
            validate_payload(record, self.spec)
            return VectorPoint(
                point_id=record.point_id,
                entity_type=record.entity_type,
                entity_id=record.entity_id,
                embedding_type=record.embedding_type,
                content_hash=record.content_hash,
                model_id=record.model_id,
                model_revision=record.model_revision,
                preprocessing_version=record.preprocessing_version,
                metadata=record.metadata if include_payload else {},
                vector=vector if include_vectors else None,
            )
        except (
            ValueError,
            KeyError,
            TypeError,
            ValidationError,
            VectorStoreError,
        ) as error:
            raise VectorStoreError(VectorErrorCode.OUTPUT) from error

    @deadline()
    async def search(self, request: VectorSearchRequest) -> VectorSearchResult:
        validate_vector(request.query_vector, self.spec)
        limit = (
            request.limit
            if "limit" in request.model_fields_set
            else self.settings.default_search_limit
        )
        if limit > self.settings.max_search_limit:
            raise VectorStoreError(VectorErrorCode.INPUT)
        filters = translate_filters(request)
        await self._require_compatible()
        started = monotonic()
        result = await self._call(
            "search",
            lambda: self.client.query_points(
                collection_name=self.spec.collection_name,
                query=list(request.query_vector),
                query_filter=filters,
                limit=limit,
                score_threshold=request.score_threshold,
                with_payload=True,
                with_vectors=request.include_vector,
            ),
        )
        if len(result.points) > limit:
            raise VectorStoreError(VectorErrorCode.OUTPUT)
        hits: list[VectorSearchHit] = []
        for item in result.points:
            if not math.isfinite(item.score):
                raise VectorStoreError(VectorErrorCode.OUTPUT)
            point = self._point(item, request.include_payload, request.include_vector)
            hits.append(VectorSearchHit(**point.model_dump(), score=item.score))
        return VectorSearchResult(
            hits=tuple(hits),
            count=len(hits),
            collection_name=self.spec.collection_name,
            model_id=self.spec.model_id,
            model_revision=self.spec.model_revision,
            elapsed_ms=(monotonic() - started) * 1000,
        )

    async def _delete(
        self, selector: models.PointsSelector, requested: int | None
    ) -> VectorWriteResult:
        await self._require_compatible()
        result = await self._call(
            "delete",
            lambda: self.client.delete(
                collection_name=self.spec.collection_name,
                points_selector=selector,
                wait=self.settings.write_wait,
            ),
        )
        self._acknowledge(result, VectorErrorCode.DELETE)
        return self._write_result([result], requested)

    @deadline()
    async def delete_points(self, point_ids: Sequence[str]) -> VectorWriteResult:
        ids = self._ids(point_ids)
        return await self._delete(models.PointIdsList(points=list(ids)), len(ids))

    @deadline()
    async def delete_entity(
        self, request: DeleteEntityVectorsRequest
    ) -> VectorWriteResult:
        for value, expected in (
            (request.model_id, self.spec.model_id),
            (request.model_revision, self.spec.model_revision),
            (request.preprocessing_version, self.spec.preprocessing_version),
        ):
            if value is not None and value != expected:
                raise VectorStoreError(VectorErrorCode.INCOMPATIBLE)
        filter_request = VectorFilters(
            entity_types=(request.entity_type,),
            entity_ids=(request.entity_id,),
            embedding_types=request.embedding_types,
        )
        filters = translate_filters(filter_request)
        # Hard deletion includes any legacy tombstones for this exact entity too.
        filters.must_not = None
        return await self._delete(models.FilterSelector(filter=filters), None)

    @deadline()
    async def get_points(
        self,
        point_ids: Sequence[str],
        *,
        include_vectors: bool = False,
    ) -> tuple[VectorPoint, ...]:
        ids = self._ids(point_ids)
        await self._require_compatible()
        result = await self._call(
            "retrieve",
            lambda: self.client.retrieve(
                collection_name=self.spec.collection_name,
                ids=ids,
                with_payload=True,
                with_vectors=include_vectors,
            ),
        )
        if len(result) > len(ids) or any(str(point.id) not in ids for point in result):
            raise VectorStoreError(VectorErrorCode.OUTPUT)
        return tuple(self._point(point, True, include_vectors) for point in result)

    def _cursor(
        self, request: VectorScrollRequest, offset: str | None = None
    ) -> str | None:
        identity = hashlib.sha256(
            json.dumps(
                {
                    "collection": self.spec.collection_name,
                    "request": request.model_dump(mode="json", exclude={"cursor"}),
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()
        if offset is not None:
            return base64.urlsafe_b64encode(
                json.dumps(
                    {"v": 1, "identity": identity, "offset": validate_uuid(offset)},
                    separators=(",", ":"),
                ).encode()
            ).decode()
        if request.cursor is None:
            return None
        try:
            decoded = json.loads(
                base64.b64decode(request.cursor, altchars=b"-_", validate=True)
            )
            if (
                set(decoded) != {"v", "identity", "offset"}
                or decoded["v"] != 1
                or decoded["identity"] != identity
            ):
                raise ValueError("cursor scope")
            return validate_uuid(decoded["offset"])
        except (
            ValueError,
            TypeError,
            KeyError,
            RecursionError,
            VectorStoreError,
        ) as error:
            raise VectorStoreError(VectorErrorCode.INPUT) from error

    @deadline()
    async def scroll(self, request: VectorScrollRequest) -> VectorScrollResult:
        if request.limit > self.settings.max_scroll_limit:
            raise VectorStoreError(VectorErrorCode.INPUT)
        filters = translate_filters(request)
        offset = self._cursor(request)
        await self._require_compatible()
        points, next_offset = await self._call(
            "scroll",
            lambda: self.client.scroll(
                collection_name=self.spec.collection_name,
                scroll_filter=filters,
                offset=offset,
                limit=request.limit,
                with_payload=True,
                with_vectors=request.include_vectors,
            ),
        )
        if len(points) > request.limit:
            raise VectorStoreError(VectorErrorCode.OUTPUT)
        try:
            cursor = (
                self._cursor(request, str(next_offset))
                if next_offset is not None
                else None
            )
        except VectorStoreError as error:
            raise VectorStoreError(VectorErrorCode.OUTPUT) from error
        return VectorScrollResult(
            points=tuple(
                self._point(point, request.include_payload, request.include_vectors)
                for point in points
            ),
            cursor=cursor,
        )

    async def get_info(self) -> VectorStoreInfo:
        code: VectorErrorCode | None = None
        try:
            result = await self.validate_collection(self.spec)
            if not result.valid:
                code = (
                    VectorErrorCode.INCOMPATIBLE
                    if result.exists
                    else VectorErrorCode.NOT_FOUND
                )
        except VectorStoreError as error:
            code = error.code
        return VectorStoreInfo(
            ready=code is None,
            collection_name=self.spec.collection_name,
            dimensions=self.spec.dimensions,
            distance_metric=self.spec.distance_metric,
            model_id=self.spec.model_id,
            model_revision=self.spec.model_revision,
            preprocessing_version=self.spec.preprocessing_version,
            transport="grpc" if self.settings.prefer_grpc else "rest",
            checked_at=datetime.now(UTC),
            last_error_code=code,
            last_error_message=MESSAGES[code] if code else None,
        )

    async def is_ready(self) -> bool:
        return (await self.get_info()).ready

    async def close(self) -> None:
        await self.client.close()
