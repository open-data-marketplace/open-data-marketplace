"""Model-governed physical analyses and atomic proposal review."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agent.settings import agent_settings
from app.assets.model import Asset, AssetType
from app.assets.schemas import AssetPageResponse, AssetRead
from app.assets.service import asset_search_conditions
from app.audit.service import set_audit_actor
from app.glossaries.ai_mapping.admission import enqueue_analysis
from app.glossaries.ai_mapping.context import asset_context, scope_assets
from app.glossaries.ai_mapping.timeouts import expire_on_access
from app.logical_data_models.ai_mapping.context import checked_model, require_generation
from app.logical_data_models.ai_mapping.model import (
    PhysicalMappingAnalysis,
    PhysicalMappingSuggestion,
)
from app.logical_data_models.ai_mapping.prompt_v1 import VERSION
from app.logical_data_models.ai_mapping.schemas import (
    PhysicalAnalysisRead,
    PhysicalSuggestionRead,
)
from app.logical_data_models.link_service import approve_physical_mapping
from app.users.model import User


def available_assets(
    db: Session, model_id: int, actor: User, *, search: str, offset: int, limit: int
) -> AssetPageResponse:
    checked_model(db, model_id, actor)
    conditions = [
        Asset.asset_type.has(
            AssetType.code.in_(["database", "table"]) & AssetType.is_active.is_(True)
        ),
        *asset_search_conditions(
            statuses=["active", "deprecated", "missing"], search=search
        ),
    ]
    total = db.scalar(select(func.count(Asset.id)).where(*conditions)) or 0
    assets = db.scalars(
        select(Asset)
        .where(*conditions)
        .order_by(Asset.name, Asset.id)
        .offset(offset)
        .limit(limit)
    )
    return AssetPageResponse(
        items=[AssetRead.model_validate(asset) for asset in assets], total=total
    )


def enqueue(
    db: Session, model_id: int, asset_id: int, actor: User
) -> PhysicalAnalysisRead:
    checked_model(db, model_id, actor)
    selected, _ = scope_assets(db, asset_id)
    if not selected.asset_type.is_active:
        raise HTTPException(422, "Choose an active Database or Table type")
    require_generation(db, model_id, actor)
    settings = agent_settings()
    if not settings.ready:
        raise HTTPException(503, "AI mapping is unavailable")
    row = PhysicalMappingAnalysis(
        requester_id=actor.id,
        logical_model_id=model_id,
        asset_id=asset_id,
        scope_context=asset_context(db, {selected.id: selected})[selected.id],
        status="queued",
        prompt_version=VERSION,
        model_identifier=settings.model,
        provider=settings.provider,
        concept_count=0,
        asset_count=0,
        total_batches=0,
        completed_batches=0,
        failed_batches=0,
    )
    admitted = enqueue_analysis(
        db,
        actor,
        row,
        PhysicalMappingAnalysis.logical_model_id == model_id,
        PhysicalMappingAnalysis.asset_id == asset_id,
    )
    return PhysicalAnalysisRead.model_validate(admitted)


def checked_analysis(
    db: Session, model_id: int, analysis_id: int, actor: User, *, lock: bool = False
) -> PhysicalMappingAnalysis:
    checked_model(db, model_id, actor, published=False)
    statement = select(PhysicalMappingAnalysis).where(
        PhysicalMappingAnalysis.id == analysis_id,
        PhysicalMappingAnalysis.logical_model_id == model_id,
    )
    if lock:
        statement = statement.with_for_update().execution_options(
            populate_existing=True
        )
    row = db.scalar(statement)
    if row is None:
        raise HTTPException(404, "AI mapping analysis not found")
    expire_on_access(db, row, actor, lock=lock)
    return row


def read(
    db: Session, model_id: int, analysis_id: int, actor: User
) -> PhysicalAnalysisRead:
    row = checked_analysis(db, model_id, analysis_id, actor)
    response = PhysicalAnalysisRead.model_validate(row)
    response.suggestions = [
        PhysicalSuggestionRead.model_validate(suggestion)
        for suggestion in db.scalars(
            select(PhysicalMappingSuggestion)
            .where(PhysicalMappingSuggestion.analysis_id == row.id)
            .order_by(PhysicalMappingSuggestion.id)
        )
    ]
    return response


def decide(
    db: Session,
    model_id: int,
    analysis_id: int,
    suggestion_id: int,
    actor: User,
    decision: Literal["accepted", "declined"],
) -> PhysicalSuggestionRead:
    analysis = checked_analysis(db, model_id, analysis_id, actor, lock=True)
    if analysis.status in {"queued", "running"}:
        raise HTTPException(409, "Wait for the analysis to finish before reviewing")
    suggestion = db.scalar(
        select(PhysicalMappingSuggestion)
        .where(
            PhysicalMappingSuggestion.id == suggestion_id,
            PhysicalMappingSuggestion.analysis_id == analysis.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if suggestion is None:
        raise HTTPException(404, "AI mapping suggestion not found")
    if suggestion.status == decision:
        return PhysicalSuggestionRead.model_validate(suggestion)
    if suggestion.status != "pending":
        raise HTTPException(409, "This suggestion already has a different decision")
    set_audit_actor(db, actor)
    if decision == "accepted":
        identity = suggestion.logical_attribute_id or suggestion.logical_entity_id
        assert identity is not None
        # The canonical operation locks current model, level, scope and implementation rows.
        approve_physical_mapping(
            db,
            actor,
            model_id,
            identity,
            suggestion.asset_id,
            analysis.asset_id,
            attribute=suggestion.logical_attribute_id is not None,
        )
    suggestion.status = decision
    suggestion.reviewer_id = actor.id
    suggestion.decided_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()
    db.refresh(suggestion)
    return PhysicalSuggestionRead.model_validate(suggestion)


def remove(db: Session, model_id: int, analysis_id: int, actor: User) -> None:
    row = checked_analysis(db, model_id, analysis_id, actor, lock=True)
    set_audit_actor(db, actor)
    # Clearing review history never retires accepted canonical implementations.
    require_generation(db, model_id, actor)
    for suggestion in db.scalars(
        select(PhysicalMappingSuggestion).where(
            PhysicalMappingSuggestion.analysis_id == row.id
        )
    ).all():
        db.delete(suggestion)
    db.flush()
    db.delete(row)
    db.commit()
