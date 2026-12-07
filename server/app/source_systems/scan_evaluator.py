"""One deterministic evaluator shared by policy previews and scan execution."""

import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import TYPE_CHECKING

from app.source_systems.scan_schemas import (
    ContainerInput,
    Decision,
    DomainRuleInput,
    GroupFilterInput,
    PolicyInput,
    RuleTarget,
    ScopeRuleInput,
)
from app.unity_catalog.connector.profile import PROFILE as UNITY_PROFILE

if TYPE_CHECKING:
    from app.source_systems.filter_group_schemas import DelegationSnapshot


@dataclass(frozen=True)
class EvaluationPolicy:
    # Rule IDs are separate from author input so provenance survives publication.
    settings: PolicyInput
    domain_rule_ids: tuple[int, ...] = ()
    scope_rule_ids: tuple[int, ...] = ()
    delegation: "DelegationSnapshot | None" = None
    catalog_opt_in: bool = False
    scan_all_catalogs: bool = False


def catalog_scan_opt_in(source_type: str) -> bool:
    return source_type in UNITY_PROFILE.source_types


def connection_domain_id(source_type: str, domain_id: int | None) -> int | None:
    # A Unity Catalog connection with its own Data Domain owns every catalog it exposes.
    return domain_id if catalog_scan_opt_in(source_type) else None


def connection_domain_settings(domain_id: int) -> PolicyInput:
    # Express connection ownership through the existing evaluator without persisting catalog mappings.
    return PolicyInput(
        scope_rules=[
            ScopeRuleInput(
                name="Connection catalogs",
                kind="catalog",
                match="glob",
                pattern="*",
                action="include",
            )
        ],
        domain_rules=[
            DomainRuleInput(
                name="Connection Data Domain",
                kind="catalog",
                match="glob",
                pattern="*",
                action="domain",
                domain_id=domain_id,
            )
        ],
    )


def matches(rule: RuleTarget | GroupFilterInput, container: ContainerInput) -> bool:
    # An exact parent limits a reusable name pattern to one namespace.
    if not rule.enabled or rule.kind != container.kind:
        return False
    if (
        rule.parent_identity is not None
        and rule.parent_identity != container.parent_identity
    ):
        return False
    if rule.match == "exact":
        return rule.pattern == container.name
    if rule.match == "glob":
        return fnmatchcase(container.name, rule.pattern)
    return re.fullmatch(rule.pattern, container.name) is not None


def _evaluate_rules(
    policy: EvaluationPolicy,
    ancestors: list[ContainerInput],
    source_domain_id: int | None,
) -> Decision:
    # Walk root to leaf: exclusions persist, while closer domain mappings replace inherited ones.
    settings = policy.settings
    included = policy.scan_all_catalogs or (
        not policy.catalog_opt_in and settings.default_scan_action == "include"
    )
    excluded = False
    kind = (
        "unassigned"
        if settings.unmatched_domain_action == "unassigned"
        or (policy.scan_all_catalogs and source_domain_id is None)
        else ("domain" if source_domain_id is not None else "enterprise_shared")
    )
    domain_id = source_domain_id if kind == "domain" else None
    winning_id = None
    conflict = False
    catalog_conflict = False
    explanations: list[str] = []
    for container in ancestors:
        scope_matches = [r for r in settings.scope_rules if matches(r, container)]
        if settings.catalog_review_enabled and container.kind == "catalog":
            # Multiple exact names within one logical rule are one decision, never self-conflicts.
            owners = {
                rule.logical_key or f"legacy:{index}"
                for index, rule in enumerate(scope_matches)
            }
            catalog_conflict = len(owners) > 1
            if catalog_conflict:
                explanations.append(
                    "Overlapping catalog rules: "
                    + ", ".join(rule.name for rule in scope_matches)
                )
        if any(r.action == "exclude" for r in scope_matches):
            excluded = True
            explanations.append(f"Excluded at {container.canonical_identity}")
        if any(r.action == "include" for r in scope_matches):
            included = True
        assignments: list[tuple[int, DomainRuleInput]] = [
            (i, rule)
            for i, rule in enumerate(settings.domain_rules)
            if matches(rule, container)
        ]
        if container.kind != "catalog":
            # SQL namespace rules retain their established exact-name assignment priority.
            exact = [(i, rule) for i, rule in assignments if rule.match == "exact"]
            if exact:
                assignments = [
                    (index, rule)
                    for index, rule in assignments
                    if rule.match == "exact"
                    or all(
                        rule.logical_key and target.logical_key for _, target in exact
                    )
                ]
        if assignments:
            outcomes = {(rule.action, rule.domain_id) for _, rule in assignments}
            conflict = len(outcomes) > 1
            if conflict:
                kind, domain_id, winning_id = "unassigned", None, None
                explanations.append(
                    f"Conflicting domain mappings at {container.canonical_identity}"
                )
            else:
                index, rule = assignments[0]
                kind, domain_id = rule.action, rule.domain_id
                winning_id = (
                    policy.domain_rule_ids[index] if policy.domain_rule_ids else None
                )
                explanations.append(f"Domain mapping at {container.canonical_identity}")
    # Catalog review requires an explicit inclusion and explicit domain handling, even for unchanged Assets.
    pending = False
    catalog = next((node for node in ancestors if node.kind == "catalog"), None)
    if excluded and not catalog_conflict:
        # Mandatory exclusions remove eligibility regardless of otherwise incompatible assignments.
        conflict = False
    if settings.catalog_review_enabled and catalog is not None:
        resolved = any(
            r.action == "include" and matches(r, catalog) for r in settings.scope_rules
        ) and any(matches(r, catalog) for r in settings.domain_rules)
        if excluded and not catalog_conflict:
            conflict = False
        elif not resolved:
            included = included and policy.scan_all_catalogs
            pending = not conflict
            explanations.append(
                "Catalog still needs a mapping decision"
                if policy.scan_all_catalogs
                else "Catalog needs an explicit inclusion and domain decision; it will not be scanned"
            )
    if policy.catalog_opt_in:
        # Child inclusions and legacy defaults cannot grant access to an unapproved catalog.
        catalog_included = catalog is not None and any(
            rule.action == "include" and matches(rule, catalog)
            for rule in settings.scope_rules
        )
        catalog_has_domain = catalog is not None and any(
            rule.action == "domain" and matches(rule, catalog)
            for rule in settings.domain_rules
        )
        admitted = catalog_included and catalog_has_domain
        included = included and (policy.scan_all_catalogs or admitted)
        pending = not excluded and (pending or not catalog_included)
        if not excluded and not admitted and not policy.scan_all_catalogs:
            explanations.append(
                "Catalog scanning requires a published Include rule and a Data Domain assignment"
            )
    conflict = conflict or catalog_conflict
    if catalog_conflict:
        pending = False
        kind, domain_id, winning_id = "unassigned", None, None
    return Decision(
        eligible=included and not excluded and not conflict,
        pending=pending,
        domain_kind=kind,  # type: ignore[arg-type]
        domain_id=domain_id,
        domain_rule_id=winning_id,
        conflict=conflict,
        explanation=explanations or ["Policy defaults"],
    )


def evaluate(
    policy: EvaluationPolicy,
    ancestors: list[ContainerInput],
    source_domain_id: int | None,
) -> Decision:
    # Explicit platform exclusions remain mandatory even inside approved delegations.
    baseline = _evaluate_rules(policy, ancestors, source_domain_id)
    # Context rows outside any delegation must still identify immutable platform exclusions.
    baseline.platform_locked = any(
        rule.action == "exclude" and matches(rule, node)
        for node in ancestors
        for rule in policy.settings.scope_rules
    )
    snapshot = policy.delegation
    if snapshot is None:
        return baseline
    claims = [
        group
        for group in snapshot.groups
        if (
            group.domain_id is not None
            and not baseline.conflict
            and baseline.domain_kind == "domain"
            and baseline.domain_id == group.domain_id
            and any(
                rule.action == "include" and matches(rule, node)
                for rule in policy.settings.scope_rules
                for node in ancestors
            )
        )
        or (
            group.domain_id is None
            and any(
                rule.action == "include"
                and rule.logical_key == group.source_rule_key
                and matches(rule, node)
                for rule in policy.settings.scope_rules
                for node in ancestors
            )
        )
    ]
    if not claims:
        return baseline
    # Unknown future names receive the same overlap protection as currently discovered catalogs.
    if len([group for group in claims if group.active]) > 1:
        baseline.eligible, baseline.conflict, baseline.pending = False, True, True
        baseline.explanation.append(
            "Overlapping connected inclusion rules require administrator review"
        )
        return baseline
    group = next((item for item in claims if item.active), claims[0])
    baseline.filter_group_id = group.group_id
    if not group.active or group.settings is None:
        baseline.explanation.append(
            "No active group filters; inherited source inclusion and assignment"
        )
        return baseline
    baseline.group_policy_id = group.policy_id
    # Ordinary exclusions preserve ownership; an administrator can also suspend inherited ownership.
    suspension_index = None
    for index, rule in enumerate(group.settings.scope_rules):
        if rule.action == "exclude" and any(matches(rule, node) for node in ancestors):
            baseline.eligible = False
            baseline.group_rule_index = index
            baseline.explanation.append(f"Excluded by Filter Group filter: {rule.name}")
            if rule.suspend_inherited_domain:
                suspension_index = index
    if (
        suspension_index is not None
        and policy.catalog_opt_in
        and not baseline.platform_locked
        and baseline.domain_kind == "domain"
    ):
        baseline.group_rule_index = suspension_index
        baseline.domain_kind, baseline.domain_id, baseline.domain_rule_id = (
            "unassigned",
            None,
            None,
        )
        baseline.inherited_domain_suspended = True
        baseline.explanation.append("Inherited Data Domain is suspended while excluded")
    return baseline


def may_enumerate_children(
    policy: EvaluationPolicy,
    ancestors: list[ContainerInput],
    source_domain_id: int | None,
    *,
    resolved_catalogs_only: bool = False,
) -> bool:
    # Preview and execution share traversal boundaries: mandatory exclusions always stop child requests.
    if not ancestors or any(
        rule.action == "exclude" and matches(rule, node)
        for node in ancestors
        for rule in policy.settings.scope_rules
    ):
        return False
    decision = evaluate(policy, ancestors, source_domain_id)
    container = ancestors[-1]
    if policy.catalog_opt_in:
        return decision.eligible
    if container.kind == "schema":
        return decision.eligible
    # Connected groups cannot create child delegations or expand a source inclusion.
    if decision.filter_group_id is None:
        return (
            not (resolved_catalogs_only and policy.settings.catalog_review_enabled)
            or decision.eligible
        )
    return decision.eligible
