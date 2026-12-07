"""Official schema, filter contracts and deterministic semantic diff regressions."""

from copy import deepcopy
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.data_use_contracts.odcs_validation import SCHEMA_SHA256, PinnedODCSValidator
from app.data_use_contracts.policies import Author
from app.data_use_contracts.revision_diff import compare_scopes, semantic_value
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    ColumnBinding,
    ColumnPolicy,
    ColumnSnapshot,
    ProductConditions,
    RowFilterPolicy,
    ScopeSnapshot,
    TableBinding,
    TableSnapshot,
)


def document() -> dict:
    # Use the actual standard spellings instead of a Marketplace-specific contract dialect.
    return {
        "apiVersion": "v3.1.0",
        "kind": "DataContract",
        "id": "test-contract",
        "version": "1.0.0",
        "status": "draft",
        "schema": [],
    }


def test_real_pinned_official_schema_rejects_malformed_and_renamed_fields() -> None:
    # The deployed validator checks the vendored official release, including required fields and unknown names.
    validator = PinnedODCSValidator()
    assert validator.schema_sha256 == SCHEMA_SHA256
    assert validator.validate(document(), "v3.1.0") == []
    for update in (
        {"kind": "Other"},
        {"apiVersion": "v3.0.2"},
        {"api_version": "v3.1.0"},
        {"schema": "not-an-array"},
    ):
        assert validator.validate({**document(), **update}, "v3.1.0")
    missing = document()
    del missing["id"]
    assert validator.validate(missing, "v3.1.0")
    assert validator.validate(document(), "v4.0.0")


def test_schema_integrity_failure_cannot_turn_into_validation_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A modified schema fails closed instead of silently weakening official validation.
    monkeypatch.setattr(
        "app.data_use_contracts.odcs_validation.SCHEMA_SHA256", "0" * 64
    )
    with pytest.raises(RuntimeError, match="integrity"):
        PinnedODCSValidator()


def row_filter(**updates: object) -> RowFilterPolicy:
    # Stable filter IDs let callers revise one restriction without positional identity.
    value: dict[str, object] = {
        "filter_id": str(uuid4()),
        "data_product_id": 1,
        "table_asset_id": 10,
        "predicate": {"op": "eq", "column_asset_id": 11, "parameter": "region"},
        "referenced_column_asset_ids": [11],
        "parameters": {"region": "NL"},
        "reason": "Regional use",
    }
    value.update(updates)
    return RowFilterPolicy.model_validate(value)


@pytest.mark.parametrize(
    "operator", ["sql", "execute", "like", "regexp", "eq OR 1=1", "ge", "le"]
)
def test_unimplemented_or_executable_filter_operators_are_rejected(
    operator: str,
) -> None:
    # Public operators are explicit and tied to the implemented MySQL preview profile.
    with pytest.raises(ValidationError):
        row_filter(
            predicate={"op": operator, "column_asset_id": 11, "parameter": "region"}
        )


def test_nested_filters_require_exact_references_and_bound_parameters() -> None:
    # Grouped comparisons retain explicit parentheses and derived column references.
    predicate = {
        "op": "and",
        "arguments": [
            {"op": "gte", "column_asset_id": 11, "parameter": "minimum"},
            {
                "op": "or",
                "arguments": [
                    {"op": "in", "column_asset_id": 12, "parameter": "regions"},
                    {"op": "is_null", "column_asset_id": 12},
                ],
            },
        ],
    }
    valid = row_filter(
        predicate=predicate,
        referenced_column_asset_ids=[11, 12],
        parameters={"minimum": 10, "regions": ["NL", "BE"]},
    )
    assert RowFilterPolicy.model_validate_json(valid.model_dump_json()) == valid
    for change in (
        {"referenced_column_asset_ids": [11]},
        {"referenced_column_asset_ids": [11, 11, 12]},
        {"parameters": {"minimum": 10, "regions": "NL"}},
        {"parameters": {"minimum": 10, "regions": []}},
        {"parameters": {"minimum": 10, "regions": ["NL"], "unused": "x"}},
    ):
        with pytest.raises(ValidationError):
            row_filter(
                predicate=predicate,
                referenced_column_asset_ids=change.get(
                    "referenced_column_asset_ids", [11, 12]
                ),
                parameters=change.get("parameters", {"minimum": 10, "regions": ["NL"]}),
            )
    nested = {"op": "eq", "column_asset_id": 11, "parameter": "region"}
    for _ in range(9):
        nested = {"op": "and", "arguments": [nested]}
    with pytest.raises(ValidationError, match="8 levels"):
        row_filter(predicate=nested)


def test_raw_sql_and_incomplete_masking_configuration_are_rejected() -> None:
    # Owners cannot submit SQL through extra fields or mask decisions without a versioned identifier.
    base = {
        "data_product_id": 1,
        "table_asset_id": 10,
        "column_asset_id": 11,
        "reason": "Protect consumers",
    }
    for extras in (
        {"action": "mask"},
        {"action": "include", "parameters": {"sql": "DROP TABLE users"}},
        {"action": "exclude", "sql": "secret"},
    ):
        with pytest.raises(ValidationError):
            ColumnPolicy.model_validate({**base, **extras})
    with pytest.raises(ValidationError):
        row_filter(
            predicate={
                "op": "eq",
                "column_asset_id": 11,
                "parameter": "region",
                "sql": "1=1",
            }
        )


def scope() -> ScopeSnapshot:
    # One unchanged neighbouring product exposes accidental cross-scope diff pollution.
    return ScopeSnapshot(
        bindings_complete=True,
        policies=AccessPolicyDocument(
            columns=[
                ColumnPolicy(
                    data_product_id=p,
                    table_asset_id=p * 10,
                    column_asset_id=p * 10 + 1,
                    action="include",
                    reason="Requested",
                )
                for p in (1, 2)
            ],
            product_conditions=[
                ProductConditions(data_product_id=p, conditions=[]) for p in (1, 2)
            ],
        ),
        tables=[
            TableSnapshot(
                data_product_id=p,
                table_asset_id=p * 10,
                odcs_object_id=f"t{p}",
                canonical_location=f"mysql://source/db/t{p}",
                classification_code="PUBLIC",
                logical_type="object",
                physical_type="table",
                columns=[
                    ColumnSnapshot(
                        column_asset_id=p * 10 + 1,
                        odcs_property_id=f"c{p}",
                        canonical_location=f"mysql://source/db/t{p}/c",
                        classification_code="PUBLIC",
                        logical_type="string",
                        physical_type="VARCHAR(8)",
                    )
                ],
            )
            for p in (1, 2)
        ],
        document_properties={"apiVersion": "v3.1.0"},
    )


def changes(after: ScopeSnapshot) -> set[str]:
    # Flatten the grouped response only for assertions; production responses retain Product/Table/Column seams.
    products, shared = compare_scopes(
        scope(), after, Author(user_id=7), "Reviewed change"
    )
    assert all(product.data_product_id == 1 for product in products)
    return {
        change.change_type
        for product in products
        for change in [
            *product.changes,
            *(item for table in product.tables for item in table.changes),
            *(
                item
                for table in product.tables
                for column in table.columns
                for item in column.changes
            ),
        ]
    } | {change.change_type for change in shared}


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("logical_type", "integer", "logical_type_changed"),
        ("physical_type", "BIGINT", "physical_type_changed"),
        ("canonical_location", "mysql://source/db/new/c", "canonical_location_changed"),
        ("classification_code", "CONFIDENTIAL", "classification_obligations_changed"),
    ],
)
def test_semantic_diff_detects_type_location_and_classification_changes(
    field: str, value: str, expected: str
) -> None:
    # Changes are attached to the stable column ID, regardless of its array position or display name.
    after = scope()
    setattr(after.tables[0].columns[0], field, value)
    assert expected in changes(after)


def test_diff_tracks_tables_columns_policies_filters_and_usage_by_identity() -> None:
    # Additions, removals and restrictions remain deterministic and preserve actor/reason context.
    before, after = scope(), scope()
    after.tables[0].columns.append(
        ColumnSnapshot(
            column_asset_id=12,
            odcs_property_id="extra",
            canonical_location=None,
            classification_code="PUBLIC",
        )
    )
    after.policies.columns[0].action = "exclude"
    after.policies.product_conditions[0].conditions.append("No onward sharing")
    after.policies.row_filters.append(row_filter())
    types = changes(after)
    assert {
        "column_added",
        "include_to_exclude",
        "row_filter_added",
        "usage_restrictions_changed",
    } <= types
    product_changes, _ = compare_scopes(before, after, Author(user_id=7), "Reviewed")
    assert product_changes[0].tables[0].columns[0].column_asset_id == 11
    actor = product_changes[0].tables[0].columns[0].changes[0].actor
    assert actor is not None and actor.user_id == 7
    before.policies.row_filters = deepcopy(after.policies.row_filters)
    after.policies.row_filters[0].parameters["region"] = "BE"
    result, _ = compare_scopes(before, after, Author(user_id=7), "Narrow geography")
    assert any(
        change.change_type == "row_filter_modified"
        for change in result[0].tables[0].changes
    )
    removed = scope()
    removed.tables.pop(0)
    assert "table_removed" in changes(removed)
    removed = scope()
    removed.tables[0].columns.clear()
    assert "column_removed" in changes(removed)


def test_reordering_arrays_does_not_create_semantic_changes() -> None:
    # Identity matching and set-like policy ordering do not report moves as owner changes.
    before, after = scope(), scope()
    after.tables.reverse()
    after.policies.columns.reverse()
    after.policies.product_conditions.reverse()
    assert compare_scopes(before, after, Author(user_id=7), "Reordered") == ([], [])
    assert semantic_value({"values": [2, 1]}) == semantic_value({"values": [1, 2]})


def test_binding_contracts_reject_duplicate_stable_references() -> None:
    # Duplicate IDs cannot make the same catalogue column belong to two ODCS properties.
    column = ColumnBinding(
        column_asset_id=11,
        odcs_property_id="country",
        canonical_location=None,
        classification_code="UNCLASSIFIED",
    )
    with pytest.raises(ValidationError, match="Duplicate"):
        TableBinding(
            data_product_id=1,
            table_asset_id=10,
            odcs_object_id="orders",
            canonical_location=None,
            classification_code="UNCLASSIFIED",
            columns=[column, column],
        )


def test_semantic_diff_preserves_json_parameter_types() -> None:
    # A Boolean parameter is not silently treated as the numeric value one during authorization or diffing.
    before, after = scope(), scope()
    original = row_filter(parameters={"region": True})
    before.policies.row_filters.append(original)
    modified = original.model_copy(deep=True)
    modified.parameters["region"] = 1
    after.policies.row_filters.append(modified)
    products, _ = compare_scopes(before, after, Author(user_id=7), "Changed type")
    assert products[0].tables[0].changes[0].change_type == "row_filter_modified"


@pytest.mark.parametrize(
    ("before_action", "after_action", "kind"),
    [
        ("include", "mask", "include_to_mask"),
        ("mask", "include", "mask_to_include"),
        ("include", "exclude", "include_to_exclude"),
    ],
)
def test_diff_distinguishes_explicit_column_access_transitions(
    before_action: str, after_action: str, kind: str
) -> None:
    # A projection restriction and a masking change remain distinct review events.
    before, after = scope(), scope()
    for target, action in ((before, before_action), (after, after_action)):
        value = target.policies.columns[0].model_dump(mode="json")
        value["action"] = action
        if action == "mask":
            value.update(
                masking_policy_id="prefix",
                masking_policy_version="1",
                expected_output_type="string",
                parameters={"visible_prefix": 2},
            )
        target.policies.columns[0] = ColumnPolicy.model_validate(value)
    products, _ = compare_scopes(before, after, Author(user_id=7), "Reviewed")
    assert products[0].tables[0].columns[0].changes[0].change_type == kind


def test_diff_detects_mask_version_parameter_and_output_type_changes() -> None:
    # Versioned masking definitions and their typed parameters participate in semantic comparisons.
    before, after = scope(), scope()
    value = before.policies.columns[0].model_dump(mode="json")
    value.update(
        action="mask",
        masking_policy_id="prefix",
        masking_policy_version="1",
        expected_output_type="string",
        parameters={"visible_prefix": 2},
    )
    before.policies.columns[0] = ColumnPolicy.model_validate(value)
    value.update(
        masking_policy_version="2",
        expected_output_type="binary",
        parameters={"visible_prefix": 1},
    )
    after.policies.columns[0] = ColumnPolicy.model_validate(value)
    products, _ = compare_scopes(
        before, after, Author(user_id=7), "New mask definition"
    )
    assert (
        products[0].tables[0].columns[0].changes[0].change_type
        == "masking_policy_changed"
    )


@pytest.mark.parametrize(
    "timestamp",
    [
        "not-a-time",
        "2026-02-30T12:00:00Z",
        "2026-10-31T12:00:00",
        "2026-10-31 12:00:00Z",
        "2026-10-31T99:00:00Z",
    ],
)
def test_official_datetime_format_cannot_be_silently_skipped(timestamp: str) -> None:
    # Date/time format assertions run even without jsonschema's optional format packages.
    validator = PinnedODCSValidator()
    errors = validator.validate(
        {**document(), "contractCreatedTs": timestamp}, "v3.1.0"
    )
    assert errors and any(error.path.endswith("contractCreatedTs") for error in errors)
    assert (
        validator.validate(
            {**document(), "contractCreatedTs": "2026-10-31T12:30:00.123+01:00"},
            "v3.1.0",
        )
        == []
    )


@pytest.mark.parametrize(
    "location",
    [
        "not a URI",
        " https://example.test/api",
        "https://example.test/%zz",
        "https:\\example.test/api",
    ],
)
def test_official_uri_format_rejects_malformed_and_normalized_input(
    location: str,
) -> None:
    # Validation must not normalize invalid URI text into an apparently valid standard field.
    validator = PinnedODCSValidator()
    contract = {
        **document(),
        "servers": [{"server": "api", "type": "api", "location": location}],
    }
    assert validator.validate(contract, "v3.1.0")
    contract["servers"][0]["location"] = "https://example.test/api"
    assert validator.validate(contract, "v3.1.0") == []


def test_optional_policy_extensions_preserve_existing_approval_fingerprints() -> None:
    # Reading old column/filter JSON must not introduce new null fields into an owner's persisted scope hash.
    from app.data_use_contracts.policies import AccessPolicies
    from app.data_use_contracts.revisions import canonical_hash, scope_hash

    legacy = {
        "data_product_id": 1,
        "tables": [
            {
                "table_asset_id": 10,
                "columns": [{"column_asset_id": 11, "action": "include", "mask": None}],
                "row_filters": [
                    {
                        "action": "filter",
                        "table_asset_id": 10,
                        "combinator": "and",
                        "predicates": [
                            {
                                "column_asset_id": 11,
                                "operator": "eq",
                                "parameter": "region",
                            }
                        ],
                        "parameters": {"region": "NL"},
                        "reason": "Regional use",
                        "author": {"user_id": 1, "agent_id": None},
                    }
                ],
            }
        ],
        "conditions": [],
        "author": {"user_id": 1, "agent_id": None},
        "reason": "Original request",
    }
    expected = canonical_hash(
        {"schema_version": 1, "shared_conditions": [], "product": legacy}
    )
    parsed = AccessPolicies.model_validate({"products": [legacy]})
    assert scope_hash(parsed, 1) == expected
