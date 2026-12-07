"""Business Rule commands and bounded, direct-relationship read contracts."""

from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.business_rules.model import (
    BusinessRuleSeverity,
    BusinessRuleStatus,
    BusinessRuleType,
)
from app.business_terms.schemas import RevisionEditor
from app.data_quality.model import DataQualityCheckSeverity, DataQualityCheckStatus
from app.users.schemas import UserDomainReference

Identifier = Annotated[int, Field(gt=0, le=2147483647)]
Name = Annotated[str, Field(min_length=1, max_length=255)]
Code = Annotated[str, Field(min_length=1, max_length=100)]
Text = Annotated[str, Field(max_length=10000)]
Identities = Annotated[list[Identifier], Field(max_length=1000)]
BusinessRuleSort = Literal[
    "name", "code", "version", "status", "severity", "created_at", "updated_at"
]


class RuleCommand(BaseModel):
    """Reject hidden workflow controls and keep explicit applicability sets distinct."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator(
        "logical_entity_ids",
        "logical_attribute_ids",
        "data_quality_check_ids",
        check_fields=False,
    )
    @classmethod
    def unique_targets(cls, value: list[int] | None) -> list[int] | None:
        if value is not None and len(value) != len(set(value)):
            raise ValueError("Relationship IDs must not contain duplicates")
        return value


class BusinessRuleCreate(RuleCommand):
    """Create one stable rule identity; version and authorship are server-controlled."""

    rule_key: Code
    name: Name
    code: Code
    rule_type: BusinessRuleType
    data_domain_id: Identifier
    description: Text | None = None
    expression: Text | None = None
    expression_language: Code | None = None
    status: BusinessRuleStatus = "draft"
    severity: BusinessRuleSeverity = "medium"
    owner_id: Identifier | None = None
    steward_id: Identifier | None = None
    change_reason: Text | None = None
    logical_entity_ids: Identities = Field(default_factory=list)
    logical_attribute_ids: Identities = Field(default_factory=list)
    data_quality_check_ids: Identities = Field(default_factory=list)


class BusinessRuleVersionCreate(RuleCommand):
    """Omission copies the source; explicit null clears optional fields, [] clears links."""

    name: Name | None = None
    code: Code | None = None
    rule_type: BusinessRuleType | None = None
    data_domain_id: Identifier | None = None
    description: Text | None = None
    expression: Text | None = None
    expression_language: Code | None = None
    status: BusinessRuleStatus | None = None
    severity: BusinessRuleSeverity | None = None
    owner_id: Identifier | None = None
    steward_id: Identifier | None = None
    change_reason: Text | None = None
    logical_entity_ids: Identities | None = None
    logical_attribute_ids: Identities | None = None
    data_quality_check_ids: Identities | None = None

    @model_validator(mode="after")
    def explicit_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("Supply at least one versioned field")
        required = {
            "name",
            "code",
            "rule_type",
            "data_domain_id",
            "status",
            "severity",
            "logical_entity_ids",
            "logical_attribute_ids",
            "data_quality_check_ids",
        }
        for name in self.model_fields_set & required:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class BusinessRuleFilters(BaseModel):
    """Filter the latest snapshots, never a matching older version of a rule."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    search: str = Field(default="", max_length=255)
    status: BusinessRuleStatus | None = None
    rule_type: BusinessRuleType | None = None
    severity: BusinessRuleSeverity | None = None
    data_domain_id: Identifier | None = None
    data_domain_ids: list[Identifier] = Field(default_factory=list)
    owner_id: Identifier | None = None
    steward_id: Identifier | None = None
    has_logical_entities: bool | None = None
    has_logical_attributes: bool | None = None
    has_data_quality_checks: bool | None = None
    sort_by: BusinessRuleSort = "name"
    sort_direction: Literal["asc", "desc"] = "asc"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


class RuleTimestamps(BaseModel):
    """Expose the shared UTC-naive MySQL timestamps with an explicit UTC offset."""

    model_config = ConfigDict(from_attributes=True)
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def utc_timestamp(cls, value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value


class BusinessRuleListItem(RuleTimestamps):
    """Overview metadata is complete without expressions or relationship arrays."""

    id: int
    rule_key: str
    version: int
    name: str
    code: str
    description: str | None
    rule_type: BusinessRuleType
    status: BusinessRuleStatus
    severity: BusinessRuleSeverity
    data_domain_id: int
    data_domain_name: str
    owner_id: int | None
    owner_name: str | None
    steward_id: int | None
    steward_name: str | None
    logical_entity_count: int
    logical_attribute_count: int
    data_quality_check_count: int
    can_delete: bool = False


class BusinessRuleSummary(BaseModel):
    rule_count: int
    domain_count: int
    linked_check_rule_count: int


class BusinessRulePage(BaseModel):
    items: list[BusinessRuleListItem]
    total: int
    offset: int
    limit: int
    summary: BusinessRuleSummary


class CheckBusinessRuleItem(BaseModel):
    """Current governed requirement evidenced by a physical Data Quality Check."""

    id: int
    rule_key: str
    name: str
    code: str
    description: str | None
    version: int
    status: BusinessRuleStatus
    data_domain: UserDomainReference
    can_manage: bool


class CheckBusinessRulePage(BaseModel):
    """Bounded linked rules or manageable choices, resolved from latest versions only."""

    items: list[CheckBusinessRuleItem]
    total: int
    offset: int
    limit: int
    can_link: bool


class CheckBusinessRuleChange(RuleCommand):
    """Add, replace or remove one evidence link using reviewed version identities."""

    target_rule_id: Identifier | None = Field(
        description="Rule version to link; null explicitly unlinks the reviewed source rule."
    )
    source_rule_id: Identifier | None = None

    @model_validator(mode="after")
    def different_rules(self) -> Self:
        # A null destination explicitly unlinks the reviewed source requirement.
        if self.source_rule_id is None and self.target_rule_id is None:
            raise ValueError("Choose a Business Rule to link or unlink")
        # Selecting the current version cannot represent a meaningful relationship change.
        if self.source_rule_id == self.target_rule_id:
            raise ValueError("Choose a different Business Rule")
        return self


class BusinessRuleLogicalEntitySummary(BaseModel):
    id: int
    name: str
    code: str
    logical_data_model_id: int
    logical_data_model_name: str


class BusinessRuleLogicalAttributeSummary(BaseModel):
    id: int
    name: str
    code: str
    logical_entity_id: int
    logical_entity_name: str
    logical_data_model_name: str | None = None


class BusinessRuleDataQualityCheckSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    check_type: str | None
    severity: DataQualityCheckSeverity
    status: DataQualityCheckStatus
    asset_id: int
    asset_name: str | None = None
    source_system_name: str | None = None


class BusinessRuleDetail(RuleTimestamps):
    """One exact historical snapshot with lightweight, live catalogue identities."""

    id: int
    rule_key: str
    version: int
    previous_version_id: int | None
    name: str
    code: str
    description: str | None
    rule_type: BusinessRuleType
    expression: str | None
    expression_language: str | None
    status: BusinessRuleStatus
    severity: BusinessRuleSeverity
    change_reason: str | None
    data_domain: UserDomainReference
    owner: RevisionEditor | None
    steward: RevisionEditor | None
    created_by: RevisionEditor
    logical_entities: list[BusinessRuleLogicalEntitySummary]
    logical_attributes: list[BusinessRuleLogicalAttributeSummary]
    data_quality_checks: list[BusinessRuleDataQualityCheckSummary]
    is_latest_version: bool
    latest_version_id: int
    latest_version: int


class BusinessRuleVersionListItem(RuleTimestamps):
    id: int
    version: int
    previous_version_id: int | None
    name: str
    status: BusinessRuleStatus
    severity: BusinessRuleSeverity
    data_domain_id: int
    data_domain_name: str
    change_reason: str | None
    created_by: RevisionEditor


class BusinessRuleVersionPage(BaseModel):
    items: list[BusinessRuleVersionListItem]
    total: int
    offset: int
    limit: int


class BusinessRuleLookupItem(BaseModel):
    """Enough catalogue context to distinguish selectable relationships."""

    id: int
    name: str
    context: str


class BusinessRuleLookupPage(BaseModel):
    """Bound relationship searches before transferring them to the editor."""

    items: list[BusinessRuleLookupItem]
    total: int
    offset: int
    limit: int
