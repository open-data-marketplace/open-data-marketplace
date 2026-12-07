"""Read-only identities, properties and explicit mappings for logical concepts."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.logical_data_models.model import LogicalMappingType
from app.logical_data_models.schemas import (
    LogicalAttributeBrowseItem,
    LogicalDiagramModel,
    LogicalEntityBrowseItem,
    LogicalEntityBrowseReference,
)


class LogicalDetailDomain(BaseModel):
    """An assigned domain's catalogue identity, without its management metadata."""

    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class LogicalDetailModel(LogicalDiagramModel):
    """The containing model supplies version and governance context."""

    data_domain: LogicalDetailDomain | None
    application_domain: LogicalDetailDomain | None


class LogicalDetailMapping(BaseModel):
    """An active, readable mapping to one business concept or physical Asset."""

    id: int
    name: str
    kind: Literal[
        "business_object",
        "business_attribute",
        "table",
        "view",
        "column",
    ]
    context: str | None
    qualified_name: str | None
    mapping_type: LogicalMappingType


class LogicalDetailMappingPage(BaseModel):
    """Counts and paging include only the mappings readable by this visitor."""

    items: list[LogicalDetailMapping]
    total: int
    offset: int
    limit: int


class LogicalConceptDetail(BaseModel):
    """Shared model context and separately paged representation and implementation."""

    can_edit_links: bool = False
    model: LogicalDetailModel
    business_mappings: LogicalDetailMappingPage
    physical_mappings: LogicalDetailMappingPage
    created_at: datetime
    updated_at: datetime


class LogicalEntityDetail(LogicalEntityBrowseItem, LogicalConceptDetail):
    """An Entity's definition and published Attribute counts."""


class LogicalAttributeDetail(LogicalAttributeBrowseItem, LogicalConceptDetail):
    """An Attribute's stored properties and containing Entity."""

    entity: LogicalEntityBrowseReference
