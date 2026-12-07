"""Stable, lightweight response contracts for Logical Data Model browsing."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.logical_data_models.model import (
    LogicalObjectStatus,
    LogicalRelationshipCardinality,
)


class LogicalDataModelBrowseItem(BaseModel):
    """A published Logical Data Model and its aggregate browse counts."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    name: str
    code: str
    description: str | None
    version: str | None
    status: LogicalObjectStatus
    data_domain: str | None = None
    entity_count: int
    attribute_count: int


class LogicalDataModelBrowseSummary(BaseModel):
    """Aggregates for the complete filtered model set, not just its current page."""

    model_count: int
    entity_count: int
    attribute_count: int


class LogicalDataModelDomainOption(BaseModel):
    """A currently supported Data Domain filter value."""

    value: str
    label: str
    count: int


class LogicalDataModelBrowseFilters(BaseModel):
    """Filter choices available to the authenticated browse audience."""

    domains: list[LogicalDataModelDomainOption]
    statuses: list[LogicalObjectStatus]


class LogicalDataModelBrowsePage(BaseModel):
    items: list[LogicalDataModelBrowseItem]
    total: int
    offset: int
    limit: int
    summary: LogicalDataModelBrowseSummary
    filters: LogicalDataModelBrowseFilters


class LogicalEntityBrowseItem(BaseModel):
    """A published Logical Entity with its published attribute count."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    logical_data_model_id: int
    name: str
    code: str
    definition: str | None
    status: LogicalObjectStatus
    ordinal: int | None
    attribute_count: int
    primary_identifier_attribute_count: int
    foreign_identifier_attribute_count: int


class LogicalDataModelBrowseReference(BaseModel):
    """The published parent identity needed to frame an entity browse page."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    name: str
    code: str


class LogicalDataModelBrowseContext(LogicalDataModelBrowseReference):
    """Unfiltered published totals for the shared model workspace header."""

    status: LogicalObjectStatus
    entity_count: int
    attribute_count: int


class LogicalEntityBrowseReference(BaseModel):
    """Stable selected Entity identity for a refreshable Attribute destination."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    logical_data_model_id: int
    name: str
    code: str


class LogicalEntityBrowsePage(BaseModel):
    model: LogicalDataModelBrowseContext
    items: list[LogicalEntityBrowseItem]
    total: int
    offset: int
    limit: int


class LogicalDataTypeBrowseSummary(BaseModel):
    """The minimum datatype identity needed to label an attribute in a list."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    name: str
    code: str


class LogicalAttributeBrowseItem(BaseModel):
    """A published Logical Attribute without nested mappings or source metadata."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    logical_entity_id: int
    name: str
    code: str
    definition: str | None
    ordinal: int | None
    data_type: str | None
    display_type: str | None
    length: int | None
    precision: int | None
    scale: int | None
    is_primary_identifier: bool
    is_foreign_identifier: bool
    is_mandatory: bool
    is_functionally_mandatory: bool
    is_personal_data: bool
    gdpr_rating: str | None
    status: LogicalObjectStatus
    logical_data_type: LogicalDataTypeBrowseSummary | None


class LogicalAttributeBrowsePage(BaseModel):
    model: LogicalDataModelBrowseContext
    entity: LogicalEntityBrowseReference
    items: list[LogicalAttributeBrowseItem]
    total: int
    offset: int
    limit: int


class LogicalIdentifierFilter(StrEnum):
    ALL = "all"
    PRIMARY = "primary"
    FOREIGN = "foreign"
    BOTH = "both"
    NONE = "none"


class LogicalModelAttributeBrowseItem(LogicalAttributeBrowseItem):
    """An Attribute retains its containing Entity even when names repeat."""

    entity: LogicalEntityBrowseReference


class LogicalModelAttributeBrowsePage(BaseModel):
    model: LogicalDataModelBrowseContext
    selected_entity: LogicalEntityBrowseReference | None
    items: list[LogicalModelAttributeBrowseItem]
    total: int
    offset: int
    limit: int


class LogicalDiagramSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LogicalDiagramModel(LogicalDiagramSchema):
    """Published model identity included in a diagram response."""

    id: int
    name: str
    code: str
    description: str | None
    version: str | None
    status: LogicalObjectStatus


class LogicalDiagramDataType(LogicalDiagramSchema):
    """Published model-scoped Logical Data Type details, when available."""

    id: int
    name: str
    code: str
    base_data_type: str | None


class LogicalDiagramAttribute(LogicalDiagramSchema):
    """Published Attribute details carried by its Entity node."""

    id: int
    handle_id: str
    name: str
    code: str
    definition: str | None
    ordinal: int | None
    data_type: str | None
    display_type: str | None
    length: int | None
    precision: int | None
    scale: int | None
    logical_data_type: LogicalDiagramDataType | None
    is_primary_identifier: bool
    is_foreign_identifier: bool
    is_mandatory: bool
    is_functionally_mandatory: bool
    is_personal_data: bool
    gdpr_rating: str | None


class LogicalDiagramNode(LogicalDiagramSchema):
    """One published Entity and its ordered published Attributes."""

    id: str
    logical_entity_id: int
    logical_data_model_id: int
    logical_data_model_code: str
    logical_data_model_name: str
    name: str
    code: str
    definition: str | None
    ordinal: int | None
    attributes: list[LogicalDiagramAttribute]


class LogicalDiagramCardinality(LogicalDiagramSchema):
    """Stored endpoint cardinality and its lossless numeric interpretation."""

    value: LogicalRelationshipCardinality
    minimum: int | None
    maximum: int | None
    maximum_is_unbounded: bool


class LogicalDiagramAttributeReference(LogicalDiagramSchema):
    """An Attribute endpoint referenced by an explicit relationship pair."""

    id: int
    name: str
    code: str


class LogicalDiagramEdge(LogicalDiagramSchema):
    """A directed Entity relationship, optionally grounded in an Attribute pair."""

    id: str
    logical_relationship_id: int
    label: str
    inverse_label: str | None
    definition: str | None
    source_node_id: str
    target_node_id: str
    source_handle: str | None
    target_handle: str | None
    source_cardinality: LogicalDiagramCardinality | None
    target_cardinality: LogicalDiagramCardinality | None
    is_identifying: bool
    source_attribute: LogicalDiagramAttributeReference | None
    target_attribute: LogicalDiagramAttributeReference | None
    attribute_pair_ordinal: int | None


class LogicalDiagramBoundaryEndpoint(LogicalDiagramSchema):
    """A published Entity outside the requested model, without its Attributes."""

    logical_entity_id: int
    logical_entity_name: str
    logical_entity_code: str
    logical_data_model_id: int
    logical_data_model_name: str
    logical_data_model_code: str


class LogicalDiagramBoundaryReference(LogicalDiagramSchema):
    """A relationship from the requested model to a published external Entity."""

    id: str
    logical_relationship_id: int
    label: str
    inverse_label: str | None
    internal_node_id: str
    external_endpoint_role: Literal["source", "target"]
    external_endpoint: LogicalDiagramBoundaryEndpoint
    source_cardinality: LogicalDiagramCardinality | None
    target_cardinality: LogicalDiagramCardinality | None
    is_identifying: bool


class LogicalDiagramCompletenessWarning(LogicalDiagramSchema):
    """A sanitized explanation for an omitted relationship or endpoint."""

    code: Literal[
        "hidden_endpoint",
        "relationship_ownership_mismatch",
        "invalid_attribute_pair",
    ]
    message: str


class LogicalDiagramCompleteness(LogicalDiagramSchema):
    is_complete: bool
    scope: Literal["model", "one_hop"]
    warnings: list[LogicalDiagramCompletenessWarning]


class LogicalDiagramCapabilities(LogicalDiagramSchema):
    supports_external_expansion: bool
    supports_attribute_relationships: bool
    supports_composite_relationships: bool
    supports_self_relationships: bool


class LogicalDiagramSummary(LogicalDiagramSchema):
    model_entity_count: int
    model_attribute_count: int
    node_count: int
    returned_attribute_count: int
    edge_count: int
    boundary_reference_count: int


class LogicalDataModelDiagram(LogicalDiagramSchema):
    """Bounded, published-only graph projection for a Logical Data Model."""

    model: LogicalDiagramModel
    scope: Literal["model", "one_hop"]
    nodes: list[LogicalDiagramNode]
    edges: list[LogicalDiagramEdge]
    boundary_references: list[LogicalDiagramBoundaryReference]
    related_models: list[LogicalDiagramModel]
    completeness: LogicalDiagramCompleteness
    capabilities: LogicalDiagramCapabilities
    summary: LogicalDiagramSummary
