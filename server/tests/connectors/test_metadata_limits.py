"""Provider descriptions and JSON cannot grow unbounded during discovery."""

import pytest
from pydantic import ValidationError

from app.connectors.metadata_limits import (
    MAX_METADATA_FIELD_BYTES,
    MetadataLimitError,
    metadata_bytes,
)
from app.connectors.models import (
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
)


def asset(**changes):
    # Keep identity valid so each refusal specifically exercises provider-owned metadata.
    return DiscoveredAsset(
        asset_type_code="table",
        external_qualified_name="source/table",
        name="table",
        **changes,
    )


@pytest.mark.parametrize("text", ["x" * (MAX_METADATA_FIELD_BYTES + 1), "界" * 22000])
def test_descriptions_are_bounded_by_utf8_bytes_without_echoing_source_text(text):
    # Non-ASCII descriptions must consume their real storage budget, not only a character count.
    with pytest.raises(ValidationError, match="metadata exceeds") as error:
        asset(description=text)
    assert text not in str(error.value)


def test_bounded_metadata_is_preserved_including_unicode_and_nulls():
    # Normal source meaning remains intact; limits do not silently truncate valid descriptions or properties.
    original = {"definition": "界" * 100, "columns": ["id", None, 12, True]}
    result = asset(description="Business meaning", metadata_json=original)
    assert result.metadata_json == original and result.metadata_json is not original


@pytest.mark.parametrize("kind", ["deep", "cycle", "wide", "aggregate", "escaped"])
def test_json_depth_cycles_and_aggregate_bytes_are_rejected_before_copying(kind):
    # Both nested shape and combined values must stay bounded even when each ordinary field looks small.
    value: object = {}
    if kind == "deep":
        for _ in range(25):
            value = {"child": value}
    elif kind == "cycle":
        cycle: dict[str, object] = {}
        cycle["self"] = cycle
        value = cycle
    elif kind == "wide":
        value = {"items": [0] * 200000}
    elif kind == "aggregate":
        value = {str(i): "x" * 50000 for i in range(6)}
    else:
        value = {"control": "\x00" * 50000}
    with pytest.raises(ValidationError, match="metadata exceeds"):
        asset(metadata_json=value)


def test_relationship_metadata_uses_the_same_record_budget():
    # Structural evidence must not offer a second path around the Asset metadata limits.
    with pytest.raises(ValidationError, match="metadata exceeds"):
        DiscoveredRelationship(
            relationship_type_code="foreign_key",
            source_external_qualified_name="source/first",
            target_external_qualified_name="source/second",
            metadata_json={"definition": "x" * (MAX_METADATA_FIELD_BYTES + 1)},
        )


def test_combined_batch_bytes_are_bounded_even_for_repeated_values():
    # Reusing a Python string still creates distinct serialized metadata in each discovery row.
    item = asset(description="x" * 60000)
    with pytest.raises(ValidationError, match="metadata exceeds"):
        DiscoveryBatch(assets=(item,) * 75, is_complete=False)
    assert len(DiscoveryBatch(assets=(item,) * 10, is_complete=False).assets) == 10


def test_mutated_nested_metadata_cannot_bypass_the_batch_boundary():
    # Frozen DTOs retain mutable JSON children for existing callers, so recheck their storage cost before persistence.
    item = asset(metadata_json={"description": "valid"})
    assert item.metadata_json is not None
    item.metadata_json["description"] = "x" * (MAX_METADATA_FIELD_BYTES + 1)
    with pytest.raises(ValidationError, match="metadata exceeds"):
        DiscoveryBatch(assets=(item,), is_complete=False)


def test_tiny_byte_budget_stops_wide_metadata_early():
    # A transport can impose a smaller remaining allowance without constructing another encoded copy first.
    with pytest.raises(MetadataLimitError):
        metadata_bytes({"items": [0] * 100}, maximum=30)
