"""Separate time waiting for mapper capacity from time spent analyzing metadata."""

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.service import set_audit_actor
from app.glossaries.ai_mapping.model import MappingAnalysis
from app.glossaries.collection_mapping.model import CollectionMappingAnalysis
from app.logical_data_models.ai_mapping.model import PhysicalMappingAnalysis
from app.users.model import User

type Analysis = MappingAnalysis | CollectionMappingAnalysis | PhysicalMappingAnalysis

# Admission and the shared worker operate on the same durable queues.
ANALYSIS_MODELS = (MappingAnalysis, CollectionMappingAnalysis, PhysicalMappingAnalysis)

QUEUE_WAIT_SECONDS = 60
EXECUTION_SECONDS = 20


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def timeout_code(row: Analysis, now: datetime | None = None) -> str | None:
    # Progress updates never extend either deadline.
    now = now or utc_now()
    if row.status == "queued":
        if now >= row.created_at + timedelta(seconds=QUEUE_WAIT_SECONDS):
            return "queue_timeout"
    elif row.status == "running":
        if row.started_at is None or now >= row.started_at + timedelta(
            seconds=EXECUTION_SECONDS
        ):
            return "execution_timeout"
    return None


def expire_if_due(row: Analysis, now: datetime | None = None) -> bool:
    # Retain committed proposals and decisions; timeout is never an empty success.
    now = now or utc_now()
    code = timeout_code(row, now)
    if code is None:
        return False
    row.status = "incomplete" if row.completed_batches else "failed"
    row.failure_code = code
    row.completed_at = now
    return True


def start_analysis(row: Analysis) -> None:
    # A worker claim starts a fresh execution budget, independently of queue age.
    if row.status == "queued":
        row.status = "running"
        row.started_at = utc_now()


def remaining_execution_seconds(row: Analysis) -> float:
    if row.started_at is None:
        return 0
    return max(
        0,
        (
            row.started_at + timedelta(seconds=EXECUTION_SECONDS) - utc_now()
        ).total_seconds(),
    )


def expire_on_access(
    db: Session, row: Analysis, actor: User, *, lock: bool = False
) -> None:
    # Status polling must terminate expired runs even when no mapper worker is available.
    if timeout_code(row) is None:
        return
    current = db.scalar(
        select(type(row))
        .where(type(row).id == row.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if current is None:
        raise HTTPException(404, "AI mapping analysis not found")
    if expire_if_due(row):
        set_audit_actor(db, actor)
        db.commit()
        if lock:
            # Reviews still own the analysis lock after persisting the automatic timeout.
            db.refresh(row, with_for_update=True)
