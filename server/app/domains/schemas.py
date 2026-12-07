from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DomainIconKey = Literal[
    "chart-no-axes-combined",
    "database",
    "users",
    "shield",
    "building-2",
    "globe-2",
    "layers-3",
    "settings",
    "credit-card",
    "trending-up",
    "chart-pie",
    "target",
    "lightbulb",
    "file-text",
    "link",
    "network",
    "server",
    "cloud",
    "lock",
    "cpu",
    "chart-no-axes-column-increasing",
    "calendar-days",
    "folder",
    "tag",
    "book-open",
    "heart",
    "leaf",
    "message-circle",
    "flag",
    "star",
    "bell",
    "award",
]


class DomainWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str
    functional_owner_id: int = Field(gt=0)
    icon: DomainIconKey = "layers-3"
    parent_domain_id: int | None = Field(
        default=None,
        gt=0,
        description=(
            "Existing parent domain, or null for a root. The hierarchy must be acyclic "
            "and at most three levels deep, including all descendants of a moved domain."
        ),
    )


class DomainResponse(DomainWrite):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int
    icon: str | None = Field()


StewardRole = Literal["LEAD_DATA_STEWARD", "DATA_STEWARD"]


class DomainStewardPersonResponse(BaseModel):
    id: int
    display_name: str
    email: str


class DomainStewardAssignmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(gt=0)
    role: StewardRole


class DomainStewardAssignmentResponse(BaseModel):
    id: int
    role: StewardRole
    created_at: datetime
    user: DomainStewardPersonResponse


class DomainStewardsPermissions(BaseModel):
    can_manage_stewards: bool


class DomainStewardsResponse(BaseModel):
    domain_owner: DomainStewardPersonResponse
    assignments: list[DomainStewardAssignmentResponse]
    permissions: DomainStewardsPermissions
