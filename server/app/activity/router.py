from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Response,
    status,
)

from app.activity import service
from app.activity.model import MarketplaceActivity
from app.activity.schemas import (
    MarketplaceActivityFeedResponse,
    MarketplaceActivityResponse,
    MarketplaceActivityWrite,
    MarketplaceFeedEventType,
    MarketplaceRecentActivityResponse,
)
from app.core.dependencies import DatabaseSession, get_current_user
from app.users.model import User

router = APIRouter()


@router.post(
    "/marketplace-activities",
    response_model=MarketplaceActivityResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_marketplace_activity(
    data: MarketplaceActivityWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> MarketplaceActivity:
    return service.create_marketplace_activity(data, db, current_user)


@router.get("/marketplace-activities", response_model=list[MarketplaceActivityResponse])
def list_marketplace_activities(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[MarketplaceActivity]:
    return service.list_marketplace_activities(db, current_user, offset, limit)


@router.get(
    "/marketplace-activities/recent",
    response_model=list[MarketplaceRecentActivityResponse],
)
def list_recent_marketplace_activities(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> list[MarketplaceRecentActivityResponse]:
    return service.list_recent_marketplace_activities(db, current_user)


@router.get(
    "/marketplace-activities/feed",
    response_model=MarketplaceActivityFeedResponse,
)
def list_marketplace_activity_feed(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    days: Annotated[
        int | None,
        Query(ge=0, le=365, description="Use 0 to include activity from all time."),
    ] = 30,
    event_type: MarketplaceFeedEventType | None = None,
    search: Annotated[str, Query(max_length=200)] = "",
) -> MarketplaceActivityFeedResponse:
    return service.list_marketplace_activity_feed(
        db,
        current_user,
        offset=offset,
        limit=limit,
        days=days,
        event_type=event_type,
        search=search,
    )


@router.get(
    "/marketplace-activities/{activity_id}", response_model=MarketplaceActivityResponse
)
def read_marketplace_activity(
    activity_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> MarketplaceActivity:
    return service.read_marketplace_activity(activity_id, db, current_user)


@router.put(
    "/marketplace-activities/{activity_id}", response_model=MarketplaceActivityResponse
)
def update_marketplace_activity(
    activity_id: int,
    data: MarketplaceActivityWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> MarketplaceActivity:
    return service.update_marketplace_activity(activity_id, data, db, current_user)


@router.delete(
    "/marketplace-activities/{activity_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_marketplace_activity(
    activity_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    service.delete_marketplace_activity(activity_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
