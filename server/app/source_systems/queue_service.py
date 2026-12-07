"""Read bounded scan pages and cancel only requests that have not started."""

from datetime import timedelta
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import String, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.authorization import policy
from app.external_agents.model import ExternalClient
from app.external_applications.scan_model import ApplicationCatalogScanRequest
from app.source_systems.execution_lease import database_now
from app.source_systems.model import (
    SourceSystem,
    SourceSystemSyncStatus,
    SourceSystemSyncTriggerType,
)
from app.source_systems.model import SourceSystemSyncRun as Run
from app.source_systems.progress import ScanProgressRead, cancel_scan
from app.source_systems.queue_schemas import (
    ScanQueueItem,
    ScanQueuePage,
    ScanQueueSource,
    ScanQueueSummary,
)
from app.users.model import User

QueuePeriod = Literal["all", "today", "week"]


def require_queue_management(user: User) -> None:
    # A global operational overview follows Metadata Configuration administration, not public Asset visibility.
    if not policy.is_admin(user):
        raise HTTPException(403, "Only administrators can manage the scan queue")


def sources(db: Session, user: User, search: str) -> list[ScanQueueSource]:
    # Remote option search avoids downloading every Source merely to populate a dropdown.
    require_queue_management(user)
    statement = select(SourceSystem.id, SourceSystem.name)
    if search.strip():
        statement = statement.where(
            SourceSystem.name.icontains(search.strip(), autoescape=True)
        )
    return [
        ScanQueueSource(id=row.id, name=row.name)
        for row in db.execute(
            statement.order_by(SourceSystem.name, SourceSystem.id).limit(50)
        )
    ]


def _scope_label(
    catalog: str | None,
    catalogs: int | None,
    schema: str | None,
    schemas: int | None,
    job_kind: str,
) -> str:
    # Explicit empty selections differ from a configured source-wide scan; never imply table-only authority.
    if catalogs == 0 or schemas == 0:
        label = "Empty selected scope"
    else:
        label = (
            ".".join(part for part in (catalog, schema) if part)
            or "Configured source scope"
        )
        if catalogs is not None and catalogs > 1:
            label += f" (+{catalogs - 1} catalogs)"
        if schemas is not None and schemas > 1:
            label += f" (+{schemas - 1} schemas)"
    return f"Catalog discovery · {label}" if job_kind == "discovery" else label


def read_queue(
    db: Session,
    user: User,
    *,
    search: str = "",
    source_id: int | None = None,
    status: SourceSystemSyncStatus | None = None,
    trigger: SourceSystemSyncTriggerType | None = None,
    period: QueuePeriod = "all",
    offset: int = 0,
    limit: int = 20,
) -> ScanQueuePage:
    # Authorization precedes summaries, exact totals, filtering and page selection.
    require_queue_management(user)
    now = database_now(db)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    waiting = (Run.status == "queued") & Run.started_at.is_(None)
    active = (Run.status == "running") | (
        (Run.status == "queued") & Run.started_at.is_not(None)
    )
    effective = case((active, "running"), else_=Run.status.cast(String))
    summary = db.execute(
        select(
            func.count().filter(active).label("running"),
            func.count().filter(waiting).label("queued"),
            func.count()
            .filter((Run.status == "succeeded") & (Run.completed_at >= today))
            .label("succeeded_today"),
            func.count()
            .filter((Run.status == "cancelled") & (Run.completed_at >= today))
            .label("cancelled_today"),
        )
    ).one()
    conditions = []
    if source_id is not None:
        conditions.append(Run.source_system_id == source_id)
    if status is not None:
        conditions.append(effective == status)
    if trigger is not None:
        conditions.append(Run.trigger_type == trigger)
    if period != "all":
        conditions.append(
            Run.created_at
            >= (today if period == "today" else today - timedelta(days=6))
        )
    term = search.strip()
    if term:
        names = or_(
            SourceSystem.name.icontains(term, autoescape=True),
            SourceSystem.code.icontains(term, autoescape=True),
        )
        conditions.append(
            or_(names, Run.id == int(term.lstrip("#")))
            if term.lstrip("#").isascii()
            and term.lstrip("#").isdigit()
            and len(term.lstrip("#")) <= 10
            and int(term.lstrip("#")) <= 2147483647
            else names
        )
    total = (
        db.scalar(
            select(func.count())
            .select_from(Run)
            .join(SourceSystem, SourceSystem.id == Run.source_system_id)
            .where(*conditions)
        )
        or 0
    )
    # Project only selected scope names/counts; large historical input and progress payloads stay in PostgreSQL.
    requested = func.coalesce(Run.scope_json["requested"], Run.scope_json)
    catalog = func.jsonb_extract_path_text(requested, "catalogs", "0")
    schema = func.jsonb_extract_path_text(requested, "schemas", "0")
    catalogs = case(
        (
            func.jsonb_typeof(requested.op("->")("catalogs")) == "array",
            func.jsonb_array_length(requested.op("->")("catalogs")),
        ),
        else_=None,
    )
    schemas = case(
        (
            func.jsonb_typeof(requested.op("->")("schemas")) == "array",
            func.jsonb_array_length(requested.op("->")("schemas")),
        ),
        else_=None,
    )
    earlier = aliased(Run)
    predecessor = (
        select(func.min(earlier.id))
        .where(
            earlier.source_system_id == Run.source_system_id,
            earlier.id < Run.id,
            earlier.status.in_(("queued", "running")),
        )
        .correlate(Run)
        .scalar_subquery()
    )
    statement = (
        select(
            Run.id,
            Run.source_system_id,
            SourceSystem.name.label("source_name"),
            SourceSystem.source_type,
            Run.trigger_type,
            effective.label("status"),
            Run.created_at,
            Run.started_at,
            Run.completed_at,
            Run.progress_json["phase"].as_string().label("phase"),
            Run.job_kind,
            catalog.label("catalog"),
            catalogs.label("catalogs"),
            schema.label("schema"),
            schemas.label("schemas"),
            case((waiting, predecessor), else_=None).label("waiting_for_id"),
            waiting.label("can_cancel"),
            func.coalesce(
                func.nullif(
                    func.trim(func.concat(User.firstname, " ", User.lastname)), ""
                ),
                User.username,
            ).label("username"),
            ExternalClient.name.label("application_name"),
        )
        .join(SourceSystem, SourceSystem.id == Run.source_system_id)
        .outerjoin(User, User.id == Run.requested_by_id)
        .outerjoin(
            ApplicationCatalogScanRequest,
            ApplicationCatalogScanRequest.run_id == Run.id,
        )
        .outerjoin(
            ExternalClient,
            ExternalClient.id == ApplicationCatalogScanRequest.application_id,
        )
        .where(*conditions)
        .order_by(Run.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = []
    for row in db.execute(statement):
        # Historical missing attribution is reported as unknown; current schedules do not rewrite old trigger descriptions.
        actor = (
            row.username
            or row.application_name
            or ("Scheduled job" if row.trigger_type == "scheduled" else "Not recorded")
        )
        items.append(
            ScanQueueItem(
                id=row.id,
                source_system_id=row.source_system_id,
                source_name=row.source_name,
                source_type=row.source_type,
                scope_label=_scope_label(
                    row.catalog, row.catalogs, row.schema, row.schemas, row.job_kind
                ),
                trigger_type=row.trigger_type,
                requested_by=actor,
                status=row.status,
                phase=row.phase,
                waiting_for_id=row.waiting_for_id,
                created_at=row.created_at,
                started_at=row.started_at,
                completed_at=row.completed_at,
                can_cancel=row.can_cancel,
            )
        )
    selected = (
        db.execute(
            select(SourceSystem.id, SourceSystem.name).where(
                SourceSystem.id == source_id
            )
        ).first()
        if source_id is not None
        else None
    )
    return ScanQueuePage(
        selected_source=ScanQueueSource(id=selected.id, name=selected.name)
        if selected
        else None,
        items=items,
        total=total,
        summary=ScanQueueSummary(**summary._mapping),
        as_of=now,
        day_started_at=today,
    )


def cancel_waiting(db: Session, user: User, run_id: int) -> ScanProgressRead:
    # Recheck under the scanner's Source-first lock order: a stale button must never cancel work that started meanwhile.
    require_queue_management(user)
    source_id = db.scalar(select(Run.source_system_id).where(Run.id == run_id))
    if source_id is None:
        raise HTTPException(404, "Scan request not found")
    source = db.scalar(
        select(SourceSystem)
        .where(SourceSystem.id == source_id)
        .with_for_update(of=SourceSystem)
    )
    if source is None:
        raise HTTPException(404, "Source system not found")
    run = db.scalar(
        select(Run)
        .where(Run.id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if run is None:
        raise HTTPException(404, "Scan request not found")
    if run.status != "queued" or run.started_at is not None:
        raise HTTPException(
            409,
            "This request is no longer waiting. Refresh the queue to see its current status.",
        )
    return cancel_scan(source_id, run_id, db, user)
