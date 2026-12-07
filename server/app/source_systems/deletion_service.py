"""Permanently remove a platform's technical catalogue, preserving business records."""

from fastapi import HTTPException
from sqlalchemy import ColumnElement, Select, cast, delete, or_, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import DatabaseError, IntegrityError
from sqlalchemy.orm import Session

from app.assets.history_model import AssetHistory
from app.assets.history_service import finalize_history_unit, stage_existing_many
from app.assets.model import Asset, AssetAttributeValue, AssetRelationship
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
    term_asset_mapping_scope,
)
from app.business_rules.model import BusinessRuleDataQualityCheck
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.business_terms.models.term import BusinessTerm
from app.classifications.model import ClassificationAssignment
from app.core.database.base import Base
from app.core.database.errors import RETRYABLE_TRANSACTION_STATES, sqlstate
from app.data_issues.model import (
    DataIssueEvidence,
    DataIssueQualityCondition,
    DataIssueQualityOccurrence,
    DataIssueSubject,
)
from app.data_products.compatibility_service import assess_source_removal
from app.data_products.model import DataProduct, DataProductAsset
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityResult,
)
from app.glossaries.ai_mapping.model import MappingAnalysis, MappingSuggestion
from app.logical_data_models.ai_mapping.model import (
    PhysicalMappingAnalysis,
    PhysicalMappingSuggestion,
)
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalAttributeAssetMapping,
    LogicalDataModel,
    LogicalEntity,
    LogicalEntityAssetMapping,
)
from app.source_systems.execution_lease import database_now
from app.source_systems.execution_lock import source_execution_lock
from app.source_systems.filter_group_model import (
    FilterGroup,
    FilterGroupMember,
    FilterGroupPolicy,
)
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.scan_model import (
    DiscoveredContainer,
    ScanDomainRule,
    ScanPolicy,
    ScanScopeRule,
)
from app.tags.models import TagAssignment
from app.unity_catalog.sql_warehouse.model import DatabricksAuditEvent
from app.users.model import User


def _remove(db: Session, model: type[Base], condition: ColumnElement[bool]) -> None:
    # Bounded batches retain per-record audit receipts even for large source catalogues.
    table = model.__table__
    while identities := list(
        db.scalars(
            select(table.c.id)
            .where(condition)
            .limit(500)
            .with_for_update()
            .execution_options(include_excluded_assets=True)
        )
    ):
        db.execute(
            delete(model)
            .where(table.c.id.in_(identities))
            .execution_options(synchronize_session=False, include_excluded_assets=True)
        )


def _clear(
    db: Session, model: type[Base], condition: ColumnElement[bool], **values: object
) -> None:
    # Optional links are cleared in audit-sized batches without removing their business record.
    table = model.__table__
    after_id = 0
    while identities := list(
        db.scalars(
            select(table.c.id)
            .where(condition, table.c.id > after_id)
            .order_by(table.c.id)
            .limit(500)
            .with_for_update()
            .execution_options(include_excluded_assets=True)
        )
    ):
        db.execute(
            update(model)
            .where(table.c.id.in_(identities))
            .values(**values)
            .execution_options(synchronize_session=False)
        )
        after_id = identities[-1]


def _purge_asset_history(db: Session, assets: Select[int]) -> None:
    # History may dwarf the Asset population: lock only ordered primary keys, never JSON.
    table = AssetHistory.__table__
    after_id = 0
    while identities := list(
        db.scalars(
            select(table.c.id)
            .where(table.c.asset_id.in_(assets), table.c.id > after_id)
            .order_by(table.c.id)
            .limit(500)
            .with_for_update()
            .execution_options(include_excluded_assets=True)
        )
    ):
        db.execute(
            delete(AssetHistory)
            .where(table.c.id.in_(identities))
            .execution_options(
                synchronize_session=False,
                asset_history_source_purge=True,
                include_excluded_assets=True,
            )
        )
        after_id = identities[-1]


def _retain_assets(db: Session, system_id: int) -> None:
    # Retained Assets become independently maintained catalogue records with their current domain.
    after_id = 0
    while assets := list(
        db.scalars(
            select(Asset)
            .where(Asset.source_system_id == system_id, Asset.id > after_id)
            .order_by(Asset.id)
            .limit(500)
            .with_for_update(of=Asset)
            .execution_options(include_excluded_assets=True)
        ).unique()
    ):
        stage_existing_many(db, assets)
        for asset in assets:
            asset.data_domain_id = asset.effective_domain_id
            asset.assignment_mode = (
                "explicit"
                if asset.data_domain_id is not None
                else asset.resolved_domain_kind
            )
            asset.source_system_id = None
            asset.origin = "manual"
            asset.discovery_container_id = None
            # Source-owned policy pointers cannot survive removal of their configuration.
            asset.assignment_policy_id = None
            asset.assignment_rule_id = None
            asset.filter_group_id = None
            asset.filter_group_policy_id = None
            asset.filter_group_rule_index = None
        finalize_history_unit(db, asset_ids=[asset.id for asset in assets])
        after_id = assets[-1].id


def delete_source_system(
    system_id: int, db: Session, actor: User, *, retain_assets: bool = False
) -> None:
    # Permanent catalogue removal is an Administrator decision, beyond delegated source management.
    policy.require_admin(actor)
    set_audit_actor(db, actor)
    with source_execution_lock(db, system_id, wait_seconds=10) as require_owner:
        try:
            system = db.scalar(
                select(SourceSystem)
                .where(SourceSystem.id == system_id)
                .with_for_update(of=SourceSystem)
            )
            if system is None:
                raise HTTPException(404, "Source system not found")
            if db.scalar(
                select(SourceSystemConnection.id)
                .where(
                    SourceSystemConnection.connector_type == "soda",
                    cast(
                        SourceSystemConnection.connection_options_json, JSONB
                    ).contains(
                        {"target_connections": [{"source_system_id": system_id}]}
                    ),
                )
                .limit(1)
            ):
                raise HTTPException(
                    409,
                    "Remove saved Soda datasource mappings before deleting this Source System",
                )
            # Bulk cleanup still changes governed catalogue content; gather exact scopes without loading Asset payloads.
            asset_ids = select(Asset.__table__.c.id).where(
                Asset.__table__.c.source_system_id == system_id
            )
            domains = set(
                db.scalars(
                    select(Asset.effective_domain_id)
                    .where(Asset.id.in_(asset_ids))
                    .distinct()
                    .execution_options(include_excluded_assets=True)
                )
            )
            scopes = [
                ContributionScope(CS.DATA_ASSET, identity) for identity in domains
            ]
            if scopes and retain_assets:
                require_contribution(
                    db,
                    actor,
                    authorized=True,
                    action=CA.EDIT,
                    scopes=scopes,
                )
            if not retain_assets:
                quality_domains = set(
                    db.scalars(
                        select(Asset.effective_domain_id)
                        .join(DataQualityCheck, DataQualityCheck.asset_id == Asset.id)
                        .where(Asset.id.in_(asset_ids))
                        .distinct()
                        .execution_options(include_excluded_assets=True)
                    )
                )
                scopes.extend(
                    ContributionScope(CS.DATA_QUALITY_CHECK, identity)
                    for identity in quality_domains
                )
                if scopes:
                    require_contribution(
                        db, actor, authorized=True, action=CA.DELETE, scopes=scopes
                    )
                for product in db.scalars(
                    select(DataProduct)
                    .join(DataProductAsset)
                    .where(DataProductAsset.asset_id.in_(asset_ids))
                    .distinct()
                ):
                    require_resource_contribution(db, actor, product, CA.RELATIONSHIPS)
                for term in db.scalars(
                    select(BusinessTerm)
                    .join(BusinessTermAssetMapping)
                    .where(BusinessTermAssetMapping.asset_id.in_(asset_ids))
                    .distinct()
                ):
                    require_contribution(
                        db,
                        actor,
                        authorized=True,
                        action=CA.RELATIONSHIPS,
                        scopes=[term_asset_mapping_scope(db, term, fresh=True)],
                    )
                entity_models = (
                    select(LogicalEntity.logical_data_model_id)
                    .join(LogicalEntityAssetMapping)
                    .where(LogicalEntityAssetMapping.asset_id.in_(asset_ids))
                )
                attribute_models = (
                    select(LogicalEntity.logical_data_model_id)
                    .join(LogicalAttribute)
                    .join(LogicalAttributeAssetMapping)
                    .where(LogicalAttributeAssetMapping.asset_id.in_(asset_ids))
                )
                for model in db.scalars(
                    select(LogicalDataModel).where(
                        LogicalDataModel.id.in_(entity_models)
                        | LogicalDataModel.id.in_(attribute_models)
                    )
                ):
                    require_contribution(
                        db,
                        actor,
                        authorized=True,
                        action=CA.RELATIONSHIPS,
                        scopes=[
                            ContributionScope(CS.LOGICAL_MAPPING, model.data_domain_id)
                        ],
                    )
            # Revoke all worker ownership before cleanup. The parent lock waits for any current
            # metadata transaction to finish and prevents claims or enqueueing during deletion.
            db.execute(
                update(SourceSystem)
                .where(SourceSystem.id == system_id)
                .values(
                    is_deleting=True,
                    execution_generation=SourceSystem.execution_generation + 1,
                )
            )
            # Only this locked destruction transaction may bypass normal Asset/EAV history capture.
            if not retain_assets:
                db.info["asset_history_source_purge"] = system_id
            stopped_at = database_now(db)
            _clear(
                db,
                SourceSystemSyncRun,
                (SourceSystemSyncRun.source_system_id == system_id)
                & SourceSystemSyncRun.status.in_(("queued", "running")),
                status="cancelled",
                lease_token=None,
                lease_expires_at=None,
                completed_at=stopped_at,
                heartbeat_at=stopped_at,
                error_code="source_system_deleted",
                error_message="Source job cancelled for permanent source system deletion",
            )

            if retain_assets:
                # Inventory can only point to Assets that still belong to this Source.
                _clear(
                    db,
                    DiscoveredContainer,
                    (DiscoveredContainer.source_system_id == system_id)
                    & DiscoveredContainer.imported_asset_id.is_not(None),
                    imported_asset_id=None,
                )
                _retain_assets(db, system_id)
                _remove(
                    db, DataIssueSubject, DataIssueSubject.source_system_id == system_id
                )
                # Provider receipts belong to the deleted Source; visible Data Flow edges survive.
                _remove(
                    db,
                    SourceLineageObservation,
                    SourceLineageObservation.source_system_id == system_id,
                )
            else:
                # Locked reads include the last committed worker batch and hidden Assets.
                assets = (
                    select(Asset.id)
                    .where(Asset.source_system_id == system_id)
                    .with_for_update()
                )
                # Publication locks its output Assets. Freeze this population before reading current releases.
                for _ in db.scalars(
                    assets.order_by(Asset.id).execution_options(
                        include_excluded_assets=True, yield_per=500
                    )
                ):
                    pass
                assess_source_removal(system_id, db, checked_at=stopped_at)
                checks = (
                    select(DataQualityCheck.id)
                    .where(DataQualityCheck.asset_id.in_(assets))
                    .with_for_update()
                )
                results = (
                    select(DataQualityResult.id)
                    .where(DataQualityResult.check_id.in_(checks))
                    .with_for_update()
                )
                conditions = (
                    select(DataIssueQualityCondition.id)
                    .where(
                        or_(
                            DataIssueQualityCondition.asset_id.in_(assets),
                            DataIssueQualityCondition.check_id.in_(checks),
                        )
                    )
                    .with_for_update()
                )
                # Keep Issues, their timeline and submitted evidence; detach removed quality observations.
                _clear(
                    db,
                    DataIssueEvidence,
                    DataIssueEvidence.result_id.in_(results),
                    result_id=None,
                )
                _remove(
                    db,
                    DataIssueQualityOccurrence,
                    or_(
                        DataIssueQualityOccurrence.condition_id.in_(conditions),
                        DataIssueQualityOccurrence.result_id.in_(results),
                    ),
                )
                _remove(
                    db,
                    DataIssueQualityCondition,
                    DataIssueQualityCondition.id.in_(conditions),
                )
                _remove(
                    db,
                    DataIssueSubject,
                    or_(
                        DataIssueSubject.asset_id.in_(assets),
                        DataIssueSubject.source_system_id == system_id,
                    ),
                )
                _remove(
                    db,
                    BusinessRuleDataQualityCheck,
                    BusinessRuleDataQualityCheck.data_quality_check_id.in_(checks),
                )
                _remove(db, DataQualityResult, DataQualityResult.check_id.in_(checks))
                _remove(
                    db,
                    DataQualityAssessment,
                    DataQualityAssessment.asset_id.in_(assets),
                )
                _remove(db, DataQualityCheck, DataQualityCheck.asset_id.in_(assets))

                # Remove both directions of lineage, including observations recorded by other platforms.
                relationships = (
                    select(AssetRelationship.id)
                    .where(
                        or_(
                            AssetRelationship.source_asset_id.in_(assets),
                            AssetRelationship.target_asset_id.in_(assets),
                        )
                    )
                    .with_for_update()
                )
                _remove(
                    db,
                    SourceLineageObservation,
                    or_(
                        SourceLineageObservation.source_system_id == system_id,
                        SourceLineageObservation.upstream_asset_id.in_(assets),
                        SourceLineageObservation.downstream_asset_id.in_(assets),
                        SourceLineageObservation.relationship_id.in_(relationships),
                    ),
                )
                _remove(db, AssetRelationship, AssetRelationship.id.in_(relationships))

                # Business identities survive: only their physical mappings and direct assignments disappear.
                for model in (
                    DataProductAsset,
                    BusinessTermAssetMapping,
                    LogicalEntityAssetMapping,
                    LogicalAttributeAssetMapping,
                    AssetAttributeValue,
                ):
                    _remove(db, model, model.asset_id.in_(assets))
                _remove(
                    db,
                    TagAssignment,
                    (TagAssignment.entity_type == "data_asset")
                    & TagAssignment.entity_id.in_(assets),
                )
                _remove(
                    db,
                    ClassificationAssignment,
                    (ClassificationAssignment.target_type == "DATA_ASSET")
                    & ClassificationAssignment.target_id.in_(assets),
                )
                # Both mapper workflows must release removed Assets without deleting business concepts.
                for analysis_model, suggestion_model in (
                    (MappingAnalysis, MappingSuggestion),
                    (PhysicalMappingAnalysis, PhysicalMappingSuggestion),
                ):
                    analyses = (
                        select(analysis_model.id)
                        .where(analysis_model.asset_id.in_(assets))
                        .with_for_update()
                    )
                    _remove(
                        db,
                        suggestion_model,
                        or_(
                            suggestion_model.asset_id.in_(assets),
                            suggestion_model.analysis_id.in_(analyses),
                        ),
                    )
                    _remove(db, analysis_model, analysis_model.asset_id.in_(assets))
                # The locked Source destruction flag authorizes history purge in this same transaction.
                _purge_asset_history(db, assets)
                _remove(db, Asset, Asset.id.in_(assets))

            # Break policy and discovery cycles before removing operational configuration and history.
            _clear(
                db,
                SourceSystem,
                SourceSystem.id == system_id,
                active_scan_policy_id=None,
            )
            _clear(
                db,
                FilterGroup,
                FilterGroup.source_system_id == system_id,
                active_policy_id=None,
            )
            _clear(
                db,
                DiscoveredContainer,
                (DiscoveredContainer.source_system_id == system_id)
                & DiscoveredContainer.parent_id.is_not(None),
                parent_id=None,
            )
            from app.external_applications.scan_service import tombstone_source

            tombstone_source(db, system_id)
            db.flush()
            # Provider observations must release their run references before Source history is purged.
            db.execute(
                delete(DatabricksAuditEvent).where(
                    DatabricksAuditEvent.source_system_id == system_id
                )
            )
            for model in (
                DiscoveredContainer,
                SourceSystemSyncRun,
                SourceSystemSyncSchedule,
                SourceSystemConnection,
                FilterGroupMember,
                FilterGroupPolicy,
                FilterGroup,
                ScanScopeRule,
                ScanDomainRule,
                ScanPolicy,
            ):
                _remove(db, model, model.source_system_id == system_id)
            # Lineage access scopes are owned by the Source system and cascade at the database boundary.
            _remove(db, SourceSystem, SourceSystem.id == system_id)
            require_owner()
            db.commit()
        except DatabaseError as exc:
            db.rollback()
            if (
                not isinstance(exc, IntegrityError)
                and sqlstate(exc) not in RETRYABLE_TRANSACTION_STATES
            ):
                raise
            raise HTTPException(
                409, "Source system relationships changed; reload and try again"
            ) from None
        except Exception:
            db.rollback()
            raise
