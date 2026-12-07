import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic

from pydantic import ValidationError
from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.database.errors import (
    RETRYABLE_TRANSACTION_STATES,
    disconnected,
    sqlstate,
)
from app.semantic_index import repository
from app.semantic_index.embedding.contracts import EmbeddingService
from app.semantic_index.embedding.errors import (
    EmbeddingErrorCode,
    EmbeddingServiceError,
)
from app.semantic_index.embedding.schemas import EmbeddingResult, EmbeddingServiceInfo
from app.semantic_index.embedding.vectors import validate_vector
from app.semantic_index.model import (
    SemanticEmbeddingType as Kind,
)
from app.semantic_index.model import (
    SemanticEntityType as Entity,
)
from app.semantic_index.model import (
    SemanticIndexJobReason as Reason,
)
from app.semantic_index.model import (
    SemanticIndexJobStatus as JobStatus,
)
from app.semantic_index.model import (
    SemanticIndexRecord,
    SemanticModelRegistry,
)
from app.semantic_index.model import (
    SemanticIndexRecordStatus as RecordStatus,
)
from app.semantic_index.representations.builder import (
    SemanticRepresentationBuilder,
    Snapshot,
)
from app.semantic_index.representations.text import FORMAT_VERSION
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.semantic_index.vector_store.identity import point_id
from app.semantic_index.vector_store.schemas import (
    VectorCollectionSpecification,
    VectorRecord,
)

from .errors import IndexingCode, IndexingError
from .metrics import IndexingMetrics, NoopMetrics
from .providers import VectorStores, active_spec
from .queue import now, require_claim, retry_delay
from .resources import EntityLease, acquire_lease, offload
from .settings import WorkerSettings

logger = logging.getLogger(__name__)
SessionFactory = Callable[[], Session]


def transient_database_error(error: DBAPIError) -> bool:
    return disconnected(error) or sqlstate(error) in RETRYABLE_TRANSACTION_STATES | {
        "53300",
        "57P01",
        "57P02",
        "57P03",
    }


@dataclass(frozen=True)
class Claim:
    id: int
    entity_type: Entity
    entity_id: int
    kinds: frozenset[Kind]
    claimed_at: datetime
    deletion: bool


@dataclass(frozen=True)
class VectorReference:
    spec: VectorCollectionSpecification
    point_id: str


def validate_model(
    model: SemanticModelRegistry | None, info: EmbeddingServiceInfo
) -> None:
    if (
        model is None
        or model.model_id != info.model_id
        or model.model_revision != info.model_revision
        or model.embedding_dimensions != info.dimensions
        or model.distance_metric != "cosine"
        or not info.normalize
    ):
        raise IndexingError(IndexingCode.MODEL)


def reference(row: SemanticIndexRecord) -> VectorReference | None:
    if not row.vector_point_id:
        return None
    if not row.vector_collection or not row.preprocessing_version:
        raise IndexingError(IndexingCode.LEGACY)
    return VectorReference(
        VectorCollectionSpecification(
            collection_name=row.vector_collection,
            model_id=row.model_id,
            model_revision=row.model_revision,
            dimensions=row.embedding_dimensions,
            preprocessing_version=row.preprocessing_version,
        ),
        row.vector_point_id,
    )


class SemanticIndexJobProcessor:
    def __init__(
        self,
        sessions: SessionFactory,
        engine: Engine,
        settings: WorkerSettings,
        embedding: EmbeddingService,
        stores: VectorStores,
        builder: SemanticRepresentationBuilder,
        metrics: IndexingMetrics | None = None,
    ):
        self.sessions, self.engine, self.settings = sessions, engine, settings
        self.embedding, self.stores, self.builder = embedding, stores, builder
        self.metrics = metrics if metrics is not None else NoopMetrics()

    def _records(self, db: Session, claim: Claim) -> list[SemanticIndexRecord]:
        records = repository.get_for_entity(
            db, claim.entity_type, claim.entity_id, limit=1001
        )
        if len(records) > 1000:
            raise IndexingError(IndexingCode.CONFIGURATION)
        return records

    def _load_claim(self, job_id: int) -> Claim:
        with self.sessions() as db, db.begin():
            job = require_claim(db, job_id, self.settings.worker_id)
            if job.claimed_at is None or not job.requested_embedding_types:
                raise IndexingError(IndexingCode.REPRESENTATION)
            return Claim(
                job.id,
                job.entity_type,
                job.entity_id,
                frozenset(job.requested_embedding_types),
                job.claimed_at,
                job.reason == Reason.DELETE_ENTITY,
            )

    def _load(
        self, claim: Claim, info: EmbeddingServiceInfo
    ) -> tuple[Snapshot, tuple[Kind, ...], list[VectorReference]]:
        with self.sessions() as db, db.begin():
            require_claim(db, claim.id, self.settings.worker_id, claim.claimed_at)
            # A deletion must remain possible even if no active embedding model exists.
            if not claim.deletion:
                validate_model(repository.get_active_model_configuration(db), info)
            snapshot = (
                Snapshot((), "delete")
                if claim.deletion
                else self.builder.build(
                    db,
                    claim.entity_type,
                    claim.entity_id,
                    set(claim.kinds),
                )
            )
            records = self._records(db, claim)
            if not snapshot.representations:
                return (
                    snapshot,
                    (),
                    [ref for row in records if (ref := reference(row)) is not None],
                )
            spec = active_spec(info, self.stores)
            changed: list[Kind] = []
            obsolete: list[VectorReference] = []
            for item in snapshot.representations:
                expected = point_id(
                    claim.entity_type,
                    claim.entity_id,
                    item.embedding_type,
                    info.model_id,
                    info.model_revision or "",
                    info.preprocessing_version,
                )
                existing = next(
                    (
                        row
                        for row in records
                        if row.embedding_type == item.embedding_type
                        and row.model_id == info.model_id
                        and row.model_revision == info.model_revision
                    ),
                    None,
                )
                if (
                    existing is not None
                    and existing.status == RecordStatus.INDEXED
                    and existing.content_hash == item.content_hash
                    and existing.vector_point_id == expected
                    and existing.vector_collection == spec.collection_name
                    and existing.preprocessing_version == info.preprocessing_version
                ):
                    self.metrics.record("skipped")
                    logger.info(
                        "event=semantic_skipped worker_id=%s job_id=%s embedding_type=%s",
                        self.settings.worker_id,
                        claim.id,
                        item.embedding_type,
                    )
                    continue
                changed.append(item.embedding_type)
                if (
                    existing is not None
                    and existing.vector_point_id
                    and (
                        existing.vector_collection != spec.collection_name
                        or existing.vector_point_id != expected
                    )
                ):
                    old = reference(existing)
                    if old is not None:
                        obsolete.append(old)
            return snapshot, tuple(changed), obsolete

    async def _delete_references(self, references: list[VectorReference]) -> None:
        # Exact historical collections prevent deleting a different model's points.
        for ref in references:
            try:
                result = await self.stores.get(ref.spec).delete_points([ref.point_id])
                if not result.acknowledged:
                    raise IndexingError(IndexingCode.WRITE, retryable=True)
            except VectorStoreError as error:
                if error.code != VectorErrorCode.NOT_FOUND:
                    raise

    def _fresh(self, db: Session, claim: Claim, snapshot: Snapshot) -> None:
        current = self.builder.build(
            db, claim.entity_type, claim.entity_id, set(claim.kinds), lock=True
        )
        if current.version != snapshot.version:
            raise IndexingError(IndexingCode.SOURCE_CHANGED, retryable=True)

    def _persist(
        self,
        claim: Claim,
        snapshot: Snapshot,
        vectors: list[VectorRecord],
        spec: VectorCollectionSpecification,
        lease: EntityLease,
        *,
        final: bool,
    ) -> None:
        lease.require_owner()
        with self.sessions() as db, db.begin():
            job = require_claim(db, claim.id, self.settings.worker_id, claim.claimed_at)
            if not claim.deletion:
                self._fresh(db, claim, snapshot)
                model = repository.get_active_model_configuration(db)
                if model is None or (
                    model.model_id,
                    model.model_revision,
                    model.embedding_dimensions,
                ) != (
                    spec.model_id,
                    spec.model_revision,
                    spec.dimensions,
                ):
                    raise IndexingError(IndexingCode.MODEL)
            if not snapshot.representations:
                if final:
                    repository.mark_deleted_for_entity(
                        db, claim.entity_type, claim.entity_id
                    )
                    job.complete(completed_at=now())
                return
            for vector in vectors:
                existing = repository.get_representation(
                    db,
                    claim.entity_type,
                    claim.entity_id,
                    vector.embedding_type,
                    vector.model_id,
                    vector.model_revision,
                )
                if existing is not None and existing.status == RecordStatus.DELETED:
                    # A previously excluded entity can become discovery-eligible again.
                    existing.status = RecordStatus.PENDING
                tracked = repository.upsert_tracking_record(
                    db,
                    entity_type=vector.entity_type,
                    entity_id=vector.entity_id,
                    embedding_type=vector.embedding_type,
                    model_id=vector.model_id,
                    model_revision=vector.model_revision,
                    embedding_dimensions=vector.dimensions,
                    content_hash=vector.content_hash,
                    embedded_text=next(
                        item.text
                        for item in snapshot.representations
                        if item.embedding_type == vector.embedding_type
                    ),
                    source_updated_at=vector.source_updated_at,
                )
                tracked.vector_collection = spec.collection_name
                tracked.preprocessing_version = spec.preprocessing_version
                tracked.vector_point_id = vector.point_id
                tracked.vector_store = self.stores.backend_id
                if final:
                    tracked.mark_indexed(
                        vector_store=tracked.vector_store or "",
                        vector_point_id=vector.point_id,
                    )
                else:
                    # Persist the write intent before external I/O so deletion/recovery
                    # can locate a vector even after a crash before finalization.
                    tracked.status = RecordStatus.PENDING
            if final:
                for old in self._records(db, claim):
                    if old.embedding_type in claim.kinds and (
                        old.model_id,
                        old.model_revision,
                    ) != (spec.model_id, spec.model_revision):
                        if old.status != RecordStatus.DELETED:
                            old.mark_stale()
                job.complete(completed_at=now())

    async def _index(self, claim: Claim, lease: EntityLease) -> None:
        info = await self.embedding.get_info()
        spec = active_spec(info, self.stores)
        snapshot, changed, obsolete = await offload(lambda: self._load(claim, info))
        if not snapshot.representations:
            await self._delete_references(obsolete)
            await offload(
                lambda: self._persist(claim, snapshot, [], spec, lease, final=True)
            )
            return
        store = self.stores.get(spec)
        # Readiness is read-only. Provisioning is an explicit administrative action.
        if not await store.is_ready():
            raise IndexingError(IndexingCode.WRITE, retryable=True)
        selected = [
            item for item in snapshot.representations if item.embedding_type in changed
        ]
        embeddings: list[EmbeddingResult] = []
        batch_size = min(self.settings.embedding_batch_size, info.max_batch_size)
        for start in range(0, len(selected), batch_size):
            batch = selected[start : start + batch_size]
            result = await self.embedding.embed_documents(
                tuple(item.text for item in batch)
            )
            if (
                result.count != len(batch)
                or len(result.embeddings) != len(batch)
                or (
                    result.model_id,
                    result.model_revision,
                    result.preprocessing_version,
                )
                != (
                    spec.model_id,
                    spec.model_revision,
                    spec.preprocessing_version,
                )
            ):
                raise IndexingError(IndexingCode.EMBEDDING)
            for item in result.embeddings:
                if (
                    item.dimensions != spec.dimensions
                    or not item.normalized
                    or (item.model_id, item.model_revision, item.preprocessing_version)
                    != (
                        spec.model_id,
                        spec.model_revision,
                        spec.preprocessing_version,
                    )
                ):
                    raise IndexingError(IndexingCode.EMBEDDING)
                validate_vector(item.vector, spec.dimensions)
            embeddings.extend(result.embeddings)
        vectors = [
            VectorRecord(
                point_id=point_id(
                    claim.entity_type,
                    claim.entity_id,
                    item.embedding_type,
                    spec.model_id,
                    spec.model_revision,
                    spec.preprocessing_version,
                ),
                vector=embedding.vector,
                entity_type=claim.entity_type,
                entity_id=claim.entity_id,
                embedding_type=item.embedding_type,
                model_id=spec.model_id,
                model_revision=spec.model_revision,
                dimensions=spec.dimensions,
                preprocessing_version=spec.preprocessing_version,
                builder_id=f"marketplace.{claim.entity_type}",
                builder_version=FORMAT_VERSION,
                content_hash=item.content_hash,
                source_updated_at=item.source_updated_at,
                indexed_at=now().replace(tzinfo=item.source_updated_at.tzinfo),
                metadata=item.payload,
            )
            for item, embedding in zip(selected, embeddings, strict=True)
        ]
        await offload(lease.require_owner)
        await self._delete_references(obsolete)
        await offload(
            lambda: self._persist(claim, snapshot, vectors, spec, lease, final=False)
        )
        if vectors:
            result = await store.upsert(vectors)
            if not result.acknowledged or result.submitted != len(vectors):
                raise IndexingError(IndexingCode.WRITE, retryable=True)
            self.metrics.record("embeddings", len(vectors))
            self.metrics.record("upserts", len(vectors))
            logger.info(
                "event=semantic_upserted worker_id=%s job_id=%s count=%s",
                self.settings.worker_id,
                claim.id,
                len(vectors),
            )
        await offload(
            lambda: self._persist(claim, snapshot, vectors, spec, lease, final=True)
        )

    def _failure(
        self, claim: Claim, code: str, retryable: bool, *, mark_records: bool = False
    ) -> None:
        with self.sessions() as db, db.begin():
            job = require_claim(db, claim.id, self.settings.worker_id, claim.claimed_at)
            if retryable:
                job.reschedule(
                    available_at=now()
                    + timedelta(seconds=retry_delay(job.attempt_count, self.settings)),
                    sanitized_error=code[:200],
                )
            else:
                job.fail(code[:200])
            if mark_records:
                for row in self._records(db, claim):
                    if (
                        row.embedding_type in claim.kinds
                        and row.status == RecordStatus.PENDING
                    ):
                        if code == IndexingCode.SOURCE_CHANGED:
                            row.mark_stale()
                        else:
                            row.mark_failed(code[:200])
            event = "retried" if job.status == JobStatus.PENDING else "failed"
            self.metrics.record(event)
            logger.warning(
                "event=semantic_%s worker_id=%s job_id=%s entity_type=%s entity_id=%s attempt_count=%s error_code=%s",
                event,
                self.settings.worker_id,
                job.id,
                job.entity_type,
                job.entity_id,
                job.attempt_count,
                code,
            )

    async def process(self, job_id: int) -> None:
        started = monotonic()
        claim: Claim | None = None
        lease: EntityLease | None = None

        def acquire() -> None:
            nonlocal lease
            if claim is None:
                raise IndexingError(IndexingCode.CLAIM_LOST)
            lease = acquire_lease(self.engine, claim.entity_type, claim.entity_id)

        try:
            claim = await offload(lambda: self._load_claim(job_id))
            await offload(acquire)
            if lease is None:
                raise IndexingError(IndexingCode.CLAIM_LOST)
            logger.info(
                "event=semantic_started worker_id=%s job_id=%s entity_type=%s entity_id=%s",
                self.settings.worker_id,
                claim.id,
                claim.entity_type,
                claim.entity_id,
            )
            await self._index(claim, lease)
            self.metrics.record("completed")
            logger.info(
                "event=semantic_completed worker_id=%s job_id=%s duration_ms=%.0f",
                self.settings.worker_id,
                claim.id,
                (monotonic() - started) * 1000,
            )
        except Exception as error:
            # Isolate job failures without logging third-party payloads/SQL parameters.
            # Cancellation is a BaseException and intentionally leaves the lease recoverable.
            if isinstance(error, IndexingError):
                code, retryable = error.code.value, error.retryable
                if error.code == IndexingCode.CLAIM_LOST:
                    logger.warning(
                        "event=semantic_claim_lost worker_id=%s job_id=%s",
                        self.settings.worker_id,
                        job_id,
                    )
                    return
            elif isinstance(error, EmbeddingServiceError):
                code = error.code.value
                retryable = error.code in {
                    EmbeddingErrorCode.CAPACITY,
                    EmbeddingErrorCode.BACKEND,
                    EmbeddingErrorCode.MODEL_NOT_READY,
                }
            elif isinstance(error, VectorStoreError):
                code = error.code.value
                retryable = error.code in {
                    VectorErrorCode.TIMEOUT,
                    VectorErrorCode.CONNECTION,
                    VectorErrorCode.UNAVAILABLE,
                }
            elif isinstance(error, DBAPIError):
                retryable = transient_database_error(error)
                code = (
                    "semantic_transient" if retryable else "semantic_database_invalid"
                )
            elif isinstance(error, TimeoutError):
                code, retryable = "semantic_transient", True
            elif isinstance(error, (ValidationError, ValueError)):
                code, retryable = "semantic_invalid_data", False
            else:
                code, retryable = "semantic_unexpected", False
            if claim is None:
                logger.error(
                    "event=semantic_claim_read_failed worker_id=%s job_id=%s error_code=%s",
                    self.settings.worker_id,
                    job_id,
                    code,
                )
                return
            try:
                if lease is not None:
                    await offload(lease.require_owner)
                await offload(
                    lambda: self._failure(
                        claim, code, retryable, mark_records=lease is not None
                    )
                )
            except (DBAPIError, IndexingError):
                logger.error(
                    "event=semantic_failure_recording_failed worker_id=%s job_id=%s",
                    self.settings.worker_id,
                    job_id,
                )
        finally:
            if lease is not None:
                await offload(lease.close)
            self.metrics.record("duration_seconds", monotonic() - started)
