"""Authenticated Tag endpoints; the existing /api mount exposes identical aliases."""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response
from sqlalchemy import select

from app.assets.model import Asset
from app.authorization import policy
from app.core.dependencies import CurrentUser, DatabaseSession
from app.core.http_errors import HttpErrorResponse
from app.search.schemas import SearchResponse
from app.search.service import search_marketplace
from app.tags import assignment_service, repository, service
from app.tags.authorization import assignment_permissions, require_enabled_user
from app.tags.entity_types import TagEntityType
from app.tags.models import Tag, TagAssignment
from app.tags.schemas import (
    AssignmentPage,
    TagAssignmentCreate,
    TagAssignmentResponse,
    TagAssignmentsUpdate,
    TagCreate,
    TagOverviewPage,
    TagOverviewSort,
    TagPage,
    TagPatch,
    TagPermissions,
    TagResponse,
)

router = APIRouter(
    prefix="/tags",
    tags=["Tags"],
    responses={code: {"model": HttpErrorResponse} for code in (403, 404, 409)},
)
Identity = Annotated[int, Path(gt=0, le=9223372036854775807)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("", response_model=TagPage)
def list_tags(
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    is_active: bool | None = None,
    offset: Offset = 0,
    limit: Limit = 25,
) -> TagPage:
    # Search the shared vocabulary, including optional inactive definitions.
    return service.list_tags(db, current_user, search, is_active, offset, limit)


@router.get("/overview", response_model=TagOverviewPage)
def overview(
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    sort: TagOverviewSort = "name",
    offset: Offset = 0,
    limit: Limit = 20,
) -> TagOverviewPage:
    # Only administrators browse inactive definitions, with counts for readable non-archived Data Assets.
    require_enabled_user(current_user)
    return repository.tag_overview(
        db,
        select(Tag),
        select(Asset.id).where(Asset.status != "archived"),
        search,
        sort,
        offset,
        limit,
        include_inactive=policy.can_manage_tags(current_user),
    )


@router.post("", response_model=TagResponse, status_code=201)
def create_tag(data: TagCreate, db: DatabaseSession, current_user: CurrentUser) -> Tag:
    # Central definition writes always require tags.manage inside the service.
    return service.create_tag(db, current_user, data)


@router.get("/entities/{entity_type}/{entity_id}", response_model=TagPage)
def entity_tags(
    entity_type: TagEntityType,
    entity_id: Identity,
    db: DatabaseSession,
    current_user: CurrentUser,
    offset: Offset = 0,
    limit: Limit = 25,
) -> TagPage:
    # Scope reads to one accessible catalogue identity.
    return assignment_service.entity_tags(
        db, current_user, entity_type, entity_id, offset, limit
    )


@router.post(
    "/entities/{entity_type}/{entity_id}",
    response_model=TagAssignmentResponse,
    status_code=201,
)
def assign_tag(
    entity_type: TagEntityType,
    entity_id: Identity,
    data: TagAssignmentCreate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> TagAssignment:
    # Assignment accepts an existing Tag ID and never creates a global definition.
    return assignment_service.assign_tag(
        db, current_user, entity_type, entity_id, data.tag_id
    )


@router.delete("/entities/{entity_type}/{entity_id}/{tag_id}", status_code=204)
def remove_tag(
    entity_type: TagEntityType,
    entity_id: Identity,
    tag_id: Identity,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> Response:
    # Removal delegates to the same underlying entity authorization as assignment.
    assignment_service.remove_tag(db, current_user, entity_type, entity_id, tag_id)
    return Response(status_code=204)


@router.get(
    "/entities/{entity_type}/{entity_id}/permissions", response_model=TagPermissions
)
def tag_permissions(
    entity_type: TagEntityType,
    entity_id: Identity,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> TagPermissions:
    # The browser receives the same resource-specific policy decision as assignment writes.
    return assignment_permissions(db, current_user, entity_type, entity_id)


@router.patch("/entities/{entity_type}/{entity_id}", response_model=TagPage)
def update_entity_tags(
    entity_type: TagEntityType,
    entity_id: Identity,
    data: TagAssignmentsUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> TagPage:
    # Save the complete reviewed selection together, preserving all assignments on failure.
    return assignment_service.update_assignments(
        db, current_user, entity_type, entity_id, data
    )


@router.get("/{tag_id}/results", response_model=SearchResponse)
def tagged_results(
    tag_id: Identity,
    db: DatabaseSession,
    current_user: CurrentUser,
    entity_type: TagEntityType | None = None,
    content_types: Annotated[list[TagEntityType] | None, Query()] = None,
    domain_ids: Annotated[list[int] | None, Query()] = None,
    source_system_ids: Annotated[list[int] | None, Query()] = None,
    owner_ids: Annotated[list[int] | None, Query()] = None,
    statuses: Annotated[list[str] | None, Query()] = None,
    offset: Offset = 0,
    limit: Limit = 20,
) -> SearchResponse:
    # Validate the global definition, then reuse authorized search before totals and pagination.
    return search_marketplace(
        db,
        current_user,
        "",
        tag_id=tag_id,
        entity_type=entity_type.value if entity_type else None,
        content_types=[kind.value for kind in content_types] if content_types else None,
        domain_ids=domain_ids,
        source_system_ids=source_system_ids,
        owner_ids=owner_ids,
        statuses=statuses,
        offset=offset,
        limit=limit,
    )


@router.get("/{tag_id}/assignments", response_model=AssignmentPage)
def assigned_entities(
    tag_id: Identity,
    db: DatabaseSession,
    current_user: CurrentUser,
    offset: Offset = 0,
    limit: Limit = 25,
) -> AssignmentPage:
    # Counts and page contents are filtered by catalogue read authority in SQL.
    return assignment_service.assigned_entities(db, current_user, tag_id, offset, limit)


@router.get("/{tag_id}", response_model=TagResponse)
def get_tag(tag_id: Identity, db: DatabaseSession, current_user: CurrentUser) -> Tag:
    # Shared definitions carry no private entity information.
    return service.get_tag(db, current_user, tag_id)


@router.patch("/{tag_id}", response_model=TagResponse)
def update_tag(
    tag_id: Identity, data: TagPatch, db: DatabaseSession, current_user: CurrentUser
) -> Tag:
    # Renaming or deactivation changes the global definition under its lock.
    return service.update_tag(db, current_user, tag_id, data)


@router.delete("/{tag_id}", status_code=204)
def delete_tag(
    tag_id: Identity, db: DatabaseSession, current_user: CurrentUser
) -> Response:
    # Tag and assignment removals share the existing audited transaction.
    service.delete_tag(db, current_user, tag_id)
    return Response(status_code=204)
