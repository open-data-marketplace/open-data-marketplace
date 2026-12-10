"""Application catalogue reads, authoring and publication share exact-domain scope."""

from typing import Annotated

from fastapi import APIRouter, Header, Path, Query, Response

from app.business_terms.schemas import PublishRequest
from app.core.dependencies import DatabaseSession
from app.external_applications import catalog_service as service
from app.external_applications import catalog_write_service as writes
from app.external_applications.authentication import CurrentApplicationPrincipal
from app.external_applications.catalog_schemas import (
    ApplicationBusinessTerm,
    ApplicationBusinessTermPage,
    ApplicationDomainResponsibilityPage,
    ApplicationDraftTermCreate,
    ApplicationDraftTermRead,
    ApplicationGlossary,
    ApplicationGlossaryCreate,
    ApplicationGlossaryEdit,
    ApplicationGlossaryPage,
    ApplicationPublishedTermWorkspace,
    ApplicationResponsibilityFilters,
    ApplicationSearch,
    ApplicationTermEdit,
    ApplicationTermFilters,
    ApplicationTermWorkspace,
)

router = APIRouter(prefix="/application", tags=["Application catalogue discovery"])

# Authoring references expose both concurrency requirements and the returned state token.
TERM_READ_RESPONSES: dict[int | str, dict[str, object]] = {
    200: {
        "headers": {
            "ETag": {
                "description": "Quoted current Term row version",
                "schema": {"type": "string"},
            }
        }
    },
    401: {"description": "Invalid or inactive application credential"},
    403: {"description": "Required current application permission is missing"},
    404: {
        "description": "Term is missing or outside supported public exact-domain scope"
    },
    409: {"description": "Term is archived or has unsupported draft content"},
}
TERM_WRITE_RESPONSES: dict[int | str, dict[str, object]] = {
    **TERM_READ_RESPONSES,
    400: {"description": "Malformed If-Match header"},
    403: {"description": "Permission is missing or Term contributions are paused"},
    409: {
        "description": "Wrong current revision, pending link proposals, or persistence conflict"
    },
    412: {"description": "Term changed since the supplied ETag"},
    428: {"description": "If-Match with the current Term ETag is required"},
}
# Document the mandatory header explicitly while allowing the service to return 428, rather than FastAPI's 422.
TERM_WRITE_OPENAPI = {
    "parameters": [
        {
            "name": "If-Match",
            "in": "header",
            "required": True,
            "schema": {"type": "string"},
            "description": "Current Term ETag; missing returns 428 and stale returns 412",
        }
    ],
}


@router.get("/glossaries", response_model=ApplicationGlossaryPage)
def list_glossaries(
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationSearch, Query()],
):
    # Public Glossaries are read only inside the application's exact Data Domain.
    response.headers["Cache-Control"] = "no-store"
    return service.list_glossaries(db, actor, filters)


@router.get("/glossaries/{glossary_id}", response_model=ApplicationGlossary)
def read_glossary(
    glossary_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # A guessed ID cannot disclose another domain or a private Glossary.
    response.headers["Cache-Control"] = "no-store"
    return service.read_glossary(glossary_id, db, actor)


@router.get("/business-terms", response_model=ApplicationBusinessTermPage)
def list_terms(
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationTermFilters, Query()],
):
    # Working drafts and archived Terms stay outside published application discovery.
    response.headers["Cache-Control"] = "no-store"
    return service.list_terms(db, actor, filters)


@router.get("/business-terms/{term_id}", response_model=ApplicationBusinessTerm)
def read_term(
    term_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Detail shares the list's canonical published projection.
    response.headers["Cache-Control"] = "no-store"
    return service.read_term(term_id, db, actor)


@router.get(
    "/domain/responsibilities", response_model=ApplicationDomainResponsibilityPage
)
def list_responsibilities(
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationResponsibilityFilters, Query()],
):
    # The roster returns User identities and roles without email, account flags or management rights.
    response.headers["Cache-Control"] = "no-store"
    return service.list_responsibilities(db, actor, filters)


@router.post("/glossaries", response_model=ApplicationGlossary, status_code=201)
def create_glossary(
    data: ApplicationGlossaryCreate,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationGlossary:
    # Explicit human ownership accompanies a new public Glossary in the token's domain.
    response.headers["Cache-Control"] = "no-store"
    return writes.create_glossary(data, db, actor)


@router.put("/glossaries/{glossary_id}", response_model=ApplicationGlossary)
def edit_glossary(
    glossary_id: Annotated[int, Path(gt=0)],
    data: ApplicationGlossaryEdit,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationGlossary:
    # Replace the name/description projection without transferring ownership or changing privacy.
    response.headers["Cache-Control"] = "no-store"
    return writes.edit_glossary(glossary_id, data, db, actor)


@router.post(
    "/business-terms", response_model=ApplicationDraftTermRead, status_code=201
)
def create_draft_term(
    data: ApplicationDraftTermCreate,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationDraftTermRead:
    # The creation receipt returns the draft identity; normal discovery remains published-only.
    response.headers["Cache-Control"] = "no-store"
    return writes.create_draft_term(data, db, actor)


@router.get(
    "/business-terms/{term_id}/working",
    response_model=ApplicationTermWorkspace,
    responses=TERM_READ_RESPONSES,
)
def read_term_workspace(
    term_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationTermWorkspace:
    # Authoring readers obtain a draft or published baseline with the ETag required for subsequent writes.
    result = writes.read_term_workspace(term_id, db, actor)
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{result.row_version}"'
    return result


@router.put(
    "/business-terms/{term_id}/working",
    response_model=ApplicationTermWorkspace,
    responses=TERM_WRITE_RESPONSES,
    openapi_extra=TERM_WRITE_OPENAPI,
)
def edit_term_content(
    term_id: Annotated[int, Path(gt=0)],
    data: ApplicationTermEdit,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    if_match: Annotated[
        str | None,
        Header(include_in_schema=False),
    ] = None,
) -> ApplicationTermWorkspace:
    # Updating content never changes publication, ownership, hierarchy or concept kind.
    result = writes.change_term_content(term_id, data, if_match, db, actor)
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{result.row_version}"'
    return result


@router.post(
    "/business-terms/{term_id}/working/publish",
    response_model=ApplicationPublishedTermWorkspace,
    responses=TERM_WRITE_RESPONSES,
    openapi_extra=TERM_WRITE_OPENAPI,
)
def publish_term_content(
    term_id: Annotated[int, Path(gt=0)],
    data: PublishRequest,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    if_match: Annotated[
        str | None,
        Header(include_in_schema=False),
    ] = None,
) -> ApplicationTermWorkspace:
    # The explicit application publication grant authorizes only this exact current content draft.
    result = writes.change_term_content(term_id, data.revision_id, if_match, db, actor)
    response.headers["Cache-Control"] = "no-store"
    response.headers["ETag"] = f'"{result.row_version}"'
    return result
