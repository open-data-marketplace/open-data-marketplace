"""Authenticated model-scoped physical mapping workflow."""

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Response
from sqlalchemy import select

from app.assets.schemas import AssetPageResponse
from app.authorization.contribution_capabilities import availability
from app.authorization.contribution_catalogue import ContributionSubject
from app.core.dependencies import CurrentUser, DatabaseSession
from app.logical_data_models.ai_mapping import service
from app.logical_data_models.ai_mapping.schemas import (
    PhysicalAnalysisRead,
    PhysicalMappingAccess,
    PhysicalMappingRequest,
    PhysicalSuggestionRead,
)
from app.logical_data_models.import_service import can_manage_logical_data_model
from app.logical_data_models.model import LogicalDataModel

router = APIRouter(
    prefix="/logical-data-models/{model_id}/ai-mapping-analyses",
    tags=["Physical AI mapping"],
)


@router.get("/access", response_model=PhysicalMappingAccess)
def access(
    model_id: int, db: DatabaseSession, actor: CurrentUser
) -> PhysicalMappingAccess:
    model = db.scalar(
        select(LogicalDataModel).where(
            LogicalDataModel.id == model_id,
            LogicalDataModel.status == "published",
        )
    )
    if model is None:
        raise HTTPException(404, "Logical Data Model not found")
    return PhysicalMappingAccess(
        can_read=can_manage_logical_data_model(db, actor, model),
        can_manage=can_manage_logical_data_model(db, actor, model)
        and availability(
            db, actor, ContributionSubject.LOGICAL_MAPPING, model.data_domain_id
        ).allowed,
    )


@router.get("/available-assets", response_model=AssetPageResponse)
def available_assets(
    model_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AssetPageResponse:
    return service.available_assets(
        db, model_id, actor, search=search, offset=offset, limit=limit
    )


@router.post("", response_model=PhysicalAnalysisRead, status_code=202)
def create_analysis(
    model_id: int, data: PhysicalMappingRequest, db: DatabaseSession, actor: CurrentUser
) -> PhysicalAnalysisRead:
    return service.enqueue(db, model_id, data.asset_id, actor)


@router.get("/{analysis_id}", response_model=PhysicalAnalysisRead)
def read_analysis(
    model_id: int, analysis_id: int, db: DatabaseSession, actor: CurrentUser
) -> PhysicalAnalysisRead:
    return service.read(db, model_id, analysis_id, actor)


@router.post(
    "/{analysis_id}/suggestions/{suggestion_id}/accept",
    response_model=PhysicalSuggestionRead,
)
def accept(
    model_id: int,
    analysis_id: int,
    suggestion_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
) -> PhysicalSuggestionRead:
    return service.decide(db, model_id, analysis_id, suggestion_id, actor, "accepted")


@router.post(
    "/{analysis_id}/suggestions/{suggestion_id}/decline",
    response_model=PhysicalSuggestionRead,
)
def decline(
    model_id: int,
    analysis_id: int,
    suggestion_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
) -> PhysicalSuggestionRead:
    return service.decide(db, model_id, analysis_id, suggestion_id, actor, "declined")


@router.delete("/{analysis_id}", status_code=204)
def clear_analysis(
    model_id: int, analysis_id: int, db: DatabaseSession, actor: CurrentUser
) -> Response:
    service.remove(db, model_id, analysis_id, actor)
    return Response(status_code=204)
