from typing import Annotated

from fastapi import APIRouter, HTTPException, Query

from app.core.http_errors import RequestValidationResponse
from app.semantic_index.model import SemanticEntityType

from .errors import Code, RetrievalError
from .factory import IndependentContextDependency, RetrievalServiceDependency
from .schemas import (
    RelatedEntitiesRequest,
    RelatedEntitiesResponse,
    RetrievalErrorResponse,
    RetrievalRequest,
    RetrievalResponse,
)

router = APIRouter(
    tags=["Semantic discovery"],
    responses={
        404: {
            "model": RetrievalErrorResponse,
            "description": "retrieval_authorization: missing and inaccessible entities or scopes are intentionally indistinguishable.",
        },
        422: {
            "model": RequestValidationResponse | RetrievalErrorResponse,
            "description": "Request validation issues, or retrieval_input for semantically invalid retrieval input.",
            "content": {
                "application/json": {
                    "examples": {
                        "request_validation": {
                            "value": {
                                "detail": [
                                    {
                                        "loc": ["body", "query"],
                                        "msg": "Field required",
                                        "type": "missing",
                                    }
                                ]
                            }
                        },
                        "retrieval_input": {
                            "value": {"detail": {"code": Code.INPUT.value}}
                        },
                    }
                }
            },
        },
        503: {
            "model": RetrievalErrorResponse,
            "description": "Retrieval is unavailable. Public codes: "
            + ", ".join(
                code.value
                for code in Code
                if code not in {Code.INPUT, Code.AUTHORIZATION, Code.TIMEOUT}
            )
            + ". Internal causes are not returned.",
        },
        504: {
            "model": RetrievalErrorResponse,
            "description": "retrieval_timeout: the bounded retrieval deadline expired.",
        },
    },
)


def http_error(error: RetrievalError) -> HTTPException:
    status = {Code.INPUT: 422, Code.AUTHORIZATION: 404, Code.TIMEOUT: 504}.get(
        error.code, 503
    )
    return HTTPException(status_code=status, detail={"code": error.code.value})


@router.post(
    "/semantic-search",
    response_model=RetrievalResponse,
    summary="Discover current Marketplace entities using bounded hybrid retrieval",
)
async def search(
    request: RetrievalRequest,
    service: RetrievalServiceDependency,
    context: IndependentContextDependency,
) -> RetrievalResponse:
    try:
        return await service.search(request, context)
    except RetrievalError as error:
        raise http_error(error) from error


@router.get(
    "/entities/{entity_type}/{entity_id}/related",
    response_model=RelatedEntitiesResponse,
    summary="Read authorized curated depth-one Marketplace relationships",
)
async def related(
    entity_type: SemanticEntityType,
    entity_id: int,
    service: RetrievalServiceDependency,
    context: IndependentContextDependency,
    target_entity_types: Annotated[
        list[SemanticEntityType] | None, Query(max_length=3)
    ] = None,
    relationship_types: Annotated[list[str] | None, Query(max_length=10)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> RelatedEntitiesResponse:
    if entity_id <= 0 or entity_id > 2**31 - 1:
        raise HTTPException(status_code=422, detail={"code": Code.INPUT.value})
    try:
        return await service.find_related(
            RelatedEntitiesRequest(
                entity_type=entity_type,
                entity_id=entity_id,
                limit=limit,
                target_entity_types=tuple(target_entity_types)
                if target_entity_types is not None
                else None,
                relationship_types=tuple(relationship_types)
                if relationship_types is not None
                else None,
            ),
            context,
        )
    except RetrievalError as error:
        raise http_error(error) from error
