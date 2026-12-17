"""Pure history policy regression tests; no catalogue or database is required."""

from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone
from typing import cast

import pytest
from pydantic import JsonValue

from app.assets.history_policy import (
    ASSET_FIELDS,
    CONTEXT_FIELDS,
    SCHEMA_VERSION,
    Snapshot,
    attribute_included,
    build_snapshot,
    change_category,
    differences,
    normalize_description,
)


def snapshot(
    *,
    metadata: dict[str, JsonValue] | None = None,
    attributes: dict[str, JsonValue] | None = None,
    definitions: dict[str, JsonValue] | None = None,
    **asset: object,
) -> Snapshot:
    # Keep test inputs at the coordinator's already-serialized value boundary.
    return build_snapshot(
        {"metadata_json": metadata, **asset}, attributes or {}, definitions or {}
    )


def metadata_document(state: Snapshot) -> dict[str, JsonValue]:
    # Assert against exported JSON rather than the private representation.
    return cast(
        dict[str, JsonValue],
        cast(dict[str, JsonValue], state.document()["asset"])["metadata_json"],
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        (" \t\r\n ", None),
        (" Customer ", "Customer"),
        ("a\r\nb\rc", "a\nb\nc"),
        ("net  income", "net  income"),
        (" Header\n  code\t block\n ", "Header\n  code\t block"),
        ("<b>Customer</b>", "<b>Customer</b>"),
        ("e\u0301", "e\u0301"),
    ],
)
def test_description_normalization(raw: str | None, expected: str | None) -> None:
    # Historical equality ignores transport whitespace, not meaningful formatting.
    state = snapshot(description=raw)
    assert normalize_description(raw) == expected
    assert (
        cast(dict[str, JsonValue], state.document()["asset"])["description"] == expected
    )


def test_normalized_noop_and_meaningful_internal_formatting() -> None:
    # The policy never collapses indentation, repeated spaces or Unicode composition.
    assert not differences(snapshot(description=None), snapshot(description=" \r\n"))
    assert not differences(
        snapshot(description=" a\r\nb "), snapshot(description="a\nb")
    )
    for before, after in (
        ("net  income", "net income"),
        ("Header\n  code", "Header\ncode"),
        ("é", "e\u0301"),
    ):
        assert "/asset/description" in differences(
            snapshot(description=before), snapshot(description=after)
        )


def test_snapshot_is_detached_canonical_and_complete() -> None:
    # Neither a caller-owned object nor a returned document can rewrite old history.
    attrs: dict[str, JsonValue] = {"custom": {"nested": [1, 2]}}
    old = snapshot(attributes=attrs, name="Orders")
    attrs["custom"] = {"nested": [9]}
    exported = old.document()
    cast(dict[str, JsonValue], exported["attributes"])["custom"] = False
    assert old.document()["attributes"] == {"custom": {"nested": [1, 2]}}
    with pytest.raises(FrozenInstanceError):
        old.__setattr__("document_json", "{}")
    assert exported["schema_version"] == SCHEMA_VERSION
    assert set(cast(dict[str, JsonValue], exported["asset"])) == {
        *ASSET_FIELDS,
        "metadata_json",
    }
    assert set(cast(dict[str, JsonValue], exported["context"])) == set(CONTEXT_FIELDS)
    assert snapshot(attributes={"b": 2, "a": 1}) == snapshot(
        attributes={"a": 1, "b": 2}
    )


def test_context_and_definition_activation_are_not_change_drivers() -> None:
    # Inactive persisted values survive, but today's activation and labels are not history.
    before = snapshot(
        attributes={"custom": "kept"},
        definitions={
            "custom": {
                "data_type": "string",
                "is_multi_value": False,
                "is_active": False,
                "default_value": "secret default",
            },
            "default_only": {"data_type": "integer"},
        },
        data_owner_since=datetime(2026, 1, 1),
    )
    after = snapshot(
        attributes={"custom": "kept"},
        definitions={
            "custom": {
                "data_type": "string",
                "is_multi_value": False,
                "is_active": True,
                "name": "Renamed",
            }
        },
        data_owner_since=datetime(2026, 1, 2, tzinfo=UTC),
        first_discovered_at=datetime(2026, 1, 2),
        metadata_updated_at=datetime(2026, 1, 2),
        assignment_resolved_at=datetime(2026, 1, 2),
        product_family_id=99,
        last_seen_at=datetime(2026, 1, 2),
    )
    assert not differences(before, after)
    assert before.document()["attribute_definitions"] == {
        "custom": {"data_type": "string", "is_multi_value": False}
    }
    assert after.document()["attributes"] == {"custom": "kept"}


def test_context_uses_microsecond_utc_wire_strings() -> None:
    # Both database-naive and offset-aware context describe the same UTC instant.
    expected = "2026-01-02T03:04:05.000006Z"
    for value in (
        datetime(2026, 1, 2, 3, 4, 5, 6),
        datetime(2026, 1, 2, 5, 4, 5, 6, tzinfo=timezone(timedelta(hours=2))),
        "2026-01-02T05:04:05.000006+02:00",
    ):
        context = snapshot(first_discovered_at=value).document()["context"]
        assert cast(dict[str, JsonValue], context)["first_discovered_at"] == expected


@pytest.mark.parametrize(
    "code",
    [
        "row_count",
        "file_size",
        "row_count_is_estimated",
        "estimated_data_length",
        "estimated_index_length",
        "sample_size",
        "sample_bytes",
        "sampled_at",
        "observed_at",
        "occurrences",
        "documents_containing",
        "null_observations",
        "presence_denominator",
        "profiling_timestamp",
        "view_definition",
        "sql_text",
        "expression",
        "generation_expression",
        "column_default",
        "validator",
        "options",
        "view_pipeline",
        "password",
    ],
)
def test_observation_and_sensitive_codes_are_excluded_in_all_mirrors(code: str) -> None:
    # A provider cannot make excluded values historical by duplicating them.
    before = snapshot()
    after = snapshot(
        attributes={code: "must not retain"},
        definitions={code: {"data_type": "string", "is_multi_value": False}},
        metadata={
            code: "must not retain",
            "_source_sync": {
                "properties": {code: "must not retain"},
                "attributes": {code: "must not retain"},
                "schema_observation": {code: "must not retain"},
            },
        },
    )
    assert not attribute_included(code)
    assert not differences(before, after)
    assert "must not retain" not in after.document_json


def test_custom_persisted_attributes_and_reviewed_raw_mirrors() -> None:
    # Unknown provider attributes need an actual persisted value, not just a definition.
    state = snapshot(
        attributes={
            "custom": {"accepted": None},
            "amount": "123456789012345678.1234567890",
        },
        definitions={"definition_only": {"data_type": "string"}},
        metadata={
            "_source_sync": {
                "attributes": {
                    "custom": {"accepted": None},
                    "definition_only": "unaccepted",
                    "unknown": "unreviewed",
                    "nullable": False,
                    "data_type": "integer",
                }
            }
        },
    )
    source = cast(dict[str, JsonValue], metadata_document(state)["_source_sync"])
    assert source["attributes"] == {
        "custom": {"accepted": None},
        "nullable": False,
        "data_type": "integer",
    }
    assert cast(dict[str, JsonValue], state.document()["attributes"])["amount"] == (
        "123456789012345678.1234567890"
    )


@pytest.mark.parametrize("owner", ["steward", "preserved", "unknown", None])
def test_source_description_has_history_under_any_ownership(owner: str | None) -> None:
    # A provider change has its own field and preserves the historical Marketplace Definition.
    def state(text: str) -> Snapshot:
        return snapshot(
            description="Curated definition",
            metadata={
                "_source_sync": {
                    "field_ownership": {"description": owner},
                    "source_description": text,
                }
            },
        )

    changes = differences(state("first"), state("second"))
    assert changes == {
        "/asset/metadata_json/_source_sync/source_description": {
            "old_present": True,
            "new_present": True,
            "old": "first",
            "new": "second",
        }
    }
    assert change_category(changes) == "business_metadata"
    assert not differences(state(" "), state(""))


def test_sql_enrichment_records_only_reported_comment_and_types() -> None:
    # Retain SQL evidence without importing its clocks, arbitrary properties or source SQL.
    before = snapshot(
        metadata={
            "_databricks_sql": {
                "columns": {"data_type": "INT", "full_data_type": "int"},
            }
        }
    )
    after = snapshot(
        metadata={
            "_databricks_sql": {
                "_provenance": {"run_id": 12},
                "columns": {
                    "comment": " Comment ",
                    "data_type": "BIGINT",
                    "full_data_type": "bigint",
                    "default_expression": "program text",
                },
            }
        }
    )
    diff = differences(before, after)
    assert set(diff) == {
        "/asset/metadata_json/_databricks_sql/columns/comment",
        "/asset/metadata_json/_databricks_sql/columns/data_type",
        "/asset/metadata_json/_databricks_sql/columns/full_data_type",
    }
    assert change_category(diff) == "mixed"


def test_source_description_and_stewardship_are_independently_meaningful() -> None:
    # Claiming stewardship matters even if visible normalized text stays identical.
    def state(owner: str, text: str) -> Snapshot:
        return snapshot(
            description="Customer",
            metadata={
                "_source_sync": {
                    "connector_type": "unity_catalog",
                    "identity_base": "native",
                    "field_ownership": {"description": owner, "unknown": "ignored"},
                    "source_description": text,
                }
            },
        )

    assert not differences(
        state("source", " Customer\r\n"), state("source", "Customer")
    )
    changed = differences(state("source", "Customer"), state("steward", "ignored"))
    assert "/asset/metadata_json/_source_sync/field_ownership/description" in changed
    assert change_category(changed) == "business_metadata"


def test_curated_provider_properties_preserve_namespaces_and_description_rules() -> (
    None
):
    # Accepted identity and comment changes remain distinct in both stored namespaces.
    properties: dict[str, JsonValue] = {
        "catalog_id": "CAT",
        "schema_id": "SCH",
        "table_id": "TABLE",
        "column_id": "COL",
        "parent_identity": "parent",
        "catalog_type": "MANAGED",
        "table_type": "TABLE",
        "position": 2,
        "engine": "InnoDB",
        "table_comment": " Customer\r\n  details ",
        "column_comment": "\tIdentifier\r",
        "nullable": False,
        "unknown": {"sql": "secret"},
        "scope_root": "receipt",
        "container_type": "table",
        "metadata_visibility": "receipt",
        "provider_created_at": "receipt",
        "_lifecycle_before_missing": "active",
        "import_id": 1,
        "availability": "receipt",
    }
    state = snapshot(
        metadata={
            **properties,
            "_source_sync": {
                **properties,
                "properties": {**properties, "table_id": "OTHER"},
                "schema_observation": {"data_type": "ignored"},
                "fingerprint": "receipt",
                "scope_root": "receipt",
            },
        }
    )
    direct = metadata_document(state)
    mirror = cast(
        dict[str, JsonValue],
        cast(dict[str, JsonValue], direct["_source_sync"])["properties"],
    )
    assert direct["table_id"] == "TABLE"
    assert mirror["table_id"] == "OTHER"
    for projected in (direct, mirror):
        assert projected["table_comment"] == "Customer\n  details"
        assert projected["column_comment"] == "Identifier"
        assert projected["nullable"] is False
    assert "secret" not in state.document_json
    assert "receipt" not in state.document_json


def test_safe_relational_structures_exclude_arbitrary_nested_bodies() -> None:
    # Key identities/order/actions survive; expressions, defaults and unknown children do not.
    structural: dict[str, JsonValue] = {
        "name": "fk_orders",
        "kind": "f",
        "columns": [
            {"name": "id", "descending": True, "expression": "sensitive", "unknown": 1}
        ],
        "column_mappings": [
            {
                "source_column": "customer_id",
                "target_column": "id",
                "ordinal_position": 1,
                "sql": "sensitive",
            }
        ],
        "target_schema": "Customer",
        "target_table": "Account",
        "target_columns": ["id"],
        "source_positions": [1],
        "target_positions": [2],
        "delete_action": "CASCADE",
        "disabled": False,
        "not_trusted": False,
        "expression": "sensitive",
        "filter": "sensitive",
        "constraint_text": "sensitive",
        "unknown": {"name": "sensitive"},
    }
    state = snapshot(
        metadata={
            "primary_key": {"name": "pk", "columns": ["id"]},
            "foreign_keys": [structural],
            "indexes": [
                {
                    "name": "ix",
                    "unique": True,
                    "columns": structural["columns"],
                    "filter": "sensitive",
                }
            ],
            "unique_constraints": [
                {
                    "constraint_name": "uq",
                    "constraint_type": "UNIQUE",
                    "constraint_column_names": ["a", "b"],
                    "expression": "sensitive",
                }
            ],
            "check_constraints": [
                {"name": "ck", "level": "Column", "expression": "sensitive"}
            ],
        }
    )
    projected = metadata_document(state)
    fk = cast(list[dict[str, JsonValue]], projected["foreign_keys"])[0]
    assert fk["columns"] == [{"name": "id", "descending": True}]
    assert fk["column_mappings"] == [
        {"source_column": "customer_id", "target_column": "id", "ordinal_position": 1}
    ]
    assert fk["target_schema"] == "Customer"
    assert fk["disabled"] is False
    assert "sensitive" not in state.document_json
    assert differences(state, snapshot(metadata={"foreign_keys": []}))


def test_mongodb_declared_observed_structure_without_literals_or_measurements() -> None:
    # Structural evidence is meaningful; samples and validator bodies are not.
    metadata: dict[str, JsonValue] = {
        "provider_type": "collection",
        "provider_uuid": "uuid",
        "identity_strategy": "collection_uuid",
        "path": ["order", None, "id"],
        "parent_path": ["order", None],
        "view_source": "orders",
        "declared": {
            "types": ["string"],
            "required": True,
            "constraints": {
                "minimum": 100,
                "enum": ["sensitive"],
                "unknown": "sensitive",
            },
            "validator": "sensitive",
        },
        "observed": {
            "types": ["string", "null"],
            "array_item_types": ["object"],
            "occurrences": 100,
            "sample_size": 100,
            "observed_at": "receipt",
            "presence_fraction": 0.5,
        },
        "indexes": [
            {
                "name": "ix",
                "keys": [["id", 1], ["name", -1]],
                "unique": True,
                "partialFilterExpression": "sensitive",
                "collation": {"locale": "sensitive"},
            }
        ],
        "options": "sensitive",
        "validator": "sensitive",
        "view_pipeline": "sensitive",
    }
    state = snapshot(metadata=metadata)
    projected = metadata_document(state)
    assert projected["declared"] == {
        "types": ["string"],
        "required": True,
        "constraints": ["enum", "minimum"],
    }
    assert projected["observed"] == {
        "types": ["string", "null"],
        "array_item_types": ["object"],
    }
    assert projected["path"] == ["order", None, "id"]
    assert projected["indexes"] == [
        {"name": "ix", "keys": [["id", 1], ["name", -1]], "unique": True}
    ]
    assert "sensitive" not in state.document_json
    assert "receipt" not in state.document_json
    cast(dict[str, JsonValue], metadata["observed"])["occurrences"] = 900
    assert not differences(state, snapshot(metadata=metadata))
    cast(dict[str, JsonValue], metadata["observed"])["types"] = ["integer"]
    assert differences(state, snapshot(metadata=metadata))


def test_allowed_scalar_paths_cannot_smuggle_arbitrary_objects() -> None:
    # Even reviewed scalar names do not authorize a new nested provider shape.
    state = snapshot(
        metadata={
            "provider_type": {"sql": "sensitive"},
            "indexes": [{"name": {"sql": "sensitive"}}],
            "_source_sync": {
                "identity_base": {"password": "sensitive"},
                "attributes": {
                    "data_type": {"sql": "sensitive"},
                    "description": {"sql": "sensitive"},
                },
            },
        }
    )
    assert "sensitive" not in state.document_json


def test_presence_null_pointer_escaping_arrays_and_json_types() -> None:
    # JSON null, omission, boolean/number distinction and multi-value order all matter.
    before = snapshot(attributes={"a~/b": {"removed": None}, "ordered": [True, 2]})
    after = snapshot(attributes={"a~/b": {"added": None}, "ordered": [1, 2, 3]})
    changed = differences(before, after)
    assert changed["/attributes/a~0~1b/removed"] == {
        "old_present": True,
        "new_present": False,
        "old": None,
        "new": None,
    }
    assert changed["/attributes/a~0~1b/added"] == {
        "old_present": False,
        "new_present": True,
        "old": None,
        "new": None,
    }
    assert changed["/attributes/ordered/0"] == {
        "old_present": True,
        "new_present": True,
        "old": True,
        "new": 1,
    }
    assert changed["/attributes/ordered/2"] == {
        "old_present": False,
        "new_present": True,
        "old": None,
        "new": 3,
    }
    assert differences(
        snapshot(attributes={"items": [1, 2]}), snapshot(attributes={"items": [2, 1]})
    )
    assert differences(snapshot(), snapshot(attributes={"empty": {}})) == {
        "/attributes/empty": {
            "old_present": False,
            "new_present": True,
            "old": None,
            "new": {},
        }
    }


@pytest.mark.parametrize(
    ("fields", "category"),
    [
        ({"description": "changed"}, "business_metadata"),
        ({"display_name": "changed"}, "business_metadata"),
        ({"data_owner_id": 7}, "business_metadata"),
        ({"status": "missing"}, "lifecycle"),
        ({"assignment_policy_id": 2}, "assignment"),
        ({"scan_eligible": False}, "assignment"),
        ({"name": "renamed"}, "technical_metadata"),
        ({"external_qualified_name": "CASE"}, "technical_metadata"),
        ({"description": "changed", "status": "missing"}, "mixed"),
    ],
)
def test_category_comes_from_complete_net_change(
    fields: dict[str, object], category: str
) -> None:
    # Assignment provenance remains historical even when effective domain is unchanged.
    assert (
        change_category(differences(snapshot(), build_snapshot(fields, {}, {})))
        == category
    )


def test_context_is_not_a_category_and_custom_attributes_default_to_technical() -> None:
    # Callers cannot turn interpretation-only context into a revision category.
    assert change_category({"/context/data_owner_since": None}) == "none"
    assert change_category({"/attribute_definitions/custom/data_type": None}) == "none"
    assert change_category(
        differences(snapshot(), snapshot(attributes={"custom": 9}))
    ) == ("technical_metadata")
    assert (
        change_category(
            differences(
                snapshot(), snapshot(attributes={"custom": 9}, data_domain_id=1)
            )
        )
        == "mixed"
    )
