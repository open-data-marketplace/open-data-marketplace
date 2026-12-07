"""Read table-level quality inventory without changing weighted Asset assessments."""

from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import String, case, cast, func, literal, or_, select, true, union
from sqlalchemy.orm import Session, aliased
from sqlalchemy.sql.selectable import CTE, Subquery

from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.core.database.types import String as CatalogueString
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import (
    DataQualityDatasetOwner,
    DataQualityDatasetOwnerPage,
    DataQualityDatasetPage,
    DataQualityDatasetRead,
    DataQualityDatasetSummary,
)
from app.data_quality.scoring import check_outcome_expression
from app.domains.model import Domain
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.users.model import User


def _table_checks() -> Subquery:
    # Only eligible physical Tables and their eligible contained Columns contribute.
    table, column = aliased(Asset), aliased(Asset)
    table_type, column_type = aliased(AssetType), aliased(AssetType)
    constraint = AssetRelationshipTypeConstraint
    configured = (
        select(constraint.id)
        .where(constraint.relationship_type_id == AssetRelationshipType.id)
        .exists()
    )
    valid_pair = (
        select(constraint.id)
        .where(
            constraint.relationship_type_id == AssetRelationshipType.id,
            constraint.source_asset_type_id == table.asset_type_id,
            constraint.target_asset_type_id == column.asset_type_id,
        )
        .exists()
    )
    tables = (
        select(table.id.label("table_id"), table.id.label("asset_id"))
        .join(table_type, table_type.id == table.asset_type_id)
        .where(
            table_type.code == "table",
            table.scan_eligible.is_(True),
            table.status.in_(("active", "deprecated")),
        )
    )
    columns = (
        select(table.id.label("table_id"), column.id.label("asset_id"))
        .join(table_type, table_type.id == table.asset_type_id)
        .join(AssetRelationship, AssetRelationship.source_asset_id == table.id)
        .join(
            AssetRelationshipType,
            AssetRelationshipType.id == AssetRelationship.relationship_type_id,
        )
        .join(column, column.id == AssetRelationship.target_asset_id)
        .join(column_type, column_type.id == column.asset_type_id)
        .where(
            table_type.code == "table",
            column_type.code == "column",
            table.scan_eligible.is_(True),
            column.scan_eligible.is_(True),
            table.status.in_(("active", "deprecated")),
            column.status.in_(("active", "deprecated")),
            AssetRelationshipType.code == "contains",
            AssetRelationshipType.is_active.is_(True),
            or_(~configured, valid_pair),
        )
    )
    # UNION deduplicates valid repeated paths before joining check definitions.
    contributors = union(tables, columns).subquery()
    return (
        select(contributors.c.table_id, DataQualityCheck.id.label("check_id"))
        .join(DataQualityCheck, DataQualityCheck.asset_id == contributors.c.asset_id)
        .where(DataQualityCheck.status == "active")
        .subquery()
    )


def _evidence(now: datetime) -> CTE:
    # Immutable current_check_id identifies one latest result, never historical executions.
    checks = _table_checks()
    ingestion, candidate = aliased(SourceSystemSyncRun), aliased(SourceSystemSyncRun)
    attempt_at = func.coalesce(candidate.started_at, candidate.created_at)
    snapshot = DataQualityResult.mapping_snapshot_json
    scope = candidate.scope_json
    # Manual NULL scope collects all mapped scopes of this proven quality source.
    # Application requests collect exactly one pinned catalog/datasource/target.
    latest_collection = (
        select(
            candidate.status.label("status"),
            attempt_at.label("attempt_at"),
        )
        .where(
            candidate.source_system_id == ingestion.source_system_id,
            candidate.job_kind == "quality",
            or_(
                candidate.id == ingestion.id,
                candidate.scope_json.is_(None),
                func.jsonb_typeof(candidate.scope_json) == "null",
                (scope["kind"].as_string() == "application_quality")
                & (
                    scope["catalog_asset_id"].as_string()
                    == snapshot["catalog_asset_id"].as_string()
                )
                & (
                    scope["target_source_system_id"].as_string()
                    == snapshot["target_source_system_id"].as_string()
                )
                & (
                    scope["datasource_id"].as_string()
                    == snapshot["datasource_id"].as_string()
                ),
            ),
            attempt_at >= func.coalesce(ingestion.started_at, ingestion.created_at),
        )
        .order_by(attempt_at.desc(), candidate.id.desc())
        .limit(1)
        .correlate(ingestion, DataQualityResult)
        .lateral()
    )
    outcome = case(
        (latest_collection.c.status.in_(("failed", "cancelled")), "error"),
        (
            latest_collection.c.status.in_(
                ("queued", "running", "partially_succeeded")
            ),
            "not_evaluated",
        ),
        else_=check_outcome_expression(now),
    )
    scan_at = func.greatest(
        latest_collection.c.attempt_at,
        DataQualityCheck.last_seen_at,
        DataQualityResult.executed_at,
        DataQualityExecution.started_at,
    )
    scan_status = case(
        (latest_collection.c.status == "succeeded", "completed"),
        (
            latest_collection.c.status.is_not(None),
            cast(latest_collection.c.status, String),
        ),
        else_=cast(DataQualityExecution.execution_status, String),
    )
    return (
        select(
            checks.c.table_id,
            checks.c.check_id,
            outcome.label("outcome"),
            scan_at.label("last_scan_at"),
            scan_status.label("last_scan_status"),
        )
        .join(DataQualityCheck, DataQualityCheck.id == checks.c.check_id)
        .outerjoin(
            DataQualityResult,
            DataQualityResult.current_check_id == DataQualityCheck.id,
        )
        .outerjoin(
            DataQualityExecution,
            DataQualityExecution.id == DataQualityResult.execution_id,
        )
        .outerjoin(
            ingestion,
            (ingestion.id == DataQualityResult.ingestion_run_id)
            & (ingestion.job_kind == "quality"),
        )
        .outerjoin(latest_collection, true())
        .cte("dataset_evidence")
    )


def _inventory(now: datetime, include_qualified_name: bool):
    # Worst check outcome is deliberately separate from the weighted Asset RAG score.
    evidence = _evidence(now)
    counts = (
        select(
            evidence.c.table_id,
            func.count().label("total_checks"),
            *(
                func.sum(case((evidence.c.outcome == outcome, 1), else_=0)).label(label)
                for outcome, label in (
                    ("pass", "passed_checks"),
                    ("warn", "warned_checks"),
                    ("fail", "failed_checks"),
                    ("error", "error_checks"),
                    ("not_evaluated", "missing_checks"),
                )
            ),
        )
        .group_by(evidence.c.table_id)
        .subquery()
    )
    latest = select(
        evidence,
        func.row_number()
        .over(
            partition_by=evidence.c.table_id,
            order_by=(
                evidence.c.last_scan_at.desc().nulls_last(),
                case(
                    (evidence.c.last_scan_status.in_(("failed", "cancelled")), 0),
                    (evidence.c.last_scan_status == "completed", 2),
                    else_=1,
                ),
                evidence.c.check_id.desc(),
            ),
        )
        .label("position"),
    ).subquery()
    quality_status = case(
        (counts.c.failed_checks > 0, "critical"),
        (counts.c.warned_checks > 0, "needs_attention"),
        (
            (counts.c.error_checks > 0) | (counts.c.missing_checks > 0),
            "not_assessed",
        ),
        else_="healthy",
    )
    return (
        select(
            Asset.id,
            Asset.name,
            (
                Asset.external_qualified_name
                if include_qualified_name
                else literal(None)
            ).label("qualified_name"),
            Asset.source_system_id,
            SourceSystem.name.label("source_system_name"),
            Asset.effective_domain_id.label("data_domain_id"),
            Domain.name.label("data_domain_name"),
            Asset.data_owner_id.label("owner_id"),
            _owner_name().label("owner_name"),
            *(
                counts.c[field]
                for field in (
                    "total_checks",
                    "passed_checks",
                    "warned_checks",
                    "failed_checks",
                    "error_checks",
                    "missing_checks",
                )
            ),
            quality_status.label("quality_status"),
            latest.c.last_scan_at,
            latest.c.last_scan_status,
        )
        .join(counts, counts.c.table_id == Asset.id)
        .join(latest, (latest.c.table_id == Asset.id) & (latest.c.position == 1))
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .outerjoin(Domain, Domain.id == Asset.effective_domain_id)
        .outerjoin(User, User.id == Asset.data_owner_id)
    )


def _owner_name():
    # Public identities use display/person names only, never email or login credentials.
    return cast(
        func.coalesce(
            func.nullif(func.trim(User.display_name), ""),
            func.nullif(func.trim(func.concat(User.firstname, " ", User.lastname)), ""),
            case((User.id.is_not(None), "Unnamed owner")),
        ),
        CatalogueString,
    )


def list_datasets(
    db: Session,
    *,
    search: str = "",
    quality_status: Literal["healthy", "needs_attention", "critical", "not_assessed"]
    | None = None,
    data_domain_id: int | None = None,
    data_domain_ids: list[int] | None = None,
    source_system_id: int | None = None,
    owner_id: int | None = None,
    sort_by: Literal["name", "last_scan_at"] = "last_scan_at",
    sort_direction: Literal["asc", "desc"] = "desc",
    offset: int = 0,
    limit: int = 25,
    include_qualified_name: bool = True,
) -> DataQualityDatasetPage:
    # All filters, summaries and pagination share the same server-side table projection.
    inventory = _inventory(
        datetime.now(UTC).replace(tzinfo=None), include_qualified_name
    ).subquery()
    statement = select(inventory)
    for field, value in (
        ("quality_status", quality_status),
        ("data_domain_id", data_domain_id),
        ("source_system_id", source_system_id),
        ("owner_id", owner_id),
    ):
        if value is not None:
            statement = statement.where(inventory.c[field] == value)
    if data_domain_ids:
        # Count and paginate only tables in one of the selected exact Domains.
        statement = statement.where(inventory.c.data_domain_id.in_(data_domain_ids))
    if search.strip():
        statement = statement.where(
            or_(
                inventory.c.name.contains(search.strip(), autoescape=True),
                *(
                    [
                        inventory.c.qualified_name.contains(
                            search.strip(), autoescape=True
                        )
                    ]
                    if include_qualified_name
                    else []
                ),
            )
        )
    filtered = statement.cte("filtered_datasets")
    counts = dict(
        db.execute(
            select(filtered.c.quality_status, func.count()).group_by(
                filtered.c.quality_status
            )
        ).all()
    )
    total = sum(counts.values())
    order_column = filtered.c[sort_by]
    order = order_column.asc() if sort_direction == "asc" else order_column.desc()
    rows = db.execute(
        select(filtered)
        .order_by(order.nulls_last(), filtered.c.name.asc(), filtered.c.id.asc())
        .offset(offset)
        .limit(limit)
    ).mappings()
    items = []
    for row in rows:
        values = dict(row)
        if values["last_scan_at"] is not None:
            values["last_scan_at"] = values["last_scan_at"].replace(tzinfo=UTC)
        items.append(DataQualityDatasetRead.model_validate(values))
    return DataQualityDatasetPage(
        items=items,
        total=total,
        offset=offset,
        limit=limit,
        summary=DataQualityDatasetSummary(datasets_with_checks=total, **counts),
    )


def list_owners(
    db: Session,
    *,
    search: str = "",
    owner_id: int | None = None,
    offset: int = 0,
    limit: int = 25,
) -> DataQualityDatasetOwnerPage:
    # Dropdown choices include only explicit owners of eligible Tables with active checks.
    tables = select(_table_checks().c.table_id).distinct().subquery()
    owners = (
        select(User.id, _owner_name().label("name"))
        .join(Asset, Asset.data_owner_id == User.id)
        .join(tables, tables.c.table_id == Asset.id)
        .distinct()
        .subquery()
    )
    statement = select(owners)
    if owner_id is not None:
        statement = statement.where(owners.c.id == owner_id)
    if search.strip():
        statement = statement.where(
            owners.c.name.contains(search.strip(), autoescape=True)
        )
    filtered = statement.subquery()
    total = db.scalar(select(func.count()).select_from(filtered)) or 0
    rows = db.execute(
        select(filtered)
        .order_by(filtered.c.name.asc(), filtered.c.id.asc())
        .offset(offset)
        .limit(limit)
    ).mappings()
    return DataQualityDatasetOwnerPage(
        items=[DataQualityDatasetOwner.model_validate(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )
