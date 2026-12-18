"""Application-only discovery of retained catalog Assets and direct Product usage."""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.assets.schemas import AssetBusinessMetadataUpdate
from app.core.dependencies import DatabaseSession
from app.core.http_errors import HttpErrorResponse
from app.external_applications import asset_service as service
from app.external_applications.asset_schemas import (
    ApplicationAsset,
    ApplicationAssetDescriptionUpdate,
    ApplicationAssetFilters,
    ApplicationAssetMetadataRead,
    ApplicationAssetOwnershipUpdate,
    ApplicationAssetPage,
)
from app.external_applications.authentication import CurrentApplicationPrincipal

router = APIRouter(prefix="/application/assets", tags=["Application Asset discovery"])


# Missing and out-of-scope Assets share a response so clients cannot infer foreign records.
_NOT_FOUND: dict[int | str, dict[str, object]] = {
    404: {
        "model": HttpErrorResponse,
        "description": "Asset or referenced record not found",
    }
}
_WRITE_ERRORS: dict[int | str, dict[str, object]] = {
    **_NOT_FOUND,
    409: {
        "model": HttpErrorResponse,
        "description": "Asset changed source or could not be saved",
    },
}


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


@router.get("/{asset_id}", response_model=ApplicationAsset, responses=_NOT_FOUND)
def read_asset(
    asset_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationAsset:
    # Detail obeys the same visibility and projection contract as the list.
    response.headers["Cache-Control"] = "no-store"
    return service.read_asset(asset_id, db, actor)


@router.patch(
    "/{asset_id}/description",
    response_model=ApplicationAssetMetadataRead,
    responses=_WRITE_ERRORS,
)
def update_description(
    asset_id: Annotated[int, Path(gt=0)],
    data: ApplicationAssetDescriptionUpdate,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationAssetMetadataRead:
    # Dedicated field contracts keep description authority independent of ownership changes.
    response.headers["Cache-Control"] = "no-store"
    return service.update_business_metadata(
        asset_id, AssetBusinessMetadataUpdate(description=data.description), db, actor
    )


@router.patch(
    "/{asset_id}/ownership",
    response_model=ApplicationAssetMetadataRead,
    responses=_WRITE_ERRORS,
)
def update_ownership(
    asset_id: Annotated[int, Path(gt=0)],
    data: ApplicationAssetOwnershipUpdate,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationAssetMetadataRead:
    # Assignment uses User IDs, never domain responsibility-row IDs or application identities.
    response.headers["Cache-Control"] = "no-store"
    return service.update_business_metadata(
        asset_id,
        AssetBusinessMetadataUpdate(data_owner_id=data.data_owner_id),
        db,
        actor,
    )
