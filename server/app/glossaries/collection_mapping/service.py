"""Authorize analysis and atomically approve canonical logical representations."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.agent.settings import agent_settings
from app.audit.service import set_audit_actor
from app.business_terms import logical_mapping_service
from app.business_terms.logical_mapping_schemas import (
    BusinessLogicalOption,
    BusinessLogicalUpdate,
)
from app.business_terms.models.term import BusinessTerm
from app.glossaries.ai_mapping.admission import enqueue_analysis
from app.glossaries.ai_mapping.context import checked_glossary
from app.glossaries.ai_mapping.timeouts import expire_on_access
from app.glossaries.collection_mapping.context import checked_model, require_generation
from app.glossaries.collection_mapping.model import (
    CollectionMappingAnalysis,
    CollectionMappingSuggestion,
)
from app.glossaries.collection_mapping.prompt_v1 import VERSION
from app.glossaries.collection_mapping.schemas import (
    CollectionAnalysisRead,
    CollectionSuggestionRead,
)
from app.logical_data_models.model import LogicalDataModel
from app.logical_data_models.representation_options import logical_option
from app.users.model import User


def available_models(
    db: Session, glossary_id: int, actor: User, search: str
) -> list[BusinessLogicalOption]:
    checked_glossary(db, glossary_id, actor)
    rows = db.scalars(
        select(LogicalDataModel)
        .where(
            LogicalDataModel.status == "published",
            or_(
                LogicalDataModel.name.icontains(search, autoescape=True),
                LogicalDataModel.code.icontains(search, autoescape=True),
            ),
        )
        .order_by(LogicalDataModel.name, LogicalDataModel.id)
        .limit(25)
    )
    return [
        BusinessLogicalOption(
            id=row.id,
            name=row.name,
            context=row.code,
            kind="logical_data_model",
            model_id=row.id,
        )
        for row in rows
    ]


def enqueue(
    db: Session, glossary_id: int, model_id: int, actor: User
) -> CollectionAnalysisRead:
    checked_glossary(db, glossary_id, actor)
    model = checked_model(db, model_id)
    require_generation(db, glossary_id, model_id, actor)
    settings = agent_settings()
    if not settings.ready:
        raise HTTPException(503, "AI mapping is unavailable")
    row = CollectionMappingAnalysis(
        requester_id=actor.id,
        glossary_id=glossary_id,
        logical_model_id=model_id,
        scope_context={
            "id": model.id,
            "name": model.name,
            "code": model.code,
            "kind": "logical_data_model",
        },
        prompt_version=VERSION,
        model_identifier=settings.model,
        provider=settings.provider,
        status="queued",
        term_count=0,
        concept_count=0,
        total_batches=0,
        completed_batches=0,
        failed_batches=0,
    )
    admitted = enqueue_analysis(
        db,
        actor,
        row,
        CollectionMappingAnalysis.glossary_id == glossary_id,
        CollectionMappingAnalysis.logical_model_id == model_id,
    )
    return CollectionAnalysisRead.model_validate(admitted)


def checked_analysis(
    db: Session, glossary_id: int, analysis_id: int, actor: User, *, lock: bool = False
) -> CollectionMappingAnalysis:
    checked_glossary(db, glossary_id, actor)
    statement = select(CollectionMappingAnalysis).where(
        CollectionMappingAnalysis.id == analysis_id,
        CollectionMappingAnalysis.glossary_id == glossary_id,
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
    db: Session, glossary_id: int, analysis_id: int, actor: User
) -> CollectionAnalysisRead:
    row = checked_analysis(db, glossary_id, analysis_id, actor)
    response = CollectionAnalysisRead.model_validate(row)
    response.suggestions = [
        CollectionSuggestionRead.model_validate(suggestion)
        for suggestion in db.scalars(
            select(CollectionMappingSuggestion)
            .where(CollectionMappingSuggestion.analysis_id == row.id)
            .order_by(CollectionMappingSuggestion.id)
        )
    ]
    return response


def decide(
    db: Session,
    glossary_id: int,
    analysis_id: int,
    suggestion_id: int,
    actor: User,
    decision: Literal["accepted", "declined"],
) -> CollectionSuggestionRead:
    # Serializing reviews on the analysis keeps repeated and conflicting decisions deterministic.
    analysis = checked_analysis(db, glossary_id, analysis_id, actor, lock=True)
    if analysis.status in {"queued", "running"}:
        raise HTTPException(409, "Wait for the analysis to finish before reviewing")
    suggestion = db.scalar(
        select(CollectionMappingSuggestion)
        .where(
            CollectionMappingSuggestion.id == suggestion_id,
            CollectionMappingSuggestion.analysis_id == analysis.id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if suggestion is None:
        raise HTTPException(404, "AI mapping suggestion not found")
    if suggestion.status == decision:
        return CollectionSuggestionRead.model_validate(suggestion)
    if suggestion.status != "pending":
        raise HTTPException(409, "This suggestion already has a different decision")
    set_audit_actor(db, actor)
    if decision == "accepted":
        # Current kind, Collection membership, publication, scope and ownership are authoritative.
        term = db.get(BusinessTerm, suggestion.business_term_id)
        attribute = suggestion.logical_attribute_id is not None
        identity = (
            suggestion.logical_attribute_id
            if attribute
            else suggestion.logical_entity_id
        )
        if (
            term is None
            or term.glossary_id != glossary_id
            or term.archived
            or not term.current
            or term.kind != ("business_attribute" if attribute else "business_object")
            or identity is None
        ):
            raise HTTPException(409, "The proposed mapping is no longer eligible")
        option = logical_option(db, identity, attribute)
        if option.model_id != analysis.logical_model_id:
            raise HTTPException(
                409, "The logical concept moved outside the selected model"
            )
        editor = logical_mapping_service.read_editor(db, actor, term.id)
        if editor.logical_count and (
            editor.logical_count != 1
            or editor.logical is None
            or editor.logical.id != identity
        ):
            raise HTTPException(
                409, "This business concept already has a logical representation"
            )
        logical_mapping_service.update_link(
            db,
            actor,
            term.id,
            BusinessLogicalUpdate(
                version=editor.version,
                logical_concept_id=identity,
                logical_model_id=analysis.logical_model_id,
            ),
            commit=False,
            expected_glossary_id=glossary_id,
            expected_kind="business_attribute" if attribute else "business_object",
        )
    suggestion.status = decision
    suggestion.reviewer_id = actor.id
    suggestion.decided_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()
    db.refresh(suggestion)
    return CollectionSuggestionRead.model_validate(suggestion)


def remove(db: Session, glossary_id: int, analysis_id: int, actor: User) -> None:
    analysis = checked_analysis(db, glossary_id, analysis_id, actor, lock=True)
    set_audit_actor(db, actor)
    require_generation(db, glossary_id, analysis.logical_model_id, actor)
    # Audited review cleanup never retires accepted canonical links.
    for suggestion in db.scalars(
        select(CollectionMappingSuggestion).where(
            CollectionMappingSuggestion.analysis_id == analysis.id
        )
    ).all():
        db.delete(suggestion)
    db.flush()
    db.delete(analysis)
    db.commit()
