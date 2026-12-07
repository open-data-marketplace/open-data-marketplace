"""Atomic logical catalog rules and authoritative worklist results."""

from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.source_systems.catalog_conflicts import CatalogConflict
from app.source_systems.scan_schemas import (
    Decision,
    DomainKind,
    PolicyInput,
    PolicyRead,
    RuleTarget,
)
from app.source_systems.schemas import SourceSystemDataDomain

Category = Literal["needs_review", "included", "excluded", "conflicts", "all"]


class CatalogRuleInput(BaseModel):
    # Exact selected IDs are resolved against this source's real inventory, never trusted names.
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    action: Literal["include", "exclude"]
    match: Literal["exact", "glob", "regex"] = "exact"
    expression: str = Field(default="", max_length=256)
    container_ids: list[int] = Field(default_factory=list, max_length=100)
    names: list[str] = Field(default_factory=list, max_length=100)
    domain_kind: DomainKind | None = None
    domain_id: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def validate_operation(self) -> Self:
        # Explicit Unassigned is valid; an omitted domain is never an implicit decision.
        if self.action == "include" and self.domain_kind is None:
            raise ValueError(
                "Choose an explicit Data Domain, Enterprise shared or Unassigned"
            )
        if (self.domain_kind == "domain") != (self.domain_id is not None):
            raise ValueError("Only a Data Domain assignment carries a domain ID")
        if self.names:
            if (
                self.container_ids
                or self.match != "exact"
                or len(set(self.names)) != len(self.names)
                or any(not name or len(name) > 255 for name in self.names)
            ):
                raise ValueError(
                    "Exact catalog names must be distinct and cannot be mixed with selected IDs"
                )
        elif self.container_ids:
            if (
                self.match != "exact"
                or len(set(self.container_ids)) != len(self.container_ids)
                or any(i <= 0 for i in self.container_ids)
            ):
                raise ValueError("Selected catalogs require distinct exact identities")
        else:
            RuleTarget(
                name=self.name,
                kind="catalog",
                match=self.match,
                pattern=self.expression,
            )
        return self


class CatalogRuleRead(BaseModel):
    # Read summaries may contain a pattern, unlike write-time bulk exact names.
    key: str
    name: str
    action: Literal["include", "exclude"]
    match: Literal["exact", "glob", "regex"]
    expression: str
    names: list[str]
    domain_kind: DomainKind | None = None
    domain_id: int | None = None
    matching_catalogs: int


class CatalogCounts(BaseModel):
    needs_review: int = 0
    included: int = 0
    excluded: int = 0
    conflicts: int = 0
    all: int = 0
    resolved: int = 0


class CatalogItem(BaseModel):
    id: int
    name: str
    identity: str
    state: Category
    decision: Decision


class CatalogWorklist(BaseModel):
    policy: PolicyRead
    items: list[CatalogItem]
    total: int
    counts: CatalogCounts
    rules: list[CatalogRuleRead]
    domains: list[SourceSystemDataDomain]
    allow_shared: bool = True
    allow_unassigned: bool = True
    enabled: bool
    validation: list[CatalogConflict] = Field(default_factory=list)
    delegated_rule_keys: list[str] = Field(default_factory=list)
    delegated_domain_ids: list[int] = Field(default_factory=list)


class CatalogOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(gt=0)
    operation: Literal["upsert", "delete", "convert", "restore"]
    key: str | None = None
    rule: CatalogRuleInput | None = None
    restore: PolicyInput | None = None
    request_id: UUID | None = None
    editor_revision: int | None = Field(default=None, ge=0)


class CatalogMatch(BaseModel):
    id: int
    name: str
    before: Category
    after: Category
    explanation: list[str]


class CatalogRulePreview(BaseModel):
    revision: int
    matching: int
    newly_resolved: int
    already_resolved: int
    conflicts: int
    blocked: int
    leaving_assets: int | None
    domain_changes: int | None
    items: list[CatalogMatch]
    offset: int
    limit: int
    validation: list[CatalogConflict] = Field(default_factory=list)
    valid: bool = True


class CatalogMutation(BaseModel):
    policy: PolicyRead
    previous: PolicyInput
    impact: CatalogRulePreview
    editor: "CatalogEditorRead | None" = None


class CatalogEditorContent(BaseModel):
    # This buffer intentionally accepts incomplete names, expressions and assignments without executing them.
    model_config = ConfigDict(extra="forbid")
    key: str | None = Field(default=None, max_length=36)
    name: str = Field(default="", max_length=255)
    action: Literal["include", "exclude"] = "include"
    match: Literal["exact", "glob", "regex"] = "glob"
    expression: str = Field(default="", max_length=30000)
    ids: list[int] = Field(default_factory=list, max_length=100)
    names: list[str] = Field(default_factory=list, max_length=100)
    domain: str = Field(default="", max_length=32)


class CatalogEditorRead(BaseModel):
    revision: int
    base_policy_revision: int
    content: CatalogEditorContent | None


class CatalogEditorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    base_policy_revision: int = Field(gt=0)
    content: CatalogEditorContent | None = None
