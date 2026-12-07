"""Anonymous GET-only Markdown documents and conditional HTTP responses."""

from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.authorization.experience_access import (
    disabled_experience_groups,
    enabled_catalogue_kind,
)
from app.core.database.session import SessionLocal
from app.core.dependencies import (
    SESSION_COOKIE,
    CatalogueReader,
    DatabaseSession,
    get_catalogue_reader,
    get_optional_user,
)
from app.mcp.config import settings
from app.users.model import User

from . import service
from .registry import BY_API, BY_SLUG, Category
from .renderer import URLs, entity_api_path, prefers_markdown

router = APIRouter(
    tags=["Markdown publishing"], dependencies=[Depends(get_catalogue_reader)]
)
Page = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=100)]


def response(request: Request, body: str, *, plain: bool = False) -> Response:
    # Live regeneration makes relationship/tag changes invalidate the content fingerprint.
    etag = '"' + sha256(body.encode()).hexdigest() + '"'
    headers = {
        "ETag": etag,
        "Cache-Control": "no-store",
        "Vary": "Accept",
        "X-Content-Type-Options": "nosniff",
    }
    candidates = [
        item.strip().removeprefix("W/")
        for item in request.headers.get("if-none-match", "").split(",")
    ]
    if etag in candidates or "*" in candidates:
        return Response(status_code=304, headers=headers)
    return Response(
        body, media_type="text/plain" if plain else "text/markdown", headers=headers
    )


def public_urls() -> URLs:
    # Use path-only canonicals until an operator configures a trusted public origin.
    try:
        return URLs(settings.marketplace_base_url or None)
    except ValueError:
        raise HTTPException(
            503, "Configure MARKETPLACE_BASE_URL for Markdown canonical URLs"
        ) from None


@router.get("/llms.txt", response_class=Response)
def llms(request: Request, actor: CatalogueReader) -> Response:
    # Lightweight discovery does not require authentication or a database read.
    return response(request, service.llms(actor), plain=True)


@router.get("/markdown/index.md", response_class=Response)
def overview(request: Request, db: DatabaseSession, actor: CatalogueReader) -> Response:
    # Counts use the public projections shared by category navigation.
    return response(request, service.overview(db, actor))


def require_category(
    category: str, actor: User | None, db: DatabaseSession
) -> Category:
    # Gate private metadata before querying any record or producing a count.
    entry = BY_SLUG.get(category)
    if entry is None:
        raise HTTPException(404, "Metadata category not found")
    if (actor is None or actor.role == "guest") and not enabled_catalogue_kind(
        entry.kind, disabled_experience_groups(db)
    ):
        raise HTTPException(404, "Metadata category not found")
    if entry.signed_in and actor is None:
        raise HTTPException(401, "Not authenticated")
    return entry


@router.get("/markdown/{category}/index.md", response_class=Response)
def index(
    request: Request,
    category: str,
    db: DatabaseSession,
    actor: CatalogueReader,
    page: Page = 1,
    page_size: PageSize = 50,
) -> Response:
    # Only registered categories can select catalogue records.
    entry = require_category(category, actor, db)
    return response(request, service.index(db, entry, page, page_size, actor))


@router.get(
    "/markdown/{category}/{identity}/relationships/{key}.md", response_class=Response
)
def relationships(
    request: Request,
    category: str,
    identity: int,
    key: str,
    db: DatabaseSession,
    actor: CatalogueReader,
    page: Page = 1,
    page_size: PageSize = 50,
) -> Response:
    # Large graph neighborhoods have independently paginated continuation documents.
    entry = require_category(category, actor, db)
    return response(
        request,
        service.relationship_document(db, entry, identity, key, page, page_size, actor),
    )


@router.get("/markdown/{category}/{identity}.md", response_class=Response)
def detail(
    request: Request,
    category: str,
    identity: int,
    db: DatabaseSession,
    actor: CatalogueReader,
) -> Response:
    # Hidden and nonexistent records use the same public projection and 404 behavior.
    entry = require_category(category, actor, db)
    return response(request, service.detail(db, entry, identity, public_urls(), actor))


class MarkdownNegotiationMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        # Default JSON behavior retains the existing authentication and response schemas.
        match = entity_api_path(request.url.path)
        category = BY_API.get(match[0]) if match else None
        if (
            request.method == "GET"
            and category
            and match
            and prefers_markdown(request.headers.get("accept", ""))
        ):

            def render() -> Response:
                # Own a read-only session in the worker thread; never commit publication requests.
                with SessionLocal() as db:
                    try:
                        user = get_optional_user(
                            db,
                            request.cookies.get(SESSION_COOKIE),
                            request.headers.get("authorization"),
                        )
                        get_catalogue_reader(user)
                        require_category(category.slug, user, db)
                        body = service.detail(
                            db, category, match[1], public_urls(), user
                        )
                    except HTTPException as error:
                        return Response(
                            status_code=error.status_code,
                            content=error.detail,
                            media_type="text/plain",
                            headers={"Vary": "Accept", "Cache-Control": "no-store"},
                        )
                    return response(request, body)

            return await run_in_threadpool(render)
        result = await call_next(request)
        if request.method == "GET" and category:
            result.headers.add_vary_header("Accept")
        return result
