from typing import Annotated, Literal

from fastapi import APIRouter, Query, status

from app.assets import (
    attribute_service,
    lineage_service,
    logical_mapping_service,
    relationship_service,
    service,
)
from app.assets.history_read import AssetHistoryPage, HistorySource, history_page
from app.assets.lineage_schemas import (
    LineageGraphResponse,
    LineageLevel,
    LineageProvider,
    LineageTraversalDirection,
)
from app.assets.model import (
    ATTRIBUTE_DATA_TYPES,
    Asset,
    AssetAttributeType,
    AssetOrigin,
    AssetRelationship,
    AssetRelationshipType,
    AssetStatus,
    AssetType,
    AttributeDataType,
)
from app.assets.schemas import (
    AssetAttributes,
    AssetAttributeTypeAdminPageResponse,
    AssetAttributeTypeCreate,
    AssetAttributeTypeOptions,
    AssetAttributeTypePageResponse,
    AssetAttributeTypeRead,
    AssetAttributeTypeUpdate,
    AssetAttributeValueSet,
    AssetAttributeValuesUpdate,
    AssetBusinessMetadataRead,
    AssetBusinessMetadataUpdate,
    AssetCreate,
    AssetDetailRead,
    AssetEditRead,
    AssetPageResponse,
    AssetRead,
    AssetRelationshipCreate,
    AssetRelationshipPageResponse,
    AssetRelationshipRead,
    AssetRelationshipTypeCreate,
    AssetRelationshipTypePageResponse,
    AssetRelationshipTypeRead,
    AssetRelationshipTypeUpdate,
    AssetRelationshipUpdate,
    AssetTypeCreate,
    AssetTypePageResponse,
    AssetTypeRead,
    AssetTypeUpdate,
    AssetUpdate,
)
from app.business_terms.asset_mapping_service import (
    AssetBusinessTermLink,
    AssetBusinessTermSummary,
    list_asset_business_term_links,
    list_asset_business_term_summaries,
)
from app.business_terms.explorer import ExplorerGraph, read_asset_explorer
from app.core.dependencies import CatalogueReader, CurrentUser, DatabaseSession
from app.logical_data_models.representation_schemas import (
    LogicalRepresentationEditor,
    LogicalRepresentationOption,
    LogicalRepresentationUpdate,
)
from app.source_systems.schemas import SourceTypeOption
from app.tags.filtering import TagFilters

router = APIRouter()


@router.get("/asset-types", response_model=AssetTypePageResponse)
def list_asset_types(
    db: DatabaseSession,
    current_user: CurrentUser,
    include_inactive: bool = False,
    search: Annotated[str, Query(max_length=255)] = "",
    active: bool | None = None,
    system_default: bool | None = None,
    sort_by: Literal[
        "name", "code", "asset_count", "is_active", "is_system_default", "sort_order"
    ] = "sort_order",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> AssetTypePageResponse:
    return service.list_asset_types(
        db,
        include_inactive=include_inactive,
        search=search,
        active=active,
        system_default=system_default,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
    )


@router.get("/asset-types/{asset_type_id}", response_model=AssetTypeRead)
def read_asset_type(
    asset_type_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AssetType:
    return service.read_asset_type(asset_type_id, db)


@router.post(
    "/asset-types",
    response_model=AssetTypeRead,
    status_code=status.HTTP_201_CREATED,
)
def create_asset_type(
    data: AssetTypeCreate, db: DatabaseSession, current_user: CurrentUser
) -> AssetType:
    return service.create_asset_type(data, db, current_user)


@router.patch("/asset-types/{asset_type_id}", response_model=AssetTypeRead)
def update_asset_type(
    asset_type_id: int,
    data: AssetTypeUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetType:
    return service.update_asset_type(asset_type_id, data, db, current_user)


@router.delete("/asset-types/{asset_type_id}", response_model=AssetTypeRead)
def deactivate_asset_type(
    asset_type_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AssetType:
    return service.deactivate_asset_type(asset_type_id, db, current_user)


@router.get("/assets/source-types", response_model=list[SourceTypeOption])
def asset_source_types(
    db: DatabaseSession, actor: CatalogueReader
) -> list[SourceTypeOption]:
    # Filter choices reflect browsable Assets, using public-safe connector labels.
    return service.list_asset_source_types(db)


@router.get("/assets", response_model=AssetPageResponse)
def list_assets(
    db: DatabaseSession,
    current_user: CurrentUser,
    tag_filter: TagFilters,
    search: Annotated[str, Query(max_length=255)] = "",
    asset_type_ids: Annotated[list[int] | None, Query()] = None,
    statuses: Annotated[list[AssetStatus] | None, Query()] = None,
    source_system_ids: Annotated[list[int] | None, Query()] = None,
    source_types: Annotated[list[str] | None, Query()] = None,
    data_domain_ids: Annotated[list[int] | None, Query(max_length=100)] = None,
    include_unassigned_domains: bool = False,
    origins: Annotated[list[AssetOrigin] | None, Query()] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> AssetPageResponse:
    return service.list_assets(
        db,
        asset_type_ids=asset_type_ids,
        statuses=statuses,
        source_system_ids=source_system_ids,
        source_types=source_types,
        origins=origins,
        search=search,
        offset=offset,
        limit=limit,
        tag_filter=tag_filter,
        data_domain_ids=data_domain_ids,
        include_unassigned_domains=include_unassigned_domains,
    )


@router.get("/assets/{asset_id}/history")
def read_asset_history(
    asset_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    field: Annotated[str | None, Query(max_length=80)] = None,
    source: HistorySource | None = None,
    days: Annotated[int | None, Query(ge=1, le=3650)] = None,
    before: Annotated[int | None, Query(gt=0)] = None,
) -> AssetHistoryPage:
    # History reads never recontact a scanner or expose the stored snapshot.
    return history_page(db, current_user, asset_id, field, source, days, before)


@router.get("/assets/{asset_id}", response_model=AssetDetailRead)
def read_asset(
    asset_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    include_relationships: bool = False,
) -> AssetDetailRead:
    return relationship_service.read_asset_detail(
        asset_id, db, include_relationships=include_relationships
    )


@router.get(
    "/assets/{asset_id}/business-terms", response_model=list[AssetBusinessTermSummary]
)
def asset_business_terms(
    asset_id: int, db: DatabaseSession, current_user: CurrentUser
) -> list[AssetBusinessTermSummary]:
    """Return readable linked Business Terms for the Asset Overview."""
    return list_asset_business_term_summaries(db, current_user, asset_id)


@router.get("/assets/{asset_id}/explorer", response_model=ExplorerGraph)
def read_asset_data_explorer(
    asset_id: int, db: DatabaseSession, current_user: CurrentUser
) -> ExplorerGraph:
    # The Asset tab uses the shared authorized semantic, membership and consumption graph.
    return read_asset_explorer(db, current_user, asset_id)


@router.get(
    "/assets/{asset_id}/lineage",
    response_model=LineageGraphResponse,
    summary="Read technical Asset lineage",
    description=(
        "Returns explicit Data Flow edges with source -> target meaning upstream "
        "-> downstream. Table level returns persisted table lineage; column level "
        "returns persisted column lineage and accepts either a column root or a "
        "table root whose direct columns form the starting context. Catalog and "
        "schema hierarchy comes from contains relationships and is context, not "
        "lineage. The response may be truncated at graph safety limits."
    ),
    responses={
        404: {"description": "The Asset was not found"},
        422: {"description": "The Asset type or requested level is unsupported"},
        500: {"description": "The technical lineage metamodel is not configured"},
    },
)
def read_asset_lineage(
    asset_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    direction: LineageTraversalDirection = Query(
        default="both",
        description="Traversal from the root: upstream, downstream, or both.",
    ),
    depth: Annotated[
        int,
        Query(
            ge=1,
            le=lineage_service.MAX_LINEAGE_DEPTH,
            description=(
                "Maximum number of data_flow hops from the root or column frontier."
            ),
        ),
    ] = 2,
    level: LineageLevel = Query(
        default="table",
        description=(
            "table traverses table-to-table edges; column traverses column-to-column "
            "edges and may use a table Asset as its root."
        ),
    ),
    provider: LineageProvider = Query(
        default="persisted",
        description=(
            "persisted reads stored technical data-flow relationships. databricks "
            "attempts live lineage from Databricks for Unity Catalog table/view roots "
            "and falls back to persisted evidence when unavailable."
        ),
    ),
) -> LineageGraphResponse:
    return lineage_service.read_lineage(
        asset_id,
        db,
        direction=direction,
        depth=depth,
        level=level,
        provider=provider,
    )


@router.post("/assets", response_model=AssetRead, status_code=status.HTTP_201_CREATED)
def create_asset(
    data: AssetCreate, db: DatabaseSession, current_user: CurrentUser
) -> Asset:
    return service.create_asset(data, db, current_user)


@router.patch("/assets/{asset_id}", response_model=AssetRead)
def update_asset(
    asset_id: int, data: AssetUpdate, db: DatabaseSession, current_user: CurrentUser
) -> Asset:
    return service.update_asset(asset_id, data, db, current_user)


@router.get(
    "/data-assets/{asset_id}/business-term-links",
    response_model=list[AssetBusinessTermLink],
)
def read_data_asset_business_term_links(
    asset_id: int, db: DatabaseSession, current_user: CurrentUser
) -> list[AssetBusinessTermLink]:
    """Return existing Term links for the Asset editor."""
    return list_asset_business_term_links(db, current_user, asset_id)


@router.get(
    "/data-assets/{asset_id}/edit",
    response_model=AssetEditRead,
    responses={404: {"description": "The data asset was not found"}},
)
def read_data_asset_for_edit(
    asset_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AssetEditRead:
    return service.read_asset_for_edit(asset_id, db, current_user)


@router.patch(
    "/data-assets/{asset_id}",
    response_model=AssetBusinessMetadataRead,
    responses={
        403: {"description": "The caller cannot manage data assets"},
        404: {"description": "The data asset or owner was not found"},
    },
)
def update_data_asset_business_metadata(
    asset_id: int,
    data: AssetBusinessMetadataUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetBusinessMetadataRead:
    return service.update_asset_business_metadata(asset_id, data, db, current_user)


@router.delete("/assets/{asset_id}", response_model=AssetRead)
def archive_asset(
    asset_id: int, db: DatabaseSession, current_user: CurrentUser
) -> Asset:
    return service.archive_asset(asset_id, db, current_user)


RelationshipTypeIds = Annotated[list[int] | None, Query()]
PageOffset = Annotated[int, Query(ge=0)]
PageLimit = Annotated[int, Query(ge=1, le=100)]


@router.get(
    "/assets/{asset_id}/relationships", response_model=AssetRelationshipPageResponse
)
def list_asset_relationships(
    asset_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    direction: Literal["incoming", "outgoing", "both"] = "both",
    relationship_type_ids: RelationshipTypeIds = None,
    relationship_type_code: Annotated[str | None, Query(max_length=100)] = None,
    target_asset_type_codes: Annotated[list[str] | None, Query(max_length=50)] = None,
    offset: PageOffset = 0,
    limit: PageLimit = 25,
) -> AssetRelationshipPageResponse:
    return relationship_service.list_asset_relationships(
        asset_id,
        db,
        direction=direction,
        relationship_type_ids=relationship_type_ids,
        relationship_type_code=relationship_type_code,
        target_asset_type_codes=target_asset_type_codes,
        offset=offset,
        limit=limit,
    )


@router.get("/assets/{asset_id}/parents", response_model=AssetPageResponse)
def list_parent_assets(
    asset_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    relationship_type_ids: RelationshipTypeIds = None,
    offset: PageOffset = 0,
    limit: PageLimit = 25,
) -> AssetPageResponse:
    return relationship_service.list_related_assets(
        asset_id,
        db,
        role="parents",
        relationship_type_ids=relationship_type_ids,
        offset=offset,
        limit=limit,
    )


@router.get("/assets/{asset_id}/children", response_model=AssetPageResponse)
def list_child_assets(
    asset_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    relationship_type_ids: RelationshipTypeIds = None,
    offset: PageOffset = 0,
    limit: PageLimit = 25,
) -> AssetPageResponse:
    return relationship_service.list_related_assets(
        asset_id,
        db,
        role="children",
        relationship_type_ids=relationship_type_ids,
        offset=offset,
        limit=limit,
    )


@router.post(
    "/asset-relationships",
    response_model=AssetRelationshipRead,
    status_code=status.HTTP_201_CREATED,
)
def create_asset_relationship(
    data: AssetRelationshipCreate, db: DatabaseSession, current_user: CurrentUser
) -> AssetRelationship:
    return relationship_service.create_relationship(data, db, current_user)


@router.get(
    "/asset-relationships/{relationship_id}", response_model=AssetRelationshipRead
)
def read_asset_relationship(
    relationship_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AssetRelationship:
    return relationship_service.read_relationship(relationship_id, db)


@router.patch(
    "/asset-relationships/{relationship_id}", response_model=AssetRelationshipRead
)
def update_asset_relationship(
    relationship_id: int,
    data: AssetRelationshipUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetRelationship:
    return relationship_service.update_relationship(
        relationship_id, data, db, current_user
    )


@router.delete(
    "/asset-relationships/{relationship_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_asset_relationship(
    relationship_id: int, db: DatabaseSession, current_user: CurrentUser
) -> None:
    relationship_service.delete_relationship(relationship_id, db, current_user)


@router.get(
    "/asset-relationship-types", response_model=AssetRelationshipTypePageResponse
)
def list_asset_relationship_types(
    db: DatabaseSession,
    current_user: CurrentUser,
    include_inactive: bool = False,
    search: Annotated[str, Query(max_length=255)] = "",
    active: bool | None = None,
    offset: PageOffset = 0,
    limit: PageLimit = 100,
) -> AssetRelationshipTypePageResponse:
    return relationship_service.list_relationship_types(
        db,
        include_inactive=include_inactive,
        search=search,
        active=active,
        offset=offset,
        limit=limit,
    )


@router.get(
    "/asset-relationship-types/{type_id}", response_model=AssetRelationshipTypeRead
)
def read_asset_relationship_type(
    type_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AssetRelationshipType:
    return relationship_service.read_relationship_type(type_id, db)


@router.post(
    "/asset-relationship-types",
    response_model=AssetRelationshipTypeRead,
    status_code=status.HTTP_201_CREATED,
)
def create_asset_relationship_type(
    data: AssetRelationshipTypeCreate, db: DatabaseSession, current_user: CurrentUser
) -> AssetRelationshipType:
    return relationship_service.create_relationship_type(data, db, current_user)


@router.patch(
    "/asset-relationship-types/{type_id}", response_model=AssetRelationshipTypeRead
)
def update_asset_relationship_type(
    type_id: int,
    data: AssetRelationshipTypeUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetRelationshipType:
    return relationship_service.update_relationship_type(
        type_id, data, db, current_user
    )


@router.delete(
    "/asset-relationship-types/{type_id}", response_model=AssetRelationshipTypeRead
)
def deactivate_asset_relationship_type(
    type_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AssetRelationshipType:
    return relationship_service.deactivate_relationship_type(type_id, db, current_user)


@router.get(
    "/asset-types/{asset_type_id}/attribute-types",
    response_model=AssetAttributeTypePageResponse,
)
def list_asset_attribute_types(
    asset_type_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    include_inactive: bool = False,
) -> AssetAttributeTypePageResponse:
    return attribute_service.list_attribute_types(
        asset_type_id, db, include_inactive=include_inactive
    )


@router.post(
    "/asset-types/{asset_type_id}/attribute-types",
    response_model=AssetAttributeTypeRead,
    status_code=status.HTTP_201_CREATED,
)
def create_asset_attribute_type(
    asset_type_id: int,
    data: AssetAttributeTypeCreate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetAttributeType:
    return attribute_service.create_attribute_type(
        asset_type_id, data, db, current_user
    )


@router.get(
    "/asset-attribute-types", response_model=AssetAttributeTypeAdminPageResponse
)
def list_asset_attribute_definitions(
    db: DatabaseSession,
    current_user: CurrentUser,
    include_inactive: bool = False,
    search: Annotated[str, Query(max_length=255)] = "",
    data_type: AttributeDataType | None = None,
    active: bool | None = None,
    asset_type_id: Annotated[int | None, Query(gt=0)] = None,
    offset: PageOffset = 0,
    limit: PageLimit = 100,
) -> AssetAttributeTypeAdminPageResponse:
    return attribute_service.list_attribute_definitions(
        db,
        include_inactive=include_inactive,
        search=search,
        data_type=data_type,
        active=active,
        asset_type_id=asset_type_id,
        offset=offset,
        limit=limit,
    )


@router.get("/asset-attribute-types/options", response_model=AssetAttributeTypeOptions)
def asset_attribute_type_options(
    current_user: CurrentUser,
) -> AssetAttributeTypeOptions:
    return AssetAttributeTypeOptions(data_types=list(ATTRIBUTE_DATA_TYPES))


@router.get(
    "/asset-attribute-types/{attribute_type_id}",
    response_model=AssetAttributeTypeRead,
)
def read_asset_attribute_type(
    attribute_type_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AssetAttributeType:
    return attribute_service.read_attribute_type(attribute_type_id, db)


@router.patch(
    "/asset-attribute-types/{attribute_type_id}",
    response_model=AssetAttributeTypeRead,
)
def update_asset_attribute_type(
    attribute_type_id: int,
    data: AssetAttributeTypeUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetAttributeType:
    return attribute_service.update_attribute_type(
        attribute_type_id, data, db, current_user
    )


@router.delete(
    "/asset-attribute-types/{attribute_type_id}",
    response_model=AssetAttributeTypeRead,
)
def deactivate_asset_attribute_type(
    attribute_type_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AssetAttributeType:
    return attribute_service.deactivate_attribute_type(
        attribute_type_id, db, current_user
    )


@router.get("/assets/{asset_id}/attributes", response_model=AssetAttributes)
def read_asset_attributes(
    asset_id: int, db: DatabaseSession, current_user: CurrentUser
) -> AssetAttributes:
    return attribute_service.read_asset_attributes(asset_id, db)


@router.patch("/assets/{asset_id}/attributes", response_model=AssetAttributes)
def update_asset_attributes(
    asset_id: int,
    data: AssetAttributeValuesUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetAttributes:
    return attribute_service.set_attribute_values(
        asset_id, data.values, db, current_user
    )


@router.put("/assets/{asset_id}/attributes/{code}", response_model=AssetAttributes)
def set_asset_attribute(
    asset_id: int,
    code: str,
    data: AssetAttributeValueSet,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> AssetAttributes:
    return attribute_service.set_attribute_values(
        asset_id, {code: data.value}, db, current_user
    )


@router.delete("/assets/{asset_id}/attributes/{code}", response_model=AssetAttributes)
def remove_asset_attribute(
    asset_id: int, code: str, db: DatabaseSession, current_user: CurrentUser
) -> AssetAttributes:
    return attribute_service.set_attribute_values(
        asset_id, {code: None}, db, current_user
    )


@router.get(
    "/data-assets/{asset_id}/logical-link", response_model=LogicalRepresentationEditor
)
def asset_logical_editor(
    asset_id: int, db: DatabaseSession, current_user: CurrentUser
) -> LogicalRepresentationEditor:
    # Asset custody grants maintenance of the same canonical implementation shown on logical pages.
    return logical_mapping_service.read_editor(db, current_user, asset_id)


@router.get(
    "/data-assets/{asset_id}/logical-link/options",
    response_model=list[LogicalRepresentationOption],
)
def asset_logical_options(
    asset_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    layer: Literal["model", "logical"],
    search: Annotated[str, Query(max_length=255)] = "",
    model_id: Annotated[int | None, Query(gt=0)] = None,
) -> list[LogicalRepresentationOption]:
    # Table and Column Asset types determine the permitted logical search level server-side.
    return logical_mapping_service.search_options(
        db, current_user, asset_id, layer=layer, search=search, model_id=model_id
    )


@router.put(
    "/data-assets/{asset_id}/logical-link", response_model=LogicalRepresentationEditor
)
def update_asset_logical_link(
    asset_id: int,
    payload: LogicalRepresentationUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> LogicalRepresentationEditor:
    # A nullable single selection leaves metadata and business associations outside the writable surface.
    return logical_mapping_service.update_link(db, current_user, asset_id, payload)


@router.get("/assets/{asset_id}/document-fields", response_model=AssetPageResponse)
def list_document_fields(
    asset_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
) -> AssetPageResponse:
    # All authenticated catalogue readers use the same field visibility, with no source-administrator requirement.
    from app.assets import document_service

    return document_service.fields(asset_id, db, offset, limit)
