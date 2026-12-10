"""Verify the bounded native query cannot attach provider rows by display name."""

from typing import cast
from unittest.mock import Mock

import pytest

from app.connectors.errors import ConnectorDiscoveryError
from app.unity_catalog.sql_warehouse.metadata import NativeMetadataReader
from app.unity_catalog.sql_warehouse.tags import information_schema_tags


def test_native_tags_bind_complete_source_identities() -> None:
    reader = Mock(spec=NativeMetadataReader)
    reader.query.return_value = [
        {
            "entity_type": "columns",
            "entity_path": '["main","b","orders","id"]',
            "tag_name": "Key",
            "tag_value": None,
        },
        {
            "entity_type": "volumes",
            "entity_path": '["main","a","bundle"]',
            "tag_name": "format",
            "tag_value": "",
        },
    ]
    snapshots = information_schema_tags(
        cast(NativeMetadataReader, reader),
        {
            11: ("columns", ("main", "a", "orders", "id")),
            12: ("columns", ("main", "b", "orders", "id")),
            13: ("volumes", ("main", "a", "bundle")),
        },
    )
    assert snapshots == {11: {}, 12: {"Key": None}, 13: {"format": ""}}
    statement, parameters = reader.query.call_args.args
    assert "main" not in statement and "bundle" not in statement
    assert {parameter["value"] for parameter in parameters} == {
        "main",
        "a",
        "b",
        "orders",
        "id",
        "bundle",
    }


def test_native_tags_reject_a_row_outside_the_observed_scope() -> None:
    reader = Mock(spec=NativeMetadataReader)
    reader.query.return_value = [
        {
            "entity_type": "tables",
            "entity_path": '["main","c","orders"]',
            "tag_name": "Key",
            "tag_value": "value",
        },
    ]
    with pytest.raises(ConnectorDiscoveryError):
        information_schema_tags(
            cast(NativeMetadataReader, reader),
            {
                11: ("tables", ("main", "a", "orders")),
            },
        )
