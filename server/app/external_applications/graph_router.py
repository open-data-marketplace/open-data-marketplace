"""Application relationship reads and application-owned persisted lineage writes."""

from typing import Annotated

from fastapi import APIRouter, Path, Query, Response

from app.core.dependencies import DatabaseSession
from app.external_applications import graph_service as service
from app.external_applications import lineage_write_service as lineage_writes
from app.external_applications.authentication import CurrentApplicationPrincipal
from app.external_applications.graph_schemas import (
    ApplicationAssetRelationshipFilters,
    ApplicationAssetRelationshipPage,
    ApplicationLineageFilters,
    ApplicationLineageGraph,
    ApplicationRelationshipFilters,
    ApplicationRelationshipTypeFilters,
    ApplicationRelationshipTypePage,
    ApplicationTermRelationshipPage,
)
from app.external_applications.lineage_write_schemas import (
    ApplicationLineageWrite,
    ApplicationOwnedLineage,
)

router = APIRouter(
    prefix="/application", tags=["Application relationships and lineage"]
)

# Receipts and mutations expose their real authorization, scope and conflict responses in the developer reference.
LINEAGE_READ_RESPONSES: dict[int | str, dict[str, object]] = {
    401: {"description": "Invalid or inactive application credential"},
    403: {"description": "Required application grant missing"},
    404: {
        "description": "Application lineage or an endpoint is missing or outside permitted scope"
    },
}
LINEAGE_WRITE_RESPONSES: dict[int | str, dict[str, object]] = {
    **LINEAGE_READ_RESPONSES,
    403: {"description": "Required grant missing or contributions paused"},
    409: {
        "description": "Ambiguous identity, conflicting producer, retained evidence or concurrent change"
    },
    422: {
        "description": "Invalid endpoint selector or incompatible technical Asset types"
    },
}


@router.put(
    "/lineage/edges",
    response_model=ApplicationOwnedLineage,
    responses=LINEAGE_WRITE_RESPONSES,
)
def save_lineage(
    data: ApplicationLineageWrite,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationOwnedLineage:
    # Each endpoint independently accepts an Asset ID, an exact Qualified Name, or both.
    response.headers["Cache-Control"] = "no-store"
    return lineage_writes.save(data, db, actor)


@router.get(
    "/lineage/edges/{edge_id}",
    response_model=ApplicationOwnedLineage,
    responses=LINEAGE_READ_RESPONSES,
)
def read_owned_lineage(
    edge_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationOwnedLineage:
    # Receipts remain scoped to their creating application and currently authorized endpoints.
    response.headers["Cache-Control"] = "no-store"
    return lineage_writes.read(edge_id, db, actor)


@router.delete(
    "/lineage/edges/{edge_id}", status_code=204, responses=LINEAGE_WRITE_RESPONSES
)
def delete_owned_lineage(
    edge_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> None:
    # Retraction cannot remove another producer's relationship or retained provider observations.
    response.headers["Cache-Control"] = "no-store"
    lineage_writes.delete(edge_id, db, actor)


@router.get(
    "/assets/{asset_id}/relationships", response_model=ApplicationAssetRelationshipPage
)
def list_asset_relationships(
    asset_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationAssetRelationshipFilters, Query()],
) -> ApplicationAssetRelationshipPage:
    # Both endpoints must satisfy application Asset visibility before totals or pagination.
    response.headers["Cache-Control"] = "no-store"
    return service.list_asset_relationships(asset_id, filters, db, actor)


@router.get(
    "/business-terms/{term_id}/relationships",
    response_model=ApplicationTermRelationshipPage,
)
def list_term_relationships(
    term_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationRelationshipFilters, Query()],
) -> ApplicationTermRelationshipPage:
    # Draft/retired assertions and unpublished or private endpoint meaning stay hidden.
    response.headers["Cache-Control"] = "no-store"
    return service.list_term_relationships(term_id, filters, db, actor)


@router.get(
    "/glossaries/{glossary_id}/relationship-types",
    response_model=ApplicationRelationshipTypePage,
)
def list_relationship_types(
    glossary_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationRelationshipTypeFilters, Query()],
) -> ApplicationRelationshipTypePage:
    # Readable vocabulary explains assertions without exposing account metadata or granting maintenance.
    response.headers["Cache-Control"] = "no-store"
    return service.list_relationship_types(glossary_id, filters, db, actor)


@router.get("/assets/{asset_id}/lineage", response_model=ApplicationLineageGraph)
def read_lineage(
    asset_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationLineageFilters, Query()],
) -> ApplicationLineageGraph:
    # Provider calls and arbitrary metadata are outside the persisted application graph contract.
    response.headers["Cache-Control"] = "no-store"
    return service.read_lineage(asset_id, filters, db, actor)
