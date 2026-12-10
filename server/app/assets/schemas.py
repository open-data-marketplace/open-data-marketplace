from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.assets.model import (
    AssetOrigin,
    AssetStatus,
    AttributeDataType,
    ManualAssetStatus,
)
from app.source_systems.schemas import HttpUrlText, SourceSystemSummary

AssetTypeCode = Annotated[
    str,
    StringConstraints(min_length=1, max_length=100, pattern=r"^[a-z][a-z0-9_]*$"),
]
Name = Annotated[str, StringConstraints(min_length=1, max_length=255)]
# Display ordering is stored in a signed MySQL INT; reject overflow before saving metadata.
SortOrder = Annotated[int, Field(ge=-(2**31), le=2**31 - 1)]


class AssetTypeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: AssetTypeCode
    name: Name
    description: str | None = None
    icon: Annotated[str, StringConstraints(max_length=100)] | None = None
    is_active: bool = True
    sort_order: SortOrder = 0


class AssetTypeUpdate(BaseModel):
    """Partial update; omitted fields are unchanged. `code` is stable."""

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    description: str | None = None
    icon: Annotated[str, StringConstraints(max_length=100)] | None = None
    is_active: bool | None = None
    sort_order: SortOrder | None = None


class AssetTypeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    code: str
    name: str
    description: str | None
    icon: str | None
    is_active: bool
    is_system_default: bool
    sort_order: int
    created_at: datetime
    updated_at: datetime


class AssetTypeListItem(AssetTypeRead):
    asset_count: int


class AssetTypePageResponse(BaseModel):
    items: list[AssetTypeListItem]
    total: int


class AssetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_type_id: int = Field(gt=0)
    name: Name
    display_name: Name | None = None
    description: str | None = None
    status: ManualAssetStatus = "active"
    source_system_id: int | None = Field(default=None, gt=0)
    data_owner_id: int | None = Field(default=None, gt=0)
    external_id: (
        Annotated[str, StringConstraints(min_length=1, max_length=255)] | None
    ) = None
    external_qualified_name: (
        Annotated[str, StringConstraints(min_length=1, max_length=700)] | None
    ) = None
    external_url: HttpUrlText | None = None
    metadata_json: dict[str, Any] | None = None


class AssetUpdate(BaseModel):
    """Partial update; omitted fields are unchanged, explicit null clears."""

    model_config = ConfigDict(extra="forbid")

    asset_type_id: int | None = Field(default=None, gt=0)
    name: Name | None = None
    display_name: Name | None = None
    description: str | None = None
    status: ManualAssetStatus | None = None
    source_system_id: int | None = Field(default=None, gt=0)
    data_owner_id: int | None = Field(default=None, gt=0)
    external_id: (
        Annotated[str, StringConstraints(min_length=1, max_length=255)] | None
    ) = None
    external_qualified_name: (
        Annotated[str, StringConstraints(min_length=1, max_length=700)] | None
    ) = None
    external_url: HttpUrlText | None = None
    metadata_json: dict[str, Any] | None = None


class AssetRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    # Resolution fields explain inherited assignments and cannot enter generic update schemas.
    data_domain_id: int | None = None
    assignment_mode: str = "inherited"
    filter_group_id: int | None = None
    filter_group_policy_id: int | None = None
    filter_group_rule_index: int | None = None
    effective_data_domain_id: int | None = None
    resolved_domain_kind: str = "enterprise_shared"
    assignment_origin: str = "source_default"
    assignment_policy_id: int | None = None
    assignment_rule_id: int | None = None
    assignment_resolved_at: datetime | None = None
    discovery_container_id: int | None = None
    scan_eligible: bool = True
    id: int
    asset_type_id: int
    name: str
    display_name: str | None
    description: str | None
    status: AssetStatus
    origin: AssetOrigin
    source_system_id: int | None
    data_owner_id: int | None = None
    data_owner_since: datetime | None = None
    external_id: str | None
    external_qualified_name: str | None
    external_url: str | None
    metadata_json: dict[str, Any] | None
    created_at: datetime
    updated_at: datetime
    first_discovered_at: datetime | None
    last_seen_at: datetime | None
    metadata_updated_at: datetime | None


class AssetEditReference(BaseModel):
    id: int
    name: str


class AssetEditOwner(BaseModel):
    id: int
    display_name: str
    email: str


class AssetEditTypeReference(AssetEditReference):
    """Stable physical subtype governs level-preserving logical selections independently of display labels."""

    code: str


class AssetEditRead(BaseModel):
    id: int
    name: str
    display_name: str | None
    external_qualified_name: str | None
    asset_type: AssetEditTypeReference
    source_system: AssetEditReference | None
    status: AssetStatus
    description: str | None
    owner: AssetEditOwner | None
    updated_at: datetime


def trim_asset_description(value: object) -> object:
    # Human and application edits normalize surrounding whitespace before the shared length check.
    return value.strip() if isinstance(value, str) else value


AssetDescription = Annotated[
    str, StringConstraints(max_length=1000), BeforeValidator(trim_asset_description)
]


class AssetBusinessMetadataUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: AssetDescription | None = None
    data_owner_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def require_editable_field(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("At least one editable field must be supplied")
        return self


class AssetBusinessMetadataRead(BaseModel):
    id: int
    description: str | None
    owner: AssetEditOwner | None
    updated_at: datetime


class AssetPageResponse(BaseModel):
    items: list[AssetRead]
    total: int


class AssetSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    asset_type_id: int
    name: str
    display_name: str | None
    description: str | None = None
    status: AssetStatus
    external_qualified_name: str | None = None
    asset_type: AssetTypeSummary | None = None
    attributes: AssetAttributes | None = None


class AssetRelationshipTypeConstraintInput(BaseModel):
    """An allowed source/target asset type pair."""

    model_config = ConfigDict(from_attributes=True, extra="forbid")

    source_asset_type_id: int = Field(gt=0)
    target_asset_type_id: int = Field(gt=0)


def _reject_duplicate_constraints(
    constraints: list[AssetRelationshipTypeConstraintInput] | None,
) -> list[AssetRelationshipTypeConstraintInput] | None:
    pairs = [
        (c.source_asset_type_id, c.target_asset_type_id) for c in constraints or []
    ]
    if len(pairs) != len(set(pairs)):
        raise ValueError("constraints must not contain duplicate pairs")
    return constraints


class AssetRelationshipTypeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: AssetTypeCode
    name: Name
    description: str | None = None
    allow_self: bool = False
    is_active: bool = True
    constraints: list[AssetRelationshipTypeConstraintInput] = []

    _unique_constraints = field_validator("constraints")(_reject_duplicate_constraints)


class AssetRelationshipTypeUpdate(BaseModel):
    """Partial update; omitted fields are unchanged. `code` is stable.

    `constraints`, when sent, replaces the whole set of allowed pairs; an empty
    list makes the type unrestricted.
    """

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    description: str | None = None
    allow_self: bool | None = None
    is_active: bool | None = None
    constraints: list[AssetRelationshipTypeConstraintInput] | None = None

    _unique_constraints = field_validator("constraints")(_reject_duplicate_constraints)


class AssetRelationshipTypeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    code: str
    name: str
    description: str | None
    allow_self: bool
    is_active: bool
    is_system_default: bool
    constraints: list[AssetRelationshipTypeConstraintInput]
    created_at: datetime
    updated_at: datetime


class AssetRelationshipTypePageResponse(BaseModel):
    items: list[AssetRelationshipTypeRead]
    total: int


class AssetRelationshipCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relationship_type_id: int = Field(gt=0)
    source_asset_id: int = Field(gt=0)
    target_asset_id: int = Field(gt=0)
    metadata_json: dict[str, Any] | None = None


class AssetRelationshipUpdate(BaseModel):
    """Partial update; omitted fields are unchanged, explicit null clears metadata."""

    model_config = ConfigDict(extra="forbid")

    relationship_type_id: int | None = Field(default=None, gt=0)
    source_asset_id: int | None = Field(default=None, gt=0)
    target_asset_id: int | None = Field(default=None, gt=0)
    metadata_json: dict[str, Any] | None = None


class AssetRelationshipRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    relationship_type_id: int
    source_asset_id: int
    target_asset_id: int
    metadata_json: dict[str, Any] | None
    relationship_type: AssetRelationshipTypeRead
    source_asset: AssetSummary
    target_asset: AssetSummary
    created_at: datetime
    updated_at: datetime


class AssetRelationshipPageResponse(BaseModel):
    items: list[AssetRelationshipRead]
    total: int


class AssetRelationshipGroups(BaseModel):
    """Relationships of one asset; each list is capped, totals are complete."""

    incoming: list[AssetRelationshipRead]
    outgoing: list[AssetRelationshipRead]
    incoming_total: int
    outgoing_total: int


class AssetAttributeTypeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: AssetTypeCode
    name: Name
    description: str | None = None
    data_type: AttributeDataType
    is_required: bool = False
    is_multi_value: bool = False
    default_value: JsonValue = None
    sort_order: SortOrder = 0
    is_active: bool = True


class AssetAttributeTypeUpdate(BaseModel):
    """Partial update; `code` and the owning asset type are stable.

    `data_type` and `is_multi_value` can change only while no values exist.
    An explicit null `default_value` removes the default.
    """

    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    description: str | None = None
    data_type: AttributeDataType | None = None
    is_required: bool | None = None
    is_multi_value: bool | None = None
    default_value: JsonValue = None
    sort_order: SortOrder | None = None
    is_active: bool | None = None


class AssetAttributeTypeRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    asset_type_id: int
    code: str
    name: str
    description: str | None
    data_type: AttributeDataType
    is_required: bool
    is_multi_value: bool
    default_value: JsonValue
    sort_order: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class AssetAttributeTypePageResponse(BaseModel):
    items: list[AssetAttributeTypeRead]
    total: int


class AssetAttributeRead(BaseModel):
    """An attribute definition with its current value (list when multi-valued)."""

    attribute_type: AssetAttributeTypeRead
    value: JsonValue


class AssetAttributes(BaseModel):
    items: list[AssetAttributeRead]
    missing_required_codes: list[str]


class AssetAttributeValueSet(BaseModel):
    """A null or empty-list value removes the attribute value."""

    model_config = ConfigDict(extra="forbid")

    value: JsonValue = None


class AssetAttributeValuesUpdate(BaseModel):
    """Bulk set by attribute code; a null value removes that attribute's value."""

    model_config = ConfigDict(extra="forbid")

    values: Annotated[dict[str, JsonValue], Field(min_length=1, max_length=200)]


class AssetTypeSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    code: str
    name: str
    icon: str | None


class AssetAttributeTypeListItem(AssetAttributeTypeRead):
    asset_type: AssetTypeSummary
    has_values: bool


class AssetAttributeTypeAdminPageResponse(BaseModel):
    items: list[AssetAttributeTypeListItem]
    total: int


class AssetAttributeTypeOptions(BaseModel):
    data_types: list[AttributeDataType]


class AssetOwnerUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    firstname: str
    lastname: str


class AssetOwnerAssignment(BaseModel):
    owner: AssetOwnerUser
    owner_since: datetime
    asset_id: int | None = Field(
        description="Assigning Asset ID; null when the reader cannot view that Asset."
    )
    asset_name: str | None = Field(
        description="Assigning Asset name; null when the reader cannot view that Asset."
    )


class AssetOwnership(BaseModel):
    effective: AssetOwnerAssignment | None = None
    conflicts: list[AssetOwnerAssignment] = []


class AssetHierarchyNode(BaseModel):
    """A readable physical ancestor, identified independently of its display name."""

    id: int
    type: str
    label: str
    name: str
    is_current: bool = False


class AssetDetailRead(AssetRead):
    asset_type: AssetTypeSummary
    source_system: SourceSystemSummary | None = None
    attributes: AssetAttributes
    relationships: AssetRelationshipGroups | None = None
    data_product: AssetDataProductSummary | None = None
    data_products: list[AssetDataProductSummary] = Field(default_factory=list)
    ownership: AssetOwnership = Field(default_factory=AssetOwnership)
    hierarchy: list[AssetHierarchyNode] = Field(default_factory=list)


class AssetDataProductSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    name: str
    definition: str
    family_id: int | None = None
    major_version: int | None = None
    current_published_version: str | None = None


AssetSummary.model_rebuild()
AssetRelationshipRead.model_rebuild()
AssetDetailRead.model_rebuild()
