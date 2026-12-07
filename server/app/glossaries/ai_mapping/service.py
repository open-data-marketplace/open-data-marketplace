"""Queue analyses and record each checked review atomically."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.settings import agent_settings
from app.assets.access import require_asset_management
from app.assets.model import Asset, AssetType
from app.assets.schemas import AssetPageResponse, AssetRead
from app.audit.service import set_audit_actor
from app.business_terms.asset_mapping_service import (
    TermAssetMappingCreate,
    create_mapping,
    require_mapping_domain,
)
from app.business_terms.models.term import BusinessTerm
from app.glossaries.ai_mapping.admission import enqueue_analysis
from app.glossaries.ai_mapping.context import (
    asset_context,
    checked_glossary,
    require_generation,
    scope_assets,
)
from app.glossaries.ai_mapping.model import MappingAnalysis, MappingSuggestion
from app.glossaries.ai_mapping.prompt_v1 import VERSION
from app.glossaries.ai_mapping.schemas import AnalysisRead, SuggestionRead
from app.glossaries.ai_mapping.timeouts import expire_on_access
from app.users.model import User


def available_assets(
    db: Session, glossary_id: int, actor: User, *, search: str, offset: int, limit: int
) -> AssetPageResponse:
    """Search one bounded page of Database/Table scopes in the Glossary's exact Data Domain."""
    from sqlalchemy import func

    from app.assets.service import asset_search_conditions

    glossary = checked_glossary(db, glossary_id, actor)
    conditions = [
        Asset.effective_domain_id == glossary.domain_id,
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


def enqueue(db: Session, glossary_id: int, asset_id: int, actor: User) -> AnalysisRead:
    # Queue only authorized selections; the worker independently checks the whole scope.
    glossary = checked_glossary(db, glossary_id, actor)
    selected, nodes = scope_assets(db, asset_id)
    require_mapping_domain(
        db, glossary.domain_id, [a for a in nodes.values() if a.status != "archived"]
    )
    for asset in nodes.values():
        if asset.status != "archived":
            require_asset_management(db, actor, asset)
    require_generation(db, glossary_id, actor)
    settings = agent_settings()
    if not settings.ready:
        raise HTTPException(503, "AI mapping is unavailable")
    row = MappingAnalysis(
        requester_id=actor.id,
        glossary_id=glossary_id,
        asset_id=selected.id,
        scope_context=asset_context(db, {selected.id: selected})[selected.id],
        prompt_version=VERSION,
        model_identifier=settings.model,
        provider=settings.provider,
        status="queued",
        term_count=0,
        asset_count=0,
        total_batches=0,
        completed_batches=0,
        failed_batches=0,
    )
    admitted = enqueue_analysis(
        db,
        actor,
        row,
        MappingAnalysis.glossary_id == glossary_id,
        MappingAnalysis.asset_id == selected.id,
    )
    return AnalysisRead.model_validate(admitted)


def checked_analysis(
    db: Session, glossary_id: int, analysis_id: int, actor: User, *, lock: bool = False
) -> MappingAnalysis:
    # Review lists require current curation and scope authority, including after role changes.
    checked_glossary(db, glossary_id, actor)
    query = select(MappingAnalysis).where(
        MappingAnalysis.id == analysis_id, MappingAnalysis.glossary_id == glossary_id
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    row = db.scalar(query)
    if row is None:
        raise HTTPException(404, "AI mapping analysis not found")
    selected, _ = scope_assets(db, row.asset_id)
    require_asset_management(db, actor, selected)
    expire_on_access(db, row, actor, lock=lock)
    return row


def read(db: Session, glossary_id: int, analysis_id: int, actor: User) -> AnalysisRead:
    # Stored display context avoids N+1 metadata requests and retains every decision.
    row = checked_analysis(db, glossary_id, analysis_id, actor)
    suggestions = list(
        db.scalars(
            select(MappingSuggestion)
            .where(MappingSuggestion.analysis_id == row.id)
            .order_by(MappingSuggestion.id)
        )
    )
    response = AnalysisRead.model_validate(row)
    response.suggestions = [SuggestionRead.model_validate(s) for s in suggestions]
    return response


def decide(
    db: Session,
    glossary_id: int,
    analysis_id: int,
    suggestion_id: int,
    actor: User,
    decision: Literal["accepted", "declined"],
) -> SuggestionRead:
    # Analysis locking serializes independent decisions without removing any review rows.
    analysis = checked_analysis(db, glossary_id, analysis_id, actor, lock=True)
    if analysis.status in {"queued", "running"}:
        raise HTTPException(409, "Wait for the analysis to finish before reviewing")
    suggestion = db.scalar(
        select(MappingSuggestion)
        .where(
            MappingSuggestion.id == suggestion_id,
            MappingSuggestion.analysis_id == analysis.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if suggestion is None:
        raise HTTPException(404, "AI mapping suggestion not found")
    if suggestion.status not in {"pending", decision}:
        raise HTTPException(409, "This suggestion already has a different decision")
    # Re-resolve containment and Term eligibility because the catalogue can change after analysis.
    _, nodes = scope_assets(db, analysis.asset_id)
    asset = nodes.get(suggestion.asset_id)
    term = db.scalar(
        select(BusinessTerm)
        .where(BusinessTerm.id == suggestion.business_term_id)
        .with_for_update(of=BusinessTerm)
        .execution_options(populate_existing=True)
    )
    if (
        asset is None
        or asset.status == "archived"
        or asset.asset_type.code not in {"table", "column"}
        or term is None
        or term.archived
        or not term.current
        or term.glossary_id != glossary_id
    ):
        raise HTTPException(409, "The proposed mapping is no longer eligible")
    require_asset_management(db, actor, asset)
    set_audit_actor(db, actor)
    if decision == "accepted":
        # The canonical checked service participates in this decision's transaction.
        create_mapping(
            db,
            actor,
            term.id,
            TermAssetMappingCreate(asset_id=asset.id),
            commit=False,
            allow_existing=True,
        )
    if suggestion.status == "pending":
        suggestion.status = decision
        suggestion.reviewer_id = actor.id
        suggestion.decided_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()
    return SuggestionRead.model_validate(suggestion)


def remove(db: Session, glossary_id: int, analysis_id: int, actor: User) -> None:
    # Cleanup follows current curation and source custody, even if the selected Asset was archived.
    checked_glossary(db, glossary_id, actor)
    analysis = db.scalar(
        select(MappingAnalysis)
        .where(
            MappingAnalysis.id == analysis_id,
            MappingAnalysis.glossary_id == glossary_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if analysis is None:
        raise HTTPException(404, "AI mapping analysis not found")
    asset = db.get(Asset, analysis.asset_id)
    if asset is None:
        raise HTTPException(404, "Data Asset not found")
    require_asset_management(db, actor, asset)
    set_audit_actor(db, actor)
    require_generation(db, glossary_id, actor)
    # Explicit child deletion retains normal audit receipts instead of relying on unaudited FK cascade.
    for suggestion in db.scalars(
        select(MappingSuggestion).where(MappingSuggestion.analysis_id == analysis.id)
    ).all():
        db.delete(suggestion)
    db.flush()
    # Canonical Business Term–Asset links are independent and remain untouched by cleanup.
    db.delete(analysis)
    db.commit()
