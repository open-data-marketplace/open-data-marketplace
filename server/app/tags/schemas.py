"""Validated Tag contracts; omitted patch fields retain their stored values."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.tags.entity_types import TagEntityType
from app.tags.validation import normalize_slug, validate_color, validate_name

TagName = Annotated[
    str, AfterValidator(validate_name), Field(min_length=1, max_length=256)
]
TagSlug = Annotated[
    str, AfterValidator(normalize_slug), Field(min_length=1, max_length=120)
]
TagColor = Annotated[
    str, AfterValidator(validate_color), Field(pattern=r"^#[0-9a-fA-F]{6}$")
]


class TagCreate(BaseModel):
    # Global definitions are explicit; assignment requests only accept an existing Tag ID.
    model_config = ConfigDict(extra="forbid")
    name: TagName
    slug: TagSlug
    description: str | None = Field(default=None, max_length=500)
    color: TagColor | None = None
    is_active: bool = True


class TagPatch(BaseModel):
    # Optional metadata can be cleared; required metadata cannot become null.
    model_config = ConfigDict(extra="forbid")
    name: TagName | None = None
    slug: TagSlug | None = None
    description: str | None = Field(default=None, max_length=500)
    color: TagColor | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def reject_required_nulls(self) -> Self:
        # Distinguish omission from explicit null for required definition fields.
        for field in self.model_fields_set & {"name", "slug", "is_active"}:
            if getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class SourceTagValue(BaseModel):
    # Source links remain distinct from the user-managed link for the same definition.
    source_system_id: int
    value: str | None
    inherited_from_asset_id: int | None = None


class TagResponse(TagCreate):
    # Timestamps follow the shared Marketplace ORM base.
    model_config = ConfigDict(from_attributes=True)
    id: int
    manually_assigned: bool | None = None
    source_assignments: list[SourceTagValue] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def utc_timestamp(cls, value: datetime) -> datetime:
        # Labels use Marketplace's UTC-naive MySQL storage while their public timestamps identify UTC explicitly.
        return (
            value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        )


class TagPage(BaseModel):
    # Use the established bounded items/total page envelope.
    items: list[TagResponse]
    total: int


TagOverviewSort = Literal["name", "-name", "asset_count", "-asset_count"]


class TagOverviewItem(BaseModel):
    # Counts describe distinct Data Assets visible to the catalogue reader.
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str | None
    color: str | None
    is_active: bool
    asset_count: int


class TagOverviewPage(BaseModel):
    items: list[TagOverviewItem]
    total: int


class TagAssignmentCreate(BaseModel):
    # Unknown fields cannot smuggle global Tag definitions through assignment writes.
    model_config = ConfigDict(extra="forbid")
    tag_id: int = Field(gt=0, le=9223372036854775807)


class TagAssignmentResponse(BaseModel):
    # All registered catalogue models currently use integer identities.
    model_config = ConfigDict(from_attributes=True)
    id: int
    tag_id: int
    entity_type: TagEntityType
    entity_id: int
    assigned_by: int | None
    source_system_id: int | None = None
    value: str | None = None
    created_at: datetime


class AssignedEntity(TagAssignmentResponse):
    # Names are projected only after applying the underlying catalogue visibility rules.
    name: str


class AssignmentPage(BaseModel):
    # Counts and page boundaries contain only accessible, existing targets.
    items: list[AssignedEntity]
    total: int


class TagAuthorizationContext(BaseModel):
    # Show the real scope that granted tagging, without inferring roles in the browser.
    label: str
    scope_type: Literal["platform", "data_domain", "application_domain"]
    scope_id: int | None = None
    scope_name: str


class TagPermissions(BaseModel):
    # Tag-specific Asset stewardship does not expand the generic Asset editing capability.
    can_assign: bool
    contexts: list[TagAuthorizationContext]


class TagAssignmentsUpdate(BaseModel):
    # A reviewed selection and its baseline make the whole dialog save atomic and concurrency-safe.
    model_config = ConfigDict(extra="forbid")
    tag_ids: list[Annotated[int, Field(gt=0, le=9223372036854775807)]] = Field(
        max_length=1000
    )
    expected_tag_ids: list[Annotated[int, Field(gt=0, le=9223372036854775807)]] = Field(
        max_length=1000
    )
