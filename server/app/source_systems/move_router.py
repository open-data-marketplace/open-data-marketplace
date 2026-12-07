"""Administrator Asset move overview and atomic confirmation."""

from typing import Annotated

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.authorization import policy
from app.core.dependencies import CurrentUser, DatabaseSession
from app.source_systems import move_service
from app.source_systems.model import SourceSystem
from app.source_systems.move_schemas import (
    AssetMovePage,
    AssetMovePreview,
    AssetMoveRequest,
    AssetMoveResult,
    AssetMoveSelection,
    AssetMoveValidation,
    AssetMoveValidationRequest,
    MoveKind,
)
from app.source_systems.queue_schemas import ScanQueueSource

router = APIRouter(prefix="/source-asset-moves", tags=["Asset moves"])


@router.get("", response_model=AssetMovePage)
def list_items(
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    source_id: Annotated[int | None, Query(gt=0)] = None,
    kind: MoveKind | None = None,
    offset: Annotated[int, Query(ge=0, le=1000000)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 12,
) -> AssetMovePage:
    # The server searches the complete authorized catalogue before paging.
    return move_service.list_items(
        db,
        current_user,
        search=search,
        source_id=source_id,
        kind=kind,
        offset=offset,
        limit=limit,
    )


@router.get("/sources", response_model=list[ScanQueueSource])
def sources(
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    active_only: bool = False,
) -> list[ScanQueueSource]:
    # Searchable source pickers remain bounded; destinations must still be active at confirmation.
    policy.require_admin(current_user)
    query = select(SourceSystem.id, SourceSystem.name).where(
        SourceSystem.is_deleting.is_(False),
        SourceSystem.name.icontains(search.strip(), autoescape=True),
    )
    if active_only:
        query = query.where(SourceSystem.is_active.is_(True))
    return [
        ScanQueueSource(id=row.id, name=row.name)
        for row in db.execute(
            query.order_by(SourceSystem.name, SourceSystem.id).limit(50)
        )
    ]


@router.post("/preview", response_model=AssetMovePreview)
def preview(
    data: AssetMoveSelection, db: DatabaseSession, current_user: CurrentUser
) -> AssetMovePreview:
    # Normalize parent/child overlap and bind the actual reviewed descendant population.
    return move_service.preview(db, current_user, data.asset_ids)


@router.post("/validate", response_model=AssetMoveValidation)
def validate(
    data: AssetMoveValidationRequest, db: DatabaseSession, current_user: CurrentUser
) -> AssetMoveValidation:
    # Name conflicts keep the dialog blocked; only a clean destination receives a validation receipt.
    return move_service.validate(db, current_user, data)


@router.post("", response_model=AssetMoveResult)
def move(
    data: AssetMoveRequest, db: DatabaseSession, current_user: CurrentUser
) -> AssetMoveResult:
    # The service repeats authorization, hierarchy, version and identity checks under Source locks.
    return move_service.move(db, current_user, data)
