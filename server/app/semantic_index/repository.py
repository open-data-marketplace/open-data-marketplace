"""Persistence operations for semantic representations and indexing jobs."""

from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import semantic_index_job_settings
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
    validate_content_hash,
)


def _utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _lock_record(db: Session, record_id: int) -> SemanticIndexRecord:
    record = db.scalar(
        select(SemanticIndexRecord)
        .where(SemanticIndexRecord.id == record_id)
        .with_for_update()
    )
    if record is None:
        raise LookupError(f"Semantic index record {record_id} does not exist")
    return record


def _lock_job(db: Session, job_id: int) -> SemanticIndexJob:
    job = db.scalar(
        select(SemanticIndexJob).where(SemanticIndexJob.id == job_id).with_for_update()
    )
    if job is None:
        raise LookupError(f"Semantic index job {job_id} does not exist")
    return job


def get_for_entity(
    db: Session,
    entity_type: SemanticEntityType,
    entity_id: int,
    *,
    limit: int | None = None,
) -> list[SemanticIndexRecord]:
    if limit is not None and not 1 <= limit <= 1001:
        raise ValueError("limit must be between 1 and 1001")
    return list(
        db.scalars(
            select(SemanticIndexRecord)
            .where(
                SemanticIndexRecord.entity_type == entity_type,
                SemanticIndexRecord.entity_id == entity_id,
            )
            .order_by(
                SemanticIndexRecord.embedding_type,
                SemanticIndexRecord.model_id,
                SemanticIndexRecord.model_revision,
            )
            .limit(limit)
        )
    )


def get_representation(
    db: Session,
    entity_type: SemanticEntityType,
    entity_id: int,
    embedding_type: SemanticEmbeddingType,
    model_id: str,
    model_revision: str,
) -> SemanticIndexRecord | None:
    return db.scalar(
        select(SemanticIndexRecord).where(
            SemanticIndexRecord.entity_type == entity_type,
            SemanticIndexRecord.entity_id == entity_id,
            SemanticIndexRecord.embedding_type == embedding_type,
            SemanticIndexRecord.model_id == model_id,
            SemanticIndexRecord.model_revision == model_revision,
        )
    )


def upsert_tracking_record(
    db: Session,
    *,
    entity_type: SemanticEntityType,
    entity_id: int,
    embedding_type: SemanticEmbeddingType,
    model_id: str,
    model_revision: str,
    embedding_dimensions: int,
    content_hash: str,
    embedded_text: str,
    source_updated_at: datetime,
) -> SemanticIndexRecord:
    """Create or refresh tracking metadata without replacing a vector itself."""
    validate_content_hash(content_hash)

    record = get_representation(
        db, entity_type, entity_id, embedding_type, model_id, model_revision
    )
    if record is None:
        record = SemanticIndexRecord(
            entity_type=entity_type,
            entity_id=entity_id,
            embedding_type=embedding_type,
            model_id=model_id,
            model_revision=model_revision,
            embedding_dimensions=embedding_dimensions,
            content_hash=content_hash,
            embedded_text=embedded_text,
            source_updated_at=_utc_naive(source_updated_at),
        )
        db.add(record)
    else:
        content_changed = (
            record.content_hash != content_hash
            or record.embedded_text != embedded_text
            or record.embedding_dimensions != embedding_dimensions
        )
        if record.status == SemanticIndexRecordStatus.DELETED and content_changed:
            raise ValueError("A deleted semantic record cannot be refreshed")
        record.embedding_dimensions = embedding_dimensions
        record.content_hash = content_hash
        record.embedded_text = embedded_text
        record.source_updated_at = _utc_naive(source_updated_at)
        if content_changed:
            record.mark_stale()
    db.flush()
    return record


def list_by_status(
    db: Session,
    status: SemanticIndexRecordStatus,
    *,
    limit: int = 100,
    offset: int = 0,
) -> list[SemanticIndexRecord]:
    if limit < 1 or offset < 0:
        raise ValueError("limit must be positive and offset cannot be negative")
    return list(
        db.scalars(
            select(SemanticIndexRecord)
            .where(SemanticIndexRecord.status == status)
            .order_by(SemanticIndexRecord.updated_at.desc(), SemanticIndexRecord.id)
            .limit(limit)
            .offset(offset)
        )
    )


def mark_pending(db: Session, record_id: int) -> SemanticIndexRecord:
    record = _lock_record(db, record_id)
    record.mark_pending()
    db.flush()
    return record


def mark_indexed(
    db: Session,
    record_id: int,
    *,
    vector_store: str,
    vector_point_id: str,
    indexed_at: datetime | None = None,
) -> SemanticIndexRecord:
    record = _lock_record(db, record_id)
    record.mark_indexed(
        vector_store=vector_store,
        vector_point_id=vector_point_id,
        indexed_at=indexed_at or _utcnow(),
    )
    db.flush()
    return record


def mark_failed(
    db: Session, record_id: int, *, sanitized_error: str
) -> SemanticIndexRecord:
    record = _lock_record(db, record_id)
    record.mark_failed(sanitized_error)
    db.flush()
    return record


def mark_stale(db: Session, record_id: int) -> SemanticIndexRecord:
    record = _lock_record(db, record_id)
    record.mark_stale()
    db.flush()
    return record


def mark_deleted_for_entity(
    db: Session, entity_type: SemanticEntityType, entity_id: int
) -> int:
    records = list(
        db.scalars(
            select(SemanticIndexRecord)
            .where(
                SemanticIndexRecord.entity_type == entity_type,
                SemanticIndexRecord.entity_id == entity_id,
            )
            .with_for_update()
        )
    )
    for record in records:
        record.mark_deleted()
    db.flush()
    return len(records)


def create_job(
    db: Session,
    *,
    entity_type: SemanticEntityType,
    entity_id: int,
    requested_embedding_types: Sequence[SemanticEmbeddingType | str],
    reason: SemanticIndexJobReason,
    priority: int = 0,
    max_attempts: int | None = None,
    available_at: datetime | None = None,
    correlation_id: str | None = None,
) -> SemanticIndexJob:
    requested_types = [
        SemanticEmbeddingType(value) for value in requested_embedding_types
    ]
    if not requested_types:
        raise ValueError("At least one requested embedding type is required")
    if len(requested_types) != len(set(requested_types)):
        raise ValueError("Requested embedding types must be unique")
    selected_max_attempts = (
        max_attempts
        if max_attempts is not None
        else semantic_index_job_settings().max_attempts
    )
    if selected_max_attempts < 1:
        raise ValueError("max_attempts must be positive")

    job = SemanticIndexJob(
        entity_type=entity_type,
        entity_id=entity_id,
        requested_embedding_types=requested_types,
        reason=reason,
        priority=priority,
        max_attempts=selected_max_attempts,
        available_at=_utc_naive(available_at or _utcnow()),
        correlation_id=correlation_id,
    )
    db.add(job)
    db.flush()
    return job


def get_job(db: Session, job_id: int) -> SemanticIndexJob | None:
    return db.get(SemanticIndexJob, job_id)


def list_jobs(
    db: Session,
    *,
    status: SemanticIndexJobStatus | None = None,
    entity_type: SemanticEntityType | None = None,
    entity_id: int | None = None,
    correlation_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[SemanticIndexJob]:
    if limit < 1 or offset < 0:
        raise ValueError("limit must be positive and offset cannot be negative")
    statement = select(SemanticIndexJob)
    if status is not None:
        statement = statement.where(SemanticIndexJob.status == status)
    if entity_type is not None:
        statement = statement.where(SemanticIndexJob.entity_type == entity_type)
    if entity_id is not None:
        statement = statement.where(SemanticIndexJob.entity_id == entity_id)
    if correlation_id is not None:
        statement = statement.where(SemanticIndexJob.correlation_id == correlation_id)
    return list(
        db.scalars(
            statement.order_by(SemanticIndexJob.created_at.desc(), SemanticIndexJob.id)
            .limit(limit)
            .offset(offset)
        )
    )


def find_pending_jobs_for_entity(
    db: Session, entity_type: SemanticEntityType, entity_id: int
) -> list[SemanticIndexJob]:
    return list(
        db.scalars(
            select(SemanticIndexJob)
            .where(
                SemanticIndexJob.entity_type == entity_type,
                SemanticIndexJob.entity_id == entity_id,
                SemanticIndexJob.status == SemanticIndexJobStatus.PENDING,
            )
            .order_by(SemanticIndexJob.created_at, SemanticIndexJob.id)
        )
    )


def supersede_redundant_pending_jobs(db: Session, newer_job: SemanticIndexJob) -> int:
    """Supersede only same-entity pending work fully covered by a newer request."""
    if newer_job.status != SemanticIndexJobStatus.PENDING:
        raise ValueError("Only a pending job can supersede older queued work")
    requested = set(newer_job.requested_embedding_types)
    candidates = list(
        db.scalars(
            select(SemanticIndexJob)
            .where(
                SemanticIndexJob.entity_type == newer_job.entity_type,
                SemanticIndexJob.entity_id == newer_job.entity_id,
                SemanticIndexJob.status == SemanticIndexJobStatus.PENDING,
                SemanticIndexJob.id != newer_job.id,
            )
            .with_for_update()
        )
    )
    superseded = 0
    for candidate in candidates:
        old_is_deletion = candidate.reason == SemanticIndexJobReason.DELETE_ENTITY
        new_is_deletion = newer_job.reason == SemanticIndexJobReason.DELETE_ENTITY
        if old_is_deletion != new_is_deletion:
            continue
        if set(candidate.requested_embedding_types).issubset(requested):
            candidate.supersede()
            superseded += 1
    db.flush()
    return superseded


def claim_next_jobs(
    db: Session,
    *,
    claimed_by: str,
    batch_size: int,
    now: datetime | None = None,
) -> list[SemanticIndexJob]:
    """Claim eligible jobs with PostgreSQL row locks held until the caller commits."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    if not claimed_by.strip():
        raise ValueError("claimed_by is required")
    claimed_at = _utc_naive(now or _utcnow())
    jobs = list(
        db.scalars(
            select(SemanticIndexJob)
            .where(
                SemanticIndexJob.status == SemanticIndexJobStatus.PENDING,
                SemanticIndexJob.available_at <= claimed_at,
            )
            .order_by(
                SemanticIndexJob.priority.desc(),
                SemanticIndexJob.created_at,
                SemanticIndexJob.id,
            )
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
    )
    for job in jobs:
        job.claim(worker_id=claimed_by, claimed_at=claimed_at)
    db.flush()
    return jobs


def mark_completed(
    db: Session, job_id: int, *, completed_at: datetime | None = None
) -> SemanticIndexJob:
    job = _lock_job(db, job_id)
    job.complete(completed_at=_utc_naive(completed_at or _utcnow()))
    db.flush()
    return job


def reschedule_for_retry(
    db: Session,
    job_id: int,
    *,
    available_at: datetime,
    sanitized_error: str,
) -> SemanticIndexJob:
    job = _lock_job(db, job_id)
    job.reschedule(
        available_at=_utc_naive(available_at), sanitized_error=sanitized_error
    )
    db.flush()
    return job


def mark_job_failed(
    db: Session, job_id: int, *, sanitized_error: str
) -> SemanticIndexJob:
    job = _lock_job(db, job_id)
    job.fail(sanitized_error)
    db.flush()
    return job


def cancel_job(
    db: Session, job_id: int, *, worker_id: str | None = None
) -> SemanticIndexJob:
    job = _lock_job(db, job_id)
    job.cancel(worker_id=worker_id)
    db.flush()
    return job


def recover_abandoned_jobs(
    db: Session,
    *,
    stale_claim_cutoff: datetime,
    now: datetime | None = None,
) -> int:
    """Return expired claims to the queue or fail jobs that exhausted attempts."""
    cutoff = _utc_naive(stale_claim_cutoff)
    current_time = _utc_naive(now or _utcnow())
    jobs = list(
        db.scalars(
            select(SemanticIndexJob)
            .where(
                SemanticIndexJob.status == SemanticIndexJobStatus.PROCESSING,
                SemanticIndexJob.claimed_at.is_not(None),
                SemanticIndexJob.claimed_at < cutoff,
            )
            .order_by(SemanticIndexJob.claimed_at, SemanticIndexJob.id)
            .with_for_update(skip_locked=True)
        )
    )
    for job in jobs:
        job.reschedule(
            available_at=current_time,
            sanitized_error="Worker claim expired before the job completed",
        )
    db.flush()
    return len(jobs)


def create_model_configuration(
    db: Session,
    *,
    model_id: str,
    model_revision: str,
    model_path: str,
    embedding_dimensions: int,
    distance_metric: SemanticDistanceMetric,
    provider: str,
    configuration_json: dict[str, JsonValue] | None = None,
) -> SemanticModelRegistry:
    configuration = SemanticModelRegistry(
        model_id=model_id,
        model_revision=model_revision,
        model_path=model_path,
        embedding_dimensions=embedding_dimensions,
        distance_metric=distance_metric,
        provider=provider,
        configuration_json=configuration_json or {},
    )
    db.add(configuration)
    db.flush()
    return configuration


def get_model_configuration(
    db: Session, model_id: str, model_revision: str
) -> SemanticModelRegistry | None:
    return db.scalar(
        select(SemanticModelRegistry).where(
            SemanticModelRegistry.model_id == model_id,
            SemanticModelRegistry.model_revision == model_revision,
        )
    )


def get_active_model_configuration(db: Session) -> SemanticModelRegistry | None:
    return db.scalar(
        select(SemanticModelRegistry).where(SemanticModelRegistry.active_slot == 1)
    )


def activate_model_configuration(
    db: Session, configuration_id: int
) -> SemanticModelRegistry:
    """Switch the active model under row locks; the unique active slot is the guard."""
    configurations = list(
        db.scalars(
            select(SemanticModelRegistry)
            .order_by(SemanticModelRegistry.id)
            .with_for_update()
        )
    )
    selected = next(
        (
            configuration
            for configuration in configurations
            if configuration.id == configuration_id
        ),
        None,
    )
    if selected is None:
        raise LookupError(
            f"Semantic model configuration {configuration_id} does not exist"
        )
    for configuration in configurations:
        if configuration.id != configuration_id:
            configuration.is_active = False
    # The non-deferrable unique active slot must be free before activating another model.
    # Release it before selecting an older row whose UPDATE would otherwise run first.
    db.flush()
    selected.is_active = True
    db.flush()
    return selected
