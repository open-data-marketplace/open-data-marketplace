"""Session-authenticated read access for the administrator audit view."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.audit import explorer
from app.audit.explorer_schemas import (
    AuditExplorerEntry,
    AuditExplorerPage,
    AuditExportSearch,
    AuditPageSearch,
    AuditSearch,
    AuditSnapshotSearch,
    AuditStatistics,
    AuditSubjectOption,
)
from app.audit.query import list_audit_records
from app.audit.schemas import AuditActorKind, AuditLogPage
from app.audit.vocabulary import AuditOperation
from app.core.dependencies import CurrentUser, DatabaseSession

router = APIRouter(prefix="/admin/audit-log", tags=["Audit log"])


@router.get("", response_model=AuditLogPage)
def read_audit_log(
    db: DatabaseSession,
    current_user: CurrentUser,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    operation: AuditOperation | None = None,
    actor_kind: AuditActorKind | None = None,
    actor_search: Annotated[str, Query(max_length=255)] = "",
) -> AuditLogPage:
    # Audit identity information must not be cached or exposed through MCP bearer credentials.
    response.headers["Cache-Control"] = "no-store"
    return list_audit_records(
        db,
        current_user,
        offset=offset,
        limit=limit,
        operation=operation,
        actor_kind=actor_kind,
        actor_search=actor_search,
    )


# Explorer reads extend the existing audit router; the original log remains compatible.
@router.get("/records", response_model=AuditExplorerPage)
def search_audit_records(
    db: DatabaseSession,
    current_user: CurrentUser,
    filters: Annotated[AuditPageSearch, Query()],
) -> AuditExplorerPage:
    # All filters and KPIs use the same bounded snapshot of retained events.
    return explorer.search_records(
        db,
        current_user,
        AuditSearch.model_validate(filters.model_dump()),
        filters.cursor,
        filters.limit,
    )


@router.get("/subjects", response_model=list[AuditSubjectOption])
def read_audit_subjects(current_user: CurrentUser) -> list[AuditSubjectOption]:
    # Canonical subject discovery never grants access to historical values.
    return explorer.subject_options(current_user)


@router.get("/statistics", response_model=AuditStatistics)
def read_audit_statistics(
    db: DatabaseSession,
    current_user: CurrentUser,
    filters: Annotated[AuditSnapshotSearch, Query()],
) -> AuditStatistics:
    # Separate consumers can reuse a search snapshot without fetching any event payload.
    criteria = AuditSearch.model_validate(filters.model_dump())
    window = explorer.read_snapshot(db, current_user, criteria, filters.snapshot)
    return explorer.statistics(db, explorer.filtered_conditions(db, criteria, window))


@router.get("/export", response_class=Response)
def export_audit_records(
    db: DatabaseSession,
    current_user: CurrentUser,
    filters: Annotated[AuditExportSearch, Query()],
) -> Response:
    # Export stays behind browser-session administrator authorization and a hard row limit.
    format = filters.format
    content = explorer.export_records(
        db,
        current_user,
        AuditSearch.model_validate(filters.model_dump()),
        filters.snapshot,
        format,
    )
    return Response(
        content,
        media_type="text/csv" if format == "csv" else "application/json",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="marketplace-audit.{format}"',
        },
    )


@router.get("/records/{identifier}", response_model=AuditExplorerEntry)
def read_audit_event(
    db: DatabaseSession, current_user: CurrentUser, identifier: str
) -> AuditExplorerEntry:
    # Individual historical values require the same administrator as search and export.
    return explorer.event_detail(db, current_user, identifier)
