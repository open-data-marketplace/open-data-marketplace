"""Future catalog overlap validation never certifies safety from a finite inventory sample."""

from fnmatch import fnmatchcase
from itertools import product
from typing import Literal
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.source_systems.catalog_conflicts import (
    MatchType,
    conflicts,
    overlap,
    require_valid,
    validate_change,
)
from app.source_systems.scan_evaluator import EvaluationPolicy, evaluate
from app.source_systems.scan_schemas import (
    ContainerInput,
    DomainRuleInput,
    PolicyInput,
    ScopeRuleInput,
)


def policy(patterns, domains=(1, 2), match: Literal["exact", "glob", "regex"] = "glob"):
    # Logical include/domain pairs are the same representation accepted by the worklist API.
    scopes, assignments = [], []
    for index, pattern in enumerate(patterns):
        key = str(uuid4())
        scopes.append(
            ScopeRuleInput(
                name=f"Rule {index}",
                kind="catalog",
                match=match,
                pattern=pattern,
                action="include",
                logical_key=key,
            )
        )
        value = domains[index]
        assignments.append(
            DomainRuleInput(
                name=f"Rule {index}",
                kind="catalog",
                match=match,
                pattern=pattern,
                action="domain" if value else "unassigned",
                domain_id=value,
                logical_key=key,
            )
        )
    return PolicyInput(
        catalog_review_enabled=True,
        default_scan_action="exclude",
        scope_rules=scopes,
        domain_rules=assignments,
    )


@pytest.mark.parametrize(
    "left,right,expected",
    [
        ("customer_*", "customer_data*", True),
        ("customer_*", "cus_*", False),
        ("*", "*", True),
        ("a?", "b*", False),
        ("a*b", "ab*", True),
        ("?", "??", False),
        ("*a", "b*", True),
        ("[ab]*", "c*", None),
    ],
)
def test_future_glob_overlap(left, right, expected):
    # Unseen catalogs are considered without creating source fixtures or enumerating wildcard expansions.
    assert overlap("glob", left, "glob", right).overlaps is expected


def test_overlap_witnesses_and_disjointness_agree_with_actual_glob_semantics():
    # Exhaustively sample small names to detect a false disjointness claim or an invented witness.
    patterns = ("*", "a*", "*a", "a?", "?b", "a*b", "?", "??", "b*a")
    names = [
        "".join(chars) for size in range(1, 6) for chars in product("ab", repeat=size)
    ]
    for left, right in product(patterns, repeat=2):
        result = overlap("glob", left, "glob", right)
        if any(fnmatchcase(name, left) and fnmatchcase(name, right) for name in names):
            assert result.overlaps is not False, (left, right)
        if result.witness:
            assert fnmatchcase(result.witness, left) and fnmatchcase(
                result.witness, right
            )


def test_future_conflicts_do_not_require_current_catalog_examples():
    # Both assignments are rejected even when discovery currently has no matching names.
    issues = conflicts(policy(("customer_*", "customer_data*")))
    assert len(issues) == 1 and issues[0].blocking
    assert issues[0].possible_name == "customer_data" and not issues[0].example_catalogs
    with pytest.raises(HTTPException) as denied:
        require_valid(issues)
    assert denied.value.status_code == 409


def test_future_only_exclusion_overlap_is_blocking_without_present_catalog_conflicts():
    # Equal-action future exclusions are distinct rules, even with no provider catalog matching either.
    settings = PolicyInput(
        catalog_review_enabled=True,
        default_scan_action="exclude",
        scope_rules=[
            ScopeRuleInput(
                name=name,
                kind="catalog",
                match="glob",
                pattern=pattern,
                action="exclude",
                logical_key=str(uuid4()),
            )
            for name, pattern in (
                ("Future banking", "banking_*"),
                ("Future tests", "banking_test_*"),
            )
        ],
    )
    issues = conflicts(settings, ("bank_siba_dev", "bank_frtdl_dev", "system"))
    assert len(issues) == 1 and issues[0].blocking
    assert (
        issues[0].possible_name == "banking_test_" and issues[0].example_catalogs == []
    )
    assert not evaluate(
        EvaluationPolicy(settings),
        [ContainerInput(kind="catalog", name="system", canonical_identity="test")],
        None,
    ).conflict
    with pytest.raises(HTTPException):
        require_valid(issues)


def test_same_domain_overlap_is_blocking_in_catalog_review():
    # Equal actions and domains cannot give distinct catalog rules implicit precedence.
    issues = conflicts(policy(("customer_*", "customer_data*"), (1, 1)))
    assert issues[0].code == "rule_overlap" and issues[0].blocking
    with pytest.raises(HTTPException):
        require_valid(issues)


def test_exact_and_pattern_conflicts_are_prevented_for_new_logical_rules():
    # New catalog rules cannot hide a contradictory assignment behind exact-match precedence.
    settings = policy(("customer_*", "customer_data"))
    settings.scope_rules[1].match = settings.domain_rules[1].match = "exact"
    assert conflicts(settings)[0].blocking
    # Retired unlinked overrides no longer receive implicit runtime priority.
    settings.scope_rules[0].logical_key = settings.domain_rules[0].logical_key = None
    assert conflicts(settings)[0].blocking
    settings.catalog_review_enabled = False
    assert conflicts(settings)


@pytest.mark.parametrize("other", ["enterprise_shared", "unassigned"])
def test_explicit_null_domain_outcomes_are_distinct_assignments(other):
    # Shared infrastructure and explicit Unassigned are real choices, not missing domain selections.
    settings = policy(("customer_*", "customer_data*"))
    settings.domain_rules[1].action, settings.domain_rules[1].domain_id = other, None
    assert conflicts(settings)[0].blocking


def test_exclusions_shadow_assignments_without_domain_conflict():
    # A source-wide mandatory exclusion cannot be turned into eligibility by conflicting inclusions.
    settings = policy(("customer_*", "customer_data*"))
    settings.scope_rules.append(
        ScopeRuleInput(
            name="Locked",
            kind="catalog",
            pattern="customer_*",
            match="glob",
            action="exclude",
        )
    )
    assert all(issue.blocking for issue in conflicts(settings))
    settings.catalog_review_enabled = False
    issue = conflicts(settings)[0]
    assert issue.code == "shadowed" and not issue.blocking


def test_complex_regex_overlap_is_conservative_and_exact_regex_is_decidable():
    # A safe regex may still be outside the future-overlap analyzer; that is never a certificate of compatibility.
    assert overlap("regex", r"customer_\d+", "glob", "customer_*").overlaps is None
    assert overlap("regex", r"customer_.*", "glob", "finance_*").overlaps is False
    assert overlap("exact", "customer_123", "regex", r"customer_\d+").overlaps is True


def test_existing_conflicts_block_the_complete_candidate_before_save():
    # An unchanged unsafe pair elsewhere in the candidate still blocks every executable write.
    settings = policy(("customer_*", "customer_data*"))
    unchanged = validate_change(settings, settings)
    assert unchanged and any(issue.blocking for issue in unchanged)
    assert any(issue.blocking for issue in conflicts(settings))


@pytest.mark.parametrize(
    "left_match,right_match,left,right",
    [
        ("exact", "exact", "banking_test_payments", "banking_test_payments"),
        ("exact", "glob", "banking_test_payments", "banking_test_*"),
        ("exact", "regex", "banking_test_payments", "banking_test_.*"),
        ("glob", "glob", "banking_te*", "banking_test_*"),
        ("glob", "regex", "banking_te*", "banking_test_.*"),
        ("regex", "regex", "banking_te.*", "banking_test_.*"),
    ],
)
@pytest.mark.parametrize("same", [True, False])
@pytest.mark.parametrize("disjoint", [True, False])
def test_all_pattern_pairs_agree_with_scan_execution(
    left_match: MatchType, right_match: MatchType, left, right, same, disjoint
):
    # Future-name proof is independent of inventory; only incompatible, unprioritized outcomes block.
    right = "finance_payments" if disjoint else right
    settings = policy((left, right), domains=(1, 1 if same else 2))
    settings.scope_rules[0].match = settings.domain_rules[0].match = left_match
    settings.scope_rules[1].match = settings.domain_rules[1].match = right_match
    issues = conflicts(settings)
    assert any(issue.blocking for issue in issues) == (not disjoint)
    if not disjoint:
        assert issues[0].possible_name
        decision = evaluate(
            EvaluationPolicy(settings),
            [
                ContainerInput(
                    kind="catalog",
                    name=issues[0].possible_name,
                    canonical_identity="test",
                )
            ],
            None,
        )
        assert decision.conflict
        assert not decision.eligible


def test_disabled_rule_and_case_sensitive_future_names():
    # Enabling an unsafe pair changes validation, while differently cased names remain separate.
    settings = policy(("banking_te*", "banking_test_*"))
    settings.scope_rules[1].enabled = settings.domain_rules[1].enabled = False
    assert not conflicts(settings)
    settings.scope_rules[1].enabled = settings.domain_rules[1].enabled = True
    assert conflicts(settings)[0].blocking
    settings.scope_rules[1].pattern = settings.domain_rules[1].pattern = (
        "Banking_test_*"
    )
    assert not conflicts(settings)


def test_exact_rules_do_not_hide_conflicting_catalog_assignments():
    # An exact catalog match cannot silently override a different domain assignment.
    settings = policy(("banking_*", "banking_test"))
    settings.scope_rules[1].match = settings.domain_rules[1].match = "exact"
    assert any(issue.blocking for issue in conflicts(settings))
    node = ContainerInput(
        kind="catalog", name="banking_test", canonical_identity="test"
    )
    assert evaluate(EvaluationPolicy(settings), [node], None).conflict


def test_bounded_regex_unknown_and_literal_escaping_are_explicit():
    # Unsupported intersection analysis never certifies future disjointness; literal punctuation keeps its meaning.
    settings = policy((r"banking_\d+", "banking_*"))
    settings.scope_rules[0].match = settings.domain_rules[0].match = "regex"
    issue = conflicts(settings)[0]
    assert issue.blocking and issue.code == "uncertain_overlap"
    assert "Cannot verify overlap" in issue.message
    assert overlap("exact", "banking_*", "regex", r"banking_\*").overlaps is True
    assert overlap("exact", "banking_X", "regex", r"banking_\*").overlaps is False
    assert overlap("exact", "x" * 256, "glob", "*").overlaps is False


def test_examples_expose_conflicts_even_with_a_third_exact_rule():
    # An additional exact match never hides conflicting catalog assignments.
    settings = policy(("banking_te*", "banking_test_*"))
    settings.catalog_review_enabled = False
    extra = policy(("banking_test_",), domains=(1,), match="exact")
    extra.scope_rules[0].logical_key = extra.domain_rules[0].logical_key = None
    settings.scope_rules.extend(extra.scope_rules)
    settings.domain_rules.extend(extra.domain_rules)
    issue = conflicts(settings)[0]
    assert issue.code == "domain_conflict" and issue.possible_name == "banking_test_"
    issue = conflicts(settings, ("banking_test_payments",))[0]
    assert issue.code == "domain_conflict"
    assert issue.possible_name == "banking_test_"
    settings = policy((r"banking_\d+", "banking_*"))
    settings.catalog_review_enabled = False
    settings.scope_rules[0].match = settings.domain_rules[0].match = "regex"
    issue = conflicts(settings, ("banking_123",))[0]
    assert issue.code == "domain_conflict" and issue.possible_name == "banking_123"
