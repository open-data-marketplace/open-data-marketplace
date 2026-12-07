"""Browser discussion contracts, generated into TypeScript through the existing OpenAPI workflow."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    WithJsonSchema,
    field_validator,
)

from app.comments.entity_types import COMMENTABLE_ENTITY_TYPES, validate_entity_type
from app.comments.validation import validate_body, validate_deletion_reason

# One existing registry drives both route validation and the generated client's allowed target strings.
CommentEntityType = Annotated[
    str,
    AfterValidator(validate_entity_type),
    WithJsonSchema({"type": "string", "enum": list(COMMENTABLE_ENTITY_TYPES)}),
]
Body = Annotated[
    str, Field(min_length=1, max_length=5000), AfterValidator(validate_body)
]


class CommentCreate(BaseModel):
    # Callers may choose a parent, never another author or a target embedded in their body.
    model_config = ConfigDict(extra="forbid")
    body: Body
    parent_id: int | None = Field(default=None, gt=0)


class CommentPatch(BaseModel):
    # Stable thread identities cannot be changed by content editing.
    model_config = ConfigDict(extra="forbid")
    body: Body


class CommentDeletion(BaseModel):
    # Reasons remain private and optional; moderation never exposes them in public projections.
    model_config = ConfigDict(extra="forbid")
    reason: Annotated[
        str | None, Field(max_length=255), AfterValidator(validate_deletion_reason)
    ] = None


class CommentAuthor(BaseModel):
    """One accountable principal, resolved by the server rather than selected by the caller."""

    type: Literal["user", "agent"]
    id: int
    display_name: str


class CommentResponse(BaseModel):
    # Per-comment actions come from checked server decisions, not browser role inference.
    id: int
    entity_type: CommentEntityType
    entity_id: int
    parent_id: int | None
    author_id: int | None
    author_agent_id: int | None = None
    author: CommentAuthor | None = None
    author_name: str
    body: str | None
    deleted_at: datetime | None
    row_version: int
    created_at: datetime
    updated_at: datetime
    reply_count: int
    edited: bool
    can_edit: bool
    can_reply: bool
    can_delete: bool

    @field_validator("created_at", "updated_at", "deleted_at")
    @classmethod
    def utc_timestamp(cls, value: datetime | None) -> datetime | None:
        # Discussion timestamps follow the same explicit UTC contract as CDE and classification metadata.
        if value is None:
            return None
        return (
            value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        )


class CommentPage(BaseModel):
    # Page totals include placeholders; the headline count includes active comments at every depth.
    items: list[CommentResponse]
    total: int
    comment_count: int
    can_post: bool
    viewer_id: int
    viewer_name: str


class CommentCount(BaseModel):
    # A bounded authorized count can be refreshed without reloading expanded conversations.
    count: int
