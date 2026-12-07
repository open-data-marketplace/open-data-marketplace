"""Collection-scoped analysis and review endpoints."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.business_terms.logical_mapping_schemas import BusinessLogicalOption
from app.core.dependencies import CurrentUser, DatabaseSession
from app.glossaries.collection_mapping import service
from app.glossaries.collection_mapping.schemas import (
    CollectionAnalysisRead,
    CollectionMappingRequest,
    CollectionSuggestionRead,
)

router = APIRouter(
    prefix="/collections/{glossary_id}/ai-mapping-analyses",
    tags=["Collection AI mapping"],
)


@router.get("/available-models")
def available_models(
    glossary_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
) -> list[BusinessLogicalOption]:
    return service.available_models(db, glossary_id, current_user, search)


@router.post("", response_model=CollectionAnalysisRead, status_code=202)
def create_analysis(
    glossary_id: int,
    data: CollectionMappingRequest,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> CollectionAnalysisRead:
    return service.enqueue(db, glossary_id, data.logical_model_id, current_user)


@router.get("/{analysis_id}", response_model=CollectionAnalysisRead)
def read_analysis(
    glossary_id: int, analysis_id: int, db: DatabaseSession, current_user: CurrentUser
) -> CollectionAnalysisRead:
    return service.read(db, glossary_id, analysis_id, current_user)


@router.post(
    "/{analysis_id}/suggestions/{suggestion_id}/accept",
    response_model=CollectionSuggestionRead,
)
def accept(
    glossary_id: int,
    analysis_id: int,
    suggestion_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> CollectionSuggestionRead:
    return service.decide(
        db, glossary_id, analysis_id, suggestion_id, current_user, "accepted"
    )


@router.post(
    "/{analysis_id}/suggestions/{suggestion_id}/decline",
    response_model=CollectionSuggestionRead,
)
def decline(
    glossary_id: int,
    analysis_id: int,
    suggestion_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> CollectionSuggestionRead:
    return service.decide(
        db, glossary_id, analysis_id, suggestion_id, current_user, "declined"
    )


@router.delete("/{analysis_id}", status_code=204)
def clear_analysis(
    glossary_id: int, analysis_id: int, db: DatabaseSession, current_user: CurrentUser
) -> Response:
    service.remove(db, glossary_id, analysis_id, current_user)
    return Response(status_code=204)
