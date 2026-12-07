"""Public writes for normalized provider Quality evidence in a caller-owned transaction.

Trusted collectors own provider authorization, physical mapping validation and scan
fencing. They lock the entire Asset batch before applying checks and observations.
Quality rechecks contribution availability for intake and retirement, and owns
evidence identities, current markers, Issue effects and assessments. Administrative
mapping cleanup retains its existing permission to remove evidence from a paused
Domain. These operations never commit; existing
ingestion error handling can roll back a failed transaction, which must be abandoned.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime

from fastapi import HTTPException
from pydantic import JsonValue
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
    require_resource_contribution,
)
from app.business_rules.model import BusinessRuleDataQualityCheck
from app.data_issues.model import (
    DataIssueEvidence,
    DataIssueQualityCondition,
    DataIssueQualityOccurrence,
)
from app.data_quality import service
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityExecutionCreate, DataQualityResultInput
from app.data_quality.scoring import lock_quality_assets, recalculate_asset_assessments
from app.users.model import User


@dataclass(frozen=True)
class ProviderIdentity:
    """The collector-assigned provider namespace retained by Checks and Executions."""

    provider: str
    external_instance: str


@dataclass(frozen=True)
class ProviderCheckDefinition:
    """Normalized provider fields; governance severity, weight and status stay intact."""

    asset_id: int
    external_check_id: str
    name: str
    description: str | None
    definition: str | None
    check_type: str | None
    external_url: str | None
    scope_json: dict[str, JsonValue]
    provider_updated_at: datetime | None
    observed_at: datetime | None
    evaluation_status: str


@dataclass(frozen=True)
class ProviderCheckReceipt:
    """Stable identity and creation outcome without exposing a mutable ORM Check."""

    check_id: int
    created: bool


@dataclass(frozen=True)
class ProviderMappingScope:
    """An exact retained datasource/catalog provenance scope within one provider."""

    identity: ProviderIdentity
    datasource_id: str
    catalog_asset_id: int


def lock_provider_assets(db: Session, asset_ids: list[int]) -> list[int]:
    """Serialize the complete collector batch in Quality's canonical Asset order."""
    return lock_quality_assets(db, asset_ids)


def upsert_provider_check(
    db: Session, identity: ProviderIdentity, definition: ProviderCheckDefinition
) -> ProviderCheckReceipt:
    """Apply provider fields after collector authorization; leave commit to its batch."""
    lock_quality_assets(db, [definition.asset_id])
    asset = db.get(Asset, definition.asset_id)
    if asset is None:
        raise HTTPException(422, "Quality evidence requires an existing Asset")
    check = db.scalar(
        select(DataQualityCheck).where(
            DataQualityCheck.asset_id == definition.asset_id,
            DataQualityCheck.provider == identity.provider,
            DataQualityCheck.external_instance_key == identity.external_instance,
            DataQualityCheck.external_check_id.collate("C")
            == definition.external_check_id,
        )
    )
    # The collector's lease/grants do not override a disabled accountable Domain.
    require_background_contribution(
        db,
        CA.CREATE if check is None else CA.EDIT,
        [ContributionScope(CS.DATA_QUALITY_CHECK, asset.resolve_domain_id())],
    )
    created = check is None
    if check is None:
        check = DataQualityCheck(
            asset_id=definition.asset_id,
            provider=identity.provider,
            external_instance=identity.external_instance,
            external_check_id=definition.external_check_id,
            name=definition.name,
        )
        db.add(check)
    # Imported metadata must never reset a steward's configured lifecycle or weighting.
    check.name, check.description = definition.name, definition.description
    check.definition, check.check_type = definition.definition, definition.check_type
    check.external_url = definition.external_url
    check.scope_json = definition.scope_json
    check.provider_updated_at = (
        service._database_datetime(definition.provider_updated_at)
        if definition.provider_updated_at is not None
        else None
    )
    check.last_seen_at = definition.observed_at
    check.last_observed_evaluation_status = definition.evaluation_status
    db.flush()
    return ProviderCheckReceipt(check_id=check.id, created=created)


def ingest_provider_observation(
    db: Session,
    identity: ProviderIdentity,
    *,
    check_id: int,
    external_check_id: str,
    result: DataQualityResultInput,
    ingestion_run_id: int,
) -> bool:
    """Retain one normalized observation, returning False for an already saved identity.

    The collector has authorized and upserted this Check in its fenced batch.
    Assessment refresh is deferred until the entire batch has been applied; Issue
    intake remains atomic with each newly retained observation.
    """
    check = db.get_one(DataQualityCheck, check_id)
    if (check.provider, check.external_instance_key, check.external_check_id) != (
        identity.provider,
        identity.external_instance,
        external_check_id,
    ):
        raise HTTPException(422, "Observation does not belong to this provider Check")
    lock_quality_assets(db, [check.asset_id])
    # Replays preserve evidence even when a provider later edits its payload.
    if (
        db.scalar(
            select(DataQualityResult.id).where(
                DataQualityResult.check_id == check_id,
                DataQualityResult.external_result_id == result.external_result_id,
            )
        )
        is not None
    ):
        return False
    observation = result.model_copy(update={"check_id": check_id})
    assert observation.executed_at is not None
    # Preserve the existing collector execution identity byte-for-byte across the boundary.
    digest = hashlib.sha256(
        json.dumps(
            [
                identity.external_instance,
                check_id,
                external_check_id,
                observation.external_result_id,
            ]
        ).encode()
    ).hexdigest()
    service._ingest_execution(
        db,
        DataQualityExecutionCreate(
            provider=identity.provider,
            external_instance=identity.external_instance,
            external_execution_id=f"observation:{digest}",
            execution_kind="observation",
            execution_status="completed",
            started_at=observation.executed_at,
            completed_at=observation.executed_at,
            results=[observation],
        ),
        actor=None,
        commit=False,
        recalculate=False,
        ingestion_run_id=ingestion_run_id,
    )
    return True


def refresh_provider_assessments(db: Session, asset_ids: list[int]) -> None:
    """Finalize an authorized collector batch without publishing an intermediate commit."""
    recalculate_asset_assessments(db, sorted(set(asset_ids)), commit=False)


def retire_provider_checks(
    db: Session,
    actor: User,
    identity: ProviderIdentity,
    check_ids: list[int],
) -> None:
    """Deprecate the collector's freshly confirmed candidates, retaining their history.

    The provider adapter must prove a complete inventory and revalidate its reviewed
    candidate set under locks before calling. Quality enforces administrative and
    contribution authority again; the adapter commits configuration and evidence.
    """
    policy.require_admin(actor)
    statement = (
        select(DataQualityCheck)
        .where(
            DataQualityCheck.id.in_(check_ids),
            DataQualityCheck.provider == identity.provider,
            DataQualityCheck.external_instance_key == identity.external_instance,
        )
        .order_by(DataQualityCheck.id)
    )
    rows = list(db.scalars(statement))
    lock_quality_assets(db, [row.asset_id for row in rows])
    # Read mutable Check state again under its lock after serializing the Assets.
    rows = list(
        db.scalars(
            statement.with_for_update(of=DataQualityCheck).execution_options(
                populate_existing=True
            )
        )
    )
    if {row.id for row in rows} != set(check_ids):
        raise HTTPException(409, "Provider Checks changed; refresh the inventory")
    set_audit_actor(db, actor)
    for check in rows:
        require_resource_contribution(db, actor, check)
        check.status = "deprecated"
    refresh_provider_assessments(db, [row.asset_id for row in rows])


def remove_provider_mapping_evidence(
    db: Session, actor: User, mapping: ProviderMappingScope
) -> None:
    """Remove only the selected mapping's evidence; the configuration owner commits."""
    policy.require_admin(actor)
    set_audit_actor(db, actor)
    datasource_id, catalog_id = mapping.datasource_id, mapping.catalog_asset_id
    # Results retain their original scope even if a provider check later moved.
    instance = mapping.identity.external_instance
    owned = (DataQualityCheck.provider == mapping.identity.provider) & (
        DataQualityCheck.external_instance_key == instance
    )
    scope = DataQualityCheck.scope_json
    snapshot = DataQualityResult.mapping_snapshot_json
    same_scope = (scope["datasource_id"].as_string() == datasource_id) & (
        scope["catalog_asset_id"].as_string() == str(catalog_id)
    )
    matching_results = select(DataQualityResult.check_id).where(
        snapshot["datasource_id"].as_string() == datasource_id,
        snapshot["catalog_asset_id"].as_string() == str(catalog_id),
    )
    check_filter = owned & or_(same_scope, DataQualityCheck.id.in_(matching_results))
    assets = list(
        db.scalars(select(DataQualityCheck.asset_id).where(check_filter).distinct())
    )
    if not assets:
        return
    lock_quality_assets(db, assets)
    checks = list(
        db.execute(
            select(
                DataQualityCheck.id,
                same_scope,
                scope["datasource_id"].as_string().is_(None),
            )
            .where(check_filter)
            .order_by(DataQualityCheck.id)
            .with_for_update(of=DataQualityCheck)
        )
    )
    check_ids = [identity for identity, _, _ in checks]
    removed = list(
        db.execute(
            select(
                DataQualityResult.id,
                DataQualityResult.check_id,
                DataQualityResult.execution_id,
                DataQualityResult.record_status,
            ).where(
                DataQualityResult.check_id.in_(check_ids),
                snapshot["datasource_id"].as_string() == datasource_id,
                snapshot["catalog_asset_id"].as_string() == str(catalog_id),
            )
        )
    )
    result_ids = [identity for identity, _, _, _ in removed]
    db.execute(
        update(DataIssueEvidence)
        .where(DataIssueEvidence.result_id.in_(result_ids))
        .values(result_id=None)
    )
    db.execute(
        delete(DataIssueQualityOccurrence).where(
            DataIssueQualityOccurrence.result_id.in_(result_ids)
        )
    )
    db.execute(delete(DataQualityResult).where(DataQualityResult.id.in_(result_ids)))

    # Shared checks and executions survive if they still have evidence from another scope.
    surviving = (
        select(DataQualityResult.check_id)
        .distinct()
        .where(DataQualityResult.check_id.in_(check_ids))
    )
    remaining = set(db.scalars(surviving))
    obsolete_checks = [
        identity
        for identity, matches, unscoped in checks
        if identity not in remaining and (matches or unscoped)
    ]
    conditions = select(DataIssueQualityCondition.id).where(
        DataIssueQualityCondition.check_id.in_(obsolete_checks)
    )
    db.execute(
        delete(DataIssueQualityOccurrence).where(
            DataIssueQualityOccurrence.condition_id.in_(conditions)
        )
    )
    db.execute(
        delete(DataIssueQualityCondition).where(
            DataIssueQualityCondition.id.in_(conditions)
        )
    )
    db.execute(
        delete(BusinessRuleDataQualityCheck).where(
            BusinessRuleDataQualityCheck.data_quality_check_id.in_(obsolete_checks)
        )
    )
    db.execute(delete(DataQualityCheck).where(DataQualityCheck.id.in_(obsolete_checks)))
    db.execute(
        delete(DataQualityExecution).where(
            DataQualityExecution.provider == mapping.identity.provider,
            DataQualityExecution.external_instance_key == instance,
            DataQualityExecution.id.in_(
                {execution_id for _, _, execution_id, _ in removed}
            ),
            ~select(DataQualityResult.id)
            .where(DataQualityResult.execution_id == DataQualityExecution.id)
            .exists(),
        )
    )
    lost_current = {check_id for _, check_id, _, state in removed if state == "current"}
    for check_id in lost_current & remaining:
        # Match ingestion's tie-break when two evaluations have the same timestamp.
        newest = db.scalar(
            select(DataQualityResult)
            .where(DataQualityResult.check_id == check_id)
            .order_by(
                DataQualityResult.executed_at.desc(),
                DataQualityResult.execution_id.desc(),
            )
            .limit(1)
        )
        if newest is not None:
            newest.record_status = "current"
    for check_id, matches, _ in checks:
        if not matches or check_id not in remaining:
            continue
        # Reconciliation must find the shared check under its last surviving scope.
        check = db.get_one(DataQualityCheck, check_id)
        observation = db.scalars(
            select(DataQualityResult)
            .where(DataQualityResult.check_id == check_id)
            .order_by(DataQualityResult.id.desc())
            .limit(1)
        ).one()
        saved_mapping = observation.mapping_snapshot_json or {}
        check.scope_json = {
            **(observation.scope_snapshot_json or {}),
            **{
                key: saved_mapping[key]
                for key in ("datasource_id", "catalog_asset_id")
                if key in saved_mapping
            },
        }
    recalculate_asset_assessments(db, assets, commit=False)
