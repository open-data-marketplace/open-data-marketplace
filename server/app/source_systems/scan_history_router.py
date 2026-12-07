"""Backend-only operational history for authorized technical users."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Response
from fastapi.responses import StreamingResponse

from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems import scan_history_service as service
from app.source_systems.model import SourceSystemSyncStatus
from app.source_systems.scan_history_schemas import (
    OperationKind,
    ScanHistoryPage,
    ScanHistoryRead,
)
from app.source_systems.scope_report import ScopeReport
from app.source_systems.scope_report_schemas import (
    ScanScopeReportPage,
    ScopeReportSort,
    ScopeReportStatus,
)

router = APIRouter(
    prefix="/source-systems/{system_id}/scan-history", tags=["Source system operations"]
)


@router.get("", response_model=ScanHistoryPage)
def list_history(
    system_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    operation: OperationKind | None = None,
    search: Annotated[str, Query(max_length=255)] = "",
    status: SourceSystemSyncStatus | None = None,
    origin: Annotated[str | None, Query(max_length=30)] = None,
    requested_by_id: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    diagnostic_code: Annotated[str | None, Query(max_length=100)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ScanHistoryPage:
    # Filtering and pagination happen on the server; no new log viewer is introduced.
    return service.history(
        db,
        system_id,
        actor,
        operation=operation,
        search=search,
        status=status,
        origin=origin,
        requested_by_id=requested_by_id,
        since=since,
        until=until,
        diagnostic_code=diagnostic_code,
        offset=offset,
        limit=limit,
    )


@router.get("/export")
def export_history(
    system_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    operation: OperationKind | None = None,
    search: Annotated[str, Query(max_length=255)] = "",
    status: SourceSystemSyncStatus | None = None,
    origin: Annotated[str | None, Query(max_length=30)] = None,
    requested_by_id: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    diagnostic_code: Annotated[str | None, Query(max_length=100)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 1000,
) -> Response:
    # Bounded exports use the same authorization and filters as history reads; callers page for larger exports.
    page = service.history(
        db,
        system_id,
        actor,
        operation=operation,
        search=search,
        status=status,
        origin=origin,
        requested_by_id=requested_by_id,
        since=since,
        until=until,
        diagnostic_code=diagnostic_code,
        offset=offset,
        limit=limit,
    )
    return Response(
        service.export_csv(page),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="scan-history.csv"',
            "X-Total-Count": str(page.total),
        },
    )


@router.get("/{operation_id}", response_model=ScanHistoryRead)
def read_history(
    system_id: int, operation_id: int, db: DatabaseSession, actor: CurrentUser
) -> ScanHistoryRead:
    # Details remain bound to the selected Source and its current operation permissions.
    return service.read(db, system_id, actor, operation_id)


@router.get("/{operation_id}/scopes", response_model=ScanScopeReportPage)
def scope_report(
    system_id: int,
    operation_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    status: ScopeReportStatus | None = None,
    changes_only: bool = False,
    sort: ScopeReportSort = "started",
    parent_scope_id: Annotated[str | None, Query(max_length=700)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ScanScopeReportPage:
    # Source-bound operation lookup precedes all hierarchy reads.
    return ScopeReport(
        db,
        system_id,
        operation_id,
        actor,
        search=search,
        status=status,
        changes_only=changes_only,
        sort=sort,
    ).page(parent_scope_id=parent_scope_id, offset=offset, limit=limit)


@router.get("/{operation_id}/scopes/export")
def export_scope_report(
    system_id: int,
    operation_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    status: ScopeReportStatus | None = None,
    changes_only: bool = False,
    sort: ScopeReportSort = "started",
) -> StreamingResponse:
    # Authorization occurs before streaming starts; one bounded cursor exports every matching row.
    report = ScopeReport(
        db,
        system_id,
        operation_id,
        actor,
        search=search,
        status=status,
        changes_only=changes_only,
        sort=sort,
    )
    return StreamingResponse(
        report.csv(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="scan-scopes.csv"'},
    )
