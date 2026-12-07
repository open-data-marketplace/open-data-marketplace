"""Register each searchable catalogue family once for queries, counts and filter support."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import partial
from types import MappingProxyType
from typing import Literal, get_args

from sqlalchemy.sql import Select

from app.data_products.status import DataProductStatus
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.search import queries
from app.search.queries import SearchContext
from app.search.schemas import SearchEntityType
from app.tags.entity_types import TagEntityType

SearchFilter = Literal[
    "domain",
    "application_domain",
    "source_system",
    "owner",
    "glossary",
    "linked_data_product",
    "strategy",
]
QueryBuilder = Callable[[SearchContext], Select | None]


@dataclass(frozen=True)
class SearchRegistration:
    # Discovery uses one declaration for a family's query, count and applicable refinements.
    entity_type: SearchEntityType
    count_field: str
    query_builder: QueryBuilder
    filters: frozenset[SearchFilter]
    statuses: tuple[str, ...] = ()
    tag_filters: frozenset[SearchFilter] = frozenset()

    def supports(self, dimension: SearchFilter, *, tagged: bool = False) -> bool:
        # Tag-scoped Asset context can add governance filtering without changing ordinary Asset discovery.
        return dimension in self.filters or (tagged and dimension in self.tag_filters)

    @property
    def taggable(self) -> bool:
        # Tags own their assignment vocabulary; adding search support never grants Tag support implicitly.
        return self.entity_type in {kind.value for kind in TagEntityType}


_REGISTRATIONS = (
    SearchRegistration(
        "data_asset",
        "data_assets",
        queries.asset_query,
        frozenset({"application_domain", "source_system"}),
        ("active", "deprecated", "archived", "missing"),
        frozenset({"domain"}),
    ),
    SearchRegistration(
        "data_product",
        "data_products",
        queries.product_query,
        frozenset({"domain", "owner"}),
        get_args(DataProductStatus),
    ),
    SearchRegistration(
        "business_term",
        "business_terms",
        queries.term_query,
        frozenset({"domain", "owner", "glossary"}),
        ("draft", "published"),
    ),
    SearchRegistration(
        "critical_data_element",
        "critical_data_elements",
        queries.cde_query,
        frozenset({"domain", "owner"}),
        ("PROPOSED", "APPROVED", "RETIRED"),
    ),
    SearchRegistration(
        "domain", "domains", queries.domain_query, frozenset({"domain", "owner"})
    ),
    SearchRegistration(
        "use_case",
        "use_cases",
        queries.use_case_query,
        frozenset({"domain", "owner", "linked_data_product", "strategy"}),
        ("proposed", "active", "retired"),
    ),
    SearchRegistration(
        "glossary", "glossaries", queries.glossary_query, frozenset({"domain", "owner"})
    ),
    SearchRegistration("user", "users", queries.user_query, frozenset({"domain"})),
    SearchRegistration(
        "logical_data_model",
        "logical_data_models",
        partial(queries.logical_query, concept=LogicalDataModel),
        frozenset({"domain", "application_domain"}),
        ("published",),
    ),
    SearchRegistration(
        "logical_entity",
        "logical_entities",
        partial(queries.logical_query, concept=LogicalEntity),
        frozenset({"domain", "application_domain"}),
        ("published",),
    ),
    SearchRegistration(
        "logical_attribute",
        "logical_attributes",
        partial(queries.logical_query, concept=LogicalAttribute),
        frozenset({"domain", "application_domain"}),
        ("published",),
    ),
    SearchRegistration(
        "business_rule",
        "business_rules",
        queries.rule_query,
        frozenset({"domain", "owner"}),
        ("draft", "published", "retired"),
    ),
)

# Stable registration order preserves grouped discovery and suggestions; callers cannot mutate the catalogue.
SEARCH_REGISTRY: Mapping[SearchEntityType, SearchRegistration] = MappingProxyType(
    {entry.entity_type: entry for entry in _REGISTRATIONS}
)
ENTITY_TYPES: tuple[SearchEntityType, ...] = tuple(SEARCH_REGISTRY)
# Existing retrieval callers keep these derived views without maintaining a second type/status list.
COUNT_FIELDS = {kind: entry.count_field for kind, entry in SEARCH_REGISTRY.items()}
STATUS_VALUES = {
    kind: entry.statuses for kind, entry in SEARCH_REGISTRY.items() if entry.statuses
}
