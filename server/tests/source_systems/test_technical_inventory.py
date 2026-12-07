"""Technical inventory does not broaden namespace policy or population evidence."""

import pytest
from pydantic import TypeAdapter, ValidationError

from app.connectors.models import DiscoveryEnumeration, complete_column_population
from app.source_systems.scan_schemas import (
    ContainerInput,
    ContainerKind,
    ScopeRuleInput,
)


@pytest.mark.parametrize(
    "status",
    [
        "complete",
        "limited",
        "incomplete",
        "forbidden",
        "unavailable",
        "failed",
        "cancelled",
        "excluded",
        "not_requested",
    ],
)
def test_column_population_requires_explicit_complete_coverage(status):
    evidence = DiscoveryEnumeration(
        container_identity="provider://source/schema",
        asset_type_codes=("table", "view", "column"),
        status=status,
    )
    assert complete_column_population("provider://source/schema/table", [evidence]) is (
        status == "complete"
    )
    assert not complete_column_population(
        "provider://source/schema_other/table", [evidence]
    )


def test_specific_column_failure_overrides_broader_complete_population():
    broad = DiscoveryEnumeration(
        container_identity="provider://source/schema",
        asset_type_codes=("table", "view", "column"),
        status="complete",
    )
    specific = DiscoveryEnumeration(
        container_identity="provider://source/schema/table",
        asset_type_codes=("column",),
        status="unavailable",
    )
    assert not complete_column_population(
        "provider://source/schema/table", [broad, specific]
    )
    assert complete_column_population(
        "provider://source/schema/sibling", [specific, broad]
    )
    assert not complete_column_population("provider://source/schema/table", [])
    assert not complete_column_population(
        "provider://source/schema/table",
        [broad.model_copy(update={"asset_type_codes": ("table", "view")})],
    )


@pytest.mark.parametrize(
    "kind", ["catalog", "database", "schema", "table", "view", "column"]
)
def test_inventory_kind_is_separate_from_namespace_policy_contract(kind):
    assert TypeAdapter(ContainerKind).validate_python(kind) == kind
    data = {"kind": kind, "name": "example", "canonical_identity": "provider://example"}
    rule = {
        "kind": kind,
        "name": "Include example",
        "pattern": "example",
        "action": "include",
    }
    # Table previews can inherit policy decisions from their parent namespace.
    if kind in {"catalog", "database", "schema", "table"}:
        assert ContainerInput.model_validate(data).kind == kind
    else:
        with pytest.raises(ValidationError):
            ContainerInput.model_validate(data)

    # Source-wide scope rules remain limited to namespaces.
    if kind in {"catalog", "database", "schema"}:
        assert ScopeRuleInput.model_validate(rule).kind == kind
    else:
        with pytest.raises(ValidationError):
            ScopeRuleInput.model_validate(rule)
