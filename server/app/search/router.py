import logging
from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from app.core.dependencies import CurrentUser, DatabaseSession
from app.search import service
from app.search.schemas import SearchEntityType, SearchResponse, SearchResultItem

router = APIRouter()
logger = logging.getLogger(__name__)
SEARCH_STREAM = "application/x-ndjson"


@router.get(
    "/search",
    response_model=SearchResponse,
    responses={
        200: {
            "content": {
                SEARCH_STREAM: {
                    "schema": {"type": "string"},
                    "example": '{"query":"customer","results":[]}\n',
                }
            },
            "description": "JSON search response, or a newline-delimited Asset result page followed by exact counts and facets.",
        }
    },
)
def search_marketplace(
    request: Request,
    db: DatabaseSession,
    current_user: CurrentUser,
    q: Annotated[str, Query(min_length=1, max_length=255)],
    entity_type: Annotated[SearchEntityType | None, Query()] = None,
    content_types: Annotated[list[SearchEntityType] | None, Query()] = None,
    domain_ids: Annotated[
        list[int] | None, Query(description="Governance Data Domain IDs.")
    ] = None,
    application_domain_ids: Annotated[
        list[int] | None,
        Query(
            description="Explicit Logical Model or Asset Source Application Domain IDs."
        ),
    ] = None,
    source_system_ids: Annotated[list[int] | None, Query()] = None,
    statuses: Annotated[list[str] | None, Query()] = None,
    owner_ids: Annotated[list[int] | None, Query()] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> SearchResponse | StreamingResponse:
    def search(part: service.SearchPart | None = None) -> SearchResponse:
        # Each stage receives the same authenticated account and filter values.
        return service.search_marketplace(
            db,
            current_user,
            q,
            entity_type=entity_type,
            content_types=content_types,
            domain_ids=domain_ids,
            application_domain_ids=application_domain_ids,
            source_system_ids=source_system_ids,
            statuses=statuses,
            owner_ids=owner_ids,
            offset=offset,
            limit=limit,
            part=part,
        )

    if entity_type != "data_asset" or request.headers.get("accept") != SEARCH_STREAM:
        return search()

    # A failed first page still uses the normal HTTP error response and status.
    page = search("results")

    def frames() -> Iterator[str]:
        # Sending rows first gives readers a usable page while PostgreSQL calculates refinements.
        yield page.model_dump_json(include={"query", "results"}) + "\n"
        try:
            summary = search("summary")
        except SQLAlchemyError as error:
            # The response has started; report the summary failure without discarding the page.
            logger.warning("search.summary_failed error_type=%s", type(error).__name__)
            yield '{"detail":"Search counts and filters could not be loaded."}\n'
            return
        yield summary.model_dump_json(include={"total", "counts", "facets"}) + "\n"

    return StreamingResponse(
        frames(),
        media_type=SEARCH_STREAM,
        headers={
            "Cache-Control": "no-store",
            "Vary": "Accept",
            "X-Accel-Buffering": "no",
        },
    )


@router.get(
    "/search/suggestions",
    response_model=list[SearchResultItem],
    response_model_exclude_none=True,
)
def search_suggestions(
    db: DatabaseSession,
    current_user: CurrentUser,
    q: Annotated[str, Query(min_length=2, max_length=255)],
    entity_type: Annotated[SearchEntityType | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=4)] = 4,
    domain_ids: Annotated[list[int] | None, Query()] = None,
    application_domain_ids: Annotated[list[int] | None, Query()] = None,
):
    # Small typeahead reads retain the same authenticated catalogue authority as full search.
    return service.search_suggestions(
        db,
        current_user,
        q,
        entity_type=entity_type,
        limit=limit,
        domain_ids=domain_ids,
        application_domain_ids=application_domain_ids,
    )
