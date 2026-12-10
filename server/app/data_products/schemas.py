from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.assets.schemas import AssetRead
from app.data_products.compatibility_model import CompatibilityStatus
from app.data_products.detail_schemas import ProductMajorSummary
from app.data_products.okf_assets import DataFormat
from app.data_products.status import DataProductStatus


class DataProductQualitySummary(BaseModel):
    """Expose the shared Asset-based quality decision on catalogue rows."""

    score: Decimal | None
    rag_status: Literal["green", "amber", "red", "unknown"]
    total_assets: int
    assessed_assets: int
    unassessed_assets: int
    asset_coverage: Decimal
    coverage: Decimal
    total_checks: int
    passed_checks: int
    warned_checks: int
    failed_checks: int
    error_checks: int
    last_assessed_at: datetime | None


class DataProductQualityCounts(BaseModel):
    """Summarize quality statuses across the active non-quality catalogue scope."""

    green: int
    amber: int
    red: int
    unknown: int


class DataProductDefinitionSuggestionRequest(BaseModel):
    """Provide the current form context for a new or existing Data Product."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    product_id: int | None = Field(default=None, gt=0)
    domain_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=255)
    domain_name: str = Field(min_length=1, max_length=255)
    domain_description: str = Field(max_length=65_535)
    existing_definition: str = Field(default="", max_length=65_535)


class DataProductDefinitionSuggestionResponse(BaseModel):
    """Return one editable suggestion without writing Product metadata."""

    definition: str = Field(min_length=1, max_length=10_000)


class DataProductMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_format: DataFormat = "structured"
    name: str = Field(min_length=1, max_length=255)
    definition: str = Field(min_length=1)
    type: Literal["source-system aligned", "subject-oriented", "use case-specific"]
    update_frequency: Literal[
        "real-time", "hourly", "daily", "weekly", "monthly", "one-off extract"
    ]
    data_product_owner_id: int = Field(gt=0)
    domain_id: int = Field(gt=0)
    certification_status: StrictBool
    icon: str = Field(default="database", min_length=1, max_length=64)


class DataProductWrite(DataProductMetadata):
    # Internal and human UI workflows retain an explicit working lifecycle.
    status: DataProductStatus = "published"


class DataProductCreate(DataProductWrite):
    """Independent creation defaults to Published; a predecessor stages a fresh Build major proposal."""

    predecessor_id: int | None = Field(
        default=None,
        gt=0,
        description="Predecessor major-version Data Product entry ID, not a release row. Creates a separate Build proposal using the existing fresh ownership workflow. Omitted status follows that proposal workflow; an explicit status must be build.",
    )
    exposed_asset_ids: list[int] | None = Field(
        default=None, min_length=1, max_length=500
    )

    @field_validator("exposed_asset_ids")
    @classmethod
    def unique_outputs(cls, ids: list[int] | None) -> list[int] | None:
        if ids is not None and (
            any(value <= 0 for value in ids) or len(set(ids)) != len(ids)
        ):
            raise ValueError("Select unique positive output Asset IDs")
        return ids


class DataProductApiCreate(DataProductMetadata):
    # Programmatic creation publishes; explicit predecessor selection stages the separate ownership proposal.
    predecessor_id: int | None = Field(default=None, gt=0)
    exposed_asset_ids: list[int] | None = Field(
        default=None, min_length=1, max_length=500
    )

    _unique_outputs = field_validator("exposed_asset_ids")(
        DataProductCreate.unique_outputs.__func__
    )


class DataProductResponse(DataProductWrite):
    @field_validator("data_format", mode="before")
    @classmethod
    def legacy_format(cls, value: str | None) -> str:
        # Legacy projections may have no stored format; they describe structured products.
        return "structured" if value is None else value

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    ownership_acknowledged: bool
    pending_data_product_owner_id: int | None = None
    pending_owner_acknowledged: bool = False
    ownership_acknowledgement_motivation: str | None = None
    id: int
    last_updated: datetime
    family_id: int
    family_public_id: str | None = None
    major_version: int
    predecessor_id: int | None = None
    publication_method: Literal["steward_ui", "programmatic"]
    current_published_version: str | None = None
    compatibility_status: CompatibilityStatus = "not_assessed"
    compatibility_version: str | None = None
    compatibility_checked_at: datetime | None = None
    proposed_version: str | None = None
    creation_method_known: bool = False
    status: DataProductStatus = Field()
    icon: str = Field()


class DataProductDetailResponse(DataProductResponse):
    # A single advisory score describes the exact revision returned by the detail read.
    review_score: float | None = Field(
        ge=1.0,
        le=10.0,
        description="Advisory average for the current Data Product revision on a 1.0–10.0 scale; null until its review is completed.",
    )


class DataProductApiUpdate(BaseModel):
    """Partial edits preserve every omitted field, including the Marketplace lifecycle."""

    model_config = ConfigDict(extra="forbid")

    data_format: DataFormat | None = None
    clear_assets_for_format_change: StrictBool = False
    name: str | None = Field(default=None, min_length=1, max_length=255)
    definition: str | None = Field(default=None, min_length=1)
    type: (
        Literal["source-system aligned", "subject-oriented", "use case-specific"] | None
    ) = None
    update_frequency: (
        Literal["real-time", "hourly", "daily", "weekly", "monthly", "one-off extract"]
        | None
    ) = None
    data_product_owner_id: int | None = Field(default=None, gt=0)
    domain_id: int | None = Field(default=None, gt=0)
    certification_status: StrictBool | None = None
    icon: str | None = Field(default=None, min_length=1, max_length=64)
    publication_version: str | None = Field(
        default=None,
        pattern=r"^[1-9][0-9]*\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$",
        max_length=64,
    )

    @model_validator(mode="after")
    def supplied_fields_are_not_null(self) -> Self:
        # Omission preserves a value; null cannot erase required Product metadata.
        if any(
            getattr(self, field) is None
            for field in self.model_fields_set - {"publication_version"}
        ):
            raise ValueError("Supplied Data Product fields must not be null")
        return self


class DataProductUpdate(DataProductApiUpdate):
    # Browser working-state and forward lifecycle changes use the explicitly human UI adapter.
    status: DataProductStatus | None = None


class DataProductOwnerTransferRequest(BaseModel):
    # The server derives the Product and requesting actor; only an enabled human may be nominated.
    model_config = ConfigDict(extra="forbid")
    data_product_owner_id: int = Field(gt=0)


class DataProductDiscoveryItem(DataProductResponse):
    """Include display metadata without loading the full domain or user directory."""

    domain_name: str
    owner_name: str
    data_quality: DataProductQualitySummary | None = None
    environment: str = "catalog"
    asset_count: int = 0
    predecessor: ProductMajorSummary | None = None
    classification_code: str = "UNCLASSIFIED"
    current_release_id: int | None = None
    declaration_available: bool | None = None
    can_view_declaration: bool = False
    can_edit: bool = False
    can_delete: bool = False
    can_create_major: bool = False


class DataProductCatalogSummary(BaseModel):
    # Counts describe matching major entries, including working entries with a known creation route.
    entries: int = 0
    published: int = 0
    steward_created: int = 0
    programmatic_created: int = 0


class DataProductFamilyGroup(BaseModel):
    # A display heading groups matching entries by durable family and environment, never by product name.
    family_id: int
    environment: str
    label: str
    matching_entries: int


class DataProductDomainCount(BaseModel):
    """Count catalogue products per domain without transferring their records."""

    id: int
    name: str
    count: int


class DataProductFacets(BaseModel):
    """Keep filter counts independent of the current result page and selected filters."""

    domains: list[DataProductDomainCount]
    statuses: dict[str, int]
    types: dict[str, int]
    certifications: dict[str, int]


class DataProductDiscoveryPage(BaseModel):
    """Return one bounded page together with catalogue-wide filter counts."""

    items: list[DataProductDiscoveryItem]
    total: int
    catalogue_total: int
    facets: DataProductFacets
    quality_counts: DataProductQualityCounts | None = None
    summary: DataProductCatalogSummary = Field(
        default_factory=DataProductCatalogSummary
    )
    family_count: int = 0
    groups: list[DataProductFamilyGroup] = Field(default_factory=list)
    pagination_total: int = 0
    pagination_unit: Literal["entries", "families"] = "entries"


class DataProductAssetLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: int = Field(gt=0)


class DataProductUseCaseLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    use_case_id: int = Field(gt=0)


class DataProductBusinessTermLinkRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    business_term_id: int = Field(gt=0)


class DataProductBusinessTermResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    data_product_id: int
    business_term_id: int
    business_term_name: str
    business_term_definition: str
    glossary_id: int
    state: Literal["draft", "published", "retired"]
    pending_retirement: bool
    introduced_revision_id: int | None
    retired_revision_id: int | None
    created_by_user_id: int
    updated_by_user_id: int
    row_version: int
    created_at: datetime
    updated_at: datetime


class DataProductAssetResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    asset: AssetRead
    asset_type_name: str
    source_system_name: str | None
    sibling_data_products: list[ProductMajorSummary] = Field(default_factory=list)


class DataProductAssetPageResponse(BaseModel):
    items: list[DataProductAssetResponse]
    total: int
    # Clients display the same history-based removal policy enforced by every mutation.
    removal_allowed: bool
    removal_blocked_reason: str | None
    publication_required: bool


class AvailableDataProductAssetResponse(AssetRead):
    bundle_location: list[str] | None = None
    marker_files: list[str] | None = None
    assigned_product_family_id: int | None = None
    source_system_type: str | None = None
    asset_type_name: str
    source_system_name: str | None
    assigned_data_product_id: int | None = None
    membership_allowed: bool | None = None
    assigned_data_product_name: str | None = None


class ProductAssetSource(BaseModel):
    id: int
    name: str
    source_type: str


class AvailableDataProductAssetPageResponse(BaseModel):
    items: list[AvailableDataProductAssetResponse]
    total: int
    sources: list[ProductAssetSource] | None = None


class DataProductOwnershipTask(BaseModel):
    """Show an ownership action with its completion dates and current product details."""

    task_id: int
    id: int
    name: str
    domain_name: str
    status: Literal["pending", "completed"]
    assigned_at: datetime | None
    completed_at: datetime | None


class DataProductOwnershipTaskSummary(BaseModel):
    open: int
    completed: int


class DataProductOwnershipAcknowledgement(BaseModel):
    """Record why the assigned owner accepts responsibility for a Data Product."""

    model_config = ConfigDict(extra="forbid")

    motivation: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]


class DataProductOwnershipTaskPage(BaseModel):
    """Page ownership requests separately from historical contract approvals."""

    items: list[DataProductOwnershipTask]
    total: int


class DataProductPredecessorChoice(BaseModel):
    """Bounded picker evidence for a predecessor authorized to create its immediate successor."""

    id: int
    name: str
    current_published_version: str
    proposed_version: str
    domain_id: int
    domain_name: str
    environment: str


class DataProductPredecessorPage(BaseModel):
    items: list[DataProductPredecessorChoice]
    total: int
    offset: int
    limit: int
