"""Semantic-index persistence and MySQL locking against isolated test databases."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from time import sleep
from uuid import uuid4

import pytest
from sqlalchemy import delete, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.core.database.session import SessionLocal, engine
from app.semantic_index.model import (
    SemanticDistanceMetric,
    SemanticEmbeddingType,
    SemanticEntityType,
    SemanticIndexJob,
    SemanticIndexJobReason,
    SemanticIndexJobStatus,
    SemanticIndexRecord,
    SemanticIndexRecordStatus,
    SemanticModelRegistry,
)
from app.semantic_index.repository import (
    activate_model_configuration,
    cancel_job,
    claim_next_jobs,
    create_job,
    create_model_configuration,
    get_active_model_configuration,
    get_for_entity,
    get_job,
    get_model_configuration,
    get_representation,
    list_by_status,
    mark_completed,
    mark_deleted_for_entity,
    mark_failed,
    mark_indexed,
    mark_job_failed,
    mark_pending,
    mark_stale,
    recover_abandoned_jobs,
    reschedule_for_retry,
    supersede_redundant_pending_jobs,
    upsert_tracking_record,
)

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@pytest.fixture(autouse=True)
def isolate_semantic_catalogue(committed_catalogue, monkeypatch: pytest.MonkeyPatch):
    # Queue-wide claiming must never consume another feature's publication jobs.
    monkeypatch.setattr(__name__ + ".engine", committed_catalogue)


@pytest.fixture
def db(isolate_semantic_catalogue) -> Generator[Session, None, None]:
    with SessionLocal() as session:
        try:
            yield session
        finally:
            session.rollback()


def _entity_id() -> int:
    return uuid4().int % 1_000_000_000 + 1


def _record(
    db: Session,
    *,
    entity_id: int,
    embedding_type: SemanticEmbeddingType = SemanticEmbeddingType.CORE,
    revision: str = "revision-1",
    content_hash: str = "a" * 64,
    embedded_text: str = "normalized test text",
) -> SemanticIndexRecord:
    return upsert_tracking_record(
        db,
        entity_type=SemanticEntityType.DATA_PRODUCT,
        entity_id=entity_id,
        embedding_type=embedding_type,
        model_id="example/model",
        model_revision=revision,
        embedding_dimensions=768,
        content_hash=content_hash,
        embedded_text=embedded_text,
        source_updated_at=datetime(2026, 1, 1),
    )


def _job(
    db: Session,
    *,
    entity_id: int,
    requested: tuple[SemanticEmbeddingType, ...] = (SemanticEmbeddingType.CORE,),
    reason: SemanticIndexJobReason = SemanticIndexJobReason.ENTITY_UPDATED,
    priority: int = 0,
    max_attempts: int = 3,
    available_at: datetime | None = None,
    correlation_id: str | None = None,
) -> SemanticIndexJob:
    return create_job(
        db,
        entity_type=SemanticEntityType.DATA_PRODUCT,
        entity_id=entity_id,
        requested_embedding_types=requested,
        reason=reason,
        priority=priority,
        max_attempts=max_attempts,
        available_at=available_at,
        correlation_id=correlation_id,
    )


def test_tracking_record_upsert_status_and_revision_coexistence(db: Session) -> None:
    entity_id = _entity_id()
    first = _record(db, entity_id=entity_id)
    same = _record(db, entity_id=entity_id)
    context = _record(
        db, entity_id=entity_id, embedding_type=SemanticEmbeddingType.CONTEXT
    )
    newer_revision = _record(db, entity_id=entity_id, revision="revision-2")

    assert first.id == same.id
    assert context.id != first.id
    assert newer_revision.id != first.id
    assert len(get_for_entity(db, SemanticEntityType.DATA_PRODUCT, entity_id)) == 3
    fetched = get_representation(
        db,
        SemanticEntityType.DATA_PRODUCT,
        entity_id,
        SemanticEmbeddingType.CORE,
        "example/model",
        "revision-1",
    )
    assert fetched is not None
    assert fetched.id == first.id

    indexed = mark_indexed(
        db, first.id, vector_store="qdrant", vector_point_id="stable-point-id"
    )
    assert indexed.status == SemanticIndexRecordStatus.INDEXED
    stale = _record(
        db,
        entity_id=entity_id,
        content_hash="b" * 64,
        embedded_text="changed normalized text",
    )
    assert stale.id == first.id
    assert stale.status == SemanticIndexRecordStatus.STALE
    assert stale.vector_point_id == "stable-point-id"


def test_record_status_repository_methods(db: Session) -> None:
    entity_id = _entity_id()
    failed = _record(db, entity_id=entity_id)
    context = _record(
        db, entity_id=entity_id, embedding_type=SemanticEmbeddingType.CONTEXT
    )

    assert mark_failed(db, failed.id, sanitized_error="safe diagnostic").status == (
        SemanticIndexRecordStatus.FAILED
    )
    assert list_by_status(db, SemanticIndexRecordStatus.FAILED) == [failed]
    assert mark_pending(db, failed.id).status == SemanticIndexRecordStatus.PENDING
    assert mark_stale(db, context.id).status == SemanticIndexRecordStatus.STALE
    assert mark_deleted_for_entity(db, SemanticEntityType.DATA_PRODUCT, entity_id) == 2
    assert failed.status == context.status == SemanticIndexRecordStatus.DELETED


def test_record_and_model_revision_constraints(db: Session) -> None:
    entity_id = _entity_id()
    existing = _record(db, entity_id=entity_id)
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            SemanticIndexRecord(
                entity_type=SemanticEntityType.DATA_PRODUCT,
                entity_id=entity_id,
                embedding_type=SemanticEmbeddingType.CORE,
                model_id="example/model",
                model_revision="revision-1",
                embedding_dimensions=768,
                content_hash="c" * 64,
                embedded_text="duplicate",
                source_updated_at=datetime(2026, 1, 1),
            )
        )
        db.flush()
    assert db.get(SemanticIndexRecord, existing.id) is not None

    configuration = create_model_configuration(
        db,
        model_id="example/registry-model",
        model_revision="pinned-1",
        model_path="models/registry-model",
        embedding_dimensions=768,
        distance_metric=SemanticDistanceMetric.COSINE,
        provider="onnx",
    )
    assert configuration.configuration_json == {}
    fetched_configuration = get_model_configuration(
        db, "example/registry-model", "pinned-1"
    )
    assert fetched_configuration is not None
    assert fetched_configuration.id == configuration.id
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            SemanticModelRegistry(
                model_id="example/registry-model",
                model_revision="pinned-1",
                model_path="models/duplicate",
                embedding_dimensions=768,
                distance_metric=SemanticDistanceMetric.COSINE,
                provider="onnx",
                configuration_json={},
                is_active=False,
            )
        )
        db.flush()

    default_configuration = SemanticModelRegistry(
        model_id="example/defaulted-model",
        model_revision="pinned-1",
        model_path="models/defaulted",
        embedding_dimensions=768,
        distance_metric=SemanticDistanceMetric.COSINE,
        provider="onnx",
    )
    db.add(default_configuration)
    db.flush()
    assert default_configuration.configuration_json == {}
    assert not default_configuration.is_active


def test_positive_dimension_and_attempt_constraints_are_enforced(db: Session) -> None:
    with pytest.raises(DBAPIError), db.begin_nested():
        db.add(
            SemanticIndexRecord(
                entity_type=SemanticEntityType.DATA_PRODUCT,
                entity_id=_entity_id(),
                embedding_type=SemanticEmbeddingType.CORE,
                model_id="example/model",
                model_revision="revision-1",
                embedding_dimensions=0,
                content_hash="d" * 64,
                embedded_text="invalid dimension",
                source_updated_at=datetime(2026, 1, 1),
            )
        )
        db.flush()

    with pytest.raises(DBAPIError), db.begin_nested():
        db.add(
            SemanticIndexJob(
                entity_type=SemanticEntityType.DATA_PRODUCT,
                entity_id=_entity_id(),
                requested_embedding_types=[SemanticEmbeddingType.CORE],
                reason=SemanticIndexJobReason.ENTITY_CREATED,
                attempt_count=-1,
                max_attempts=3,
                available_at=datetime(2026, 1, 1),
            )
        )
        db.flush()

    with pytest.raises(DBAPIError), db.begin_nested():
        db.add(
            SemanticIndexJob(
                entity_type=SemanticEntityType.DATA_PRODUCT,
                entity_id=_entity_id(),
                requested_embedding_types=[SemanticEmbeddingType.CORE],
                reason=SemanticIndexJobReason.ENTITY_CREATED,
                attempt_count=0,
                max_attempts=0,
                available_at=datetime(2026, 1, 1),
            )
        )
        db.flush()


def test_job_creation_eligibility_priority_and_future_schedule(db: Session) -> None:
    entity_id = _entity_id()
    now = datetime.now(UTC).replace(tzinfo=None)
    low = _job(
        db, entity_id=entity_id, priority=1, available_at=now - timedelta(minutes=1)
    )
    high = _job(
        db, entity_id=entity_id, priority=9, available_at=now - timedelta(minutes=1)
    )
    future = _job(
        db, entity_id=entity_id, priority=99, available_at=now + timedelta(hours=1)
    )
    assert get_job(db, high.id) is high

    claimed = claim_next_jobs(db, claimed_by="semantic-worker-1", batch_size=5, now=now)
    assert [job.id for job in claimed] == [high.id, low.id]
    assert all(job.status == SemanticIndexJobStatus.PROCESSING for job in claimed)
    assert future.status == SemanticIndexJobStatus.PENDING


def test_job_terminal_states_and_pending_cancellation(db: Session) -> None:
    entity_id = _entity_id()
    now = datetime.now(UTC).replace(tzinfo=None)
    completed = _job(db, entity_id=entity_id, available_at=now - timedelta(seconds=1))
    failed = _job(db, entity_id=entity_id, available_at=now - timedelta(seconds=1))
    cancelled = _job(db, entity_id=entity_id, available_at=now + timedelta(hours=1))

    claimed = claim_next_jobs(db, claimed_by="terminal-worker", batch_size=2, now=now)
    assert set(job.id for job in claimed) == {completed.id, failed.id}
    mark_completed(db, completed.id, completed_at=now)
    mark_job_failed(db, failed.id, sanitized_error="safe diagnostic")
    cancel_job(db, cancelled.id)
    assert completed.status == SemanticIndexJobStatus.COMPLETED
    assert failed.status == SemanticIndexJobStatus.FAILED
    assert cancelled.status == SemanticIndexJobStatus.CANCELLED


def test_retries_and_abandoned_claim_recovery(db: Session) -> None:
    entity_id = _entity_id()
    now = datetime(2026, 4, 1)
    job = _job(
        db,
        entity_id=entity_id,
        max_attempts=2,
        available_at=now - timedelta(minutes=1),
    )
    assert claim_next_jobs(db, claimed_by="worker-retry", batch_size=1, now=now) == [
        job
    ]
    retry_at = now + timedelta(minutes=5)
    reschedule_for_retry(
        db, job.id, available_at=retry_at, sanitized_error="temporary failure"
    )
    assert job.status == SemanticIndexJobStatus.PENDING
    assert job.available_at == retry_at
    assert job.attempt_count == 1

    claim_next_jobs(db, claimed_by="worker-retry", batch_size=1, now=retry_at)
    assert (
        recover_abandoned_jobs(
            db,
            stale_claim_cutoff=retry_at + timedelta(seconds=1),
            now=retry_at + timedelta(minutes=1),
        )
        == 1
    )
    assert job.status == SemanticIndexJobStatus.FAILED
    assert job.last_error == "Worker claim expired before the job completed"


def test_only_covered_pending_jobs_are_superseded(db: Session) -> None:
    entity_id = _entity_id()
    older_core = _job(db, entity_id=entity_id)
    older_context = _job(
        db, entity_id=entity_id, requested=(SemanticEmbeddingType.CONTEXT,)
    )
    deletion = _job(
        db,
        entity_id=entity_id,
        reason=SemanticIndexJobReason.DELETE_ENTITY,
    )
    processing = _job(db, entity_id=entity_id)
    processing.claim(worker_id="busy-worker", claimed_at=datetime(2026, 1, 1))
    completed = _job(db, entity_id=entity_id)
    completed.claim(worker_id="finished-worker", claimed_at=datetime(2026, 1, 1))
    completed.complete(completed_at=datetime(2026, 1, 1, 0, 1))
    newer = _job(
        db,
        entity_id=entity_id,
        requested=(SemanticEmbeddingType.CORE,),
    )
    assert supersede_redundant_pending_jobs(db, newer) == 1
    assert older_core.status == SemanticIndexJobStatus.SUPERSEDED
    assert older_context.status == SemanticIndexJobStatus.PENDING
    assert deletion.status == SemanticIndexJobStatus.PENDING
    assert processing.status == SemanticIndexJobStatus.PROCESSING
    assert completed.status == SemanticIndexJobStatus.COMPLETED


def test_active_model_switch_is_atomic_with_one_active_configuration(
    db: Session,
) -> None:
    first = create_model_configuration(
        db,
        model_id="example/model",
        model_revision="revision-1",
        model_path="models/revision-1",
        embedding_dimensions=768,
        distance_metric=SemanticDistanceMetric.COSINE,
        provider="onnx",
    )
    second = create_model_configuration(
        db,
        model_id="example/model",
        model_revision="revision-2",
        model_path="models/revision-2",
        embedding_dimensions=1024,
        distance_metric=SemanticDistanceMetric.COSINE,
        provider="onnx",
    )
    assert get_active_model_configuration(db) is None
    activate_model_configuration(db, first.id)
    assert first.is_active
    activate_model_configuration(db, second.id)
    assert not first.is_active
    assert second.is_active
    active_configuration = get_active_model_configuration(db)
    assert active_configuration is not None
    assert active_configuration.id == second.id
    # Operators must be able to roll back to an older model without a slot conflict.
    activate_model_configuration(db, first.id)
    assert first.is_active and not second.is_active
    with pytest.raises(IntegrityError), db.begin_nested():
        second.is_active = True
        db.flush()


def test_two_workers_cannot_claim_the_same_job() -> None:
    # PostgreSQL 16 SKIP LOCKED is exercised rather than silently bypassing the worker race.
    with engine.connect() as connection:
        assert int(connection.scalar(text("SHOW server_version_num"))) >= 160000

    correlation_id = f"semantic-race-{uuid4().hex}"
    now = datetime.now(UTC).replace(tzinfo=None)
    with SessionLocal() as db, db.begin():
        job = _job(
            db,
            entity_id=_entity_id(),
            available_at=now - timedelta(seconds=1),
            correlation_id=correlation_id,
        )
        job_id = job.id
    barrier = Barrier(2)

    def claim(worker_id: str) -> list[int]:
        with SessionLocal() as db, db.begin():
            barrier.wait(timeout=5)
            jobs = claim_next_jobs(db, claimed_by=worker_id, batch_size=1, now=now)
            sleep(0.1)
            return [claimed.id for claimed in jobs]

    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            claims = list(workers.map(claim, ("worker-a", "worker-b")))
        assert sum(len(result) for result in claims) == 1
        with SessionLocal() as db:
            claimed_job = db.get(SemanticIndexJob, job_id)
            assert claimed_job is not None
            assert claimed_job.status == SemanticIndexJobStatus.PROCESSING
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(
                delete(SemanticIndexJob).where(
                    SemanticIndexJob.correlation_id == correlation_id
                )
            )
