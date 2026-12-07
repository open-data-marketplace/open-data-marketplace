"""Request and response models for relationship types and term relationships."""

from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

KEY_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


class _TypeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=10_000)
    inverse_label: str | None = Field(default=None, max_length=255)
    hierarchical: bool = False
    acyclic: bool = False
    allow_self: bool = False

    @field_validator("label")
    @classmethod
    def strip_label(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Label must not be blank")
        return value

    @field_validator("description")
    @classmethod
    def strip_description(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Description must not be blank")
        return value

    @field_validator("inverse_label")
    @classmethod
    def strip_inverse(cls, value: str | None) -> str | None:
        return _blank_to_none(value)

    @model_validator(mode="after")
    def check_flags(self) -> Self:
        # A hierarchy is by definition acyclic and cannot point at itself.
        if self.hierarchical:
            self.acyclic = True
        if self.acyclic and self.allow_self:
            raise ValueError("Acyclic or hierarchical types cannot allow self links")
        return self


class RelationshipTypeCreate(_TypeSettings):
    key: str = Field(pattern=KEY_PATTERN)


class RelationshipTypeUpdate(_TypeSettings):
    """The stable key is immutable and therefore not part of updates."""


class RelationshipTypeResponse(BaseModel):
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
    retired_at: datetime | None
    retired_by_id: int | None
    created_by_id: int | None
    updated_by_id: int | None
    creator_application_id: int | None = None
    updater_application_id: int | None = None
    row_version: int
    created_at: datetime
    updated_at: datetime


class StarterRelationshipRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StarterRelationshipResult(BaseModel):
    key: str
    relationship_type_id: int
    outcome: Literal["created", "existing_active", "existing_retired"]


class StarterRelationshipResponse(BaseModel):
    results: list[StarterRelationshipResult]
    created_count: int
    skipped_count: int


class RelationshipCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relationship_type_id: int = Field(gt=0)
    object_term_id: int = Field(gt=0)
    is_critical: bool = False


class RelationshipUpdate(RelationshipCreate):
    """Published criticality edits propose a replacement; endpoints remain unchanged."""


class RelationshipResponse(BaseModel):
    id: int
    direction: Literal["outgoing", "incoming"]
    subject_term_id: int
    subject_name: str
    subject_kind: Literal["business_term", "business_object", "business_attribute"] = (
        "business_term"
    )
    subject_glossary_id: int
    relationship_type_id: int
    type_key: str
    type_label: str
    type_inverse_label: str | None
    object_term_id: int
    object_name: str
    object_kind: Literal["business_term", "business_object", "business_attribute"] = (
        "business_term"
    )
    object_glossary_id: int
    owning_glossary_id: int
    is_critical: bool
    replaces_relationship_id: int | None = None
    state: Literal["draft", "published", "retired"]
    pending_retirement: bool
    introduced_revision_id: int | None
    retired_revision_id: int | None
    created_by_id: int | None
    updated_by_id: int | None
    creator_application_id: int | None = None
    updater_application_id: int | None = None
    row_version: int
    created_at: datetime
    updated_at: datetime


class RelationshipPageResponse(BaseModel):
    items: list[RelationshipResponse]
    total: int
    offset: int
    limit: int
