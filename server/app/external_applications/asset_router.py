"""Application-only discovery of retained catalog Assets and direct Product usage."""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.core.dependencies import DatabaseSession
from app.external_applications import asset_service as service
from app.external_applications.asset_schemas import (
    ApplicationAsset,
    ApplicationAssetFilters,
    ApplicationAssetPage,
)
from app.external_applications.authentication import CurrentApplicationPrincipal

router = APIRouter(prefix="/application/assets", tags=["Application Asset discovery"])


@router.get("", response_model=ApplicationAssetPage)
def list_assets(
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationAssetFilters, Query()],
) -> ApplicationAssetPage:
    # Domain-filtered discovery and bounded allocation context are never cached by intermediaries.
    response.headers["Cache-Control"] = "no-store"
    return service.list_assets(db, actor, filters)


@router.get("/{asset_id}", response_model=ApplicationAsset)
def read_asset(
    asset_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationAsset:
    # Detail obeys the same visibility and projection contract as the list.
    response.headers["Cache-Control"] = "no-store"
    return service.read_asset(asset_id, db, actor)
