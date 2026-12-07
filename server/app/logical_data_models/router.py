"""Authenticated browsing and reviewed DBML imports for Logical Data Models."""

from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Response
from pydantic import Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.business_terms.explorer import ExplorerGraph, read_logical_explorer
from app.core.dependencies import CurrentUser, DatabaseSession
from app.core.http_errors import HttpErrorResponse
from app.logical_data_models import (
    browse_service,
    dbml_export,
    delete_service,
    detail_service,
    diagram_service,
    import_service,
    link_service,
)
from app.logical_data_models.detail_schemas import (
    LogicalAttributeDetail,
    LogicalEntityDetail,
)
from app.logical_data_models.import_schemas import (
    LogicalImportOptions,
    LogicalImportPreview,
    LogicalImportRequest,
    LogicalImportResult,
)
from app.logical_data_models.link_schemas import (
    LogicalLinkEditor,
    LogicalLinkOption,
    LogicalLinksUpdate,
)
from app.logical_data_models.schemas import (
    LogicalAttributeBrowsePage,
    LogicalDataModelBrowsePage,
    LogicalDataModelDiagram,
    LogicalEntityBrowsePage,
    LogicalIdentifierFilter,
    LogicalModelAttributeBrowsePage,
)

router = APIRouter(tags=["Logical Data Models"])


@router.get(
    "/logical-data-models/{model_id}/entities/{entity_id}",
    response_model=LogicalEntityDetail,
    responses={
        404: {"description": "Published Logical Entity not found in this model."}
    },
)
def logical_entity_detail(
    model_id: Annotated[int, Path(gt=0)],
    entity_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    current_user: CurrentUser,
    business_offset: Annotated[int, Query(ge=0)] = 0,
    physical_offset: Annotated[int, Query(ge=0)] = 0,
) -> LogicalEntityDetail | LogicalAttributeDetail:
    # Read-only details keep the selected Entity inside its published model.
    return detail_service.read_concept(
        db,
        current_user,
        model_id,
        entity_id,
        attribute=False,
        business_offset=business_offset,
        physical_offset=physical_offset,
    )


@router.get(
    "/logical-data-models/{model_id}/attributes/{attribute_id}",
    response_model=LogicalAttributeDetail,
    responses={
        404: {"description": "Published Logical Attribute not found in this model."}
    },
)
def logical_attribute_detail(
    model_id: Annotated[int, Path(gt=0)],
    attribute_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    current_user: CurrentUser,
    business_offset: Annotated[int, Query(ge=0)] = 0,
    physical_offset: Annotated[int, Query(ge=0)] = 0,
) -> LogicalEntityDetail | LogicalAttributeDetail:
    # Attribute ancestry is checked before business context or physical implementations are read.
    return detail_service.read_concept(
        db,
        current_user,
        model_id,
        attribute_id,
        attribute=True,
        business_offset=business_offset,
        physical_offset=physical_offset,
    )


@router.get(
    "/logical-data-models/{model_id}/explorer",
    response_model=ExplorerGraph,
    summary="Explore one published Logical Entity or Attribute",
    description="Uses the shared Data Explorer graph contract and membership traversal, with readable Business representations and exact Product versions.",
)
def logical_explorer(
    model_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    current_user: CurrentUser,
    entity_id: Annotated[int | None, Query(gt=0)] = None,
    attribute_id: Annotated[int | None, Query(gt=0)] = None,
) -> ExplorerGraph:
    # The model bounds the starting concept; callers cannot select an object from another model.
    return read_logical_explorer(db, current_user, model_id, entity_id, attribute_id)


@router.get(
    "/logical-data-models",
    response_model=LogicalDataModelBrowsePage,
    summary="List Logical Data Models",
    description=(
        "Returns published Logical Data Models available for Marketplace browsing."
    ),
)
def list_logical_data_models(
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[
        str,
        Query(
            max_length=255,
            description="Search model name, code, or description.",
        ),
    ] = "",
    sort_by: Literal["name"] = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    domain: str | None = Query(
        pattern=r"^(unassigned|[1-9][0-9]*)$",
        default=None,
        description="Filter by a numeric Data Domain ID, or 'unassigned' for models without an assignment.",
    ),
    domains: Annotated[
        list[Annotated[str, Field(pattern=r"^(unassigned|[1-9][0-9]*)$")]] | None,
        Query(),
    ] = None,
    status: Literal["published"] | None = Query(
        default=None,
        description="Limit results to published models; drafts are not browseable.",
    ),
    offset: Annotated[int, Query(ge=0, description="Number of results to skip.")] = 0,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Maximum results per page.")
    ] = 25,
) -> LogicalDataModelBrowsePage:
    return browse_service.list_logical_data_models(
        db,
        search=search,
        domain=domain,
        domains=domains,
        status=status,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
    )


@router.delete(
    "/logical-data-models/{model_id}",
    status_code=204,
    summary="Delete Logical Data Model",
    responses={
        403: {"description": "Authority over every assigned domain is required."},
        404: {"description": "Logical Data Model not found."},
        409: {"description": "The model or its contents remain referenced or changed."},
    },
)
def delete_logical_data_model(
    model_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    current_user: CurrentUser,
) -> Response:
    # The server rechecks domain authority and retains referenced catalogue records.
    delete_service.delete_model(db, current_user, model_id)
    return Response(status_code=204)


@router.get(
    "/logical-data-models/{logical_data_model_id}/entities",
    response_model=LogicalEntityBrowsePage,
    summary="List Logical Entities",
    description=(
        "Returns published Logical Entities contained in the specified Logical Data Model."
    ),
    responses={404: {"description": "Logical Data Model not found."}},
)
def list_logical_entities(
    logical_data_model_id: Annotated[
        int, Path(gt=0, description="Marketplace Logical Data Model ID.")
    ],
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[
        str,
        Query(
            max_length=255,
            description="Search entity name, code, or definition.",
        ),
    ] = "",
    sort_by: Literal["ordinal", "name"] = "ordinal",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: Annotated[int, Query(ge=0, description="Number of results to skip.")] = 0,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Maximum results per page.")
    ] = 25,
) -> LogicalEntityBrowsePage:
    return browse_service.list_logical_entities(
        db,
        logical_data_model_id,
        search=search,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/logical-data-models/{logical_data_model_id}/attributes",
    response_model=LogicalModelAttributeBrowsePage,
    summary="List Attributes across a Logical Data Model",
    description="Published Attributes with combined search, Entity and identifier filters.",
    responses={
        404: {"description": "Logical Data Model or selected Entity not found."}
    },
)
def list_model_attributes(
    logical_data_model_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    entity_id: Annotated[int | None, Query(gt=0)] = None,
    identifier: LogicalIdentifierFilter = LogicalIdentifierFilter.ALL,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> LogicalModelAttributeBrowsePage:
    return browse_service.list_model_attributes(
        db,
        logical_data_model_id,
        search=search,
        entity_id=entity_id,
        identifier=identifier,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/logical-entities/{logical_entity_id}/attributes",
    response_model=LogicalAttributeBrowsePage,
    summary="List Logical Attributes",
    description=(
        "Returns published Logical Attributes contained in the specified Logical Entity."
    ),
    responses={404: {"description": "Logical Entity not found."}},
)
def list_logical_attributes(
    logical_entity_id: Annotated[
        int, Path(gt=0, description="Marketplace Logical Entity ID.")
    ],
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[
        str,
        Query(
            max_length=255,
            description="Search attribute name, code, or definition.",
        ),
    ] = "",
    sort_by: Literal["ordinal", "name"] = "ordinal",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: Annotated[int, Query(ge=0, description="Number of results to skip.")] = 0,
    limit: Annotated[
        int, Query(ge=1, le=100, description="Maximum results per page.")
    ] = 25,
) -> LogicalAttributeBrowsePage:
    return browse_service.list_logical_attributes(
        db,
        logical_entity_id,
        search=search,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/logical-data-models/{logical_data_model_id}/diagram",
    response_model=LogicalDataModelDiagram,
    summary="Get a Logical Data Model diagram",
    description=(
        "Returns a bounded diagram of published Entities and Attributes. "
        "Cross-model relationships are boundary references by default; "
        "include_external=true expands directly connected published Entities "
        "and their published Attributes one hop."
    ),
    responses={
        404: {"description": "Logical Data Model not found."},
        413: {"model": HttpErrorResponse},
    },
)
def get_logical_data_model_diagram(
    logical_data_model_id: Annotated[
        int, Path(gt=0, description="Marketplace Logical Data Model ID.")
    ],
    db: DatabaseSession,
    current_user: CurrentUser,
    include_external: Annotated[
        bool,
        Query(
            description=(
                "Expand directly connected published Entities from other models "
                "and their published Attributes."
            )
        ),
    ] = False,
) -> LogicalDataModelDiagram:
    return diagram_service.get_logical_data_model_diagram(
        db,
        logical_data_model_id,
        include_external=include_external,
    )


@router.get(
    "/logical-data-models/{logical_data_model_id}/exports/dbml",
    response_class=Response,
    summary="Download a published Logical Data Model as DBML",
    responses={
        200: {"content": {"text/plain": {"schema": {"type": "string"}}}},
        404: {"model": HttpErrorResponse},
        409: {"model": HttpErrorResponse},
        413: {"model": HttpErrorResponse},
        503: {"model": HttpErrorResponse},
    },
)
def download_logical_data_model_dbml(
    logical_data_model_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    current_user: CurrentUser,
    include_external: bool = False,
) -> Response:
    # Authorization and bounded serialization complete before any downloadable bytes are sent.
    # Authentication may already have read under READ COMMITTED; start a separate metadata snapshot without committing it.
    bind = db.get_bind()
    engine = bind if isinstance(bind, Engine) else bind.engine
    with Session(
        bind=engine.execution_options(isolation_level="REPEATABLE READ"),
        info=dict(db.info),
    ) as snapshot:
        export = dbml_export.export_dbml(
            snapshot, logical_data_model_id, include_external=include_external
        )
    return Response(
        export.content,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": export.content_disposition,
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/logical-data-models/import/options", response_model=LogicalImportOptions)
def logical_import_options(
    db: DatabaseSession, current_user: CurrentUser
) -> LogicalImportOptions:
    # Only models and Data Domains the current person can maintain are offered as targets.
    return import_service.options(db, current_user)


@router.post("/logical-data-models/import/preview", response_model=LogicalImportPreview)
def preview_logical_import(
    payload: LogicalImportRequest, db: DatabaseSession, current_user: CurrentUser
) -> LogicalImportPreview:
    # Preview validates the file and dependencies without saving logical records.
    return import_service.preview_import(db, current_user, payload)


@router.post("/logical-data-models/import/commit", response_model=LogicalImportResult)
def commit_logical_import(
    payload: LogicalImportRequest, db: DatabaseSession, current_user: CurrentUser
) -> LogicalImportResult:
    # Confirmation rechecks authority and the signed review before one atomic publication.
    return import_service.commit_import(db, current_user, payload)


@router.get(
    "/logical-data-models/{model_id}/{concept_kind}/{concept_id}/links",
    response_model=LogicalLinkEditor,
)
def logical_links_editor(
    model_id: Annotated[int, Path(gt=0)],
    concept_kind: Literal["entities", "attributes"],
    concept_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    current_user: CurrentUser,
) -> LogicalLinkEditor:
    # Edit context exposes only readable current targets and an optimistic concurrency version.
    return link_service.read_editor(
        db, current_user, model_id, concept_id, attribute=concept_kind == "attributes"
    )


@router.get(
    "/logical-data-models/{model_id}/{concept_kind}/{concept_id}/links/options",
    response_model=list[LogicalLinkOption],
)
def logical_link_options(
    model_id: Annotated[int, Path(gt=0)],
    concept_kind: Literal["entities", "attributes"],
    concept_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    current_user: CurrentUser,
    layer: Literal["business", "physical", "database", "schema", "collection"],
    database_id: Annotated[int | None, Query(gt=0)] = None,
    schema_id: Annotated[int | None, Query(gt=0)] = None,
    collection_id: Annotated[int | None, Query(gt=0)] = None,
    search: Annotated[str, Query(max_length=255)] = "",
) -> list[LogicalLinkOption]:
    # Each picker searches the existing catalogue at exactly the selected semantic level.
    return link_service.search_options(
        db,
        current_user,
        model_id,
        concept_id,
        attribute=concept_kind == "attributes",
        layer=layer,
        search=search,
        database_id=database_id,
        schema_id=schema_id,
        collection_id=collection_id,
    )


@router.put(
    "/logical-data-models/{model_id}/{concept_kind}/{concept_id}/links",
    response_model=LogicalLinkEditor,
)
def save_logical_links(
    model_id: Annotated[int, Path(gt=0)],
    concept_kind: Literal["entities", "attributes"],
    concept_id: Annotated[int, Path(gt=0)],
    payload: LogicalLinksUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> LogicalLinkEditor:
    # The server accepts only two nullable target IDs and rejects imported fields or arrays.
    return link_service.update_links(
        db,
        current_user,
        model_id,
        concept_id,
        payload,
        attribute=concept_kind == "attributes",
    )
