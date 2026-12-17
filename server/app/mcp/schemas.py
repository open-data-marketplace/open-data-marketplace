from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.assets.lineage_schemas import LineageLevel, LineageTraversalDirection
from app.assets.lineage_service import MAX_LINEAGE_DEPTH
from app.assets.model import AssetStatus
from app.assets.schemas import AssetOwnership, AssetTypeSummary
from app.business_terms.asset_mapping_service import MappedAssetReference
from app.business_values.schemas import BusinessValueResponse
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.data_management_maturity.metric_catalogue import MetricDefinition
from app.data_management_maturity.metric_measurement import (
    SharedMetricInput,
    SharedMetricPopulationPage,
    SharedMetricResult,
)
from app.data_products.status import DataProductStatus
from app.mcp.config import settings
from app.source_systems.schemas import SourceSystemSummary
from app.use_cases.schemas import UseCaseResponse, UseCaseWrite
from app.use_cases.strategic_definitions import (
    StrategicDriverCode,
    StrategicImportanceFilter,
)
from app.use_cases.strategic_schemas import StrategicAssessmentResponse

McpEntityType = Literal[
    "data_product", "use_case", "business_term", "glossary", "data_asset"
]
EntityReferenceType = Literal[
    "data_product",
    "use_case",
    "business_term",
    "glossary",
    "data_asset",
    "domain",
    "source_system",
    "critical_data_element",
]
TraversalDirection = Literal["incoming", "outgoing", "both"]
PositiveId = Annotated[int, Field(gt=0)]
RelationshipTypeName = Annotated[str, Field(min_length=1, max_length=100)]


class CreateUseCaseInput(UseCaseWrite):
    # Callers keep this UUID for one creation intent, including retries after an uncertain response.
    request_id: UUID | None = None


class CreateUseCaseResponse(UseCaseResponse):
    """Return the saved Use Case and its Marketplace detail link."""

    url: str


class SearchDataProductsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=settings.max_query_length)
    domain_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    owner_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    statuses: list[DataProductStatus] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    limit: int = Field(
        default=settings.default_search_limit, ge=1, le=settings.max_search_limit
    )
    offset: int = Field(default=0, ge=0)


AssetSearchText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=settings.max_query_length
    ),
]


class SearchSourceSystemsInput(BaseModel):
    """Find recorded Source systems before selecting their technical Assets."""

    model_config = ConfigDict(extra="forbid")

    source_system_name: AssetSearchText | None = None
    application_owner_name: AssetSearchText | None = Field(
        default=None,
        description="Literal substring of an Application owner's full name or username.",
    )
    limit: int = Field(
        default=settings.default_search_limit, ge=1, le=settings.max_search_limit
    )
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def require_selector(self) -> Self:
        # Avoid unscoped catalogue scans when resolving an application or its accountable owner.
        if self.source_system_name is None and self.application_owner_name is None:
            raise ValueError("Supply a source system name or application owner name")
        return self


class AssetProductExpansion(BaseModel):
    """Bounded Product context shared by Asset discovery and direct reads."""

    model_config = ConfigDict(extra="forbid")

    version: Literal["bounded-v1"] = "bounded-v1"
    included: bool = True
    offset: int = Field(default=0, ge=0, le=2**31 - 1)
    limit: int = Field(
        default=min(25, settings.max_returned_relationships),
        ge=1,
        le=min(50, settings.max_returned_relationships),
    )


class SearchAssetsInput(BaseModel):
    """Find lineage starting points by catalogue wording or explicit linked identities."""

    model_config = ConfigDict(extra="forbid")

    asset_name: AssetSearchText | None = Field(
        default=None,
        description="Literal substring of the technical, display or qualified Asset name.",
    )
    source_system_name: AssetSearchText | None = Field(
        default=None,
        description="Literal substring of the recorded Source system name.",
    )
    source_system_id: PositiveId | None = None
    data_product_name: AssetSearchText | None = Field(
        default=None,
        description="Literal substring of a directly associated Data Product name; multiple matches are returned.",
    )
    data_product_id: PositiveId | None = None
    asset_type: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
        ]
        | None
    ) = Field(
        default=None,
        description="Optional Asset type code, for example table or column.",
    )
    limit: int = Field(
        default=settings.default_search_limit, ge=1, le=settings.max_search_limit
    )
    offset: int = Field(default=0, ge=0)
    product_relationships: AssetProductExpansion = Field(
        default_factory=AssetProductExpansion,
        description="Bounded Product page per Asset; omitted controls use the default page. Product definitions are excluded.",
    )

    @model_validator(mode="after")
    def require_selector(self) -> Self:
        # A caller supplies an asset name or business/source scope instead of scanning everything.
        if not any(
            value is not None
            for value in (
                self.asset_name,
                self.source_system_name,
                self.source_system_id,
                self.data_product_name,
                self.data_product_id,
            )
        ):
            raise ValueError(
                "Supply an asset name, source system name/ID or data product name/ID"
            )
        return self


class GetDataProductInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_product_id: int = Field(gt=0)
    include_relationships: bool = True
    include_owners: bool = True
    include_business_terms: bool = True
    include_data_assets: bool = True
    use_cases_offset: int = Field(default=0, ge=0)
    business_terms_offset: int = Field(default=0, ge=0)
    data_assets_offset: int = Field(default=0, ge=0)
    relationship_limit: int = Field(
        default=min(50, settings.max_returned_relationships),
        ge=1,
        le=settings.max_returned_relationships,
    )


class GetLineageInput(BaseModel):
    """Explore recorded table or column dependencies within existing safety limits."""

    model_config = ConfigDict(extra="forbid")

    asset_id: int = Field(gt=0, le=2**31 - 1)
    direction: LineageTraversalDirection = "both"
    depth: int = Field(default=2, ge=1, le=MAX_LINEAGE_DEPTH)
    level: LineageLevel = "table"


class SearchUseCasesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategic_importances: list[StrategicImportanceFilter] | None = Field(
        default=None, max_length=5
    )
    strategic_drivers: list[StrategicDriverCode] | None = Field(
        default=None, max_length=7
    )
    query: str = Field(min_length=1, max_length=settings.max_query_length)
    domain_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    statuses: list[Literal["proposed", "active", "retired"]] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    owner_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    linked_data_product_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    limit: int = Field(
        default=settings.default_search_limit, ge=1, le=settings.max_search_limit
    )
    offset: int = Field(default=0, ge=0)


class SearchBusinessTermsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=settings.max_query_length)
    domain_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    glossary_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    statuses: list[Literal["draft", "published"]] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    owner_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    include_synonyms: bool = True
    limit: int = Field(
        default=settings.default_search_limit, ge=1, le=settings.max_search_limit
    )
    offset: int = Field(default=0, ge=0)


class GetRelatedEntitiesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity_type: McpEntityType
    entity_id: int = Field(gt=0)
    target_entity_types: list[McpEntityType] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    relationship_types: list[RelationshipTypeName] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    direction: TraversalDirection = "both"
    max_depth: int = Field(default=1, ge=1, le=settings.max_relationship_depth)
    max_entities: int = Field(
        default=min(50, settings.max_traversed_entities),
        ge=1,
        le=settings.max_traversed_entities,
    )
    max_relationships: int = Field(
        default=min(100, settings.max_returned_relationships),
        ge=1,
        le=settings.max_returned_relationships,
    )


class GetGlossaryContextInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=settings.max_query_length)
    domain_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    glossary_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    include_related_terms: bool = True
    include_linked_entities: bool = True
    limit: int = Field(
        default=min(settings.default_search_limit, 30, settings.max_search_limit),
        ge=1,
        le=min(30, settings.max_search_limit),
    )


class PaginationMetadata(BaseModel):
    offset: int
    limit: int
    returned: int
    total: int
    has_more: bool


class OwnerSummary(BaseModel):
    user_id: int
    display_name: str
    ownership_type: str | None = None


class SourceSystemSearchItem(BaseModel):
    # Connection configuration is deliberately absent from this discovery contract.
    entity_type: Literal["source_system"] = "source_system"
    id: int
    code: str
    name: str
    source_type: str
    description: str | None
    environment: str | None
    is_active: bool
    application_owner: OwnerSummary | None
    asset_count: int
    created_at: datetime
    updated_at: datetime
    url: str


class SearchSourceSystemsResponse(BaseModel):
    items: list[SourceSystemSearchItem]
    pagination: PaginationMetadata
    filters_applied: dict[str, object]


class EntityReference(BaseModel):
    id: int
    entity_type: EntityReferenceType
    name: str
    description: str | None = None
    domain_id: int | None = None
    domain_name: str | None = None
    url: str


class DataProductSummary(EntityReference):
    entity_type: Literal["data_product"] = "data_product"
    status: DataProductStatus
    product_type: str
    owner: OwnerSummary
    matching_fields: list[str] | None = None
    family_id: int | None = None
    family_public_id: str | None = None
    major_version: int = 1
    predecessor_id: int | None = None
    publication_method: Literal["steward_ui", "programmatic"] = "steward_ui"
    current_published_version: str | None = None


class RelationshipMetadata(BaseModel):
    """Completeness concerns readable records only; filtering never reveals hidden existence."""

    included: bool
    complete: bool | None = Field(
        description="True only when this response contains the whole authorized eligible relationship from offset zero; null when not requested."
    )
    returned: int
    total: int | None
    offset: int
    limit: int
    has_more: bool | None
    next_offset: int | None
    completeness_scope: Literal["authorized_population"] = "authorized_population"
    authorization_filtered: bool = Field(
        description="A permission filter applies; this does not assert that hidden records exist."
    )
    inaccessible_records: Literal["not_disclosed", "none"] = Field(
        description="Hidden counts, identities and presence are not disclosed when filtering applies."
    )


class DataProductDetail(DataProductSummary):
    owner: OwnerSummary | None
    update_frequency: str
    certification_status: bool
    linked_use_cases: list[EntityReference] = Field(default_factory=list)
    linked_business_terms: list[EntityReference] = Field(default_factory=list)
    linked_data_assets: list[EntityReference] = Field(default_factory=list)
    linked_use_cases_meta: RelationshipMetadata | None = None
    linked_business_terms_meta: RelationshipMetadata | None = None
    linked_data_assets_meta: RelationshipMetadata | None = None


class AssetSearchDataProduct(BaseModel):
    # Product ownership stays distinct from direct or inherited technical Asset ownership.
    id: int
    name: str
    definition: None = None
    definition_included: Literal[False] = Field(
        default=False,
        description="False means the entire definition was omitted by bounded-v1, not that it is empty.",
    )
    owner: OwnerSummary


class AssetSearchItem(BaseModel):
    entity_type: Literal["data_asset"] = "data_asset"
    id: int
    name: str
    display_name: str | None
    definition: str | None
    external_qualified_name: str | None
    asset_type: AssetTypeSummary
    status: AssetStatus
    source_system: SourceSystemSummary | None
    data_product: AssetSearchDataProduct | None
    data_products: list[AssetSearchDataProduct] = Field(default_factory=list)
    product_projection: Literal["bounded-v1"] = "bounded-v1"
    data_products_meta: RelationshipMetadata | None = None
    data_owner_id: int | None
    ownership: AssetOwnership
    lineage_levels: list[LineageLevel] = Field(
        description="Supported data_asset_get_lineage levels; this does not assert that lineage edges exist."
    )
    created_at: datetime
    updated_at: datetime
    url: str


class SearchAssetsResponse(BaseModel):
    items: list[AssetSearchItem]
    pagination: PaginationMetadata
    filters_applied: dict[str, object]


class SearchDataProductsResponse(BaseModel):
    # An empty authorized page still returns the applied query and pagination metadata.
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "query": "Finance",
                    "items": [],
                    "pagination": {
                        "offset": 0,
                        "limit": 10,
                        "returned": 0,
                        "total": 0,
                        "has_more": False,
                    },
                    "filters_applied": {},
                }
            ]
        }
    )
    query: str
    items: list[DataProductSummary]
    pagination: PaginationMetadata
    filters_applied: dict[str, object]


class UseCaseSummary(EntityReference, StrategicAssessmentResponse):
    entity_type: Literal["use_case"] = "use_case"
    business_objective: str
    status: Literal["proposed", "active", "retired"]
    owner: OwnerSummary
    matching_fields: list[str] | None = None
    linked_data_products: list[EntityReference] = Field(default_factory=list)
    # Saved benefits retain their measurement, recurrence and provenance rather than a legacy narrative.
    business_values: list[BusinessValueResponse] = Field(default_factory=list)
    business_values_truncated: bool = False


class SearchUseCasesResponse(BaseModel):
    query: str
    items: list[UseCaseSummary]
    pagination: PaginationMetadata
    filters_applied: dict[str, object]


class BusinessTermSummary(EntityReference):
    entity_type: Literal["business_term"] = "business_term"
    glossary_id: int
    glossary_name: str
    status: Literal["draft", "published"]
    synonyms: list[str] = Field(default_factory=list)
    owner: OwnerSummary
    matching_fields: list[str] | None = None


class SearchBusinessTermsResponse(BaseModel):
    query: str
    items: list[BusinessTermSummary]
    pagination: PaginationMetadata
    filters_applied: dict[str, object]


class RelationshipNode(BaseModel):
    id: str
    entity_id: int
    entity_type: McpEntityType
    name: str
    description: str | None = None
    domain_id: int | None = None
    domain_name: str | None = None
    url: str


class RelationshipEdge(BaseModel):
    id: str
    source_id: str
    source_type: McpEntityType
    target_id: str
    target_type: McpEntityType
    relationship_type: str
    relationship_label: str | None = None
    direction: Literal["incoming", "outgoing"]


class RelatedEntitiesResponse(BaseModel):
    scope_limited: bool = False
    scope_domain_id: int | None = None
    root: RelationshipNode
    nodes: list[RelationshipNode]
    edges: list[RelationshipEdge]
    depth_reached: int
    truncated: bool
    warnings: list[str] = Field(default_factory=list)


class GlossaryTermContext(BaseModel):
    term: EntityReference
    definition: str | None = None
    synonyms: list[str] = Field(default_factory=list)
    glossary: EntityReference | None = None
    domain: EntityReference | None = None
    related_terms: list[EntityReference] = Field(default_factory=list)
    linked_data_products: list[EntityReference] = Field(default_factory=list)
    linked_use_cases: list[EntityReference] = Field(default_factory=list)


class GlossaryContextResponse(BaseModel):
    query: str
    matches: list[GlossaryTermContext]
    ambiguous: bool
    warnings: list[str] = Field(default_factory=list)


class GetBusinessTermInput(BaseModel):
    # Stable IDs avoid guessing between similarly named business definitions.
    model_config = ConfigDict(extra="forbid")
    business_term_id: int = Field(gt=0)
    include_mapped_assets: bool = False
    mapped_assets_offset: int = Field(default=0, ge=0)
    mapped_assets_limit: int = Field(default=25, ge=1, le=50)


class GetUseCaseInput(BaseModel):
    # Read a single known Use Case without accepting caller authority in the input.
    model_config = ConfigDict(extra="forbid")
    use_case_id: int = Field(gt=0)


class GetAssetInput(BaseModel):
    # Asset metadata reads do not imply permission to execute lineage or query its source.
    model_config = ConfigDict(extra="forbid")
    asset_id: int = Field(gt=0)


class GetAssetProjectionInput(GetAssetInput):
    """Bounded MCP relationship controls; native detail selectors carry only Asset identity."""

    product_relationships: AssetProductExpansion = Field(
        default_factory=AssetProductExpansion,
        description="Bounded Product page, with continuation from data_products_meta.next_offset; omitted controls use the default page.",
    )


class GetSourceSystemInput(BaseModel):
    # Source-system identifiers expose descriptive metadata, never connection configuration.
    model_config = ConfigDict(extra="forbid")
    source_system_id: int = Field(gt=0)


class BusinessTermDetail(BusinessTermSummary):
    # Serve the canonical revision's definition and explicit lifecycle context.
    definition: str
    archived: bool
    version: int
    created_at: datetime
    updated_at: datetime
    mapped_assets: list[MappedAssetReference] = Field(default_factory=list)
    mapped_assets_meta: RelationshipMetadata | None = None
    mapping_basis: Literal["explicit_business_term_asset_mapping"] | None = None
    mapped_assets_with_active_checks: int | None = None


class UseCaseDetail(EntityReference, StrategicAssessmentResponse):
    entity_type: Literal["use_case"] = "use_case"
    business_objective: str
    status: Literal["proposed", "active", "retired"]
    owner: OwnerSummary
    # Business objectives explain why a Use Case needs data.
    type: Literal["offensive", "defensive"]
    # Bound benefit context and explicitly disclose when further records exist in the application.
    business_values: list[BusinessValueResponse] = Field(default_factory=list)
    business_values_truncated: bool = False
    created_at: datetime
    updated_at: datetime


class SearchCriticalDataElementsInput(BaseModel):
    # A bounded read request discovers governance designations without granting lifecycle authority.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=settings.max_query_length)
    domain_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    owner_ids: list[PositiveId] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    statuses: list[CDEStatus] | None = Field(
        default=None, max_length=settings.max_filter_list_length
    )
    limit: int = Field(
        default=settings.default_search_limit, ge=1, le=settings.max_search_limit
    )
    offset: int = Field(default=0, ge=0)


class CriticalDataElementSearchItem(BaseModel):
    # Summaries describe the existing Term designation; they carry no account secrets or write capability.
    entity_type: Literal["critical_data_element"] = "critical_data_element"
    id: int
    business_term_name: str
    business_term_id: int | None = None
    scope: Literal["ENTERPRISE", "DOMAIN"]
    domain_id: int | None
    domain_name: str | None
    criticality: Criticality
    status: CDEStatus
    justification: str
    owner: OwnerSummary | None
    updated_at: datetime | None
    url: str


class SearchCriticalDataElementsResponse(BaseModel):
    # Match the existing MCP search envelope and authoritative pagination metadata.
    query: str
    items: list[CriticalDataElementSearchItem]
    pagination: PaginationMetadata
    filters_applied: dict[str, object]


class GetSharedMetricInput(SharedMetricInput):
    """Optional exact population navigation uses the existing measurement's scope."""

    records_population: Literal["numerator", "denominator"] | None = None
    records_offset: int = Field(default=0, ge=0)
    records_limit: int = Field(default=5, ge=1, le=50)


class SharedMetricDetail(SharedMetricResult):
    definition: MetricDefinition | None = None
    records_page: SharedMetricPopulationPage | None = None
