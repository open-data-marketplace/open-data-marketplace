"""Read semantic tracking metadata without counting representations as separate items."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.semantic_index import repository
from app.semantic_index.model import (
    SemanticIndexJob,
    SemanticIndexRecord,
    SemanticIndexRecordStatus,
)

from .model import SemanticWorkerHeartbeat
from .presence import STALE_SECONDS, utcnow
from .schemas import SemanticIndexStatistics


@dataclass(frozen=True)
class DatabaseStatus:
    # Export only a detached snapshot so no database connection spans provider health checks.
    model_id: str | None
    revision: str | None
    dimensions: int | None
    workers: int
    starting: bool
    last_heartbeat: datetime | None
    statistics: SemanticIndexStatistics


def read_status(db: Session) -> DatabaseStatus:
    # Distinct entity IDs prevent core and context representations doubling catalogue counts.
    model = repository.get_active_model_configuration(db)
    counts: dict[str, int] = {}
    if model is not None:
        counts = {
            str(kind): count
            for kind, count in db.execute(
                select(
                    SemanticIndexRecord.entity_type,
                    func.count(distinct(SemanticIndexRecord.entity_id)),
                )
                .where(
                    SemanticIndexRecord.model_id == model.model_id,
                    SemanticIndexRecord.model_revision == model.model_revision,
                    SemanticIndexRecord.embedding_dimensions
                    == model.embedding_dimensions,
                    SemanticIndexRecord.status == SemanticIndexRecordStatus.INDEXED,
                )
                .group_by(SemanticIndexRecord.entity_type)
            )
        }
    # Queue jobs are model-independent; show current backlog across the catalogue.
    jobs = {
        str(state): count
        for state, count in db.execute(
            select(SemanticIndexJob.status, func.count()).group_by(
                SemanticIndexJob.status
            )
        )
    }
    rows = list(
        db.scalars(
            select(SemanticWorkerHeartbeat).where(
                SemanticWorkerHeartbeat.state.in_(("starting", "running")),
                SemanticWorkerHeartbeat.heartbeat_at
                >= utcnow() - timedelta(seconds=STALE_SECONDS),
            )
        )
    )
    last = max((row.heartbeat_at for row in rows), default=None)
    return DatabaseStatus(
        model.model_id if model else None,
        model.model_revision if model else None,
        model.embedding_dimensions if model else None,
        sum(row.state == "running" for row in rows),
        any(row.state == "starting" for row in rows),
        last.replace(tzinfo=UTC) if last else None,
        SemanticIndexStatistics(
            data_products=counts.get("data_product", 0),
            use_cases=counts.get("use_case", 0),
            business_terms=counts.get("business_term", 0),
            data_issues=counts.get("data_issue", 0),
            pending_jobs=jobs.get("pending", 0),
            processing_jobs=jobs.get("processing", 0),
            failed_jobs=jobs.get("failed", 0),
        ),
    )
