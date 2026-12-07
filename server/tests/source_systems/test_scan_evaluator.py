"""Policy decisions retain scope safety and unambiguous domain assignment."""

import pytest
from pydantic import ValidationError

from app.source_systems.scan_evaluator import (
    EvaluationPolicy,
    evaluate,
    may_enumerate_children,
)
from app.source_systems.scan_schemas import (
    ContainerInput,
    DomainKind,
    DomainRuleInput,
    NamespaceKind,
    PolicyInput,
    ScopeRuleInput,
)


def container(name="main", kind: NamespaceKind = "catalog", parent=None):
    # Original names and exact parents prevent cross-catalog schema collisions.
    return ContainerInput(
        kind=kind,
        name=name,
        canonical_identity=(parent + "/" if parent else "unity_catalog://source/")
        + name,
        parent_identity=parent,
    )


def scope(action, pattern="main", kind: NamespaceKind = "catalog", **options):
    # Manual selections use the same exact rule contract as saved policies.
    return ScopeRuleInput(
        name="Scope choice", kind=kind, action=action, pattern=pattern, **options
    )


def domain(
    action: DomainKind = "domain",
    domain_id: int | None = 1,
    pattern="main",
    kind: NamespaceKind = "catalog",
    **options,
):
    # Shared and unassigned assignments carry no Data Domain identifier.
    return DomainRuleInput(
        name="Domain choice",
        kind=kind,
        action=action,
        domain_id=domain_id,
        pattern=pattern,
        **options,
    )


def decide(chain=None, **settings):
    # All expectations exercise the exact evaluator used by previews and workers.
    return evaluate(
        EvaluationPolicy(PolicyInput(**settings)), chain or [container()], 9
    )


def test_ancestor_exclusion_wins_over_child_include():
    # Child inclusion cannot escape an excluded catalog.
    root = container()
    child = container("finance", "schema", root.canonical_identity)
    result = decide(
        [root, child],
        scope_rules=[scope("exclude"), scope("include", "finance", "schema")],
    )
    assert not result.eligible


@pytest.mark.parametrize(
    "rules",
    [[], [scope("include", "finance", "schema")], [scope("include", enabled=False)]],
)
def test_unity_opt_in_never_uses_defaults_or_child_admission(rules):
    root = container()
    child = container("finance", "schema", root.canonical_identity)
    policy = EvaluationPolicy(PolicyInput(scope_rules=rules), catalog_opt_in=True)
    assert not evaluate(policy, [root, child], 9).eligible
    assert evaluate(policy, [root], 9).pending
    assert not may_enumerate_children(policy, [root], 9)


def test_unity_review_exclusion_denies_scanning_without_hiding_rule_conflicts():
    settings = PolicyInput(
        catalog_review_enabled=True,
        default_scan_action="exclude",
        scope_rules=[scope("include")],
    )
    policy = EvaluationPolicy(settings, catalog_opt_in=True)
    assert evaluate(policy, [container()], 9).pending
    assert not may_enumerate_children(policy, [container()], 9)
    settings.scope_rules.append(scope("exclude", "m*", match="glob"))
    result = evaluate(policy, [container()], 9)
    assert not result.eligible and result.conflict and not result.pending


def test_included_parent_covers_descendants_and_new_names_follow_default():
    # An include rule opens the selected namespace while the default holds new namespaces out.
    root = container()
    assert decide(
        [root, container("new", "schema", root.canonical_identity)],
        default_scan_action="exclude",
        scope_rules=[scope("include")],
    ).eligible
    assert not decide(
        [container("other")],
        default_scan_action="exclude",
        scope_rules=[scope("include")],
    ).eligible


def test_closest_schema_assignment_overrides_catalog():
    # Schema governance can differ from the platform and its parent catalog.
    root = container()
    result = decide(
        [root, container("finance", "schema", root.canonical_identity)],
        domain_rules=[domain(), domain(domain_id=2, pattern="finance", kind="schema")],
    )
    assert (result.domain_kind, result.domain_id) == ("domain", 2)


def test_exact_catalog_assignment_does_not_override_conflicting_patterns():
    # Conflicting catalog ownership must be resolved through logical mappings.
    result = decide(
        domain_rules=[
            domain(domain_id=2, pattern="*", match="glob"),
            domain(domain_id=3),
        ]
    )
    assert result.conflict and not result.eligible


@pytest.mark.parametrize("kind", ["database", "schema"])
def test_sql_namespace_exact_assignments_retain_priority(kind):
    # Removing the Unity Catalog editor does not change existing SQL namespace ownership.
    result = decide(
        [container(kind=kind)],
        domain_rules=[
            domain(domain_id=2, pattern="*", match="glob", kind=kind),
            domain(domain_id=3, kind=kind),
        ],
    )
    assert result.domain_id == 3 and not result.conflict


def test_conflicting_patterns_hold_out_only_matching_containers():
    # Conflicts never silently choose the first pattern.
    rules = [
        domain(pattern="m*", match="glob"),
        domain(domain_id=2, pattern="*n", match="glob"),
    ]
    assert decide(domain_rules=rules).conflict
    assert not decide(domain_rules=rules).eligible
    assert decide([container("other")], domain_rules=rules).eligible
    assert decide(domain_rules=list(reversed(rules))) == decide(domain_rules=rules)


@pytest.mark.parametrize("action", ["enterprise_shared", "unassigned"])
def test_shared_and_unassigned_remain_distinct(action):
    # Neither null-domain outcome is mistaken for a specific Data Domain.
    result = decide(domain_rules=[domain(action=action, domain_id=None)])
    assert result.domain_kind == action and result.domain_id is None


def test_exact_parent_and_disabled_rules():
    # A schema rule for a different catalog or a disabled rule has no effect.
    root = container()
    child = container("finance", "schema", root.canonical_identity)
    result = decide(
        [root, child],
        domain_rules=[
            domain(pattern="finance", kind="schema", parent_identity="other"),
            domain(pattern="finance", kind="schema", enabled=False),
        ],
    )
    assert result.domain_id == 9


@pytest.mark.parametrize(
    "pattern", ["(a+)+$", "a*a*a*", "(a|aa)+", r"(a)\1", "a{1,10000}"]
)
def test_unsafe_regex_rejected(pattern):
    # Reject costly patterns at configuration time, before any source names are evaluated.
    with pytest.raises(ValidationError):
        scope("include", pattern, match="regex")


def test_safe_regex_and_source_defaults():
    # Bounded matching supports regex rules and preserves enterprise source semantics.
    assert (
        decide(scope_rules=[scope("exclude", "m[a-z]{1,9}", match="regex")]).eligible
        is False
    )
    result = evaluate(EvaluationPolicy(PolicyInput()), [container()], None)
    assert result.domain_kind == "enterprise_shared"
    assert decide(unmatched_domain_action="unassigned").domain_kind == "unassigned"


@pytest.mark.usefixtures("connector_registry_drivers")
def test_unity_identity_preserves_container_ancestry():
    # Custom connector schemes and escaped names must preserve the exact Catalog/Schema hierarchy.
    from app.source_systems.model import SourceSystem
    from app.source_systems.scan_service import chain_for_name

    source = SourceSystem(
        id=1, code="source", name="Source", source_type="unity_catalog"
    )
    chain = chain_for_name(
        source, "unity_catalog://source/catalog/schema%2Fname/table", "table"
    )
    assert [(item.kind, item.name) for item in chain] == [
        ("catalog", "catalog"),
        ("schema", "schema/name"),
        ("table", "table"),
    ]
    assert chain[1].parent_identity == "unity_catalog://source/catalog"
    assert chain[1].canonical_identity == "unity_catalog://source/catalog/schema%2Fname"


@pytest.mark.parametrize(
    ("scheme", "expected"),
    [
        ("unity_catalog", ["catalog", "schema", "table"]),
        ("databricks_unity_catalog", ["catalog", "schema", "table"]),
        ("mysql", ["database", "table"]),
        ("unknown", ["database", "table"]),
    ],
)
def test_reused_registry_preserves_uri_scheme_semantics(monkeypatch, scheme, expected):
    # Mixed legacy URI schemes retain their own hierarchy, even when the Source System has another type.
    from app import connectors
    from app.source_systems.model import SourceSystem
    from app.source_systems.scan_service import chain_for_name

    registry = connectors.create_default_registry()
    source = SourceSystem(id=1, code="source", name="Source", source_type="mysql")
    identity = f"{scheme}://source/catalog/schema%2Fname/table/column"
    original = chain_for_name(source, identity, "column")

    def reject_registry_rebuild():
        raise AssertionError("Retained Asset evaluation must reuse connector metadata")

    monkeypatch.setattr(connectors, "create_default_registry", reject_registry_rebuild)
    reused = chain_for_name(source, identity, "column", registry=registry)
    assert reused == original
    assert [item.kind for item in reused] == expected
