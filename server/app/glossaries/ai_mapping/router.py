"""Authenticated review routes for durable metadata mapping analyses."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.assets.schemas import AssetPageResponse
from app.core.dependencies import DatabaseSession, get_current_user
from app.glossaries.ai_mapping import service
from app.glossaries.ai_mapping.schemas import (
    AnalysisRead,
    MappingRequest,
    SuggestionRead,
)
from app.users.model import User

router = APIRouter(
    prefix="/glossaries/{glossary_id}/ai-mapping-analyses", tags=["AI mapping"]
)
Actor = Annotated[User, Depends(get_current_user)]


@router.get("/available-assets", response_model=AssetPageResponse)
def available_assets(
    glossary_id: int,
    db: DatabaseSession,
    current_user: Actor,
    search: Annotated[str, Query(max_length=255)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AssetPageResponse:
    # Scope discovery by the saved Glossary domain, never a caller-supplied domain override.
    return service.available_assets(
        db, glossary_id, current_user, search=search, offset=offset, limit=limit
    )


@router.post("", response_model=AnalysisRead, status_code=202)
def create_analysis(
    glossary_id: int, data: MappingRequest, db: DatabaseSession, current_user: Actor
) -> AnalysisRead:
    # A durable queue keeps database-wide generation outside HTTP request timeouts.
    return service.enqueue(db, glossary_id, data.asset_id, current_user)


@router.get("/{analysis_id}", response_model=AnalysisRead)
def read_analysis(
    glossary_id: int, analysis_id: int, db: DatabaseSession, current_user: Actor
) -> AnalysisRead:
    # Refreshing the analysis returns accepted and declined items alongside pending items.
    return service.read(db, glossary_id, analysis_id, current_user)


@router.post(
    "/{analysis_id}/suggestions/{suggestion_id}/accept", response_model=SuggestionRead
)
def accept(
    glossary_id: int,
    analysis_id: int,
    suggestion_id: int,
    db: DatabaseSession,
    current_user: Actor,
) -> SuggestionRead:
    # The route identifies only an existing proposal; clients cannot substitute either endpoint.
    return service.decide(
        db, glossary_id, analysis_id, suggestion_id, current_user, "accepted"
    )


@router.post(
    "/{analysis_id}/suggestions/{suggestion_id}/decline", response_model=SuggestionRead
)
def decline(
    glossary_id: int,
    analysis_id: int,
    suggestion_id: int,
    db: DatabaseSession,
    current_user: Actor,
) -> SuggestionRead:
    # Declining records one decision without creating a canonical relationship.
    return service.decide(
        db, glossary_id, analysis_id, suggestion_id, current_user, "declined"
    )


@router.delete("/{analysis_id}", status_code=204)
def clear_analysis(
    glossary_id: int, analysis_id: int, db: DatabaseSession, current_user: Actor
) -> Response:
    # Clearing also stops queued/running work without revoking accepted canonical relationships.
    service.remove(db, glossary_id, analysis_id, current_user)
    return Response(status_code=204)
