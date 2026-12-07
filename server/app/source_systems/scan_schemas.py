"""Reviewable scan scope and Data Domain assignment contracts."""

import json
import re
from datetime import datetime
from typing import Literal, Self
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field, model_validator

NamespaceKind = Literal["catalog", "database", "schema"]
ContainerKind = Literal[NamespaceKind, "table", "view", "column"]
NAMESPACE_KINDS: tuple[NamespaceKind, ...] = ("catalog", "database", "schema")
SCHEMA_KINDS = ("table", "view", "column")
DomainKind = Literal["domain", "enterprise_shared", "unassigned"]


class CatalogConflictRule(BaseModel):
    # Only rules in the caller's authorized source-policy context enter these explanations.
    name: str
    expression: str
    match: str
    domain_kind: str
    domain_id: int | None
    filter_group_name: str | None = None


class CatalogConflict(BaseModel):
    code: str
    message: str
    rules: list[CatalogConflictRule] = Field(default_factory=list)
    example_catalogs: list[str] = Field(default_factory=list)
    possible_name: str | None = None
    blocking: bool = True


def validate_pattern(pattern: str) -> None:
    # A deliberately small regex language bounds work without a new runtime dependency.
    # Groups, alternation, backreferences and repeated repetitions are not admitted.
    if len(pattern) > 256 or re.search(r"[()|]|\\[1-9]", pattern):
        raise ValueError("Regex groups, alternation and backreferences are unsupported")
    repetitions = re.findall(r"(?<!\\)[*+?]|\{[^}]*\}", pattern)
    if len(repetitions) > 1:
        raise ValueError("Regex permits at most one repetition")
    for repetition in repetitions:
        if repetition.startswith("{") and not re.fullmatch(
            r"\{\d{1,2}(,\d{1,2})?\}", repetition
        ):
            raise ValueError("Regex repetition must be bounded below 100")
    try:
        re.compile(pattern)
    except re.error:
        raise ValueError("Invalid regular expression") from None


class NameRule(BaseModel):
    # Parent identity is exact and source-local; names retain their original case.
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    name: str = Field(min_length=1, max_length=255)
    match: Literal["exact", "glob", "regex"] = "exact"
    pattern: str = Field(min_length=1, max_length=256)
    parent_identity: str | None = Field(default=None, max_length=700)
    enabled: bool = True
    logical_key: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")

    @model_validator(mode="after")
    def safe_regex(self) -> Self:
        # Reject costly expressions when saving, before preview or worker evaluation.
        if self.match == "regex":
            validate_pattern(self.pattern)
        return self


class RuleTarget(NameRule):
    # Source-level rules retain their namespace-only contract.
    kind: NamespaceKind


class ScopeRuleInput(RuleTarget):
    action: Literal["include", "exclude"]


class DomainRuleInput(RuleTarget):
    action: DomainKind
    domain_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def domain_required(self) -> Self:
        # Shared and unassigned decisions must never carry a hidden domain grant.
        if (self.action == "domain") != (self.domain_id is not None):
            raise ValueError("Only a domain action requires domain_id")
        return self


class PolicyInput(BaseModel):
    # Replacing a draft is atomic and guarded by its revision at the service boundary.
    model_config = ConfigDict(extra="forbid")
    catalog_review_enabled: bool = False
    default_scan_action: Literal["include", "exclude"] = "include"
    unmatched_domain_action: Literal["source_default", "unassigned"] = "source_default"
    scope_rules: list[ScopeRuleInput] = Field(default_factory=list, max_length=500)
    domain_rules: list[DomainRuleInput] = Field(default_factory=list, max_length=500)

    @model_validator(mode="after")
    def coherent_catalog_rules(self) -> Self:
        # Linked Include operations are indivisible, including through legacy full-draft APIs.
        keys = {
            r.logical_key
            for r in [*self.scope_rules, *self.domain_rules]
            if r.logical_key
        }
        for key in keys:
            scope = [r for r in self.scope_rules if r.logical_key == key]
            domains = [r for r in self.domain_rules if r.logical_key == key]
            if not scope or any(
                r.kind != "catalog" or r.parent_identity is not None
                for r in [*scope, *domains]
            ):
                raise ValueError("Catalog rules require catalog targets")
            if len({rule.enabled for rule in [*scope, *domains]}) != 1:
                raise ValueError(
                    "A logical inclusion and its assignment must be enabled or disabled together"
                )
            if len({(r.name, r.action, r.match) for r in scope}) != 1:
                raise ValueError(
                    "A logical catalog rule has one name, action and match type"
                )
            targets = {(r.match, r.pattern) for r in scope}
            if len(targets) != len(scope) or (
                len(scope) > 1 and scope[0].match != "exact"
            ):
                raise ValueError("Bulk catalog rules require distinct exact names")
            if scope[0].action == "include":
                if (
                    len(domains) != len(scope)
                    or {(r.match, r.pattern) for r in domains} != targets
                    or len({(r.name, r.action, r.domain_id) for r in domains}) != 1
                    or domains[0].name != scope[0].name
                ):
                    raise ValueError(
                        "Include and domain assignment must be saved together"
                    )
            elif domains:
                raise ValueError("Exclusion does not carry domain assignment")
        if self.catalog_review_enabled and self.default_scan_action != "exclude":
            raise ValueError(
                "Unresolved catalogs must remain excluded in review worklists"
            )
        return self


class GroupFilterInput(NameRule):
    # Only delegated exclusions may target individual tables (including views).
    kind: Literal["catalog", "database", "schema", "table"]
    action: Literal["exclude"] = "exclude"
    id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    suspend_inherited_domain: bool = False


class FilterGroupPolicyInput(BaseModel):
    # A group's overlay cannot expand admission or replace the source's configured mapping.
    model_config = ConfigDict(extra="forbid")
    catalog_review_enabled: Literal[False] = False
    default_scan_action: Literal["include"] = "include"
    unmatched_domain_action: Literal["source_default"] = "source_default"
    scope_rules: list[GroupFilterInput] = Field(default_factory=list, max_length=500)
    domain_rules: list[DomainRuleInput] = Field(default_factory=list, max_length=0)

    @model_validator(mode="before")
    @classmethod
    def stable_filter_ids(cls, value: object) -> object:
        # Legacy JSON gets repeatable IDs on read; subsequent saves carry those IDs across edits.
        if isinstance(value, BaseModel):
            value = value.model_dump(mode="json")
        if isinstance(value, dict):
            value = dict(value)
            if not isinstance(value.get("scope_rules", []), list):
                return value
            rules = []
            for index, item in enumerate(value.get("scope_rules", [])):
                if not isinstance(item, (BaseModel, dict)):
                    rules.append(item)
                    continue
                rule = (
                    item.model_dump(mode="json")
                    if isinstance(item, BaseModel)
                    else dict(item)
                )
                if not rule.get("id"):
                    rule["id"] = str(
                        uuid5(
                            NAMESPACE_URL,
                            f"group-filter:{index}:" + json.dumps(rule, sort_keys=True),
                        )
                    )
                rules.append(rule)
            value["scope_rules"] = rules
        return value

    @model_validator(mode="after")
    def distinct_filters(self) -> Self:
        # A candidate substitutes exactly one saved entry; duplicate IDs cannot silently remove another filter.
        if len({rule.id for rule in self.scope_rules}) != len(self.scope_rules):
            raise ValueError("Filter IDs must be distinct")
        return self


class ScopeRuleRead(ScopeRuleInput):
    # Stable rule identities let configuration readers explain recorded scan decisions.
    id: int


class DomainRuleRead(DomainRuleInput):
    # Asset provenance points to this exact immutable assignment rule.
    id: int


class RuleFilterGroup(BaseModel):
    # Delegated teams provide context, rather than ownership of a source-level rule.
    id: int
    name: str


class PublishedSourceRule(RuleTarget):
    # Keep scope and assignment rules distinct even when they share a business name.
    id: int
    category: Literal["scope", "domain"]
    action: Literal["include", "exclude", "domain", "enterprise_shared", "unassigned"]
    domain_name: str | None = None
    filter_groups: list[RuleFilterGroup]


class PublishedSourceRules(BaseModel):
    # An unconfigured source has no published policy; drafts must never fill this view.
    policy_id: int | None
    version: int | None
    rules: list[PublishedSourceRule]


class PolicyRead(BaseModel):
    # Read attribution stays separate from author-supplied draft configuration.
    id: int
    source_system_id: int
    version: int
    revision: int
    status: Literal["draft", "published"]
    default_scan_action: Literal["include", "exclude"]
    unmatched_domain_action: Literal["source_default", "unassigned"]
    catalog_review_enabled: bool = False
    scope_rules: list[ScopeRuleRead]
    domain_rules: list[DomainRuleRead]
    author_id: int | None
    created_at: datetime
    updated_at: datetime
    published_at: datetime | None


class ContainerInput(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    kind: Literal["catalog", "database", "schema", "table"]
    name: str = Field(min_length=1, max_length=255)
    canonical_identity: str = Field(min_length=1, max_length=700)
    parent_identity: str | None = Field(default=None, max_length=700)


class Decision(BaseModel):
    # Reject unknown fields rather than silently dropping a Filter Group assignment.
    model_config = ConfigDict(extra="forbid")
    filter_group_id: int | None = None
    group_policy_id: int | None = None
    group_rule_index: int | None = None
    inherited_domain_suspended: bool = False
    pending: bool = False
    platform_locked: bool = False
    eligible: bool
    domain_kind: DomainKind
    domain_id: int | None = None
    domain_rule_id: int | None = None
    conflict: bool = False
    explanation: list[str] = Field(default_factory=list)


class DecisionSummary(BaseModel):
    # Counts describe discovered containers, never inferred Table or Column totals.
    included: int = 0
    excluded: int = 0
    pending: int = 0
    conflicting: int = 0
    unmapped: int = 0
    newly_discovered: int = 0


class DomainAssignmentSummary(BaseModel):
    domain_kind: DomainKind
    domain_id: int | None
    catalogs: int = 0
    databases: int = 0
    schemas: int = 0


class AssetImpact(BaseModel):
    # Retained identity lets a reviewer inspect the exact Asset affected by publication.
    id: int
    name: str
    qualified_name: str | None
    current_domain_kind: str
    current_domain_id: int | None
    new_domain_kind: str
    new_domain_id: int | None
    reason: str
    container_name: str | None = None
    # A retained explicit assignment or named owner needs a separate handover review.
    proposed_domain_kind: str | None = None
    proposed_domain_id: int | None = None
    ownership_exception: str | None = None
    data_owner_id: int | None = None
    data_owner_name: str | None = None


class AssetImpactPage(BaseModel):
    items: list[AssetImpact]
    total: int


class PreviewRead(BaseModel):
    validation: list[CatalogConflict] = Field(default_factory=list)
    token: str
    containers: int
    eligible: int
    conflicts: int
    # Catalog-rule publication does not assess retained Assets; null is not a zero-impact claim.
    existing_assets: int | None
    excluded_assets: int | None
    domain_changes: int | None
    ownership_exceptions: int | None = 0
    leaving_assets: int | None = 0
    summary: DecisionSummary = Field(default_factory=DecisionSummary)
    domain_summary: list[DomainAssignmentSummary] = Field(default_factory=list)
    new_assets: int | None = None
    policy: PolicyRead | None = None


class PublishInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_token: str
    launch_scan: bool = False


class AssetAssignmentInput(BaseModel):
    # Explicit overrides remain separate from source-wide automatic domain mappings.
    model_config = ConfigDict(extra="forbid")
    mode: Literal["inherited", "domain", "enterprise_shared", "unassigned"]
    domain_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_domain(self) -> Self:
        # Shared and unassigned are deliberate choices, never aliases for inherited null.
        if (self.mode == "domain") != (self.domain_id is not None):
            raise ValueError("Only a domain override requires domain_id")
        return self


class ScopeCountDomain(BaseModel):
    # Totals describe currently visible eligible metadata, never an estimated number of new Assets.
    domain_kind: DomainKind
    domain_id: int | None
    catalogs: int = 0
    schemas: int = 0
    tables: int = 0
    views: int = 0


class ScopeCountsRead(BaseModel):
    preview_token: str
    observed_at: datetime
    status: Literal["complete", "partial"]
    domains: list[ScopeCountDomain]
    diagnostics: list[str] = Field(default_factory=list)
