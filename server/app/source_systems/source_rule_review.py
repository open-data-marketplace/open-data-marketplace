"""Read published source rules with their directly connected Filter Groups."""

from collections.abc import Sequence
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.model import Domain
from app.source_systems import scan_service
from app.source_systems.filter_group_model import FilterGroup
from app.source_systems.model import SourceSystem
from app.source_systems.scan_evaluator import catalog_scan_opt_in
from app.source_systems.scan_schemas import (
    DomainRuleRead,
    PublishedSourceRule,
    PublishedSourceRules,
    RuleFilterGroup,
    ScopeRuleRead,
)


def published_rules(db: Session, source: SourceSystem) -> PublishedSourceRules:
    # Only the active immutable source policy belongs in the read-only viewer.
    if source.active_scan_policy_id is None:
        return PublishedSourceRules(policy_id=None, version=None, rules=[])
    record = scan_service.get_policy(db, source.id, source.active_scan_policy_id)
    policy = scan_service.read_policy(db, record)
    if policy.status != "published":
        return PublishedSourceRules(policy_id=None, version=None, rules=[])
    domains = dict(db.execute(select(Domain.id, Domain.name)).all())
    # The relationship is explicit and survives new policy versions; exclusions never authorize groups.
    groups = {
        (
            group.domain_id if group.domain_id is not None else group.source_rule_key
        ): RuleFilterGroup(
            id=group.id,
            name=domains.get(group.domain_id, group.name)
            if group.domain_id is not None
            else group.name,
        )
        for group in db.scalars(
            select(FilterGroup).where(
                FilterGroup.source_system_id == source.id,
                FilterGroup.deleted_at.is_(None),
            )
        )
    }
    rows = []
    categories: tuple[
        tuple[Literal["scope", "domain"], Sequence[ScopeRuleRead | DomainRuleRead]], ...
    ] = (
        ("scope", policy.scope_rules),
        ("domain", policy.domain_rules),
    )
    for category, rules in categories:
        for rule in rules:
            # Every inclusion mapping into a Domain shows that Domain's Filter Group.
            assignment = next(
                (
                    item
                    for item in policy.domain_rules
                    if item.logical_key == rule.logical_key
                    and item.enabled
                    and item.action == "domain"
                ),
                None,
            )
            identity = (
                assignment.domain_id
                if catalog_scan_opt_in(source.source_type) and assignment is not None
                else rule.logical_key
            )
            connected = groups.get(identity) if identity is not None else None
            # Assignment destinations describe inherited Data Domains independently of group membership.
            domain_name = None
            if isinstance(rule, DomainRuleRead):
                domain_name = (
                    domains.get(rule.domain_id, f"Data Domain {rule.domain_id}")
                    if rule.action == "domain" and rule.domain_id is not None
                    else rule.action.replace("_", " ").capitalize()
                )
            rows.append(
                PublishedSourceRule(
                    **rule.model_dump(exclude={"domain_id"}),
                    category=category,
                    domain_name=domain_name,
                    filter_groups=[connected]
                    if connected is not None
                    and (category == "domain" or rule.action == "include")
                    else [],
                )
            )
    return PublishedSourceRules(policy_id=policy.id, version=policy.version, rules=rows)
