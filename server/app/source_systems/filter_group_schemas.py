"""Typed delegation contracts and reproducible worker snapshots."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.source_systems.scan_schemas import (
    ContainerInput,
    Decision,
    FilterGroupPolicyInput,
    GroupFilterInput,
    PolicyInput,
    ScopeRuleInput,
)


class GroupSourceRule(BaseModel):
    # A published logical inclusion can contain one pattern or multiple exact catalog names.
    key: str
    name: str
    rules: list[ScopeRuleInput]
    domain_kind: Literal["domain", "enterprise_shared", "unassigned"]
    domain_id: int | None
    domain_name: str
    connected_group_id: int | None = None


class GroupInput(BaseModel):
    # Administrators choose the source inclusion and explicit editors independently of team taxonomy.
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str = Field(default="", max_length=2000)
    source_rule_key: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    domain_id: int | None = Field(default=None, gt=0)
    active: bool = True


class GroupUpdate(GroupInput):
    revision: int = Field(gt=0)


class Capabilities(BaseModel):
    administer: bool
    edit_policy: bool
    publish_policy: bool
    reason: str


class GroupMemberDomain(BaseModel):
    # Context labels describe existing responsibilities; they never grant group access.
    id: int
    name: str
    kind: Literal["data", "application"]


class GroupMemberRead(BaseModel):
    user_id: int
    name: str
    is_disabled: bool
    domains: list[GroupMemberDomain] = Field(default_factory=list)


class GroupMemberOptions(BaseModel):
    # Only a bounded page of enabled people is offered for explicit membership.
    items: list[GroupMemberRead]
    total: int


class GroupMembersInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(gt=0)
    user_ids: list[int] = Field(max_length=200)

    @model_validator(mode="after")
    def unique_members(self) -> "GroupMembersInput":
        # A membership list acknowledges each enabled person exactly once.
        if any(identity <= 0 for identity in self.user_ids) or len(
            set(self.user_ids)
        ) != len(self.user_ids):
            raise ValueError("Choose distinct enabled users")
        return self


class GroupRead(GroupInput):
    name: str = Field(...)
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_system_id: int
    revision: int
    active_policy_id: int | None
    author_id: int
    created_at: datetime
    updated_at: datetime
    source_rule: GroupSourceRule | None
    members: list[GroupMemberRead]
    scope_count: int = 0
    published_version: int | None = None
    capabilities: Capabilities


class GroupSaveInput(BaseModel):
    # Immediate saves acknowledge both group authority and the active version being replaced.
    model_config = ConfigDict(extra="forbid")
    settings: FilterGroupPolicyInput
    group_revision: int = Field(gt=0)
    active_policy_id: int | None


class GroupDraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    settings: FilterGroupPolicyInput | PolicyInput
    revision: int | None = Field(default=None, gt=0)


class FilterGroupPolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    source_system_id: int
    group_id: int
    version: int
    revision: int
    group_revision: int
    status: str
    settings: FilterGroupPolicyInput
    author_id: int
    published_at: datetime | None
    created_at: datetime
    updated_at: datetime


class GroupSnapshot(BaseModel):
    # Runs pin the stable parent identity and an optional published exclusion overlay.
    group_id: int
    active: bool
    revision: int
    source_rule_key: str | None = None
    domain_id: int | None = None
    policy_id: int | None
    settings: FilterGroupPolicyInput | None


class DelegationSnapshot(BaseModel):
    # Old queued scans retain mapping-based admission; newly queued direct-domain scans pin the new mode.
    connection_domain_owned: bool = False
    source_policy_id: int | None
    source_domain_id: int | None
    groups: list[GroupSnapshot] = Field(default_factory=list)


class FilterGroupDecision(BaseModel):
    container_id: int = 0
    children_count: int = 0
    state: Literal["included", "excluded", "pending", "conflicting"] = "pending"
    container: ContainerInput
    decision: Decision
    editable: bool
    access: Literal["editable", "read_only", "platform_locked"]
    assignment_source: Literal["group_rule", "inherited_rule", "group_default"]
    reason: str


class FilterGroupPage(BaseModel):
    items: list[FilterGroupDecision]
    total: int


class GroupPreview(BaseModel):
    policy: FilterGroupPolicyRead | None = None
    # Names-only discovery cannot predict a definitive number of new Assets.
    token: str
    included: int
    excluded: int
    pending: int
    conflicts: int
    domain_changes: int
    ownership_exceptions: int = 0
    leaving_scope: int
    new_assets: int | None = None
    new_eligible_containers: int = 0


class GroupRunResults(BaseModel):
    # These are observed worker counters, never estimates from names-only discovery.
    containers_seen: int = 0
    containers_excluded: int = 0
    pending: int = 0
    conflicts: int = 0
    assets_discovered: int = 0
    assets_created: int = 0
    assets_updated: int = 0
    assets_unchanged: int = 0
    domain_changes: int = 0


class GroupWorkspace(BaseModel):
    # Counts cover only groups the actor is allowed to inspect.
    groups: list[GroupRead]
    can_create: bool
    can_view_platform_policy: bool
    delegated_catalogs: int
    boundary_conflicts: int
    inclusion_rules: list[GroupSourceRule]


class GroupActivityFilter(BaseModel):
    # Historical omissions stay absent; default values must never invent an older filter's settings.
    name: str | None = None
    target: str | None = None
    match: str | None = None
    expression: str | None = None
    enabled: bool | None = None
    parent_identity: str | None = None


class GroupActivityDetail(BaseModel):
    # Expose only reviewed filter or group fields, rather than the raw audit payload.
    kind: Literal["added", "removed", "edited", "recorded", "field"]
    label: str
    before_filter: GroupActivityFilter | None = None
    after_filter: GroupActivityFilter | None = None
    before_text: str | None = None
    after_text: str | None = None


class GroupActivity(BaseModel):
    id: int
    actor: str
    timestamp: datetime
    summary: str
    category: Literal["filter_policies", "filter_group", "authorized_users"] = (
        "filter_group"
    )
    label: str | None = None
    policy_version: int | None = None
    details: list[GroupActivityDetail] = Field(default_factory=list)


class FilterPreviewInput(BaseModel):
    # Preview submits unsaved values without creating or replacing a draft.
    model_config = ConfigDict(extra="forbid")
    candidate: GroupFilterInput
    existing_filter_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    policy_id: int | None = Field(default=None, gt=0)


class FilterPreviewAsset(BaseModel):
    identity: str
    catalog: str | None
    namespace: str | None
    name: str
    matched_by: str
    inherited: bool = False


class FilterPreviewSet(BaseModel):
    # Unknown full-population totals remain null; known counts and samples remain useful.
    count: int | None
    known_count: int
    items: list[FilterPreviewAsset]


class FilterPreviewRead(BaseModel):
    target: Literal["catalog", "database", "schema", "table"]
    namespace_label: str
    population: str
    complete: bool
    notice: str | None
    snapshot_at: datetime | None
    policy_id: int | None
    policy_revision: int | None
    excluded: FilterPreviewSet
    included: FilterPreviewSet
