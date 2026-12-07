"""Shared Asset maintenance API for browser sessions and External Applications."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.assets import manual_editor
from app.assets import manual_service as service
from app.assets.manual_schemas import (
    GlobalName,
    ManualAssetCreate,
    ManualAssetEditorRow,
    ManualAssetEditorSave,
    ManualAssetPage,
    ManualAssetRead,
    ManualAssetRelocate,
    ManualAssetTarget,
    ManualAssetUpdate,
    ManualSourceGrant,
)
from app.authorization.principal import AgentPrincipal
from app.core.dependencies import CurrentUser, DatabaseSession
from app.external_applications.authentication import CurrentPublicationPrincipal

router = APIRouter(
    prefix="/manual-sources/{source_code}/assets", tags=["Manual Asset maintenance"]
)
grants_router = APIRouter(
    prefix="/admin/external-applications", tags=["Manual Asset maintenance"]
)


def maintenance_actor(
    actor: CurrentPublicationPrincipal, response: Response
) -> service.Actor:
    # A browser session or an explicitly granted Application can use this API.
    if isinstance(actor, AgentPrincipal):
        raise HTTPException(
            403, "Use a Marketplace session or an External Application token"
        )
    response.headers["Cache-Control"] = "no-store"
    return actor


MaintenanceActor = Annotated[service.Actor, Depends(maintenance_actor)]


@router.get("", response_model=ManualAssetPage | ManualAssetRead)
def read_assets(
    source_code: str,
    db: DatabaseSession,
    actor: MaintenanceActor,
    global_asset_name: Annotated[GlobalName | None, Query()] = None,
    after_id: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    # Exact name lookup and bounded listing share the same access boundary.
    return service.read_assets(
        db, actor, source_code, global_asset_name, after_id, limit
    )


@router.post("", status_code=201, response_model=ManualAssetRead)
def create_asset(
    source_code: str,
    data: ManualAssetCreate,
    db: DatabaseSession,
    actor: MaintenanceActor,
):
    # Register a single Asset with its source identity and optional parent.
    return service.create(db, actor, source_code, data)


@router.patch("", response_model=ManualAssetRead)
def update_asset(
    source_code: str,
    data: ManualAssetUpdate,
    db: DatabaseSession,
    actor: MaintenanceActor,
):
    # Require a current version before applying partial metadata changes.
    return service.update(db, actor, source_code, data)


@router.get("/editor", response_model=list[ManualAssetEditorRow])
def read_editor(
    source_code: str,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    parent_asset_id: Annotated[int | None, Query(gt=0)] = None,
):
    # A browser editor sees only the selected Manual database or parent's rows.
    response.headers["Cache-Control"] = "no-store"
    return manual_editor.read(db, actor, source_code, parent_asset_id)


@router.patch("/editor", status_code=204)
def save_editor(
    source_code: str,
    data: ManualAssetEditorSave,
    db: DatabaseSession,
    actor: CurrentUser,
    parent_asset_id: Annotated[int | None, Query(gt=0)] = None,
) -> None:
    # Save all changed rows together or keep the entire draft for correction.
    manual_editor.save(db, actor, source_code, parent_asset_id, data)


@router.post("/relocate", response_model=ManualAssetRead)
def relocate_asset(
    source_code: str,
    data: ManualAssetRelocate,
    db: DatabaseSession,
    actor: MaintenanceActor,
):
    # Identity changes are explicit and preserve the same Marketplace Asset IDs.
    return service.relocate(db, actor, source_code, data)


@router.post("/archive", response_model=ManualAssetRead)
def archive_asset(
    source_code: str,
    data: ManualAssetTarget,
    db: DatabaseSession,
    actor: MaintenanceActor,
):
    # Explicit archival keeps relationships and reserves the Asset name.
    return service.change_lifecycle(db, actor, source_code, data, restore=False)


@router.post("/restore", response_model=ManualAssetRead)
def restore_asset(
    source_code: str,
    data: ManualAssetTarget,
    db: DatabaseSession,
    actor: MaintenanceActor,
):
    # Restore uses the retained identity and validates the current parent.
    return service.change_lifecycle(db, actor, source_code, data, restore=True)


@grants_router.get(
    "/{application_id}/manual-source-grants/{source_code}",
    response_model=ManualSourceGrant,
)
def read_maintenance_grant(
    application_id: int,
    source_code: str,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # The grant is registration administration data.
    response.headers["Cache-Control"] = "no-store"
    return ManualSourceGrant(
        enabled=service.read_grant(db, actor, application_id, source_code)
    )


@grants_router.put(
    "/{application_id}/manual-source-grants/{source_code}", status_code=204
)
def set_maintenance_grant(
    application_id: int,
    source_code: str,
    data: ManualSourceGrant,
    db: DatabaseSession,
    actor: CurrentUser,
):
    # Administrators grant or revoke access per registration and Manual Source system.
    service.set_grant(db, actor, application_id, source_code, data.enabled)
