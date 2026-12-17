"""Domain-limited discovery and application-owned, immutable quality publication."""

from datetime import UTC

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, contains_eager

from app.assets.model import Asset
from app.audit.service import set_audit_actor
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal
from app.data_quality import service as quality
from app.data_quality.check_ownership import (
    AGENT_CHECK_PROVIDER,
    agent_check_instance,
    check_registration_asset_scope,
)
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import (
    DataQualityExecutionCreate,
    DataQualityResultInput,
    DataQualityResultPage,
    DataQualityResultRead,
)
from app.data_quality.scoring import lock_quality_assets, recalculate_asset_assessment
from app.external_agents.permissions import QUALITY_CHECK_CREATE
from app.external_agents.service import current_agent
from app.external_applications.quality_evidence_schemas import (
    ApplicationCheckCreate,
    ApplicationCheckPage,
    ApplicationCheckRead,
    ApplicationResultPublish,
)
from app.external_applications.scan_authorization import digest
from app.external_applications.scan_service import require_operation
from app.source_systems.model import SourceSystem

PROVIDER = "external_application"


def instance(actor: ApplicationPrincipal) -> str:
    return f"external-application:{actor.application_id}"


def unavailable() -> HTTPException:
    return HTTPException(
        404,
        {
            "code": "QUALITY_CHECK_UNAVAILABLE",
            "message": "Data Quality check or Asset is unavailable",
        },
    )


def _owned(check: DataQualityCheck, actor: ApplicationPrincipal) -> bool:
    return check.provider == PROVIDER and check.external_instance == instance(actor)


def _read(
    check: DataQualityCheck, actor: ApplicationPrincipal | AgentPrincipal
) -> ApplicationCheckRead:
    # Only the application API's publish permission is represented by this projection.
    return ApplicationCheckRead.model_validate(check).model_copy(
        update={
            "can_publish_results": isinstance(actor, ApplicationPrincipal)
            and _owned(check, actor)
            and check.asset.status in ("active", "deprecated")
            and check.status == "active"
            and "data_quality_result_publish" in actor.permissions
        }
    )


def _scope_locks(db: Session, asset_ids: list[int]) -> None:
    # Source defaults can govern unresolved Assets; serialize those defaults before Asset ownership.
    sources = list(
        db.scalars(select(Asset.source_system_id).where(Asset.id.in_(asset_ids)))
    )
    list(
        db.scalars(
            select(SourceSystem.id)
            .where(
                SourceSystem.id.in_(
                    [source_id for source_id in sources if source_id is not None]
                )
            )
            .order_by(SourceSystem.id)
            .with_for_update()
        )
    )
    lock_quality_assets(db, asset_ids)
    current_sources = set(
        db.scalars(select(Asset.source_system_id).where(Asset.id.in_(asset_ids)))
    )
    if not current_sources.issubset(set(sources) | {None}):
        raise unavailable()


def _asset(db: Session, domain_id: int, asset_id: int) -> Asset:
    # Use the same status and effective-domain rules for either integration producer.
    asset = db.scalar(
        select(Asset)
        .where(
            Asset.id == asset_id,
            check_registration_asset_scope(domain_id),
        )
        .execution_options(populate_existing=True)
    )
    if asset is None:
        raise unavailable()
    return asset


def authorize_publication(
    db: Session, actor: ApplicationPrincipal, check_ids: list[int]
) -> list[DataQualityCheck]:
    require_operation(db, actor, "data_quality_result_publish")
    statement = (
        select(DataQualityCheck)
        .join(Asset)
        .options(contains_eager(DataQualityCheck.asset))
        .where(
            DataQualityCheck.id.in_(check_ids),
            DataQualityCheck.provider.collate("C") == PROVIDER,
            DataQualityCheck.external_instance.collate("C") == instance(actor),
            DataQualityCheck.status == "active",
            Asset.effective_domain_id == actor.domain_id,
            Asset.status.in_(("active", "deprecated")),
        )
        .order_by(DataQualityCheck.id)
    )
    checks = list(db.scalars(statement))
    if not checks or len(checks) != len(check_ids):
        raise unavailable()
    _scope_locks(db, [check.asset_id for check in checks])
    require_operation(db, actor, "data_quality_result_publish", lock=True)
    checks = list(
        db.scalars(
            statement.with_for_update(of=DataQualityCheck).execution_options(
                populate_existing=True
            )
        )
    )
    if len(checks) != len(check_ids):
        raise unavailable()
    set_audit_actor(db, actor)
    return checks


def list_checks(
    db: Session,
    actor: ApplicationPrincipal,
    *,
    offset: int,
    limit: int,
    asset_id: int | None = None,
    search: str = "",
) -> ApplicationCheckPage:
    require_operation(db, actor, "data_quality_check_read")
    statement = (
        select(DataQualityCheck)
        .join(Asset)
        .where(Asset.effective_domain_id == actor.domain_id)
        .options(contains_eager(DataQualityCheck.asset))
    )
    if asset_id is not None:
        statement = statement.where(DataQualityCheck.asset_id == asset_id)
    if search:
        statement = statement.where(DataQualityCheck.name.ilike(f"%{search}%"))
    total = db.scalar(select(func.count()).select_from(statement.subquery())) or 0
    checks = db.scalars(
        statement.order_by(DataQualityCheck.id).offset(offset).limit(limit)
    )
    return ApplicationCheckPage(
        items=[_read(check, actor) for check in checks],
        total=total,
        offset=offset,
        limit=limit,
    )


def read_check(
    db: Session,
    actor: ApplicationPrincipal,
    check_id: int,
    permission: str = "data_quality_check_read",
) -> DataQualityCheck:
    require_operation(db, actor, permission)
    check = db.scalar(
        select(DataQualityCheck)
        .join(Asset)
        .options(contains_eager(DataQualityCheck.asset))
        .where(
            DataQualityCheck.id == check_id,
            Asset.effective_domain_id == actor.domain_id,
        )
    )
    if check is None:
        raise unavailable()
    return check


def check_detail(
    db: Session, actor: ApplicationPrincipal, check_id: int
) -> ApplicationCheckRead:
    return _read(read_check(db, actor, check_id), actor)


def _authorize_registration(
    db: Session, actor: ApplicationPrincipal | AgentPrincipal, *, lock: bool = False
) -> ApplicationPrincipal | AgentPrincipal:
    # Each transport keeps its own grant and live credential validation.
    if isinstance(actor, AgentPrincipal):
        return current_agent(db, actor, {QUALITY_CHECK_CREATE}, lock=lock)
    return require_operation(db, actor, "data_quality_check_create", lock=lock)


def create_check(
    db: Session,
    actor: ApplicationPrincipal | AgentPrincipal,
    data: ApplicationCheckCreate,
) -> tuple[ApplicationCheckRead, bool]:
    # Check both authorization boundaries again after taking the shared Asset and Source locks.
    _authorize_registration(db, actor)
    _asset(db, actor.domain_id, data.asset_id)
    _scope_locks(db, [data.asset_id])
    actor = _authorize_registration(db, actor, lock=True)
    _asset(db, actor.domain_id, data.asset_id)
    set_audit_actor(db, actor)
    provider, owner_instance = (
        (AGENT_CHECK_PROVIDER, agent_check_instance(actor.agent_id))
        if isinstance(actor, AgentPrincipal)
        else (PROVIDER, instance(actor))
    )
    fields = data.model_dump()
    # A retry can only recover the caller's producer identity on the selected Asset.
    existing = db.scalar(
        select(DataQualityCheck)
        .where(
            DataQualityCheck.asset_id == data.asset_id,
            DataQualityCheck.provider.collate("C") == provider,
            DataQualityCheck.external_instance.collate("C") == owner_instance,
            DataQualityCheck.external_check_id == data.external_check_id,
        )
        .with_for_update()
    )
    if existing is not None:
        if any(getattr(existing, key) != value for key, value in fields.items()):
            raise HTTPException(
                409,
                {
                    "code": "QUALITY_CHECK_CONFLICT",
                    "message": "Check identity already has a different definition",
                },
            )
        return _read(existing, actor), False
    check = DataQualityCheck(
        **fields, provider=provider, external_instance=owner_instance
    )
    db.add(check)
    try:
        db.flush()
        recalculate_asset_assessment(db, check.asset_id, commit=False)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            {
                "code": "QUALITY_CHECK_CONFLICT",
                "message": "Check identity conflicts with existing data",
            },
        ) from None
    db.refresh(check)
    return _read(check, actor), True


def results(
    db: Session, actor: ApplicationPrincipal, check_id: int, offset: int, limit: int
) -> DataQualityResultPage:
    read_check(db, actor, check_id, "data_quality_result_read")
    items, total = quality.list_check_results(db, check_id, offset=offset, limit=limit)
    return DataQualityResultPage(items=items, total=total, offset=offset, limit=limit)


def validate_retry(
    execution: DataQualityExecution, data: DataQualityExecutionCreate
) -> None:
    # Legacy execution receipts must not turn a different observation into a successful retry.
    submitted = {item.check_id: item for item in data.results}
    conflict = HTTPException(
        409,
        {
            "code": "QUALITY_RESULT_CONFLICT",
            "message": "Observation identity conflicts with existing evidence",
        },
    )
    if len(execution.results) != len(submitted):
        raise conflict
    for stored in execution.results:
        item = submitted.get(stored.check_id)
        if item is None:
            raise conflict
        fingerprint = (item.provider_metadata_json or {}).get(
            "application_submission_hash"
        )
        if (
            not isinstance(fingerprint, str)
            or stored.external_result_id != item.external_result_id
            or (stored.provider_metadata_json or {}).get("application_submission_hash")
            != fingerprint
        ):
            raise conflict


def publish(
    db: Session,
    actor: ApplicationPrincipal,
    check_id: int,
    data: ApplicationResultPublish,
) -> tuple[DataQualityResultRead, bool]:
    check = authorize_publication(db, actor, [check_id])[0]
    # Normalize UTC instants and numeric scale before comparing a retry with immutable evidence.
    normalized = data.model_copy(
        update={
            "executed_at": data.executed_at.astimezone(UTC),
            "data_timestamp": data.data_timestamp.astimezone(UTC)
            if data.data_timestamp
            else None,
            "measured_value": data.measured_value.normalize()
            if data.measured_value is not None
            else None,
        }
    )
    fingerprint = digest({"check_id": check_id, **normalized.model_dump(mode="json")})
    previous = db.scalar(
        select(DataQualityResult).where(
            DataQualityResult.check_id == check_id,
            DataQualityResult.external_result_id.collate("C")
            == data.external_result_id,
        )
    )
    if previous is not None:
        if (previous.provider_metadata_json or {}).get(
            "application_submission_hash"
        ) != fingerprint:
            raise HTTPException(
                409,
                {
                    "code": "QUALITY_RESULT_CONFLICT",
                    "message": "Result identity already has different evidence",
                },
            )
        return DataQualityResultRead.model_validate(previous), False
    execution_identity = f"check:{check_id}:result:{digest(data.external_result_id)}"
    existing_execution = db.scalar(
        select(DataQualityExecution.id).where(
            DataQualityExecution.provider == PROVIDER,
            DataQualityExecution.external_instance_key == instance(actor),
            DataQualityExecution.external_execution_id == execution_identity,
        )
    )
    if existing_execution is not None:
        raise HTTPException(
            409,
            {
                "code": "QUALITY_RESULT_CONFLICT",
                "message": "Observation identity conflicts with existing evidence",
            },
        )
    execution = quality._ingest_execution(
        db,
        DataQualityExecutionCreate(
            provider=PROVIDER,
            external_instance=instance(actor),
            external_execution_id=execution_identity,
            execution_kind="observation",
            started_at=data.executed_at,
            completed_at=data.executed_at,
            results=[
                DataQualityResultInput(
                    check_id=check_id,
                    **data.model_dump(),
                    definition_snapshot=check.definition,
                    provider_metadata_json={"application_submission_hash": fingerprint},
                )
            ],
        ),
        actor=actor,
    )
    return execution.results[0], True
