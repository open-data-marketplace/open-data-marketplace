"""Authenticated browser discussion endpoints; revisions stay internal."""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.business_terms.service import parse_if_match
from app.comments import repository, service
from app.comments.schemas import (
    CommentCount,
    CommentCreate,
    CommentDeletion,
    CommentEntityType,
    CommentPage,
    CommentPatch,
    CommentResponse,
)
from app.core.dependencies import CurrentUser, DatabaseSession, IfMatch
from app.core.http_errors import HttpErrorResponse

router = APIRouter(
    prefix="/comments",
    tags=["Comments"],
    responses={code: {"model": HttpErrorResponse} for code in (403, 404, 409, 428)},
)
Identity = Annotated[int, Path(gt=0, le=9223372036854775807)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("/entities/{entity_type}/{entity_id}", response_model=CommentPage)
def list_comments(
    entity_type: CommentEntityType,
    entity_id: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    offset: Offset = 0,
    limit: Limit = 10,
) -> CommentPage:
    # Initial pages include roots only; replies are fetched explicitly on demand.
    return service.list_comments(db, actor, entity_type, entity_id, None, offset, limit)


@router.get("/entities/{entity_type}/{entity_id}/count", response_model=CommentCount)
def count_comments(
    entity_type: CommentEntityType,
    entity_id: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
) -> CommentCount:
    # Count only after visibility is established, including private Business Terms.
    service.target(db, actor, entity_type, entity_id)
    return CommentCount(count=repository.count_comments(db, entity_type, entity_id))


@router.post(
    "/entities/{entity_type}/{entity_id}",
    response_model=CommentResponse,
    status_code=201,
)
def create_comment(
    entity_type: CommentEntityType,
    entity_id: Identity,
    data: CommentCreate,
    db: DatabaseSession,
    actor: CurrentUser,
) -> CommentResponse:
    # Authors always come from the checked session, never from request data.
    return service.create_comment(db, actor, entity_type, entity_id, data)


@router.get("/{identity}/replies", response_model=CommentPage)
def replies(
    identity: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    offset: Offset = 0,
    limit: Limit = 10,
) -> CommentPage:
    # Tombstones retain their readable child pages while rejecting new replies.
    comment, _entity = service.checked_comment(db, actor, identity)
    return service.list_comments(
        db, actor, comment.entity_type, comment.entity_id, comment.id, offset, limit
    )


@router.get("/{identity}", response_model=CommentResponse)
def read_comment(
    identity: Identity, db: DatabaseSession, actor: CurrentUser
) -> CommentResponse:
    # Refresh a single saved version after a conflicting edit without reloading the discussion tree.
    return service.read_comment(db, actor, identity)


@router.patch("/{identity}", response_model=CommentResponse)
def update_comment(
    identity: Identity,
    data: CommentPatch,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    if_match: IfMatch = None,
) -> CommentResponse:
    # Require the row version reviewed by the author.
    comment = service.update_comment(
        db, actor, identity, data.body, parse_if_match(if_match)
    )
    response.headers["ETag"] = f'"{comment.row_version}"'
    return comment


@router.delete("/{identity}", response_model=CommentResponse)
def delete_comment(
    identity: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    data: CommentDeletion | None = None,
    if_match: IfMatch = None,
) -> CommentResponse:
    # Return the committed placeholder so expanded replies remain in their existing position.
    return service.delete_comment(
        db, actor, identity, data.reason if data else None, parse_if_match(if_match)
    )
