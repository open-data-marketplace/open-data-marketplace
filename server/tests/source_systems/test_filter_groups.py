"""Connected inclusion scope and optional exclusions share the worker's deterministic evaluator."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Literal
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.source_systems import filter_group_router
from app.source_systems.filter_group_schemas import DelegationSnapshot, GroupSnapshot
from app.source_systems.scan_evaluator import (
    EvaluationPolicy,
    evaluate,
    may_enumerate_children,
)
from app.source_systems.scan_schemas import (
    ContainerInput,
    Decision,
    DomainRuleInput,
    PolicyInput,
    ScopeRuleInput,
)
from app.users.model import User

KEY = str(uuid4())
ROOT = "unity_catalog://source/"


@pytest.mark.parametrize(
    "scope,expected",
    [
        (
            {
                "mapping_group_results": {
                    "4": {
                        "assets_discovered": 17,
                        "assets_created": 12,
                        "containers_seen": 23,
                    }
                }
            },
            (17, 12, 23),
        ),
        (
            {
                "filter_group_results": {
                    "4": {
                        "assets_discovered": 19,
                        "assets_created": 14,
                        "containers_seen": 25,
                    }
                }
            },
            (19, 14, 25),
        ),
        (
            {
                "filter_group_results": {},
                "mapping_group_results": {"4": {"assets_discovered": 17}},
            },
            (0, 0, 0),
        ),
    ],
)
def test_group_run_counters_preserve_both_historical_formats(
    monkeypatch, scope, expected
):
    # Renaming the API must not replace retained pre-rename scan results with fabricated zeros.
    db = MagicMock()
    monkeypatch.setattr(
        filter_group_router.service,
        "group_for",
        lambda *_, **_kwargs: (
            None,
            SimpleNamespace(created_at=datetime(2026, 1, 1, tzinfo=UTC)),
        ),
    )
    db.scalars.return_value = [
        SimpleNamespace(
            mapping_snapshot=DelegationSnapshot(
                source_policy_id=2,
                source_domain_id=7,
                groups=[group()],
            ).model_dump(mode="json"),
            scope_json=scope,
            id=6,
            scan_policy_id=2,
            status="succeeded",
            job_kind="sync",
        )
    ]
    result = filter_group_router.runs(1, 4, db, User(id=1), offset=0, limit=50)
    counters = result[0].results
    assert (
        counters.assets_discovered,
        counters.assets_created,
        counters.containers_seen,
    ) == expected


def test_decision_requires_the_canonical_filter_group_field():
    decision = Decision.model_validate(
        {"filter_group_id": 7, "eligible": False, "domain_kind": "enterprise_shared"}
    )
    assert decision.model_dump()["filter_group_id"] == 7
    with pytest.raises(ValidationError, match="mapping_group_id"):
        Decision.model_validate(
            {
                "mapping_group_id": 7,
                "eligible": False,
                "domain_kind": "enterprise_shared",
            }
        )


def source(pattern="banking_*", domain=7, key=KEY):
    # One logical inclusion owns its scan admission and assignment across policy versions.
    return PolicyInput(
        default_scan_action="exclude",
        scope_rules=[
            ScopeRuleInput(
                name="Banking",
                kind="catalog",
                match="glob",
                pattern=pattern,
                action="include",
                logical_key=key,
            )
        ],
        domain_rules=[
            DomainRuleInput(
                name="Banking",
                kind="catalog",
                match="glob",
                pattern=pattern,
                action="domain",
                domain_id=domain,
                logical_key=key,
            )
        ],
    )


def group(settings=None, active=True, key=KEY, identity=4):
    # No group policy is a valid default, rather than a pending delegation.
    return GroupSnapshot(
        group_id=identity,
        active=active,
        revision=1,
        source_rule_key=key,
        policy_id=1 if settings else None,
        settings=settings,
    )


def filters(
    kind: Literal["catalog", "schema"] = "schema", pattern="test_*", parent=None
):
    # Additional filters cannot create eligibility or replace a domain assignment.
    return PolicyInput(
        scope_rules=[
            ScopeRuleInput(
                name="Exclude test data",
                kind=kind,
                match="glob",
                pattern=pattern,
                parent_identity=parent,
                action="exclude",
            )
        ]
    )


def chain(name="banking_payments", schema="production"):
    # Catalog and schema containment supply all scope needed by the evaluator.
    return [
        ContainerInput(kind="catalog", name=name, canonical_identity=ROOT + name),
        ContainerInput(
            kind="schema",
            name=schema,
            canonical_identity=ROOT + name + "/" + schema,
            parent_identity=ROOT + name,
        ),
    ]


def decide(groups, settings=None, names=None):
    # Runs use a frozen delegation snapshot and the exact source-policy rule identities.
    policy = EvaluationPolicy(
        settings or source(),
        domain_rule_ids=(101,),
        delegation=DelegationSnapshot(
            source_policy_id=2, source_domain_id=None, groups=groups
        ),
    )
    return evaluate(policy, names or chain(), None)


def test_no_filters_preserves_source_assignment_and_admission():
    # Neither an empty group nor its first empty published policy requires a second inclusion.
    for settings in (None, PolicyInput()):
        result = decide([group(settings)])
        assert result.eligible and result.domain_id == 7 and not result.pending
        assert result.domain_rule_id == 101 and result.filter_group_id == 4


def test_new_catalogs_automatically_enter_connected_scope():
    # Matching does not depend on previously discovered names or exact scope grants.
    result = decide([group()], names=chain("banking_brand_new"))
    assert result.filter_group_id == 4 and result.eligible and result.domain_id == 7
    outside = decide([group(filters("catalog", "*"))], names=chain("insurance_prod"))
    assert outside.filter_group_id is None and not outside.eligible


def test_group_exclusion_cannot_change_inherited_assignment():
    # Filtered Assets retain their governance assignment while becoming scan-ineligible.
    result = decide([group(filters())], names=chain(schema="test_scratch"))
    assert (
        not result.eligible and result.domain_id == 7 and result.group_rule_index == 0
    )
    assert result.domain_rule_id == 101


def test_source_exclusions_remain_mandatory():
    # A source exclusion cannot be reopened by even a malformed group inclusion.
    settings = source()
    settings.scope_rules.append(
        ScopeRuleInput(
            name="Platform exclusion",
            kind="schema",
            pattern="production",
            action="exclude",
        )
    )
    result = decide([group(PolicyInput())], settings)
    assert not result.eligible and result.platform_locked


def test_disabled_group_restores_unfiltered_source_behavior():
    # Disabling delegation removes the extra filters, not the administrator's source inclusion.
    result = decide([group(filters("catalog", "*"), active=False)])
    assert result.eligible and result.domain_id == 7 and result.group_policy_id is None


def test_parent_filter_is_exact_and_clipped_to_source_rule():
    # Identical schema names in another catalog do not share a parent-specific filter.
    overlay = filters(parent=ROOT + "banking_payments")
    assert not decide([group(overlay)], names=chain(schema="test_scratch")).eligible
    assert decide(
        [group(overlay)], names=chain("banking_cards", "test_scratch")
    ).eligible


def test_source_rule_removal_or_narrowing_removes_authority():
    # A retained group cannot preserve an old scope after its source inclusion changes.
    for settings in (
        PolicyInput(default_scan_action="exclude"),
        source("banking_cards"),
    ):
        result = decide([group()], settings)
        assert not result.eligible and result.filter_group_id is None


def test_new_parent_assignment_is_inherited_with_stable_rule_key():
    # A new published source version can change the assignment without rewriting group filters.
    result = decide([group()], source(domain=8))
    assert result.eligible and result.domain_id == 8


def test_ambiguous_delegation_holds_future_matches():
    # Evaluation is safe even if competing groups reach a worker through corrupted input.
    other = str(uuid4())
    settings = source()
    extra = source("banking_pay*", key=other)
    settings.scope_rules.extend(extra.scope_rules)
    settings.domain_rules.extend(extra.domain_rules)
    result = decide([group(), group(key=other, identity=5)], settings)
    assert not result.eligible and result.conflict and result.pending


def test_traversal_respects_catalog_and_schema_exclusions():
    # Filtered containers cause no child metadata enumeration.
    policy = EvaluationPolicy(
        source(),
        delegation=DelegationSnapshot(
            source_policy_id=2,
            source_domain_id=None,
            groups=[group(filters("catalog", "banking_*"))],
        ),
    )
    assert not may_enumerate_children(policy, chain()[:1], None)
    inherited = replace(
        policy,
        delegation=DelegationSnapshot(
            source_policy_id=2, source_domain_id=None, groups=[group()]
        ),
    )
    assert may_enumerate_children(inherited, chain(), None)


def test_disabling_parent_inclusion_and_assignment_suspends_the_group():
    # Both halves of a logical source rule are disabled together, leaving no executable group scope.
    settings = source()
    for rule in [*settings.scope_rules, *settings.domain_rules]:
        rule.enabled = False
    disabled = PolicyInput.model_validate(settings.model_dump())
    result = decide([group()], disabled)
    assert not result.eligible and result.filter_group_id is None
