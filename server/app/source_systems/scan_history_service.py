"""Filter and export operational summaries without exposing private diagnostics."""

import csv
import io
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.external_agents.model import ExternalClient
from app.source_systems.lineage_schemas import LineageOutcome
from app.source_systems.model import (
    SourceScanSubmission,
    SourceSystemSyncRun,
    SourceSystemSyncStatus,
)
from app.source_systems.operations_service import read_operable_source_system
from app.source_systems.scan_diagnostics import guidance, safe_code
from app.source_systems.scan_history_model import ScanDiagnostic, ScanOperation
from app.source_systems.scan_history_schemas import (
    OperationKind,
    ScanDiagnosticRead,
    ScanHistoryPage,
    ScanHistoryRead,
)
from app.unity_catalog.runtime_schemas import RuntimeLineageOutcome
from app.unity_catalog.sql_warehouse.schemas import SqlWarehouseOutcome
from app.users.model import User

COUNTERS = (
    "assets_discovered",
    "assets_created",
    "assets_updated",
    "assets_unchanged",
    "assets_marked_missing",
    "relationships_created",
    "attributes_updated",
    "databases_discovered",
    "schemas_discovered",
    "tables_discovered",
    "views_discovered",
    "columns_discovered",
    "collections_discovered",
    "fields_discovered",
    "containers_excluded",
)


def utc(value: datetime | None) -> datetime | None:
    # Database timestamps represent UTC even when PostgreSQL returns them without an offset.
    return (
        value.replace(tzinfo=UTC)
        if value is not None and value.tzinfo is None
        else value.astimezone(UTC)
        if value
        else None
    )


def requester_labels(db: Session, operations: list[ScanOperation]) -> dict[int, str]:
    # Resolve only the selected page's callers in bounded queries; deleted identities keep an honest ID fallback.
    user_ids = {
        row.requested_by_id for row in operations if row.requested_by_id is not None
    }
    people = (
        {
            user.id: " ".join(
                part for part in (user.firstname, user.lastname) if part
            ).strip()
            or user.username
            for user in db.scalars(select(User).where(User.id.in_(user_ids)))
        }
        if user_ids
        else {}
    )
    run_ids = [row.run_id for row in operations if row.run_id is not None]
    applications: dict[int, str] = {}
    if run_ids:
        for run_id, name in db.execute(
            select(SourceScanSubmission.run_id, ExternalClient.name)
            .join(
                ExternalClient, ExternalClient.id == SourceScanSubmission.application_id
            )
            .where(SourceScanSubmission.run_id.in_(run_ids))
            .order_by(SourceScanSubmission.id)
        ):
            if run_id is not None:
                applications.setdefault(run_id, name)
    labels: dict[int, str] = {}
    for row in operations:
        if row.run_id is not None and row.run_id in applications:
            labels[row.id] = applications[row.run_id]
        elif row.requested_by_id is not None and row.requested_by_id in people:
            labels[row.id] = people[row.requested_by_id]
    return labels


def render(
    db: Session,
    operation: ScanOperation,
    run: SourceSystemSyncRun | None,
    diagnostics: list[ScanDiagnostic],
) -> ScanHistoryRead:
    # Existing scan outcomes remain authoritative; catalog-only HTTP requests own independent timing and status.
    status = run.status if run else operation.status
    started = run.started_at if run else operation.started_at
    completed = run.completed_at if run else operation.completed_at
    requested = operation.created_at
    error = run.error_code if run else operation.error_code
    entries = [
        ScanDiagnosticRead(
            stage=row.stage,
            severity=row.severity,
            code=safe_code(row.code),
            occurrences=row.occurrences,
            message=guidance(row.code).message,
            action=guidance(row.code).action,
        )
        for row in diagnostics
    ]
    if not entries and error:
        # Legacy summaries expose known categories safely; their missing occurrence counts are not manufactured.
        explanation = guidance(error)
    else:
        cause = next(
            (
                row.code
                for row in sorted(
                    entries,
                    key=lambda row: (-int(row.severity == "error"), -row.occurrences),
                )
                if row.code not in {"unknown_failure", "incomplete_discovery"}
            ),
            error,
        )
        explanation = (
            guidance(cause)
            if cause
            else guidance("unknown_failure")
            if status in {"failed", "partially_succeeded"}
            else None
        )
    primary = safe_code(error) if error else None
    if primary not in {
        None,
        "unknown_failure",
        "incomplete_discovery",
        "discovery_warnings",
    }:
        # Recovery warnings describe the journey; a specific terminal failure explains the final outcome.
        explanation = guidance(primary)
    if status == "succeeded":
        explanation = None
    scope = run.scope_json if run else None
    counts = {name: getattr(run, name) for name in COUNTERS} if run else {}
    if run is not None and (
        operation.connector_type == "unity_catalog" or run.job_kind == "discovery"
    ):
        counts["catalogs_discovered"] = run.databases_discovered
    elif run is None and operation.catalogs_discovered is not None:
        counts["catalogs_discovered"] = operation.catalogs_discovered
    effective_scope = scope.get("effective") if scope else None
    catalog_scope = scope.get("catalog_scope") if scope else None
    no_op = (
        catalog_scope.get("no_op_reason") if isinstance(catalog_scope, dict) else None
    )
    unknown_counts = (
        bool(operation.context.get("legacy"))
        and not entries
        and status in {"failed", "partially_succeeded", "cancelled"}
    )
    return ScanHistoryRead(
        id=operation.id,
        source_system_id=operation.source_system_id,
        run_id=operation.run_id,
        operation=operation.operation,
        origin=operation.origin,
        requested_by_id=operation.requested_by_id,
        correlation_id=operation.correlation_id,
        connector_type=operation.connector_type,
        configuration_revision=operation.configuration_revision,
        application_revision=operation.application_revision,
        context=operation.context,
        lineage_result=LineageOutcome.model_validate(run.lineage_result)
        if run and run.lineage_result
        else None,
        sql_warehouse_result=SqlWarehouseOutcome.model_validate(
            run.sql_warehouse_result
        )
        if run and run.sql_warehouse_result
        else None,
        runtime_lineage_result=RuntimeLineageOutcome.model_validate(
            run.runtime_lineage_result
        )
        if run and run.runtime_lineage_result
        else None,
        status=status,
        requested_at=requested.replace(tzinfo=UTC),
        started_at=utc(started),
        completed_at=utc(completed),
        queue_seconds=max(0, (started - requested).total_seconds())
        if started
        else None,
        execution_seconds=max(
            0,
            (
                (completed or datetime.now(UTC).replace(tzinfo=None)) - started
            ).total_seconds(),
        )
        if started
        else None,
        inventory_complete=run.inventory_complete
        if run
        else operation.inventory_complete,
        counts=counts,
        effective_scope=effective_scope if isinstance(effective_scope, dict) else None,
        no_op_reason=str(no_op) if no_op else None,
        error_code=safe_code(error) if error else None,
        message=explanation.message if explanation else None,
        action=explanation.action if explanation else None,
        errors=None
        if unknown_counts
        else sum(row.occurrences for row in entries if row.severity == "error"),
        warnings=None
        if unknown_counts
        else sum(row.occurrences for row in entries if row.severity == "warning"),
        diagnostics=entries,
    )


def history(
    db: Session,
    source_id: int,
    actor: User,
    *,
    operation: OperationKind | None = None,
    search: str = "",
    status: SourceSystemSyncStatus | None = None,
    origin: str | None = None,
    requested_by_id: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    diagnostic_code: str | None = None,
    offset: int = 0,
    limit: int = 50,
) -> ScanHistoryPage:
    # Source operation authorization is enforced before counts, diagnostics or initiator details are queried.
    read_operable_source_system(source_id, db, actor)
    since, until = utc(since), utc(until)
    if since and until and since > until:
        raise HTTPException(422, "The history start must precede its end")
    conditions = [ScanOperation.source_system_id == source_id]
    term = search.strip()
    if term:
        # Search only controlled summaries and caller identities, never provider text or individual object errors.
        alternatives = [
            ScanOperation.origin.collate("C").icontains(term, autoescape=True),
            func.replace(ScanOperation.operation, "_", " ")
            .collate("C")
            .icontains(term, autoescape=True),
            func.replace(
                func.coalesce(
                    SourceSystemSyncRun.status.cast(ScanOperation.status.type),
                    ScanOperation.status,
                ),
                "_",
                " ",
            )
            .collate("C")
            .icontains(term, autoescape=True),
            ScanOperation.correlation_id.collate("C").icontains(term, autoescape=True),
            select(User.id)
            .where(
                User.id == ScanOperation.requested_by_id,
                or_(
                    User.username.collate("C").icontains(term, autoescape=True),
                    func.concat(User.firstname, " ", User.lastname)
                    .collate("C")
                    .icontains(term, autoescape=True),
                ),
            )
            .exists(),
            select(SourceScanSubmission.id)
            .join(
                ExternalClient, ExternalClient.id == SourceScanSubmission.application_id
            )
            .where(
                SourceScanSubmission.run_id == ScanOperation.run_id,
                ExternalClient.name.collate("C").icontains(term, autoescape=True),
            )
            .exists(),
        ]
        identifier = term.lstrip("#")
        if (
            identifier.isascii()
            and identifier.isdigit()
            and len(identifier) <= 10
            and int(identifier) <= 2147483647
        ):
            alternatives.extend(
                [
                    ScanOperation.id == int(identifier),
                    ScanOperation.run_id == int(identifier),
                ]
            )
        conditions.append(or_(*alternatives))
    if operation is not None:
        conditions.append(ScanOperation.operation == operation)
    if status is not None:
        conditions.append(
            func.coalesce(
                SourceSystemSyncRun.status.cast(ScanOperation.status.type),
                ScanOperation.status,
            )
            == status
        )
    if origin is not None:
        conditions.append(
            or_(
                ScanOperation.origin == origin,
                select(SourceScanSubmission.id)
                .where(
                    SourceScanSubmission.run_id == ScanOperation.run_id,
                    SourceScanSubmission.origin == origin,
                )
                .exists(),
            )
        )
    if requested_by_id is not None:
        conditions.append(
            or_(
                ScanOperation.requested_by_id == requested_by_id,
                select(SourceScanSubmission.id)
                .where(
                    SourceScanSubmission.run_id == ScanOperation.run_id,
                    SourceScanSubmission.requested_by_id == requested_by_id,
                )
                .exists(),
            )
        )
    if since:
        conditions.append(
            ScanOperation.created_at >= since.astimezone(UTC).replace(tzinfo=None)
        )
    if until:
        conditions.append(
            ScanOperation.created_at <= until.astimezone(UTC).replace(tzinfo=None)
        )
    if diagnostic_code is not None:
        conditions.append(
            select(ScanDiagnostic.id)
            .where(
                ScanDiagnostic.operation_id == ScanOperation.id,
                ScanDiagnostic.code == diagnostic_code,
            )
            .exists()
        )
    statement = (
        select(ScanOperation, SourceSystemSyncRun)
        .outerjoin(SourceSystemSyncRun, SourceSystemSyncRun.id == ScanOperation.run_id)
        .where(*conditions)
    )
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    rows = db.execute(
        statement.order_by(ScanOperation.created_at.desc(), ScanOperation.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    ids = [operation.id for operation, _ in rows]
    grouped: dict[int, list[ScanDiagnostic]] = {}
    if ids:
        for diagnostic in db.scalars(
            select(ScanDiagnostic)
            .where(ScanDiagnostic.operation_id.in_(ids))
            .order_by(ScanDiagnostic.id)
        ):
            grouped.setdefault(diagnostic.operation_id, []).append(diagnostic)
    labels = requester_labels(db, [operation for operation, _ in rows])
    return ScanHistoryPage(
        items=[
            render(db, operation, run, grouped.get(operation.id, [])).model_copy(
                update={"requester_label": labels.get(operation.id)}
            )
            for operation, run in rows
        ],
        total=total,
    )


def read(
    db: Session, source_id: int, actor: User, operation_id: int
) -> ScanHistoryRead:
    # Bind every direct lookup to its authorized Source; guessing another operation ID never broadens access.
    read_operable_source_system(source_id, db, actor)
    row = db.execute(
        select(ScanOperation, SourceSystemSyncRun)
        .outerjoin(SourceSystemSyncRun, SourceSystemSyncRun.id == ScanOperation.run_id)
        .where(
            ScanOperation.source_system_id == source_id,
            ScanOperation.id == operation_id,
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "Scan history entry not found")
    diagnostics = list(
        db.scalars(
            select(ScanDiagnostic)
            .where(ScanDiagnostic.operation_id == operation_id)
            .order_by(ScanDiagnostic.id)
        )
    )
    return render(db, row[0], row[1], diagnostics).model_copy(
        update={"requester_label": requester_labels(db, [row[0]]).get(operation_id)}
    )


def export_csv(page: ScanHistoryPage) -> str:
    # Export only the selected bounded summaries; omit free text and names to avoid spreadsheet formula injection.
    output = io.StringIO()
    writer = csv.writer(output)
    columns = [
        "id",
        "run_id",
        "operation",
        "origin",
        "requested_by_id",
        "status",
        "requested_at",
        "started_at",
        "completed_at",
        "queue_seconds",
        "execution_seconds",
        "inventory_complete",
        "connector_type",
        "configuration_revision",
        "application_revision",
        "policy_version",
        "execution_attempts",
        "provider_requests",
        "provider_retries",
        "provider_metrics_complete",
        "errors",
        "warnings",
        "error_code",
        "correlation_id",
        "catalogs_discovered",
        *COUNTERS,
    ]
    writer.writerow(columns)
    for row in page.items:
        values = row.model_dump(mode="json")
        writer.writerow(
            [
                row.context.get(key)
                if key
                in {
                    "policy_version",
                    "execution_attempts",
                    "provider_requests",
                    "provider_retries",
                    "provider_metrics_complete",
                }
                else row.counts.get(key)
                if key in {"catalogs_discovered", *COUNTERS}
                else values.get(key)
                for key in columns
            ]
        )
    return output.getvalue()
