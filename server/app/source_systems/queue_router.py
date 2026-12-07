"""Administrator scan queue, searched and paginated on the server."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems.model import SourceSystemSyncStatus, SourceSystemSyncTriggerType
from app.source_systems.progress import ScanProgressRead
from app.source_systems.queue_schemas import ScanQueuePage, ScanQueueSource
from app.source_systems.queue_service import (
    QueuePeriod,
    cancel_waiting,
    read_queue,
    sources,
)

router = APIRouter(prefix="/source-scan-queue", tags=["Scan queue"])


@router.get("", response_model=ScanQueuePage)
def list_queue(
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    source_id: Annotated[int | None, Query(gt=0)] = None,
    status: SourceSystemSyncStatus | None = None,
    trigger: SourceSystemSyncTriggerType | None = None,
    period: QueuePeriod = "all",
    offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ScanQueuePage:
    # Filters never change authorization or permit raw SQL/field selection.
    return read_queue(
        db,
        current_user,
        search=search,
        source_id=source_id,
        status=status,
        trigger=trigger,
        period=period,
        offset=offset,
        limit=limit,
    )


@router.get("/sources", response_model=list[ScanQueueSource])
def list_sources(
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
) -> list[ScanQueueSource]:
    # Search options remotely so large Source directories do not become a client-side inventory fetch.
    return sources(db, current_user, search)


@router.post("/{run_id}/cancel", response_model=ScanProgressRead)
def cancel_request(
    run_id: int, db: DatabaseSession, current_user: CurrentUser
) -> ScanProgressRead:
    # Cancellation preserves the request row and all existing scanner evidence.
    return cancel_waiting(db, current_user, run_id)
