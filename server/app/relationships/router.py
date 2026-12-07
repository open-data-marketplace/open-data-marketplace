from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Query,
    Response,
    status,
)

import app.business_terms.service as business_term_service
import app.relationships.graph.service as relationship_graph_service
import app.relationships.service as relationship_service
import app.relationships.type_service as relationship_type_service
from app.core.dependencies import (
    CurrentUser,
    DatabaseSession,
    IfMatch,
)
from app.relationships.graph.schemas import GlossaryGraphResponse, TermGraphResponse
from app.relationships.models.relationship_type import RelationshipType
from app.relationships.schemas import (
    RelationshipCreate,
    RelationshipPageResponse,
    RelationshipResponse,
    RelationshipTypeCreate,
    RelationshipTypeResponse,
    RelationshipTypeUpdate,
    RelationshipUpdate,
    StarterRelationshipRequest,
    StarterRelationshipResponse,
)

router = APIRouter()


def _relationship_etag(
    relationship: RelationshipResponse, response: Response
) -> RelationshipResponse:
    response.headers["ETag"] = f'"{relationship.row_version}"'
    return relationship


def _type_etag(
    relationship_type: RelationshipType, response: Response
) -> RelationshipType:
    response.headers["ETag"] = relationship_type_service.etag_for(relationship_type)
    return relationship_type


@router.get(
    "/glossaries/{glossary_id}/relationship-types",
    response_model=list[RelationshipTypeResponse],
)
def list_relationship_types(
    glossary_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    include_retired: bool = False,
) -> list[RelationshipType]:
    return relationship_type_service.list_types(
        db, glossary_id, current_user, include_retired
    )


@router.post(
    "/glossaries/{glossary_id}/relationship-types",
    response_model=RelationshipTypeResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_relationship_type(
    glossary_id: int,
    data: RelationshipTypeCreate,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> RelationshipType:
    created = relationship_type_service.create_type(db, glossary_id, data, current_user)
    return _type_etag(created, response)


@router.get(
    "/glossaries/{glossary_id}/relationship-types/starter-kit",
    response_model=list[RelationshipTypeCreate],
)
def read_starter_relationship_definitions(
    glossary_id: int, db: DatabaseSession, current_user: CurrentUser
) -> tuple[RelationshipTypeCreate, ...]:
    return relationship_type_service.starter_definitions(db, glossary_id, current_user)


@router.post(
    "/glossaries/{glossary_id}/relationship-types/starter-kit",
    response_model=StarterRelationshipResponse,
)
def add_starter_relationship_types(
    glossary_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    data: StarterRelationshipRequest | None = None,
) -> StarterRelationshipResponse:
    return relationship_type_service.add_starter_types(db, glossary_id, current_user)


@router.get(
    "/glossaries/{glossary_id}/relationship-types/{type_id}",
    response_model=RelationshipTypeResponse,
)
def read_relationship_type(
    glossary_id: int,
    type_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> RelationshipType:
    found = relationship_type_service.get_type(db, glossary_id, type_id, current_user)
    return _type_etag(found, response)


@router.put(
    "/glossaries/{glossary_id}/relationship-types/{type_id}",
    response_model=RelationshipTypeResponse,
)
def update_relationship_type(
    glossary_id: int,
    type_id: int,
    data: RelationshipTypeUpdate,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
    if_match: IfMatch = None,
) -> RelationshipType:
    updated = relationship_type_service.update_type(
        db,
        glossary_id,
        type_id,
        data,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return _type_etag(updated, response)


@router.post(
    "/glossaries/{glossary_id}/relationship-types/{type_id}/retire",
    response_model=RelationshipTypeResponse,
)
def retire_relationship_type(
    glossary_id: int,
    type_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
    if_match: IfMatch = None,
) -> RelationshipType:
    changed = relationship_type_service.set_retired(
        db,
        glossary_id,
        type_id,
        True,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return _type_etag(changed, response)


@router.post(
    "/glossaries/{glossary_id}/relationship-types/{type_id}/restore",
    response_model=RelationshipTypeResponse,
)
def restore_relationship_type(
    glossary_id: int,
    type_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
    if_match: IfMatch = None,
) -> RelationshipType:
    changed = relationship_type_service.set_retired(
        db,
        glossary_id,
        type_id,
        False,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return _type_etag(changed, response)


@router.get(
    "/business-terms/{term_id}/graph",
    response_model=TermGraphResponse,
)
def get_term_graph(
    term_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    depth: Annotated[int, Query(ge=1, le=relationship_graph_service.MAX_DEPTH)] = 3,
    direction: Literal["outgoing", "incoming", "both"] = "both",
    relationship_type_ids: Annotated[
        list[int],
        Query(max_length=relationship_graph_service.MAX_TYPE_FILTERS),
    ] = [],  # noqa: B006
    node_limit: Annotated[
        int,
        Query(
            ge=relationship_graph_service.MIN_NODE_LIMIT,
            le=relationship_graph_service.MAX_NODE_LIMIT,
        ),
    ] = relationship_graph_service.DEFAULT_NODE_LIMIT,
    edge_limit: Annotated[
        int, Query(ge=1, le=relationship_graph_service.MAX_EDGE_LIMIT)
    ] = relationship_graph_service.DEFAULT_EDGE_LIMIT,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> TermGraphResponse:
    return relationship_graph_service.get_graph(
        db,
        term_id,
        current_user,
        depth=depth,
        direction=direction,
        relationship_type_ids=relationship_type_ids,
        node_limit=node_limit,
        edge_limit=edge_limit,
        cursor=cursor,
    )


@router.get("/glossaries/{glossary_id}/graph", response_model=GlossaryGraphResponse)
def get_glossary_graph(
    glossary_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    page_size: Annotated[int, Query(ge=1, le=500)] = 200,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> GlossaryGraphResponse:
    return relationship_graph_service.get_glossary_graph(
        db, glossary_id, current_user, page_size=page_size, cursor=cursor
    )


@router.get(
    "/business-terms/{term_id}/relationships",
    response_model=list[RelationshipResponse],
)
def list_term_relationships(
    term_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    direction: Literal["outgoing", "incoming", "both"] = "both",
    include_retired: bool = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> list[RelationshipResponse]:
    return relationship_service.list_relationships(
        db, term_id, direction, current_user, include_retired, offset, limit
    )


@router.post(
    "/business-terms/{term_id}/relationships",
    response_model=RelationshipResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_term_relationship(
    term_id: int,
    data: RelationshipCreate,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> RelationshipResponse:
    created = relationship_service.create_relationship(db, term_id, data, current_user)
    return _relationship_etag(created, response)


@router.get(
    "/glossaries/{glossary_id}/relationships",
    response_model=RelationshipPageResponse,
)
def list_glossary_relationships(
    glossary_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    direction: Literal["outgoing", "incoming", "both"] = "both",
    state: Literal["draft", "published", "retired"] | None = None,
    relationship_type_id: Annotated[int | None, Query(gt=0)] = None,
    subject: Annotated[str | None, Query(max_length=255)] = None,
    target: Annotated[str | None, Query(max_length=255)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> RelationshipPageResponse:
    return relationship_service.list_glossary_relationships(
        db,
        glossary_id,
        current_user,
        direction=direction,
        state=state,
        type_id=relationship_type_id,
        subject_query=subject,
        object_query=target,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/business-terms/{term_id}/relationships/{relationship_id}",
    response_model=RelationshipResponse,
)
def read_term_relationship(
    term_id: int,
    relationship_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> RelationshipResponse:
    found = relationship_service.get_relationship(
        db, term_id, relationship_id, current_user
    )
    return _relationship_etag(found, response)


@router.put(
    "/business-terms/{term_id}/relationships/{relationship_id}",
    response_model=RelationshipResponse,
)
def update_term_relationship(
    term_id: int,
    relationship_id: int,
    data: RelationshipUpdate,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
    if_match: IfMatch = None,
) -> RelationshipResponse:
    updated = relationship_service.update_relationship(
        db,
        term_id,
        relationship_id,
        data,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return _relationship_etag(updated, response)


@router.delete(
    "/business-terms/{term_id}/relationships/{relationship_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_term_relationship_draft(
    term_id: int,
    relationship_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    if_match: IfMatch = None,
) -> Response:
    relationship_service.delete_draft(
        db,
        term_id,
        relationship_id,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/business-terms/{term_id}/relationships/{relationship_id}/retire",
    response_model=RelationshipResponse,
)
def retire_term_relationship(
    term_id: int,
    relationship_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
    if_match: IfMatch = None,
) -> RelationshipResponse:
    changed = relationship_service.set_pending_retirement(
        db,
        term_id,
        relationship_id,
        True,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return _relationship_etag(changed, response)


@router.post(
    "/business-terms/{term_id}/relationships/{relationship_id}/restore",
    response_model=RelationshipResponse,
)
def cancel_term_relationship_retirement(
    term_id: int,
    relationship_id: int,
    response: Response,
    db: DatabaseSession,
    current_user: CurrentUser,
    if_match: IfMatch = None,
) -> RelationshipResponse:
    changed = relationship_service.set_pending_retirement(
        db,
        term_id,
        relationship_id,
        False,
        current_user,
        business_term_service.parse_if_match(if_match),
    )
    return _relationship_etag(changed, response)


@router.get(
    "/business-terms/{term_id}/revisions/{revision_id}/relationships",
    response_model=list[RelationshipResponse],
)
def list_revision_relationships(
    term_id: int,
    revision_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> list[RelationshipResponse]:
    return relationship_service.revision_relationships(
        db, term_id, revision_id, current_user
    )
