"""Catalog review eligibility is the same shared contract used by metadata and lineage."""

from typing import Literal

import pytest
from pydantic import ValidationError

from app.source_systems.catalog_schemas import CatalogRuleInput
from app.source_systems.scan_evaluator import EvaluationPolicy, evaluate
from app.source_systems.scan_schemas import (
    ContainerInput,
    DomainKind,
    DomainRuleInput,
    PolicyInput,
    ScopeRuleInput,
)

KEY = "12345678-1234-1234-1234-123456789012"


def node(name="finance"):
    # Catalog evaluation never requires asset or table-row discovery.
    return ContainerInput(
        kind="catalog", name=name, canonical_identity=f"unitycatalog://test/{name}"
    )


def scope(action: Literal["include", "exclude"] = "include"):
    return ScopeRuleInput(
        name="Catalog",
        kind="catalog",
        match="glob",
        pattern="fin*",
        action=action,
        logical_key=KEY,
    )


def domain(kind: DomainKind = "unassigned", domain_id: int | None = None):
    return DomainRuleInput(
        name="Catalog",
        kind="catalog",
        match="glob",
        pattern="fin*",
        action=kind,
        domain_id=domain_id,
        logical_key=KEY,
    )


@pytest.mark.parametrize(
    "scopes,domains",
    [
        ([], []),
        ([], [domain().model_copy(update={"logical_key": None})]),
        ([scope().model_copy(update={"logical_key": None})], []),
    ],
)
def test_unresolved_catalogs_never_become_scan_eligible(scopes, domains):
    # A domain rule alone and a scope-only legacy rule cannot bypass catalog review.
    settings = PolicyInput(
        catalog_review_enabled=True,
        default_scan_action="exclude",
        scope_rules=scopes,
        domain_rules=domains,
    )
    result = evaluate(EvaluationPolicy(settings), [node()], 1)
    assert not result.eligible and result.pending


@pytest.mark.parametrize(
    "kind,domain_id", [("unassigned", None), ("enterprise_shared", None), ("domain", 1)]
)
def test_explicit_domain_decisions_complete_inclusion(kind, domain_id):
    settings = PolicyInput(
        catalog_review_enabled=True,
        default_scan_action="exclude",
        scope_rules=[scope()],
        domain_rules=[domain(kind, domain_id)],
    )
    result = evaluate(EvaluationPolicy(settings), [node()], 2)
    assert result.eligible and not result.pending and result.domain_kind == kind


def test_catalog_review_conflicts_cannot_be_shadowed_by_an_exclusion():
    # Distinct logical patterns with different effective domains are held out until resolved.
    rules = [
        scope(),
        scope().model_copy(
            update={"logical_key": "22345678-1234-1234-1234-123456789012"}
        ),
    ]
    assignments = [
        domain("domain", 1),
        domain("domain", 2).model_copy(update={"logical_key": rules[1].logical_key}),
    ]
    settings = PolicyInput(
        catalog_review_enabled=True,
        default_scan_action="exclude",
        scope_rules=rules,
        domain_rules=assignments,
    )
    assert evaluate(EvaluationPolicy(settings), [node()], 1).conflict
    settings.scope_rules.append(
        scope("exclude").model_copy(update={"logical_key": None})
    )
    result = evaluate(EvaluationPolicy(settings), [node()], 1)
    assert not result.eligible and result.conflict and not result.pending


def test_linked_include_cannot_be_half_saved():
    with pytest.raises(ValidationError, match="saved together"):
        PolicyInput(scope_rules=[scope()])
    with pytest.raises(ValidationError, match="explicit Data Domain"):
        CatalogRuleInput(name="Incomplete", action="include", expression="*")
    with pytest.raises(ValidationError):
        CatalogRuleInput(
            name="Unsafe", action="exclude", match="regex", expression="(a+)+"
        )


def test_legacy_inclusion_behavior_is_preserved_without_conversion():
    assert evaluate(EvaluationPolicy(PolicyInput()), [node()], 1).eligible


def test_future_names_follow_saved_rules_and_unmatched_names_stay_held():
    # The published pattern applies to future catalogs without changing the pinned rule set.
    settings = PolicyInput(
        catalog_review_enabled=True,
        default_scan_action="exclude",
        scope_rules=[scope()],
        domain_rules=[domain()],
    )
    policy = EvaluationPolicy(settings)
    assert evaluate(policy, [node("finance_new")], 1).eligible
    unmatched = evaluate(policy, [node("new_customer")], 1)
    assert not unmatched.eligible and unmatched.pending


def test_catalog_review_cannot_override_source_inclusion_or_platform_exclusions():
    # Connected groups inherit resolved source inclusion; suspending filters never grants extra scope.
    from tests.source_systems.test_filter_groups import decide, group, source

    settings = source()
    settings.catalog_review_enabled = True
    inherited = decide([group()], settings)
    assert inherited.eligible and inherited.filter_group_id == 4
    assert decide([group(active=False)], settings).eligible
    unresolved = PolicyInput(catalog_review_enabled=True, default_scan_action="exclude")
    assert not decide([group()], unresolved).eligible
    settings.scope_rules.append(
        ScopeRuleInput(
            name="Platform locked",
            kind="catalog",
            pattern="banking_payments",
            action="exclude",
        )
    )
    excluded = decide([group()], settings)
    assert not excluded.eligible and excluded.platform_locked
