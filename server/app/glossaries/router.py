from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Response,
    status,
)
from pydantic import Field

from app.business_terms.schemas import BusinessTermKind
from app.core.dependencies import (
    DatabaseSession,
    get_current_user,
)
from app.glossaries import service
from app.glossaries.model import Glossary
from app.glossaries.schemas import (
    GlossaryAncestorsResponse,
    GlossaryResponse,
    GlossaryTermPageResponse,
    GlossaryWrite,
    RelationshipTargetGlossaryResponse,
)
from app.tags.filtering import TagFilters
from app.users.model import User

router = APIRouter()


@router.get(
    "/glossaries/relationship-targets",
    response_model=list[RelationshipTargetGlossaryResponse],
    summary="Search eligible relationship target Glossaries",
    description=(
        "Return visible external Glossaries that accept incoming relationships "
        "when the source Glossary permits outgoing relationships. Counts include "
        "all non-archived Business Terms."
    ),
)
def list_relationship_target_glossaries(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    source_glossary_id: Annotated[int, Query(gt=0)],
    exclude_ids: Annotated[
        list[Annotated[int, Field(gt=0)]],
        Query(
            default_factory=list,
            description="Glossary IDs to omit, including already-selected Glossaries.",
        ),
    ],
    q: Annotated[str | None, Query(max_length=255)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> list[RelationshipTargetGlossaryResponse]:
    return service.list_relationship_target_glossaries(
        db, source_glossary_id, current_user, q, offset, limit, exclude_ids
    )


@router.post(
    "/glossaries", response_model=GlossaryResponse, status_code=status.HTTP_201_CREATED
)
def create_glossary(
    data: GlossaryWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Glossary:
    return service.create_glossary(data, db, current_user)


@router.get("/glossaries", response_model=list[GlossaryResponse])
def list_glossaries(
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    tag_filter: TagFilters,
    domain_id: Annotated[int | None, Query(gt=0)] = None,
    parent_id: Annotated[int | None, Query(gt=0)] = None,
    roots_only: bool = False,
    scope: Literal["terms", "collections", "collection_management"] | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[Glossary]:
    return service.list_glossaries(
        db,
        current_user,
        domain_id,
        parent_id,
        roots_only,
        offset,
        limit,
        tag_filter=tag_filter,
        scope=scope,
    )


@router.get("/glossaries/{glossary_id}", response_model=GlossaryResponse)
def read_glossary(
    glossary_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Glossary:
    return service.read_glossary(glossary_id, db, current_user)


@router.get("/glossaries/{glossary_id}/children", response_model=list[GlossaryResponse])
def list_glossary_children(
    glossary_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> list[Glossary]:
    return service.list_glossary_children(glossary_id, db, current_user, offset, limit)


@router.get(
    "/glossaries/{glossary_id}/ancestors", response_model=GlossaryAncestorsResponse
)
def list_glossary_ancestors(
    glossary_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> GlossaryAncestorsResponse:
    return service.list_glossary_ancestors(glossary_id, db, current_user)


@router.get("/glossaries/{glossary_id}/terms", response_model=GlossaryTermPageResponse)
def list_glossary_terms(
    glossary_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    kinds: Annotated[list[BusinessTermKind] | None, Query()] = None,
    owner_id: Annotated[int | None, Query(gt=0)] = None,
    status: Literal["draft", "published"] | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 25,
) -> GlossaryTermPageResponse:
    return service.list_glossary_terms(
        glossary_id, db, current_user, owner_id, status, offset, limit, kinds
    )


@router.put("/glossaries/{glossary_id}", response_model=GlossaryResponse)
def update_glossary(
    glossary_id: int,
    data: GlossaryWrite,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Glossary:
    return service.update_glossary(glossary_id, data, db, current_user)


@router.delete("/glossaries/{glossary_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_glossary(
    glossary_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
) -> Response:
    service.delete_glossary(glossary_id, db, current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
