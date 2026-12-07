from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.business_terms.schemas import BusinessTermResponse


class GlossaryWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_collection: bool = False
    name: str = Field(min_length=1, max_length=255)
    description: str
    domain_id: int = Field(gt=0)
    glossary_owner_id: int = Field(gt=0)
    status: Literal["public", "private"] = "public"
    glossary_parent_id: int | None = Field(default=None, gt=0)
    allow_incoming_cross_glossary_relationships: bool = False
    allow_outgoing_cross_glossary_relationships: bool = False


class GlossaryResponse(GlossaryWrite):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    allow_incoming_cross_glossary_relationships: bool = Field(...)
    allow_outgoing_cross_glossary_relationships: bool = Field(...)
    id: int


class GlossaryBreadcrumbResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    status: Literal["public", "private"]


class GlossaryAncestorsResponse(BaseModel):
    # Root-first readable ancestors; `truncated` means an unreadable ancestor was cut.
    items: list[GlossaryBreadcrumbResponse]
    truncated: bool


class GlossaryTermPageResponse(BaseModel):
    items: list[BusinessTermResponse]
    total: int
    offset: int
    limit: int


class RelationshipTargetGlossaryResponse(BaseModel):
    id: int
    name: str
    description: str
    business_term_count: int
    is_current_glossary: bool
