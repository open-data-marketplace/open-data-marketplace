from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.semantic_index.model import (
    SemanticEmbeddingType as Kind,
)
from app.semantic_index.model import (
    SemanticEntityType as Entity,
)
from app.semantic_index.model import (
    SemanticIndexJob,
    SemanticIndexRecord,
)
from app.semantic_index.model import (
    SemanticIndexJobReason as Reason,
)
from app.semantic_index.model import (
    SemanticIndexJobStatus as JobStatus,
)
from app.semantic_index.model import (
    SemanticIndexRecordStatus as RecordStatus,
)
from app.semantic_index.representations.builder import ENTITY_MODELS

from .queue import SemanticIndexEnqueuer


def status(db: Session) -> dict[str, object]:
    jobs = {
        str(state): count
        for state, count in db.execute(
            select(
                SemanticIndexJob.status,
                func.count(),
            ).group_by(SemanticIndexJob.status)
        )
    }
    records = {
        str(state): count
        for state, count in db.execute(
            select(
                SemanticIndexRecord.status,
                func.count(),
            ).group_by(SemanticIndexRecord.status)
        )
    }
    oldest = db.scalar(
        select(func.min(SemanticIndexJob.created_at)).where(
            SemanticIndexJob.status == JobStatus.PENDING,
        )
    )
    return {
        "jobs": jobs,
        "records": records,
        "oldest_pending_at": oldest.isoformat() if oldest else None,
    }


def entity_page(
    db: Session, entity_type: Entity, *, after: int, limit: int
) -> list[int]:
    model = ENTITY_MODELS[entity_type]
    return list(
        db.scalars(
            select(model.id).where(model.id > after).order_by(model.id).limit(limit)
        )
    )


def stale_page(
    db: Session, *, after: int, limit: int, entity_type: Entity | None = None
) -> list[SemanticIndexRecord]:
    statement = select(SemanticIndexRecord).where(
        SemanticIndexRecord.id > after,
        SemanticIndexRecord.status.in_((RecordStatus.STALE, RecordStatus.FAILED)),
    )
    if entity_type is not None:
        statement = statement.where(SemanticIndexRecord.entity_type == entity_type)
    return list(db.scalars(statement.order_by(SemanticIndexRecord.id).limit(limit)))


def retry_failed(
    db: Session,
    enqueuer: SemanticIndexEnqueuer,
    *,
    limit: int,
    entity_type: Entity | None = None,
    created_after: datetime | None = None,
    model_revision: str | None = None,
    dry_run: bool = False,
) -> int:
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    statement = select(SemanticIndexJob).where(
        SemanticIndexJob.status == JobStatus.FAILED
    )
    if entity_type is not None:
        statement = statement.where(SemanticIndexJob.entity_type == entity_type)
    if created_after is not None:
        statement = statement.where(SemanticIndexJob.created_at >= created_after)
    if model_revision is not None:
        statement = statement.where(
            select(SemanticIndexRecord.id)
            .where(
                SemanticIndexRecord.entity_type == SemanticIndexJob.entity_type,
                SemanticIndexRecord.entity_id == SemanticIndexJob.entity_id,
                SemanticIndexRecord.model_revision == model_revision,
            )
            .exists()
        )
    jobs = list(
        db.scalars(
            statement.order_by(SemanticIndexJob.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
    )
    count = 0
    for job in jobs:
        model = ENTITY_MODELS[job.entity_type]
        if job.reason != Reason.DELETE_ENTITY and db.get(model, job.entity_id) is None:
            continue
        if not dry_run:
            # A retry is a new auditable job; do not erase prior attempts or retry
            # cancelled/superseded entries, and retain covering pending work.
            enqueuer.enqueue(
                db,
                job.entity_type,
                job.entity_id,
                job.reason,
                job.requested_embedding_types,
                correlation_id=f"retry:{job.id}",
            )
            job.status = JobStatus.SUPERSEDED
        count += 1
    if not dry_run:
        db.flush()
    return count


def enqueue_page(
    db: Session,
    enqueuer: SemanticIndexEnqueuer,
    entity_type: Entity,
    identifiers: Sequence[int],
    kinds: Sequence[Kind],
    *,
    dry_run: bool,
) -> int:
    for identifier in identifiers:
        if not dry_run:
            enqueuer.enqueue_manual_reindex(db, entity_type, identifier, kinds)
    return len(identifiers)
