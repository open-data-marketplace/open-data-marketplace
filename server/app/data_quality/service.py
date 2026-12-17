"""Data Quality use cases, authorization, history and bounded read projections."""

from datetime import UTC, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import Select, String, case, cast, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, lazyload, selectinload

from app.assets.access import can_manage_data_asset
from app.assets.model import Asset, AssetStatus, AssetType
from app.assets.schemas import AssetRead
from app.assets.service import asset_search_conditions
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
    require_contribution,
    require_resource_contribution,
)
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal, Principal
from app.data_issues.quality import process_quality_result
from app.data_products.model import DataProduct, DataProductAsset
from app.data_quality.check_ownership import (
    AGENT_CHECK_PROVIDER,
    agent_check_instance,
    agent_owns_check,
    check_registration_asset_scope,
)
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityRagStatus,
    DataQualityResult,
)
from app.data_quality.schemas import (
    AssetReference,
    DataQualityAssessmentPage,
    DataQualityAssessmentRead,
    DataQualityAssetSummary,
    DataQualityCheckCreate,
    DataQualityCheckPage,
    DataQualityCheckRead,
    DataQualityCheckSort,
    DataQualityCheckSummary,
    DataQualityCheckTrend,
    DataQualityCheckTrends,
    DataQualityCheckUpdate,
    DataQualityDomainOverviewItem,
    DataQualityDomainOverviewPage,
    DataQualityDomainOverviewSummary,
    DataQualityExecutionCreate,
    DataQualityExecutionPage,
    DataQualityExecutionRead,
    DataQualityExecutionUpdate,
    DataQualityOutcomePoint,
    DataQualityOverviewItem,
    DataQualityOverviewPage,
    DataQualityOverviewSummary,
    DataQualityProductAssessment,
    DataQualityProductAsset,
    DataQualityResultRead,
    DataQualityScoreCheck,
    DataQualityScoreDetails,
    DataQualityScoreSummary,
    DataQualityTrend,
    DataQualityTrendPoint,
)
from app.data_quality.scoring import (
    MINIMUM_COVERAGE,
    OUTCOME_SCORES,
    QualityState,
    asset_quality_projection,
    calculate_asset_quality,
    check_outcome_expression,
    classify_check_result,
    load_asset_qualities,
    load_asset_quality,
    load_quality_evidence,
    lock_quality_assets,
    recalculate_asset_assessment,
    recalculate_asset_assessments,
)
from app.discovery.visibility import PublicVisibility
from app.domains.model import Domain
from app.external_agents.permissions import DATA_QUALITY_INGEST_PERMISSION
from app.source_systems.model import SourceSystem


def _database_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def _read_asset(asset_id: int, db: Session) -> Asset:
    asset = db.scalar(
        select(Asset)
        .options(
            joinedload(Asset.asset_type),
            joinedload(Asset.source_system).joinedload(SourceSystem.data_domain),
        )
        .where(Asset.id == asset_id)
    )
    if asset is None:
        raise HTTPException(404, "Asset not found")
    return asset


def _asset_reference(asset: Asset) -> AssetReference:
    source = asset.source_system
    data_domain = (
        asset.effective_data_domain
        if asset.assignment_resolved_at is not None
        else (source.data_domain if source is not None else None)
    )
    return AssetReference(
        id=asset.id,
        name=asset.display_name or asset.name,
        asset_type_id=asset.asset_type_id,
        asset_type_name=asset.asset_type.name,
        asset_type_code=asset.asset_type.code,
        source_system_id=asset.source_system_id,
        source_system_name=source.name if source is not None else None,
        data_domain_id=asset.effective_domain_id,
        data_domain_name=data_domain.name if data_domain is not None else None,
    )


def can_manage_data_quality_check(db: Session, actor: Principal, asset: Asset) -> bool:
    # A Quality Check can be maintained by the Asset custody team or its effective Data Domain.
    domain_id = asset.effective_domain_id
    return can_manage_data_asset(db, actor, asset) or (
        domain_id is not None and policy.can_manage_catalog_domain(db, actor, domain_id)
    )


def _require_asset_management(db: Session, actor: Principal, asset: Asset) -> None:
    # Reuse the same Asset boundary for Check and execution maintenance.
    if not can_manage_data_quality_check(db, actor, asset):
        raise HTTPException(403, "You cannot manage Data Quality for this Asset")


def _asset_for_check_management(db: Session, actor: Principal, asset_id: int) -> Asset:
    asset = _read_asset(asset_id, db)
    _require_asset_management(db, actor, asset)
    return asset


def _check(
    db: Session,
    check_id: int,
    *,
    lock: bool = False,
    owner: AgentPrincipal | None = None,
) -> DataQualityCheck:
    statement = (
        select(DataQualityCheck)
        .options(
            joinedload(DataQualityCheck.asset)
            .joinedload(Asset.source_system)
            .joinedload(SourceSystem.data_domain),
            joinedload(DataQualityCheck.asset).joinedload(Asset.asset_type),
        )
        .where(DataQualityCheck.id == check_id)
    )
    if owner is not None:
        # The receipt reader selects the Check owner and the eligible Asset in the same statement.
        statement = statement.where(
            DataQualityCheck.provider.collate("C") == AGENT_CHECK_PROVIDER,
            DataQualityCheck.external_instance.collate("C")
            == agent_check_instance(owner.agent_id),
            DataQualityCheck.asset.has(check_registration_asset_scope(owner.domain_id)),
        )
    if lock:
        # Check-to-Asset identity cannot change through the API; discover it before locking children.
        asset_id = db.scalar(
            select(DataQualityCheck.asset_id).where(DataQualityCheck.id == check_id)
        )
        if asset_id is None:
            raise HTTPException(404, "Data Quality check not found")
        lock_quality_assets(db, [asset_id])
        statement = statement.with_for_update(of=DataQualityCheck).execution_options(
            populate_existing=True
        )
    check = db.scalar(statement)
    if check is None or check.asset is None:
        # A scope-filtered join can conceal the Asset after the Check ID has been resolved.
        raise HTTPException(404, "Data Quality check not found")
    return check


def _latest_results(db: Session, check_ids: list[int]) -> dict[int, DataQualityResult]:
    if not check_ids:
        return {}
    return {
        row.check_id: row
        for row in db.scalars(
            select(DataQualityResult)
            .where(
                DataQualityResult.current_check_id.in_(check_ids),
            )
            .order_by(DataQualityResult.check_id)
        )
    }


def _check_read(
    check: DataQualityCheck,
    result: DataQualityResult | None = None,
) -> DataQualityCheckRead:
    return DataQualityCheckRead(
        id=check.id,
        asset_id=check.asset_id,
        name=check.name,
        description=check.description,
        check_type=check.check_type,
        provider=check.provider,
        external_instance=check.external_instance,
        external_check_id=check.external_check_id,
        external_url=check.external_url,
        definition=check.definition,
        severity=check.severity,
        weight=check.weight,
        status=check.status,
        freshness_interval_hours=check.freshness_interval_hours,
        created_at=check.created_at,
        updated_at=check.updated_at,
        asset=_asset_reference(check.asset),
        latest_result=(
            DataQualityResultRead.model_validate(result) if result is not None else None
        ),
    )


def _quality_scope(
    db: Session,
    asset_id: int | None,
    include_descendants: bool,
    check_level: Literal["direct", "column"] | None = None,
) -> list[int] | None:
    # Effective quality follows configured physical containment, never matching names.
    if asset_id is None:
        if include_descendants or check_level is not None:
            raise HTTPException(
                422, "asset_id is required for hierarchy or check level"
            )
        return None
    if include_descendants:
        from app.data_quality.hierarchy import containment_asset_ids

        _read_asset(asset_id, db)
        return containment_asset_ids(db, asset_id)
    return [asset_id]


def list_checks(
    db: Session,
    *,
    asset_id: int | None = None,
    include_descendants: bool = False,
    check_level: Literal["direct", "column"] | None = None,
    source_system_id: int | None = None,
    data_domain_id: int | None = None,
    data_domain_ids: list[int] | None = None,
    asset_type_id: int | None = None,
    check_type: str | None = None,
    include_qualified_name: bool = True,
    provider: str | None = None,
    severity: str | None = None,
    status: str | None = None,
    latest_outcome: str | None = None,
    search: str = "",
    sort_by: DataQualityCheckSort = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: int = 0,
    limit: int = 25,
) -> DataQualityCheckPage:
    asset_ids = _quality_scope(db, asset_id, include_descendants, check_level)
    # One current result per check is guaranteed by the database's generated unique key.
    outcome = check_outcome_expression(datetime.now(UTC).replace(tzinfo=None))
    statement = (
        select(DataQualityCheck, DataQualityResult, outcome.label("current_outcome"))
        .join(Asset, Asset.id == DataQualityCheck.asset_id)
        .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
        .outerjoin(Domain, Domain.id == Asset.effective_domain_id)
        .outerjoin(
            DataQualityResult,
            DataQualityResult.current_check_id == DataQualityCheck.id,
        )
        .outerjoin(
            DataQualityExecution,
            DataQualityExecution.id == DataQualityResult.execution_id,
        )
    )
    if asset_ids is not None:
        statement = statement.where(DataQualityCheck.asset_id.in_(asset_ids))
    if check_level == "direct":
        statement = statement.where(DataQualityCheck.asset_id == asset_id)
    elif check_level == "column":
        statement = statement.join(
            AssetType, AssetType.id == Asset.asset_type_id
        ).where(AssetType.code == "column")
    if source_system_id is not None:
        statement = statement.where(Asset.source_system_id == source_system_id)
    if data_domain_id is not None:
        statement = statement.where(Asset.effective_domain_id == data_domain_id)
    if data_domain_ids:
        # Match any selected exact Domain; parent selection does not expand descendants here.
        statement = statement.where(Asset.effective_domain_id.in_(data_domain_ids))
    if asset_type_id is not None:
        statement = statement.where(Asset.asset_type_id == asset_type_id)
    if check_type is not None:
        statement = statement.where(DataQualityCheck.check_type == check_type)
    if provider is not None:
        statement = statement.where(DataQualityCheck.provider == provider)
    if severity is not None:
        statement = statement.where(DataQualityCheck.severity == severity)
    if status is not None:
        statement = statement.where(DataQualityCheck.status == status)
    if latest_outcome is not None:
        statement = statement.where(outcome == latest_outcome)
    if search.strip():
        statement = statement.where(
            or_(
                DataQualityCheck.name.contains(search.strip(), autoescape=True),
                Asset.name.contains(search.strip(), autoescape=True),
                Asset.display_name.contains(search.strip(), autoescape=True),
                *(
                    [
                        DataQualityCheck.description.contains(
                            search.strip(), autoescape=True
                        ),
                        Asset.external_qualified_name.contains(
                            search.strip(), autoescape=True
                        ),
                    ]
                    if include_qualified_name
                    else []
                ),
            )
        )
    filtered = statement.subquery()
    counts = dict(
        db.execute(
            select(filtered.c.current_outcome, func.count())
            .where(filtered.c.status == "active")
            .group_by(filtered.c.current_outcome)
        ).all()
    )
    total = db.scalar(select(func.count()).select_from(filtered)) or 0
    order_column = {
        "name": DataQualityCheck.name,
        "created_at": DataQualityCheck.created_at,
        "updated_at": DataQualityCheck.updated_at,
        "severity": case(
            # Compare through the mapped enum so PostgreSQL keeps severity labels correctly typed.
            *(
                (DataQualityCheck.severity == level, rank)
                for rank, level in enumerate(("low", "medium", "high", "critical"))
            )
        ),
        "status": DataQualityCheck.status,
        "outcome": case(
            {"fail": 0, "warn": 1, "error": 2, "pass": 3, "not_evaluated": 4},
            value=outcome,
        ),
        "last_execution_at": DataQualityResult.executed_at,
        "asset": func.coalesce(Asset.display_name, Asset.name),
        "domain": Domain.name,
    }[sort_by]
    order = order_column.asc() if sort_direction == "asc" else order_column.desc()
    rows = (
        db.execute(
            statement.options(
                joinedload(DataQualityCheck.asset)
                .joinedload(Asset.source_system)
                .joinedload(SourceSystem.data_domain),
                joinedload(DataQualityCheck.asset).joinedload(Asset.asset_type),
            )
            .order_by(order, DataQualityCheck.id)
            .offset(offset)
            .limit(limit)
        )
        .unique()
        .all()
    )
    items = [
        _check_read(check, result).model_copy(
            update={
                "current_outcome": current_outcome,
                # The inventory exposes the same current-evidence score used in Asset scoring.
                "score": OUTCOME_SCORES.get(current_outcome),
                "asset_qualified_name": check.asset.external_qualified_name
                if include_qualified_name
                else None,
            }
        )
        for check, result, current_outcome in rows
    ]
    return DataQualityCheckPage(
        items=items,
        total=total,
        offset=offset,
        limit=limit,
        summary=DataQualityCheckSummary(
            active_checks=sum(counts.values()),
            passed_checks=counts.get("pass", 0),
            warned_checks=counts.get("warn", 0),
            failed_checks=counts.get("fail", 0),
            error_checks=counts.get("error", 0),
            missing_checks=counts.get("not_evaluated", 0),
        ),
        check_types=[
            value
            for value in db.scalars(
                select(DataQualityCheck.check_type)
                .where(
                    DataQualityCheck.check_type.is_not(None),
                    DataQualityCheck.check_type != "",
                )
                .distinct()
                .order_by(DataQualityCheck.check_type)
            )
            if value is not None
        ],
    )


def read_check(
    db: Session, check_id: int, *, owner: AgentPrincipal | None = None
) -> DataQualityCheckRead:
    # A receipt can select an owned Check while ordinary catalogue callers use their existing policies.
    check = _check(db, check_id, owner=owner)
    return _check_read(check, _latest_results(db, [check.id]).get(check.id))


def _commit_or_conflict(db: Session, message: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, detail=message) from None


def create_check(
    db: Session, actor: Principal, data: DataQualityCheckCreate
) -> DataQualityCheckRead:
    asset = _asset_for_check_management(db, actor, data.asset_id)
    lock_quality_assets(db, [asset.id])
    db.refresh(asset)
    _require_asset_management(db, actor, asset)
    # Provider identity for agent-created Checks is assigned only by the registration service.
    if data.provider.casefold() == AGENT_CHECK_PROVIDER:
        raise HTTPException(
            422, "This Check provider is reserved for agent registration"
        )
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[ContributionScope(CS.DATA_QUALITY_CHECK, asset.resolve_domain_id())],
    )
    check = DataQualityCheck(**data.model_dump())
    db.add(check)
    try:
        db.flush()
        recalculate_asset_assessment(db, asset.id, commit=False)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Data Quality check conflicts with existing data"
        ) from None
    db.refresh(check)
    return read_check(db, check.id)


def update_check(
    db: Session,
    actor: Principal,
    check_id: int,
    data: DataQualityCheckUpdate,
) -> DataQualityCheckRead:
    check = _check(db, check_id, lock=True)
    _require_asset_management(db, actor, check.asset)
    require_resource_contribution(db, actor, check)
    changes = data.model_dump(exclude_unset=True)
    # Human managers can govern a Check's lifecycle while its producer and retry identity stay fixed.
    if check.provider == AGENT_CHECK_PROVIDER:
        if any(
            changes.get(key, getattr(check, key)) != getattr(check, key)
            for key in ("provider", "external_instance", "external_check_id")
        ):
            raise HTTPException(422, "Agent Check producer identity is fixed")
    elif data.provider and data.provider.casefold() == AGENT_CHECK_PROVIDER:
        raise HTTPException(
            422, "This Check provider is reserved for agent registration"
        )
    for field, value in changes.items():
        setattr(check, field, value)
    try:
        recalculate_asset_assessment(db, check.asset_id, commit=False)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Data Quality check conflicts with existing data"
        ) from None
    db.refresh(check)
    return read_check(db, check.id)


def delete_check(
    db: Session, actor: Principal, check_id: int
) -> DataQualityCheckRead | None:
    check = _check(db, check_id, lock=True)
    _require_asset_management(db, actor, check.asset)
    require_resource_contribution(db, actor, check, CA.DELETE)
    has_history = (
        db.scalar(
            select(DataQualityResult.id)
            .where(DataQualityResult.check_id == check.id)
            .limit(1)
            .with_for_update(read=True)
        )
        is not None
    )
    asset_id = check.asset_id
    try:
        if has_history:
            check.status = "deprecated"
        else:
            db.delete(check)
        recalculate_asset_assessment(db, asset_id, commit=False)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409, "Data Quality check could not be deleted or deprecated"
        ) from None
    if has_history:
        db.refresh(check)
        return read_check(db, check.id)
    return None


def _authorize_ingestion(
    db: Session, actor: Principal, checks: list[DataQualityCheck]
) -> None:
    if policy.is_admin(actor):
        return
    if (
        isinstance(actor, AgentPrincipal)
        and DATA_QUALITY_INGEST_PERMISSION in actor.permissions
    ):
        # An ingestion agent is limited to Assets in its exact Data Domain.
        # The existing ingest grant also respects the producer boundary on agent-created Checks.
        if checks and all(
            check.asset.source_system is not None
            and check.asset.effective_domain_id == actor.domain_id
            and (
                check.provider != AGENT_CHECK_PROVIDER
                or agent_owns_check(check, actor.agent_id)
            )
            for check in checks
        ):
            return
    raise HTTPException(403, "Privileged Data Quality ingestion access is required")


def _authorize_execution_access(
    db: Session,
    actor: Principal | ApplicationPrincipal,
    execution: DataQualityExecution,
    *,
    submitted: DataQualityExecutionCreate | None = None,
) -> None:
    check_ids = [result.check_id for result in execution.results]
    if isinstance(actor, ApplicationPrincipal):
        from app.external_applications.quality_evidence_service import (
            PROVIDER,
            authorize_publication,
            instance,
            unavailable,
            validate_retry,
        )

        authorize_publication(db, actor, check_ids)
        if execution.provider != PROVIDER or execution.external_instance != instance(
            actor
        ):
            raise unavailable()
        if submitted is None:
            raise HTTPException(
                409, "An application execution retry requires its original evidence"
            )
        validate_retry(execution, submitted)
        return
    checks = list(
        db.scalars(
            select(DataQualityCheck)
            .options(joinedload(DataQualityCheck.asset).joinedload(Asset.source_system))
            .where(DataQualityCheck.id.in_(check_ids))
            .order_by(DataQualityCheck.id)
        )
    )
    if len(checks) != len(check_ids):
        raise HTTPException(409, "Execution contains an unavailable check")
    _authorize_ingestion(db, actor, checks)


def _execution(
    db: Session, execution_id: int, *, lock: bool = False
) -> DataQualityExecution:
    statement = (
        select(DataQualityExecution)
        .options(selectinload(DataQualityExecution.results))
        .where(DataQualityExecution.id == execution_id)
    )
    if lock:
        # Execution result membership is fixed at ingestion; lock its Assets before the mutable execution.
        asset_ids = list(
            db.scalars(
                select(DataQualityCheck.asset_id)
                .join(
                    DataQualityResult, DataQualityResult.check_id == DataQualityCheck.id
                )
                .where(DataQualityResult.execution_id == execution_id)
            )
        )
        if not asset_ids:
            # An execution invisible to this read view must not invert Asset-before-evidence locking.
            raise HTTPException(404, "Data Quality execution not found")
        lock_quality_assets(db, asset_ids)
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    execution = db.scalar(statement)
    if execution is None:
        raise HTTPException(404, "Data Quality execution not found")
    return execution


def read_execution(db: Session, execution_id: int) -> DataQualityExecutionRead:
    return _execution_read(_execution(db, execution_id))


def _execution_read(
    row: DataQualityExecution,
    results: list[DataQualityResultRead] | None = None,
) -> DataQualityExecutionRead:
    # Report measured check outcomes independently of the collector's run state.
    evidence = (
        results
        if results is not None
        else [DataQualityResultRead.model_validate(result) for result in row.results]
    )
    return DataQualityExecutionRead(
        id=row.id,
        provider=row.provider,
        external_instance=row.external_instance,
        external_execution_id=row.external_execution_id,
        execution_status=row.execution_status,
        execution_kind=row.execution_kind,
        started_at=row.started_at,
        completed_at=row.completed_at,
        error_message=row.error_message,
        created_at=row.created_at,
        results=evidence,
        total_checks=len(evidence),
        passed_checks=sum(result.outcome == "pass" for result in evidence),
        warned_checks=sum(result.outcome == "warn" for result in evidence),
        failed_checks=sum(result.outcome == "fail" for result in evidence),
        error_checks=sum(result.outcome == "error" for result in evidence),
    )


def list_executions(
    db: Session,
    *,
    asset_id: int | None = None,
    include_descendants: bool = False,
    provider: str | None = None,
    execution_status: str | None = None,
    offset: int = 0,
    limit: int = 25,
) -> DataQualityExecutionPage:
    asset_ids = _quality_scope(db, asset_id, include_descendants)
    statement = select(DataQualityExecution)
    if provider is not None:
        statement = statement.where(DataQualityExecution.provider == provider)
    if execution_status is not None:
        statement = statement.where(
            DataQualityExecution.execution_status == execution_status
        )
    if asset_id is not None:
        statement = (
            statement.join(DataQualityResult)
            .join(DataQualityCheck)
            .where(DataQualityCheck.asset_id.in_(asset_ids or []))
            .distinct()
        )
    total = (
        db.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
        or 0
    )
    if asset_id is None:
        statement = statement.options(selectinload(DataQualityExecution.results))
    executions = list(
        db.scalars(
            statement.order_by(
                DataQualityExecution.started_at.desc(), DataQualityExecution.id.desc()
            )
            .offset(offset)
            .limit(limit)
        ).unique()
    )
    if asset_id is None:
        items = [_execution_read(row) for row in executions]
    else:
        # Scope the projection, not the ORM relationship: another reader in this
        # request must still see the complete shared execution.
        results_by_execution: dict[int, list[DataQualityResultRead]] = {
            row.id: [] for row in executions
        }
        if executions:
            for result in db.scalars(
                select(DataQualityResult)
                .join(DataQualityCheck)
                .where(
                    DataQualityResult.execution_id.in_(results_by_execution),
                    DataQualityCheck.asset_id.in_(asset_ids or []),
                )
                .order_by(DataQualityResult.id)
            ):
                results_by_execution[result.execution_id].append(
                    DataQualityResultRead.model_validate(result)
                )
        items = [
            _execution_read(row, results_by_execution[row.id]) for row in executions
        ]
    return DataQualityExecutionPage(
        items=items,
        total=total,
        offset=offset,
        limit=limit,
    )


def _existing_external_execution(
    db: Session, data: DataQualityExecutionCreate
) -> DataQualityExecution | None:
    if data.external_execution_id is None:
        return None
    return db.scalar(
        select(DataQualityExecution)
        .options(selectinload(DataQualityExecution.results))
        .where(
            DataQualityExecution.provider == data.provider,
            DataQualityExecution.external_instance_key
            == (data.external_instance or ""),
            DataQualityExecution.external_execution_id == data.external_execution_id,
        )
        .with_for_update()
    )


def create_execution(
    db: Session, actor: Principal, data: DataQualityExecutionCreate
) -> DataQualityExecutionRead:
    return _ingest_execution(db, data, actor=actor)


def create_seed_execution(
    db: Session, data: DataQualityExecutionCreate
) -> DataQualityExecutionRead:
    """Ingest trusted demo history without an HTTP principal or an intermediate commit."""
    return _ingest_execution(
        db,
        data,
        actor=None,
        commit=False,
        recalculate=False,
        report_issues=False,
    )


def _ingest_execution(
    db: Session,
    data: DataQualityExecutionCreate,
    *,
    actor: Principal | ApplicationPrincipal | None,
    assessed_at: datetime | None = None,
    commit: bool = True,
    recalculate: bool = True,
    report_issues: bool = True,
    ingestion_run_id: int | None = None,
) -> DataQualityExecutionRead:
    # Serialize overlapping Assets before check, result or external-execution identity locks.
    check_ids = [item.check_id for item in data.results]
    if isinstance(actor, ApplicationPrincipal):
        from app.external_applications.quality_evidence_service import (
            authorize_publication,
        )

        authorize_publication(db, actor, check_ids)
    asset_ids = list(
        db.scalars(
            select(DataQualityCheck.asset_id).where(DataQualityCheck.id.in_(check_ids))
        )
    )
    if len(asset_ids) != len(check_ids):
        raise HTTPException(422, "One or more referenced checks do not exist")
    lock_quality_assets(db, asset_ids)
    existing = _existing_external_execution(db, data)
    # Single observations deduplicate independently of the collector's changing batch identity.
    if existing is None and len(data.results) == 1:
        item = data.results[0]
        if item.external_result_id is not None:
            prior = db.scalar(
                select(DataQualityResult).where(
                    DataQualityResult.check_id == item.check_id,
                    DataQualityResult.external_result_id.collate("C")
                    == item.external_result_id,
                )
            )
            if prior is not None:
                existing = _execution(db, prior.execution_id)
    if existing is not None:
        if actor is not None:
            _authorize_execution_access(db, actor, existing, submitted=data)
        return _execution_read(existing)

    check_rows = list(
        db.scalars(
            select(DataQualityCheck)
            .options(
                joinedload(DataQualityCheck.asset)
                .joinedload(Asset.source_system)
                .joinedload(SourceSystem.data_domain)
            )
            .where(DataQualityCheck.id.in_(check_ids))
            .order_by(DataQualityCheck.id)
            # Asset ownership is already locked; nullable catalogue details are read-only.
            .with_for_update(of=DataQualityCheck)
            .execution_options(populate_existing=True)
        )
    )
    checks = {check.id: check for check in check_rows}
    if len(checks) != len(data.results):
        raise HTTPException(422, "One or more referenced checks do not exist")
    if actor is not None and not isinstance(actor, ApplicationPrincipal):
        _authorize_ingestion(db, actor, check_rows)
        require_contribution(
            db,
            actor,
            authorized=True,
            action=CA.INGEST,
            scopes=[
                ContributionScope(
                    CS.DATA_QUALITY_EXECUTION, check.asset.resolve_domain_id()
                )
                for check in check_rows
            ],
        )

    if actor is None:
        require_background_contribution(
            db,
            CA.INGEST,
            [
                ContributionScope(
                    CS.DATA_QUALITY_EXECUTION, check.asset.resolve_domain_id()
                )
                for check in check_rows
            ],
        )
    assets_changed = sorted({check.asset_id for check in check_rows})
    execution = DataQualityExecution(
        provider=data.provider,
        external_instance=data.external_instance,
        external_execution_id=data.external_execution_id,
        execution_status=data.execution_status,
        started_at=_database_datetime(data.started_at),
        completed_at=(
            _database_datetime(data.completed_at)
            if data.completed_at is not None
            else None
        ),
        error_message=data.error_message,
        execution_kind=data.execution_kind,
        provider_status=data.provider_status,
    )
    db.add(execution)
    try:
        db.flush()
        for item in data.results:
            check = checks[item.check_id]
            current = db.scalar(
                select(DataQualityResult)
                .where(
                    DataQualityResult.check_id == check.id,
                    DataQualityResult.record_status == "current",
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            executed_at = _database_datetime(
                item.executed_at or data.completed_at or data.started_at
            )
            is_newer = current is None or (
                executed_at,
                execution.id,
            ) > (current.executed_at, current.execution_id)
            if is_newer and current is not None:
                current.record_status = "archived"
            db.add(
                DataQualityResult(
                    check_id=check.id,
                    execution_id=execution.id,
                    outcome=item.outcome,
                    record_status="current" if is_newer else "archived",
                    measured_value=item.measured_value,
                    measured_value_json=item.measured_value_json,
                    threshold_json=item.threshold_json,
                    message=item.message,
                    executed_at=executed_at,
                    external_result_id=item.external_result_id,
                    provider_outcome=item.provider_outcome,
                    data_timestamp=_database_datetime(item.data_timestamp)
                    if item.data_timestamp is not None
                    else None,
                    measured_unit=item.measured_unit,
                    definition_snapshot=item.definition_snapshot,
                    scope_snapshot_json=item.scope_snapshot_json,
                    mapping_snapshot_json=item.mapping_snapshot_json,
                    provider_metadata_json=item.provider_metadata_json,
                    ingestion_run_id=ingestion_run_id,
                )
            )
        db.flush()
        # Live scans report newly saved observations even when assessments are refreshed in batches.
        if report_issues:
            for result in db.scalars(
                select(DataQualityResult).where(
                    DataQualityResult.execution_id == execution.id
                )
            ):
                scope = result.scope_snapshot_json if data.provider == "soda" else None
                process_quality_result(db, result.id, scope=scope)
        if recalculate:
            recalculate_asset_assessments(
                db, assets_changed, commit=False, now=assessed_at
            )
        if commit:
            db.commit()
    except HTTPException:
        # Automated issue intake participates in this execution; a denied downstream scope rolls back every result.
        db.rollback()
        raise
    except IntegrityError:
        db.rollback()
        if data.external_execution_id is not None:
            existing = _existing_external_execution(db, data)
            if existing is not None:
                if actor is not None:
                    _authorize_execution_access(db, actor, existing, submitted=data)
                return _execution_read(existing)
        raise HTTPException(
            409, "Execution ingestion conflicts with existing data"
        ) from None
    if not commit:
        db.flush()
    return read_execution(db, execution.id)


def update_execution(
    db: Session,
    actor: Principal,
    execution_id: int,
    data: DataQualityExecutionUpdate,
) -> DataQualityExecutionRead:
    execution = _execution(db, execution_id, lock=True)
    asset_ids = sorted(
        set(
            db.scalars(
                select(DataQualityCheck.asset_id).where(
                    DataQualityCheck.id.in_(
                        [result.check_id for result in execution.results]
                    )
                )
            )
        )
    )
    lock_quality_assets(db, asset_ids)
    assets = [_read_asset(asset_id, db) for asset_id in asset_ids]
    for asset in assets:
        _require_asset_management(db, actor, asset)
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.EDIT,
        scopes=[
            ContributionScope(CS.DATA_QUALITY_EXECUTION, asset.resolve_domain_id())
            for asset in assets
        ],
    )
    for field, value in data.model_dump(exclude_unset=True).items():
        if field == "completed_at" and value is not None:
            value = _database_datetime(value)
        setattr(execution, field, value)
    recalculate_asset_assessments(db, asset_ids, commit=False)
    _commit_or_conflict(db, "Data Quality execution could not be updated")
    return read_execution(db, execution.id)


def list_check_results(
    db: Session,
    check_id: int,
    *,
    offset: int = 0,
    limit: int = 25,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    sort_direction: Literal["asc", "desc"] = "desc",
) -> tuple[list[DataQualityResultRead], int]:
    if db.get(DataQualityCheck, check_id) is None:
        raise HTTPException(404, "Data Quality check not found")
    conditions = [DataQualityResult.check_id == check_id]
    if from_date is not None:
        conditions.append(
            DataQualityResult.executed_at >= _database_datetime(from_date)
        )
    if to_date is not None:
        conditions.append(DataQualityResult.executed_at <= _database_datetime(to_date))
    total = db.scalar(select(func.count(DataQualityResult.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(DataQualityResult)
        .options(joinedload(DataQualityResult.execution))
        .where(*conditions)
        .order_by(
            DataQualityResult.executed_at.asc()
            if sort_direction == "asc"
            else DataQualityResult.executed_at.desc(),
            DataQualityResult.id.asc()
            if sort_direction == "asc"
            else DataQualityResult.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    return [_history_result(row) for row in rows], total


def _history_result(row: DataQualityResult) -> DataQualityResultRead:
    return DataQualityResultRead.model_validate(row).model_copy(
        update={
            "execution_reference": row.execution.external_execution_id
            or str(row.execution_id),
            "execution_status": row.execution.execution_status,
        }
    )


def read_check_trends(
    db: Session,
    check_ids: list[int],
    days: int = 30,
    *,
    recent_limit: int | None = None,
) -> DataQualityCheckTrends:
    """Return chronological actual results, daily or the latest bounded set per Check."""
    if recent_limit is not None and not 1 <= recent_limit <= 8:
        raise HTTPException(422, "recent_limit must be between 1 and 8")
    ids = sorted(set(check_ids))
    known = set(
        db.scalars(select(DataQualityCheck.id).where(DataQualityCheck.id.in_(ids)))
    )
    if known != set(ids):
        raise HTTPException(404, "Data Quality check not found")
    now = datetime.now(UTC).replace(tzinfo=None)
    ranked = (
        select(
            DataQualityResult.id,
            func.row_number()
            .over(
                partition_by=(
                    (
                        DataQualityResult.check_id,
                        func.date(DataQualityResult.executed_at),
                    )
                    if recent_limit is None
                    else (DataQualityResult.check_id,)
                ),
                order_by=(
                    DataQualityResult.executed_at.desc(),
                    DataQualityResult.id.desc(),
                ),
            )
            .label("position"),
        )
        .where(
            DataQualityResult.check_id.in_(ids),
            DataQualityResult.executed_at >= now - timedelta(days=days),
            DataQualityResult.executed_at <= now,
        )
        .subquery()
    )
    rows = db.scalars(
        select(DataQualityResult)
        .options(joinedload(DataQualityResult.execution))
        .join(ranked, ranked.c.id == DataQualityResult.id)
        .where(ranked.c.position <= (recent_limit or 1))
        .order_by(DataQualityResult.executed_at, DataQualityResult.id)
    )
    grouped: dict[int, list[DataQualityResultRead]] = {identity: [] for identity in ids}
    for row in rows:
        grouped[row.check_id].append(_history_result(row))
    return DataQualityCheckTrends(
        days=days,
        items=[
            DataQualityCheckTrend(check_id=identity, points=points)
            for identity, points in grouped.items()
        ],
    )


def read_result(db: Session, result_id: int) -> DataQualityResultRead:
    result = db.get(DataQualityResult, result_id)
    if result is None:
        raise HTTPException(404, "Data Quality result not found")
    return DataQualityResultRead.model_validate(result)


def read_score_details(
    db: Session, asset_id: int, *, offset: int = 0, limit: int = 5
) -> DataQualityScoreDetails:
    """Explain the direct inventory score, never a parent's hierarchical score."""
    asset = _read_asset(asset_id, db)
    checks, results = load_quality_evidence(db, [asset_id])
    now = datetime.now(UTC).replace(tzinfo=None)
    state = calculate_asset_quality(checks, results, now)
    priority = {"fail": 0, "warn": 1, "error": 2, "pass": 3, "missing": 4}
    classified = []
    for check in checks:
        result, execution = results.get(check.id, (None, None))
        outcome, _ = classify_check_result(check, result, execution, now)
        classified.append(
            (priority[outcome], check.name.casefold(), check.id, outcome, check, result)
        )
    classified.sort(key=lambda entry: entry[:3])
    # Only current, policy-classified evidence is returned; histories stay in the detail tab.
    return DataQualityScoreDetails(
        **DataQualityScoreSummary.model_validate(state).model_dump(),
        asset=_asset_reference(asset),
        offset=offset,
        limit=limit,
        checks=[
            DataQualityScoreCheck.model_validate(
                {
                    "id": check.id,
                    "name": check.name,
                    "outcome": "not_evaluated" if outcome == "missing" else outcome,
                    "weight": check.weight,
                    "severity": check.severity,
                    "result": DataQualityResultRead.model_validate(result)
                    if result is not None
                    else None,
                }
            )
            for _, _, _, outcome, check, result in classified[offset : offset + limit]
        ],
    )


def read_asset_summary(
    db: Session, asset_id: int, *, offset: int = 0, limit: int = 100
) -> DataQualityAssetSummary:
    asset = _read_asset(asset_id, db)
    recalculate_asset_assessment(db, asset_id)
    assessment = db.scalar(
        select(DataQualityAssessment).where(
            DataQualityAssessment.asset_id == asset_id,
            DataQualityAssessment.record_status == "current",
        )
    )
    checks = list(
        db.scalars(
            select(DataQualityCheck)
            .options(
                joinedload(DataQualityCheck.asset)
                .joinedload(Asset.source_system)
                .joinedload(SourceSystem.data_domain),
                joinedload(DataQualityCheck.asset).joinedload(Asset.asset_type),
            )
            .where(DataQualityCheck.asset_id == asset_id)
            .order_by(DataQualityCheck.name, DataQualityCheck.id)
            .offset(offset)
            .limit(limit)
        )
    )
    check_count = (
        db.scalar(
            select(func.count(DataQualityCheck.id)).where(
                DataQualityCheck.asset_id == asset_id
            )
        )
        or 0
    )
    results = _latest_results(db, [check.id for check in checks])
    state = load_asset_quality(db, asset_id)
    return DataQualityAssetSummary(
        asset=_asset_reference(asset),
        assessment=(
            DataQualityAssessmentRead.model_validate(assessment)
            if assessment is not None
            else None
        ),
        latest_execution_at=state.latest_execution_at,
        checks=[_check_read(check, results.get(check.id)) for check in checks],
        check_count=check_count,
    )


def read_current_assessment(
    db: Session, asset_id: int
) -> DataQualityAssessmentRead | None:
    _read_asset(asset_id, db)
    recalculate_asset_assessment(db, asset_id)
    assessment = db.scalar(
        select(DataQualityAssessment).where(
            DataQualityAssessment.asset_id == asset_id,
            DataQualityAssessment.record_status == "current",
        )
    )
    return (
        DataQualityAssessmentRead.model_validate(assessment)
        if assessment is not None
        else None
    )


def list_assessment_history(
    db: Session, asset_id: int, *, offset: int = 0, limit: int = 25
) -> DataQualityAssessmentPage:
    _read_asset(asset_id, db)
    total = (
        db.scalar(
            select(func.count(DataQualityAssessment.id)).where(
                DataQualityAssessment.asset_id == asset_id
            )
        )
        or 0
    )
    rows = db.scalars(
        select(DataQualityAssessment)
        .where(DataQualityAssessment.asset_id == asset_id)
        .order_by(
            DataQualityAssessment.assessed_at.desc(), DataQualityAssessment.id.desc()
        )
        .offset(offset)
        .limit(limit)
    )
    return DataQualityAssessmentPage(
        items=[DataQualityAssessmentRead.model_validate(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


def recalculate_asset(
    db: Session, asset_id: int, actor: Principal
) -> DataQualityAssessment | None:
    asset = _asset_for_check_management(db, actor, asset_id)
    return recalculate_asset_assessment(db, asset.id)


def _product_assessment_projection(
    product_id: int,
    assets: list[Asset],
    assessments: dict[int, DataQualityAssessment],
    states: dict[int, QualityState],
) -> DataQualityProductAssessment:
    asset_rows: list[DataQualityProductAsset] = []
    contributing: list[DataQualityProductAsset] = []
    unknown_assets: list[AssetReference] = []
    scores: list[Decimal] = []
    critical_failure = False
    coverage_total = Decimal("0")
    counts = {
        "total_checks": 0,
        "passed_checks": 0,
        "warned_checks": 0,
        "failed_checks": 0,
        "error_checks": 0,
        "missing_checks": 0,
    }
    latest_assessed_at: datetime | None = None
    valid_asset_ids: set[int] = set()
    assessed_asset_ids: set[int] = set()

    for asset in assets:
        if asset.id in assessed_asset_ids:
            continue
        assessed_asset_ids.add(asset.id)
        assessment = assessments.get(asset.id)
        state = states.get(asset.id)
        coverage = assessment.coverage if assessment is not None else Decimal("0")
        coverage_total += coverage
        if assessment is not None:
            latest_assessed_at = max(
                latest_assessed_at or assessment.assessed_at, assessment.assessed_at
            )
            for field in counts:
                counts[field] += getattr(assessment, field)
        asset_critical_failure = state.critical_failure if state is not None else False
        critical_failure = critical_failure or asset_critical_failure
        asset_score = assessment.score if assessment is not None else None
        asset_rag_status: DataQualityRagStatus = (
            assessment.rag_status if assessment is not None else "unknown"
        )
        asset_is_valid = False
        if (
            assessment is not None
            and assessment.score is not None
            and assessment.rag_status != "unknown"
        ):
            asset_is_valid = True
            valid_asset_ids.add(asset.id)
            scores.append(assessment.score)
        else:
            unknown_assets.append(_asset_reference(asset))
        asset_row = DataQualityProductAsset(
            asset=_asset_reference(asset),
            score=asset_score,
            rag_status=asset_rag_status,
            coverage=assessment.coverage if assessment is not None else None,
            critical_failure=asset_critical_failure,
            total_checks=assessment.total_checks if assessment is not None else 0,
            passed_checks=assessment.passed_checks if assessment is not None else 0,
            warned_checks=assessment.warned_checks if assessment is not None else 0,
            failed_checks=assessment.failed_checks if assessment is not None else 0,
            error_checks=assessment.error_checks if assessment is not None else 0,
            missing_checks=assessment.missing_checks if assessment is not None else 0,
            assessed_at=assessment.assessed_at if assessment is not None else None,
            latest_execution_at=state.latest_execution_at
            if state is not None
            else None,
        )
        asset_rows.append(asset_row)
        if asset_is_valid:
            contributing.append(asset_row)

    score = (
        (sum(scores, Decimal("0")) / Decimal(len(scores))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if scores
        else None
    )
    total_assets = len(asset_rows)
    coverage = (
        (coverage_total / Decimal(total_assets)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if total_assets
        else Decimal("0.00")
    )
    asset_coverage = (
        (
            Decimal(len(valid_asset_ids)) * Decimal("100") / Decimal(total_assets)
        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if total_assets
        else Decimal("0.00")
    )
    if critical_failure:
        rag_status = "red"
    elif score is None or coverage < MINIMUM_COVERAGE:
        rag_status = "unknown"
    elif score < Decimal("80"):
        rag_status = "red"
    elif score < Decimal("95"):
        rag_status = "amber"
    else:
        rag_status = "green"
    return DataQualityProductAssessment(
        product_id=product_id,
        score=score,
        rag_status=rag_status,
        coverage=coverage,
        asset_coverage=asset_coverage,
        total_assets=total_assets,
        assets_with_valid_assessments=len(valid_asset_ids),
        assets_without_assessments=sum(
            1 for row in asset_rows if row.assessed_at is None
        ),
        assets_with_unknown_assessments=sum(
            1
            for row in asset_rows
            if row.assessed_at is not None and row.asset.id not in valid_asset_ids
        ),
        total_checks=counts["total_checks"],
        passed_checks=counts["passed_checks"],
        warned_checks=counts["warned_checks"],
        failed_checks=counts["failed_checks"],
        error_checks=counts["error_checks"],
        missing_checks=counts["missing_checks"],
        assessed_at=latest_assessed_at,
        assets=asset_rows,
        contributing_assets=contributing,
        unknown_assets=unknown_assets,
    )


PRODUCT_LOW_QUALITY_SELECTION_POLICY = "product-low-quality/2"


def matches_low_quality_product(
    assessment: DataQualityProductAssessment,
    *,
    maximum_score: Decimal,
    rag_status: DataQualityRagStatus | None = None,
    minimum_coverage: Decimal | None = None,
) -> bool:
    """Select findings from authoritative assessments without recalculating quality.

    Explicit known RAG selectors replace the numeric/critical selection. Unknown
    assessments remain unmeasured, including when explicitly requested. Coverage
    is an inclusive independent filter, including for critical findings.
    """
    # Unknown quality is not evidence of poor quality, and coverage never becomes a score.
    if assessment.rag_status == "unknown" or (
        minimum_coverage is not None and assessment.coverage < minimum_coverage
    ):
        return False
    if rag_status is not None:
        return assessment.rag_status == rag_status

    # A null-score Red is retained under the existing projection's critical override.
    critical_red = assessment.rag_status == "red" and (
        assessment.score is None
        or any(asset.critical_failure for asset in assessment.assets)
    )
    return critical_red or (
        assessment.score is not None and assessment.score < maximum_score
    )


def read_product_assessments(
    db: Session, product_ids: list[int], *, recalculate: bool = True
) -> dict[int, DataQualityProductAssessment]:
    """Project direct Asset links in batches so catalogue and detail use one policy."""
    ordered_product_ids = list(dict.fromkeys(product_ids))
    if not ordered_product_ids:
        return {}
    assets_by_product: dict[int, list[Asset]] = {
        product_id: [] for product_id in ordered_product_ids
    }
    for product_id, asset in db.execute(
        select(DataProductAsset.data_product_id, Asset)
        .join(Asset, Asset.id == DataProductAsset.asset_id)
        .options(
            joinedload(Asset.asset_type),
            joinedload(Asset.source_system).joinedload(SourceSystem.data_domain),
        )
        .where(DataProductAsset.data_product_id.in_(ordered_product_ids))
        .order_by(DataProductAsset.data_product_id, Asset.id)
    ):
        assets_by_product[product_id].append(asset)

    asset_ids = list(
        dict.fromkeys(
            asset.id for assets in assets_by_product.values() for asset in assets
        )
    )
    if recalculate:
        for offset in range(0, len(asset_ids), 100):
            recalculate_asset_assessments(db, asset_ids[offset : offset + 100])
    assessments = (
        {
            row.asset_id: row
            for row in db.scalars(
                select(DataQualityAssessment).where(
                    DataQualityAssessment.asset_id.in_(asset_ids),
                    DataQualityAssessment.record_status == "current",
                )
            )
        }
        if asset_ids
        else {}
    )
    states = load_asset_qualities(db, asset_ids)
    return {
        product_id: _product_assessment_projection(
            product_id,
            assets_by_product[product_id],
            assessments,
            states,
        )
        for product_id in ordered_product_ids
    }


def read_product_assessment(
    db: Session, product_id: int
) -> DataQualityProductAssessment:
    if db.get(DataProduct, product_id) is None:
        raise HTTPException(404, "Data product not found")
    return read_product_assessments(db, [product_id])[product_id]


def read_domain_quality_overview(
    db: Session,
    *,
    search: str = "",
    rag_status: str | None = None,
    sort_by: Literal["name", "score"] = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: int = 0,
    limit: int = 100,
    public: bool = False,
    root_only: bool = False,
) -> DataQualityDomainOverviewPage:
    """Aggregate the Assets directly assigned to each searched Data Domain."""
    statement: Select[Domain] = select(Domain)
    # Apply the overview's hierarchy scope before scoring, status counts and pagination.
    if root_only:
        statement = statement.where(Domain.parent_domain_id.is_(None))
    if public:
        statement = statement.where(PublicVisibility().clause("domain"))
    search_term = search.strip()
    if search_term:
        name_match = Domain.name.contains(search_term, autoescape=True)
        statement = statement.where(
            or_(name_match, Domain.description.contains(search_term, autoescape=True))
        )
    domains = list(db.scalars(statement.order_by(Domain.name, Domain.id)))
    domain_ids = [domain.id for domain in domains]
    # Roll up live direct scores without walking, locking or refreshing every Asset.
    rollups = {}
    if domain_ids:
        quality = asset_quality_projection(datetime.now(UTC).replace(tzinfo=None))
        valid = quality.c.score.is_not(None) & (quality.c.rag_status != "unknown")
        rollups = {
            row.quality_domain_id: row
            for row in db.execute(
                select(
                    Asset.effective_domain_id.label("quality_domain_id"),
                    func.count().label("total_assets"),
                    # Monitoring needs an applicable check with current canonical evidence.
                    func.sum(
                        case(
                            (
                                quality.c.passed_checks
                                + quality.c.warned_checks
                                + quality.c.failed_checks
                                + quality.c.error_checks
                                > 0,
                                1,
                            ),
                            else_=0,
                        )
                    ).label("monitored_assets"),
                    func.sum(case((valid, 1), else_=0)).label("assessed_assets"),
                    func.avg(case((valid, quality.c.score))).label("score"),
                    func.avg(func.coalesce(quality.c.coverage, 0)).label("coverage"),
                    func.max(quality.c.critical_failure).label("critical_failure"),
                    func.max(DataQualityAssessment.assessed_at).label("assessed_at"),
                    *(
                        func.coalesce(func.sum(quality.c[name]), 0).label(name)
                        for name in (
                            "total_checks",
                            "passed_checks",
                            "warned_checks",
                            "failed_checks",
                            "error_checks",
                            "missing_checks",
                        )
                    ),
                )
                .select_from(Asset)
                .join(SourceSystem, SourceSystem.id == Asset.source_system_id)
                .outerjoin(quality, quality.c.asset_id == Asset.id)
                .outerjoin(
                    DataQualityAssessment,
                    DataQualityAssessment.current_asset_id == Asset.id,
                )
                .where(Asset.effective_domain_id.in_(domain_ids))
                # Group by the selected governance key so MySQL does not compare separate scalar subqueries.
                .group_by("quality_domain_id")
            )
        }
    projected: list[DataQualityDomainOverviewItem] = []
    for domain in domains:
        aggregate = rollups.get(domain.id)
        total_assets = aggregate.total_assets if aggregate is not None else 0
        assessed_assets = aggregate.assessed_assets if aggregate is not None else 0
        score = (
            Decimal(str(aggregate.score)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if aggregate is not None and aggregate.score is not None
            else None
        )
        coverage = (
            Decimal(str(aggregate.coverage)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if aggregate is not None
            else Decimal("0.00")
        )
        if aggregate is not None and aggregate.critical_failure:
            rag = "red"
        elif score is None or coverage < MINIMUM_COVERAGE:
            rag = "unknown"
        elif score < 80:
            rag = "red"
        elif score < 95:
            rag = "amber"
        else:
            rag = "green"
        projected.append(
            DataQualityDomainOverviewItem(
                domain_id=domain.id,
                domain_name=domain.name,
                description=domain.description,
                icon=domain.icon,
                score=score,
                rag_status=rag,
                coverage=coverage,
                asset_coverage=(
                    (Decimal(assessed_assets) * 100 / Decimal(total_assets)).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP
                    )
                    if total_assets
                    else Decimal("0.00")
                ),
                total_assets=total_assets,
                monitored_assets=int(aggregate.monitored_assets or 0)
                if aggregate
                else 0,
                assessed_assets=assessed_assets,
                unassessed_assets=0,
                unknown_assessments=total_assets - assessed_assets,
                total_active_checks=aggregate.total_checks if aggregate else 0,
                passed_checks=aggregate.passed_checks if aggregate else 0,
                warned_checks=aggregate.warned_checks if aggregate else 0,
                failed_checks=aggregate.failed_checks if aggregate else 0,
                error_checks=aggregate.error_checks if aggregate else 0,
                missing_checks=aggregate.missing_checks if aggregate else 0,
                assessed_at=aggregate.assessed_at if aggregate else None,
            )
        )

    summary = DataQualityDomainOverviewSummary(
        total_domains=len(projected),
        green_domains=sum(item.rag_status == "green" for item in projected),
        amber_domains=sum(item.rag_status == "amber" for item in projected),
        red_domains=sum(item.rag_status == "red" for item in projected),
        unknown_domains=sum(item.rag_status == "unknown" for item in projected),
    )
    if rag_status is not None:
        projected = [item for item in projected if item.rag_status == rag_status]
    descending = sort_direction == "desc"
    if sort_by == "score":
        scored = [item for item in projected if item.score is not None]
        unscored = [item for item in projected if item.score is None]
        scored.sort(
            key=lambda item: (item.score, item.domain_name.casefold()),
            reverse=descending,
        )
        unscored.sort(key=lambda item: (item.domain_name.casefold(), item.domain_id))
        projected = [*scored, *unscored]
    else:
        projected.sort(
            key=lambda item: (item.domain_name.casefold(), item.domain_id),
            reverse=descending,
        )

    total = len(projected)
    return DataQualityDomainOverviewPage(
        items=projected[offset : offset + limit],
        total=total,
        offset=offset,
        limit=limit,
        summary=summary,
    )


def _overview_base(
    *, include_details: bool = True, now: datetime | None = None
) -> Select:
    # Live scores expire on time without refreshing or locking persisted history.
    quality = asset_quality_projection(now or datetime.now(UTC).replace(tzinfo=None))
    statement = select(
        *(
            (
                Asset,
                AssetType.name.label("asset_type_name"),
                SourceSystem.name.label("source_system_name"),
                # Keep projected governance distinct from the Asset's stored domain in filtered counts.
                Asset.effective_domain_id.label("quality_domain_id"),
                Domain.name.label("data_domain_name"),
            )
            if include_details
            else (Asset.id,)
        ),
        quality.c.score,
        func.coalesce(quality.c.coverage, 0).label("coverage"),
        func.coalesce(quality.c.rag_status, "unknown").label("rag_status"),
        *((DataQualityAssessment.assessed_at,) if include_details else ()),
        *(
            func.coalesce(quality.c[name], 0).label(name)
            for name in (
                "total_checks",
                "passed_checks",
                "warned_checks",
                "failed_checks",
                "error_checks",
            )
        ),
        quality.c.last_execution_at,
        func.coalesce(quality.c.total_checks, 0).label("active_checks"),
    ).select_from(Asset)
    if include_details:
        statement = (
            statement.join(AssetType, AssetType.id == Asset.asset_type_id)
            .outerjoin(SourceSystem, SourceSystem.id == Asset.source_system_id)
            .outerjoin(Domain, Domain.id == Asset.effective_domain_id)
        )
    statement = statement.outerjoin(quality, quality.c.asset_id == Asset.id)
    if include_details:
        statement = statement.outerjoin(
            DataQualityAssessment,
            DataQualityAssessment.current_asset_id == Asset.id,
        )
    return statement


def _overview_summary(db: Session, statement: Select) -> DataQualityOverviewSummary:
    # Compute distribution and averages together; page-only metadata joins are absent.
    filtered = statement.order_by(None).subquery()
    (
        total,
        monitored_assets,
        total_active_checks,
        green_assets,
        amber_assets,
        red_assets,
        unknown_assets,
        average_score,
        average_coverage,
    ) = tuple(
        db.execute(
            select(
                func.count(),
                func.coalesce(
                    func.sum(case((filtered.c.active_checks > 0, 1), else_=0)), 0
                ),
                func.coalesce(func.sum(filtered.c.active_checks), 0),
                *(
                    func.coalesce(
                        func.sum(case((filtered.c.rag_status == rag, 1), else_=0)), 0
                    )
                    for rag in ("green", "amber", "red", "unknown")
                ),
                func.avg(filtered.c.score),
                func.avg(filtered.c.coverage),
            ).select_from(filtered)
        ).one()
    )
    return DataQualityOverviewSummary(
        total_assets=total,
        monitored_assets=monitored_assets,
        assessed_assets=green_assets + amber_assets + red_assets,
        unassessed_assets=unknown_assets,
        total_active_checks=total_active_checks,
        green_assets=green_assets,
        amber_assets=amber_assets,
        red_assets=red_assets,
        unknown_assets=unknown_assets,
        average_score=(
            Decimal(str(average_score)).quantize(Decimal("0.01"))
            if average_score is not None
            else None
        ),
        average_coverage=(
            Decimal(str(average_coverage)).quantize(Decimal("0.01"))
            if average_coverage is not None
            else None
        ),
    )


def _overview_asset_ids(
    *,
    asset_type_id: int | None,
    source_system_id: int | None,
    data_domain_id: int | None,
    data_domain_ids: list[int] | None = None,
    include_unassigned_domains: bool = False,
    statuses: list[AssetStatus] | None,
    search: str,
    search_check_names: bool = True,
    source_types: list[str] | None = None,
) -> Select:
    conditions = asset_search_conditions(
        asset_type_ids=[asset_type_id] if asset_type_id is not None else None,
        statuses=statuses,
        source_types=source_types,
    )
    search_term = search.strip()
    if search_term:
        asset_match = or_(*asset_search_conditions(search=search_term))
        if search_check_names:
            asset_match = or_(
                asset_match,
                Asset.id.in_(
                    select(DataQualityCheck.asset_id).where(
                        DataQualityCheck.name.contains(search_term, autoescape=True)
                    )
                ),
            )
        conditions.append(asset_match)
    asset_ids = select(Asset.id).where(*conditions)
    if source_system_id is not None:
        asset_ids = asset_ids.where(Asset.source_system_id == source_system_id)
    if data_domain_id is not None:
        asset_ids = asset_ids.where(Asset.effective_domain_id == data_domain_id)
    if data_domain_ids or include_unassigned_domains:
        # Unassigned means no effective Domain, including Source defaults and curated overrides.
        domain_match = Asset.effective_domain_id.in_(data_domain_ids or [])
        if include_unassigned_domains:
            domain_match = or_(domain_match, Asset.effective_domain_id.is_(None))
        asset_ids = asset_ids.where(domain_match)
    return asset_ids


def _daily_outcomes(
    db: Session, asset_ids: list[int], days: int, now: datetime
) -> list[DataQualityOutcomePoint]:
    # Historical observations are counted only on their actual UTC day, not carried forward.
    first_day = now.date() - timedelta(days=days - 1)
    ranked = (
        select(
            func.date(DataQualityResult.executed_at).label("day"),
            DataQualityResult.outcome,
            DataQualityExecution.execution_status,
            DataQualityExecution.completed_at,
            func.row_number()
            .over(
                partition_by=(
                    DataQualityResult.check_id,
                    func.date(DataQualityResult.executed_at),
                ),
                order_by=(
                    DataQualityResult.executed_at.desc(),
                    DataQualityResult.id.desc(),
                ),
            )
            .label("position"),
        )
        .join(DataQualityCheck, DataQualityCheck.id == DataQualityResult.check_id)
        .join(
            DataQualityExecution,
            DataQualityExecution.id == DataQualityResult.execution_id,
        )
        .where(
            DataQualityCheck.asset_id.in_(asset_ids),
            DataQualityCheck.status == "active",
            DataQualityResult.executed_at >= datetime.combine(first_day, time.min),
            DataQualityResult.executed_at <= now,
        )
        .subquery()
    )
    # A broken or unfinished collector cannot supply successful quality evidence.
    outcome = case(
        (
            or_(
                ranked.c.outcome == "error",
                ranked.c.execution_status.in_(["failed", "cancelled"]),
            ),
            "error",
        ),
        (
            or_(
                ranked.c.execution_status != "completed",
                ranked.c.completed_at.is_(None),
            ),
            "missing",
        ),
        else_=cast(ranked.c.outcome, String),
    )
    # Aggregate ranked evidence in SQL so Python receives at most one row per requested day.
    rows = db.execute(
        select(
            ranked.c.day,
            *(
                func.sum(case((outcome == value, 1), else_=0)).label(field)
                for value, field in [
                    ("pass", "passed_checks"),
                    ("warn", "warned_checks"),
                    ("fail", "failed_checks"),
                    ("error", "error_checks"),
                    ("missing", "missing_checks"),
                ]
            ),
        )
        .where(ranked.c.position == 1)
        .group_by(ranked.c.day)
    )
    by_day = {
        row.day: DataQualityOutcomePoint(
            date=row.day,
            **{
                field: getattr(row, field)
                for field in (
                    "passed_checks",
                    "warned_checks",
                    "failed_checks",
                    "error_checks",
                    "missing_checks",
                )
            },
        )
        for row in rows
    }
    return [
        by_day.get(day, DataQualityOutcomePoint(date=day))
        for day in (first_day + timedelta(days=offset) for offset in range(days))
    ]


def read_quality_trend(
    db: Session,
    *,
    asset_id: int | None = None,
    include_descendants: bool = False,
    days: int = 30,
    asset_type_id: int | None = None,
    source_system_id: int | None = None,
    data_domain_id: int | None = None,
    data_domain_ids: list[int] | None = None,
    statuses: list[AssetStatus] | None = None,
    search: str = "",
) -> DataQualityTrend:
    scope_ids = _quality_scope(db, asset_id, include_descendants)
    now = datetime.now(UTC).replace(tzinfo=None)
    if asset_id is not None and not include_descendants:
        _read_asset(asset_id, db)
    first_day = now.date() - timedelta(days=days - 1)
    start = datetime.combine(first_day, time.min)
    asset_ids = _overview_asset_ids(
        asset_type_id=asset_type_id,
        source_system_id=source_system_id,
        data_domain_id=data_domain_id,
        data_domain_ids=data_domain_ids,
        statuses=statuses,
        search=search,
    )
    if asset_id is not None:
        asset_ids = asset_ids.where(Asset.id == asset_id)
    asset_id_query = asset_ids.subquery()
    total_assets = db.scalar(select(func.count()).select_from(asset_id_query)) or 0
    outcomes = (
        _daily_outcomes(db, scope_ids, days, now) if scope_ids is not None else []
    )
    points: list[DataQualityTrendPoint] = []
    if total_assets == 0:
        return DataQualityTrend(
            points=[
                DataQualityTrendPoint(
                    date=first_day + timedelta(days=offset),
                    average_score=None,
                    assessed_assets=0,
                    total_assets=0,
                    coverage=Decimal("0.00"),
                )
                for offset in range(days)
            ],
            outcomes=outcomes,
        )

    prior_rank = (
        select(
            DataQualityAssessment.id.label("assessment_id"),
            DataQualityAssessment.asset_id.label("asset_id"),
            func.row_number()
            .over(
                partition_by=DataQualityAssessment.asset_id,
                order_by=(
                    DataQualityAssessment.assessed_at.desc(),
                    DataQualityAssessment.id.desc(),
                ),
            )
            .label("rank"),
        )
        .where(
            DataQualityAssessment.asset_id.in_(select(asset_id_query.c.id)),
            DataQualityAssessment.assessed_at < start,
        )
        .subquery()
    )
    prior = list(
        db.execute(
            select(
                DataQualityAssessment.asset_id,
                DataQualityAssessment.score,
                DataQualityAssessment.rag_status,
                DataQualityAssessment.assessed_at,
                DataQualityAssessment.coverage,
            )
            .join(prior_rank, prior_rank.c.assessment_id == DataQualityAssessment.id)
            .where(prior_rank.c.rank == 1)
        )
    )
    recent_statement = select(
        DataQualityAssessment.asset_id,
        DataQualityAssessment.score,
        DataQualityAssessment.rag_status,
        DataQualityAssessment.assessed_at,
        DataQualityAssessment.coverage,
    ).where(
        DataQualityAssessment.asset_id.in_(select(asset_id_query.c.id)),
        DataQualityAssessment.assessed_at >= start,
        DataQualityAssessment.assessed_at <= now,
    )
    if asset_id is not None:
        # Return at most one effective snapshot per day for the detail chart.
        daily_rank = (
            select(
                DataQualityAssessment.id.label("assessment_id"),
                func.row_number()
                .over(
                    partition_by=func.date(DataQualityAssessment.assessed_at),
                    order_by=(
                        DataQualityAssessment.assessed_at.desc(),
                        DataQualityAssessment.id.desc(),
                    ),
                )
                .label("rank"),
            )
            .where(
                DataQualityAssessment.asset_id == asset_id,
                DataQualityAssessment.assessed_at >= start,
                DataQualityAssessment.assessed_at <= now,
            )
            .subquery()
        )
        recent_statement = recent_statement.join(
            daily_rank, daily_rank.c.assessment_id == DataQualityAssessment.id
        ).where(daily_rank.c.rank == 1)
    recent = list(
        db.execute(
            recent_statement.order_by(
                DataQualityAssessment.assessed_at, DataQualityAssessment.id
            )
        )
    )
    history = sorted([*prior, *recent], key=lambda row: (row.assessed_at, row.asset_id))
    latest_by_asset: dict[int, tuple[Decimal | None, str]] = {}
    history_offset = 0
    latest_assessment = None
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        day_end = min(datetime.combine(day + timedelta(days=1), time.min), now)
        while history_offset < len(history) and (
            history[history_offset].assessed_at < day_end
            or history[history_offset].assessed_at == day_end == now
        ):
            row = history[history_offset]
            latest_by_asset[row.asset_id] = (row.score, row.rag_status)
            latest_assessment = row
            history_offset += 1
        scores = [
            score
            for score, rag in latest_by_asset.values()
            if score is not None and rag in {"green", "amber", "red"}
        ]
        assessed = len(scores)
        average = (
            (sum(scores, Decimal("0")) / assessed).quantize(Decimal("0.01"))
            if assessed
            else None
        )
        coverage = (
            (Decimal(assessed) * Decimal("100") / Decimal(total_assets)).quantize(
                Decimal("0.01")
            )
            if total_assets
            else Decimal("0.00")
        )
        # A single-Asset chart retains its actual policy status and evidence coverage,
        # including a critical override or an unknown numeric score.
        asset_snapshot = latest_assessment if asset_id is not None else None
        points.append(
            DataQualityTrendPoint(
                date=day,
                average_score=asset_snapshot.score
                if asset_snapshot is not None
                else average,
                assessed_assets=assessed,
                total_assets=total_assets,
                coverage=asset_snapshot.coverage
                if asset_snapshot is not None
                else coverage,
                rag_status=asset_snapshot.rag_status
                if asset_snapshot is not None
                else None,
                assessed_at=asset_snapshot.assessed_at
                if asset_snapshot is not None
                else None,
            )
        )
    return DataQualityTrend(points=points, outcomes=outcomes)


def list_overview(
    db: Session,
    *,
    asset_type_id: int | None = None,
    source_system_id: int | None = None,
    source_types: list[str] | None = None,
    data_domain_id: int | None = None,
    data_domain_ids: list[int] | None = None,
    include_unassigned_domains: bool = False,
    statuses: list[AssetStatus] | None = None,
    rag_status: str | None = None,
    minimum_score: Decimal | None = None,
    maximum_score: Decimal | None = None,
    search: str = "",
    search_check_names: bool = True,
    monitored_only: bool = False,
    sort_by: Literal[
        "name", "score", "coverage", "last_execution_at", "rag_status", "active_checks"
    ] = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: int = 0,
    limit: int = 25,
) -> DataQualityOverviewPage:
    asset_ids = _overview_asset_ids(
        asset_type_id=asset_type_id,
        source_system_id=source_system_id,
        source_types=source_types,
        data_domain_id=data_domain_id,
        data_domain_ids=data_domain_ids,
        include_unassigned_domains=include_unassigned_domains,
        statuses=statuses,
        search=search,
        search_check_names=search_check_names,
    )
    now = datetime.now(UTC).replace(tzinfo=None)
    # Membership always excludes ineligible Assets; state it on the outer page too so its order index is usable.
    base_statement = _overview_base(now=now).where(
        Asset.scan_eligible.is_(True), Asset.id.in_(asset_ids)
    )
    summary = _overview_summary(
        db,
        _overview_base(include_details=False, now=now).where(Asset.id.in_(asset_ids)),
    )
    statement = base_statement
    # Keep summary counts stable while narrowing the inventory to configured monitoring.
    if monitored_only:
        statement = statement.where(statement.selected_columns.active_checks > 0)
    if rag_status is not None:
        rag_status_column = statement.selected_columns.rag_status
        if rag_status == "unknown":
            statement = statement.where(
                or_(rag_status_column == "unknown", rag_status_column.is_(None))
            )
        else:
            statement = statement.where(rag_status_column == rag_status)
    if minimum_score is not None:
        statement = statement.where(statement.selected_columns.score >= minimum_score)
    if maximum_score is not None:
        statement = statement.where(statement.selected_columns.score <= maximum_score)
    # The summary already counted the scope unless a quality-only filter narrows it.
    total = summary.total_assets
    if (
        monitored_only
        or rag_status is not None
        or minimum_score is not None
        or maximum_score is not None
    ):
        total = (
            db.scalar(
                select(func.count()).select_from(statement.order_by(None).subquery())
            )
            or 0
        )
    # An exact empty scope/filter count proves there is no page; do not walk the name index looking for nonexistent matches.
    if total == 0:
        return DataQualityOverviewPage(
            items=[], total=0, offset=offset, limit=limit, summary=summary
        )
    sortable = {
        "name": Asset.name,
        "score": statement.selected_columns.score,
        "coverage": statement.selected_columns.coverage,
        "last_execution_at": statement.selected_columns.last_execution_at,
        "rag_status": statement.selected_columns.rag_status,
        "active_checks": statement.selected_columns.active_checks,
    }
    sort_column = sortable[sort_by]
    value_order = sort_column.asc() if sort_direction == "asc" else sort_column.desc()
    null_order = case((sort_column.is_(None), 1), else_=0).asc()
    rows = list(
        db.execute(
            # Asset names cannot be null. A redundant CASE would prevent ordered index access for this default sort.
            statement.options(lazyload(Asset.effective_data_domain))
            .order_by(
                *(
                    [value_order, Asset.id]
                    if sort_by == "name"
                    else [null_order, value_order, Asset.id]
                )
            )
            .offset(offset)
            .limit(limit)
        )
    )
    items = []
    for row in rows:
        (
            asset,
            _asset_type_name,
            _source_name,
            domain_id,
            domain_name,
            score,
            coverage,
            rag,
            assessed_at,
            total_checks,
            passed,
            warned,
            failed,
            errors,
            last_execution_at,
            active_checks,
        ) = row
        reference = AssetReference(
            id=asset.id,
            name=asset.display_name or asset.name,
            asset_type_id=asset.asset_type_id,
            asset_type_name=_asset_type_name,
            source_system_id=asset.source_system_id,
            source_system_name=_source_name,
            data_domain_id=domain_id,
            data_domain_name=domain_name,
        )
        items.append(
            DataQualityOverviewItem(
                asset=reference,
                asset_record=AssetRead.model_validate(asset),
                score=score,
                rag_status=rag or "unknown",
                coverage=coverage,
                assessed_at=assessed_at,
                total_checks=total_checks or 0,
                active_checks=active_checks or 0,
                evaluated_checks=(
                    (passed or 0) + (warned or 0) + (failed or 0) + (errors or 0)
                ),
                passed_checks=passed or 0,
                warned_checks=warned or 0,
                failed_checks=failed or 0,
                error_checks=errors or 0,
                last_execution_at=last_execution_at,
            )
        )
    return DataQualityOverviewPage(
        items=items, total=total, offset=offset, limit=limit, summary=summary
    )


def read_overview_summary(db: Session) -> DataQualityOverviewSummary:
    return _overview_summary(db, _overview_base(include_details=False))
