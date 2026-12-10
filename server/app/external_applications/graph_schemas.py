"""Bounded application relationship inventories and persisted technical lineage."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.assets.lineage_schemas import (
    LineageAssetContext,
    LineageLevel,
    LineageNodeDirection,
    LineageRootAsset,
    LineageTraversalDirection,
)
from app.assets.lineage_service import MAX_LINEAGE_DEPTH
from app.assets.model import AssetStatus
from app.assets.schemas import AssetTypeSummary
from app.external_applications.catalog_schemas import ApplicationSearch


class ApplicationRelationshipFilters(BaseModel):
    # Direction refers to the persisted source/target, not a reversed display edge.
    model_config = ConfigDict(extra="forbid")
    direction: Literal["incoming", "outgoing", "both"] = "both"
    relationship_type_ids: list[Annotated[int, Field(gt=0)]] = Field(
        default_factory=list, max_length=50
    )
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


class ApplicationAssetRelationshipFilters(ApplicationRelationshipFilters):
    # Type-code filters narrow the authorized inventory before counting or paging.
    relationship_type_code: str | None = Field(
        default=None, min_length=1, max_length=100
    )
    target_asset_type_codes: list[
        Annotated[str, Field(min_length=1, max_length=100)]
    ] = Field(default_factory=list, max_length=50)


class ApplicationRelationshipTypeFilters(ApplicationSearch):
    # Retired vocabulary can explain retained published assertions without authorizing new writes.
    include_retired: bool = False


class ApplicationLineageFilters(BaseModel):
    # No provider switch is accepted: application reads use persisted evidence only.
    model_config = ConfigDict(extra="forbid")
    direction: LineageTraversalDirection = "both"
    depth: int = Field(default=3, ge=1, le=MAX_LINEAGE_DEPTH)
    level: LineageLevel = "table"


class ApplicationRelatedAsset(BaseModel):
    # Compact endpoint identities exclude provider payloads, attributes and source connection data.
    id: int
    name: str
    display_name: str | None
    asset_type: str
    qualified_name: str | None


class ApplicationAssetRelationship(BaseModel):
    # Relationship metadata JSON is intentionally outside this application contract.
    id: int
    relationship_type_id: int
    type_code: str
    type_name: str
    source: ApplicationRelatedAsset
    target: ApplicationRelatedAsset


class ApplicationAssetRelationshipPage(BaseModel):
    # Counts describe only edges whose two endpoints are readable in the application's domain.
    domain_id: int
    items: list[ApplicationAssetRelationship]
    total: int
    offset: int
    limit: int


class ApplicationTermRelationship(BaseModel):
    # Published endpoint names follow the canonical Term projection, never a working draft.
    id: int
    subject_term_id: int
    subject_name: str
    object_term_id: int
    object_name: str
    owning_glossary_id: int
    relationship_type_id: int
    type_key: str
    type_label: str
    type_inverse_label: str | None
    is_critical: bool


class ApplicationTermRelationshipPage(BaseModel):
    # Paging applies after visibility and published lifecycle filtering at both ends.
    domain_id: int
    items: list[ApplicationTermRelationship]
    total: int
    offset: int
    limit: int


class ApplicationRelationshipType(BaseModel):
    # Public vocabulary omits administrator and actor account metadata.
    model_config = ConfigDict(from_attributes=True)
    id: int
    glossary_id: int
    key: str
    label: str
    description: str
    inverse_label: str | None
    hierarchical: bool
    acyclic: bool
    allow_self: bool
    state: Literal["active", "retired"]


class ApplicationRelationshipTypePage(BaseModel):
    # Vocabulary reads are bounded independently of a Glossary's number of published assertions.
    domain_id: int
    items: list[ApplicationRelationshipType]
    total: int
    offset: int
    limit: int


class ApplicationLineageNode(BaseModel):
    # Hierarchy context contains only readable Asset identities; source IDs confer no source-management authority.
    id: int
    name: str
    display_name: str | None
    asset_type: AssetTypeSummary
    status: AssetStatus
    source_system_id: int | None
    qualified_name: str | None
    catalog: LineageAssetContext | None
    schema_context: LineageAssetContext | None = Field(serialization_alias="schema")
    table: LineageAssetContext | None
    distance: int
    direction: LineageNodeDirection


class ApplicationLineageEdge(BaseModel):
    # Stored edge direction is preserved without returning arbitrary provider metadata.
    id: int
    source_asset_id: int
    target_asset_id: int
    relationship_type: Literal["data_flow"] = "data_flow"


class ApplicationLineageGraph(BaseModel):
    # Scope limitation is explicit even when the authorized graph fits inside every size limit.
    root_asset_id: int
    root_asset_type: str
    root_asset: LineageRootAsset
    level: LineageLevel
    direction: LineageTraversalDirection
    depth: int
    nodes: list[ApplicationLineageNode]
    edges: list[ApplicationLineageEdge]
    truncated: bool
    scope_limited: Literal[True]
    scope_domain_id: int
