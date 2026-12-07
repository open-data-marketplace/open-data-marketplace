"""Catalogue Source projections read only public inventory and completed scan facts."""

from typing import get_args

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.connectors import create_default_registry
from app.source_systems import service
from app.source_systems.model import (
    SourceSystem,
    SourceSystemSyncRun,
    SourceSystemSyncStatus,
)
from app.source_systems.schemas import (
    PublicSourceScanPageResponse,
    PublicSourceScanRead,
    PublicSourceScanStatus,
    PublicSourceSystemDetailRead,
)


def completed_catalogue_scans(system: SourceSystem):
    # Internal enrichment and live queue activity are separate from completed catalogue imports.
    run = SourceSystemSyncRun
    return (
        run.source_system_id == system.id,
        run.job_kind == ("quality" if system.source_type == "soda" else "sync"),
        run.status.in_(get_args(PublicSourceScanStatus)),
    )


def _scan_columns():
    # Project named public columns before fetching rows, keeping internal JSON out of the reader path.
    return [
        getattr(SourceSystemSyncRun, name) for name in PublicSourceScanRead.model_fields
    ]


def read_detail(
    system_id: int, db: Session, *, include_relationship_count: bool = True
) -> PublicSourceSystemDetailRead:
    # Use the same retained inventory without opening the operator detail path.
    system = service.get_source_system(system_id, db)
    counts, asset_count, relationship_count = service.source_inventory(
        system_id, db, include_relationship_count=include_relationship_count
    )
    run = SourceSystemSyncRun
    conditions = completed_catalogue_scans(system)
    latest_row = (
        db.execute(
            select(*_scan_columns())
            .where(*conditions)
            .order_by(run.created_at.desc(), run.id.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    latest = PublicSourceScanRead.model_validate(latest_row) if latest_row else None
    last_success = db.scalar(
        select(func.max(run.completed_at)).where(*conditions, run.status == "succeeded")
    )
    catalogue = service.source_catalogue_read(system, asset_count)
    return PublicSourceSystemDetailRead(
        **catalogue.model_dump(),
        connector_configuration=create_default_registry().configuration(
            system.source_type
        ),
        sync_status=latest.status if latest else None,
        latest_sync_run=latest,
        last_successful_sync_at=last_success,
        asset_counts=counts,
        relationship_count=relationship_count,
    )


def list_runs(
    system_id: int,
    db: Session,
    *,
    offset: int,
    limit: int,
    status: SourceSystemSyncStatus | None,
) -> PublicSourceScanPageResponse:
    # Scope the page and its total to the same public history population.
    system = service.get_source_system(system_id, db)
    run = SourceSystemSyncRun
    conditions = list(completed_catalogue_scans(system))
    if status is not None:
        conditions.append(run.status == status)
    total = db.scalar(select(func.count()).select_from(run).where(*conditions)) or 0
    rows = db.execute(
        select(*_scan_columns())
        .where(*conditions)
        .order_by(run.created_at.desc(), run.id.desc())
        .offset(offset)
        .limit(limit)
    ).mappings()
    return PublicSourceScanPageResponse(
        items=[PublicSourceScanRead.model_validate(row) for row in rows], total=total
    )
