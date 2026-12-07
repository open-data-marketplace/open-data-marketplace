import logging
import random
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.semantic_index import repository
from app.semantic_index.model import (
    SemanticEmbeddingType as Kind,
)
from app.semantic_index.model import (
    SemanticEntityType as Entity,
)
from app.semantic_index.model import (
    SemanticIndexJob,
)
from app.semantic_index.model import (
    SemanticIndexJobReason as Reason,
)
from app.semantic_index.model import (
    SemanticIndexJobStatus as Status,
)

from .errors import IndexingCode, IndexingError
from .resources import acquire_lease
from .settings import WorkerSettings

logger = logging.getLogger(__name__)


def now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def retry_delay(
    attempt: int, settings: WorkerSettings, jitter: Callable[[], float] = random.random
) -> float:
    delay = min(
        settings.worker_retry_max_seconds,
        settings.worker_retry_base_seconds * 2 ** min(max(attempt - 1, 0), 30),
    )
    # Equal jitter stays bounded by the capped delay, never a zero-delay retry.
    return delay * (0.5 + 0.5 * jitter()) if settings.worker_retry_jitter else delay


class ChangeCategory(StrEnum):
    CONTENT = "content"
    CONTEXT = "context"
    BOTH = "both"


class SemanticIndexEnqueuer:
    def __init__(self, settings: WorkerSettings):
        self.settings = settings

    def enqueue(
        self,
        db: Session,
        entity_type: Entity,
        entity_id: int,
        reason: Reason,
        requested: Sequence[Kind] = tuple(Kind),
        *,
        correlation_id: str | None = None,
    ) -> SemanticIndexJob:
        entity_type, reason = Entity(entity_type), Reason(reason)
        kinds = tuple(sorted({Kind(value) for value in requested}))
        if type(entity_id) is not int or entity_id <= 0 or not kinds:
            raise IndexingError(IndexingCode.REPRESENTATION)
        # Serialize deduplication even when the entity has no existing queue rows.
        # Execution advisory locks cannot participate in the caller's transaction; lock the source
        # row where present, and use conservative supersession for absent entities.
        from app.semantic_index.representations.builder import ENTITY_MODELS

        model = ENTITY_MODELS[entity_type]
        db.scalar(select(model.id).where(model.id == entity_id).with_for_update())
        pending = list(
            db.scalars(
                select(SemanticIndexJob)
                .where(
                    SemanticIndexJob.entity_type == entity_type,
                    SemanticIndexJob.entity_id == entity_id,
                    SemanticIndexJob.status == Status.PENDING,
                )
                .order_by(SemanticIndexJob.id)
                .limit(1001)
                .with_for_update()
            )
        )
        if len(pending) > 1000:
            raise IndexingError(IndexingCode.CONFIGURATION)
        for job in pending:
            if (job.reason == Reason.DELETE_ENTITY) == (
                reason == Reason.DELETE_ENTITY
            ) and set(kinds) <= set(job.requested_embedding_types):
                return job
        job = repository.create_job(
            db,
            entity_type=entity_type,
            entity_id=entity_id,
            requested_embedding_types=kinds,
            reason=reason,
            max_attempts=self.settings.worker_max_attempts,
            correlation_id=correlation_id,
        )
        for candidate in pending:
            if (candidate.reason == Reason.DELETE_ENTITY) == (
                reason == Reason.DELETE_ENTITY
            ) and set(candidate.requested_embedding_types) <= set(kinds):
                candidate.supersede()
        db.flush()
        return job

    def enqueue_entity_created(
        self, db: Session, entity_type: Entity, entity_id: int
    ) -> SemanticIndexJob:
        return self.enqueue(db, entity_type, entity_id, Reason.ENTITY_CREATED)

    def enqueue_entity_updated(
        self, db: Session, entity_type: Entity, entity_id: int, category: ChangeCategory
    ) -> SemanticIndexJob:
        kinds = {
            ChangeCategory.CONTENT: (Kind.CORE,),
            ChangeCategory.CONTEXT: (Kind.CONTEXT,),
            ChangeCategory.BOTH: tuple(Kind),
        }
        return self.enqueue(
            db,
            entity_type,
            entity_id,
            Reason.ENTITY_UPDATED,
            kinds[ChangeCategory(category)],
        )

    def enqueue_relationship_changed(
        self, db: Session, entity_type: Entity, entity_id: int
    ) -> SemanticIndexJob:
        return self.enqueue(
            db, entity_type, entity_id, Reason.RELATIONSHIP_CHANGED, (Kind.CONTEXT,)
        )

    def enqueue_delete(
        self, db: Session, entity_type: Entity, entity_id: int
    ) -> SemanticIndexJob:
        return self.enqueue(db, entity_type, entity_id, Reason.DELETE_ENTITY)

    def enqueue_manual_reindex(
        self,
        db: Session,
        entity_type: Entity,
        entity_id: int,
        requested: Sequence[Kind] = tuple(Kind),
    ) -> SemanticIndexJob:
        return self.enqueue(
            db, entity_type, entity_id, Reason.MANUAL_REINDEX, requested
        )


def require_claim(
    db: Session, job_id: int, worker_id: str, claimed_at: datetime | None = None
) -> SemanticIndexJob:
    job = db.scalar(
        select(SemanticIndexJob).where(SemanticIndexJob.id == job_id).with_for_update()
    )
    if (
        job is None
        or job.status != Status.PROCESSING
        or job.claimed_by != worker_id
        or (claimed_at is not None and job.claimed_at != claimed_at)
    ):
        raise IndexingError(IndexingCode.CLAIM_LOST)
    return job


def recover(
    db: Session, settings: WorkerSettings, *, current: datetime | None = None
) -> int:
    """Skip live entity execution locks, even when an inference outlasts the claim timeout."""
    from sqlalchemy import Engine

    engine = db.get_bind()
    if not isinstance(engine, Engine):
        engine = engine.engine
    current = current or now()
    jobs = list(
        db.scalars(
            select(SemanticIndexJob)
            .where(
                SemanticIndexJob.status == Status.PROCESSING,
                SemanticIndexJob.claimed_at
                < current - timedelta(seconds=settings.worker_claim_timeout_seconds),
            )
            .order_by(SemanticIndexJob.id)
            .limit(settings.worker_batch_size)
            .with_for_update(skip_locked=True)
        )
    )
    count = 0
    for job in jobs:
        try:
            lease = acquire_lease(engine, job.entity_type, job.entity_id)
        except IndexingError as error:
            if error.code != IndexingCode.BUSY:
                raise
            continue
        try:
            previous = job.claimed_by
            job.reschedule(
                available_at=current
                + timedelta(seconds=retry_delay(job.attempt_count, settings)),
                sanitized_error="semantic_claim_expired",
            )
            job.claimed_at = job.claimed_by = job.started_at = None
            logger.warning(
                "event=semantic_recovered job_id=%s previous_worker_id=%s outcome=%s",
                job.id,
                previous,
                job.status,
            )
            count += 1
        finally:
            lease.close()
    db.flush()
    return count
