from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

SearchEntityType = Literal[
    "data_asset",
    "data_product",
    "business_term",
    "critical_data_element",
    "domain",
    "use_case",
    "glossary",
    "user",
    "logical_data_model",
    "logical_entity",
    "logical_attribute",
    "business_rule",
]


class CatalogueResultItem(BaseModel):
    # Search and confidentiality discovery share safe catalogue summary fields.
    id: int
    title: str
    subtitle: str | None = None
    description: str | None = None
    domain_id: int | None = None
    domain_name: str | None = None
    source_system_id: int | None = None
    source_system_name: str | None = None
    status: str | None = None
    owner_id: int | None = None
    owner_name: str | None = None
    entity_subtype: str | None = None
    updated_at: datetime | None = None


class SearchResultItem(CatalogueResultItem):
    entity_type: SearchEntityType
    # Logical concept links include their Model and exact concept identity.
    logical_model_id: int | None = None


class SearchFilterOption(BaseModel):
    id: int
    label: str
    count: int


class SearchStatusOption(BaseModel):
    value: str
    count: int


class SearchFacets(BaseModel):
    # Application context is a separate filter vocabulary from governance Data Domains.
    application_domains: list[SearchFilterOption] = Field(default_factory=list)
    domains: list[SearchFilterOption]
    source_systems: list[SearchFilterOption]
    owners: list[SearchFilterOption]
    statuses: list[SearchStatusOption]


class SearchCounts(BaseModel):
    # Additive counts keep existing scoped discovery callers compatible.
    logical_data_models: int = 0
    logical_entities: int = 0
    logical_attributes: int = 0
    business_rules: int = 0
    data_assets: int
    data_products: int
    critical_data_elements: int
    business_terms: int
    domains: int
    use_cases: int
    glossaries: int
    users: int


class SearchResponse(BaseModel):
    query: str
    total: int
    counts: SearchCounts
    results: list[SearchResultItem]
    facets: SearchFacets
