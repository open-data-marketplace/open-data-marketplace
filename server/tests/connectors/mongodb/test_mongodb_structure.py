"""Document evidence preserves paths, bounds and BSON semantics without retaining document values."""

from datetime import datetime

import pytest

pytest.importorskip(
    "pymongo",
    reason="MongoDB structure tests require the pymongo driver and its BSON support",
    exc_type=ModuleNotFoundError,
)

from bson import Binary, Decimal128, Int64, ObjectId

from app.connectors.mongodb.mapping import field_key, stable_id
from app.connectors.mongodb.structure import Structure, bson_type, canonical, display


def structure(**changes):
    # Test bounds are deliberately small enough to exercise truncation without large documents.
    return Structure(
        **{"max_depth": 8, "max_fields": 100, "array_elements": 10, **changes}
    )


@pytest.mark.parametrize(
    "value,kind",
    [
        (ObjectId(), "objectId"),
        ("sensitive-value", "string"),
        (True, "bool"),
        (12, "int"),
        (Int64(12), "long"),
        (1.2, "double"),
        (Decimal128("12.25"), "decimal"),
        (datetime(2026, 1, 1), "date"),
        (Binary(b"x"), "binData"),
        ({}, "object"),
        ([], "array"),
        (None, "null"),
    ],
)
def test_bson_types_are_faithful(value, kind):
    # Type inference never coerces Decimal128, bool/int or ObjectId and never persists a scalar value.
    assert bson_type(value) == kind


def test_literal_paths_array_markers_and_type_changes_keep_identity():
    # A literal dotted key, a nested object key and an array element have distinct canonical identities.
    value = structure()
    value.observe(
        {
            "address.city": "private-literal",
            "address": {"city": "private-nested"},
            "beneficiaries": [{"name": "private-name"}],
        }
    )
    paths = [("address.city",), ("address", "city"), ("beneficiaries", None, "name")]
    assert len({field_key(path) for path in paths}) == 3
    assert (
        display(paths[0]) == '["address.city"]' and display(paths[1]) == "address.city"
    )
    assert display(paths[2]) == "beneficiaries[].name"
    before = field_key(("address", "city"))
    value.observe({"address": {"city": 12}})
    assert value.fields[("address", "city")].observed == {"string", "int"}
    assert field_key(("address", "city")) == before
    assert "private-" not in str(
        [value.metadata(entry) for entry in value.fields.values()]
    )
    assert canonical(("a[]",)) != canonical(("a", None))
    assert stable_id("source", "relation", "uuid") != stable_id(
        "other", "relation", "uuid"
    )


def test_declared_observed_required_null_and_parent_denominators():
    # Null presence is distinct from absence; nested object and array-element counts use explicit populations.
    value = structure()
    value.declare(
        {
            "bsonType": "object",
            "required": ["email"],
            "properties": {
                "email": {
                    "bsonType": ["string", "null"],
                    "description": "Contact field",
                },
                "address": {
                    "bsonType": "object",
                    "properties": {"city": {"bsonType": "string"}},
                },
                "items": {
                    "bsonType": "array",
                    "items": {
                        "bsonType": "object",
                        "properties": {"name": {"bsonType": "string"}},
                    },
                },
            },
        }
    )
    value.observe(
        {
            "email": None,
            "address": {"city": "hidden"},
            "items": [{"name": "x"}, {"other": 1}],
        }
    )
    value.observe({"items": [{"name": "y"}]})
    email = value.fields[("email",)]
    assert email.required is True and email.description == "Contact field"
    assert email.nulls == 1 and len(email.documents) == 1
    assert value.metadata(email)["presence_denominator"] == 2
    assert (
        value.metadata(value.fields[("address", "city")])["presence_denominator"] == 1
    )
    item = value.metadata(value.fields[("items", None, "name")])
    assert (
        item["occurrences"] == 2
        and item["presence_denominator"] == 3
        and item["documents_containing"] == 2
    )
    assert value.fields[("address",)].required is False
    assert value.fields[("items", None)].required is None


@pytest.mark.parametrize(
    "settings,document,reason",
    [
        ({"max_depth": 1}, {"x": {"nested": {"child": 1}}}, "maximum_depth"),
        ({"max_fields": 1}, {"one": 1, "two": 2}, "maximum_fields"),
        ({"array_elements": 1}, {"array": [1, 2, 3]}, "array_elements_truncated"),
    ],
)
def test_sampling_bounds(settings, document, reason):
    # Truncation is evidence of limited coverage, never an exhaustive schema or a quality score.
    value = structure(**settings)
    value.observe(document)
    assert reason in value.limits
    assert all(
        value.metadata(e)["sampling_exhaustive"] is False for e in value.fields.values()
    )


def test_empty_and_partial_validators_do_not_fabricate_fields():
    # An empty collection may have declared structure; unsupported validators are explicitly limited.
    value = structure()
    assert not value.fields
    value.declare(
        {
            "bsonType": "object",
            "properties": {"known": {"bsonType": "string"}},
            "oneOf": [{"required": ["other"]}],
        }
    )
    assert (
        set(value.fields) == {("known",)}
        and "unsupported_validator_clause" in value.limits
    )
    assert not value.fields[("known",)].observed
