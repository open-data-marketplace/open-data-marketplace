"""Verify runtime default restoration without writing to a database or changing frozen migrations."""

from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy import Enum, insert
from sqlalchemy.dialects.postgresql import psycopg
from sqlalchemy.engine import Connection

from app.assets import default_metamodel as defaults
from app.assets.model import AssetAttributeType


def test_restored_attribute_definition_binds_the_existing_native_enum():
    # Restoring a deleted definition must use the same PostgreSQL enum as Asset administration.
    enum_type = AssetAttributeType.__table__.c.data_type.type
    assert isinstance(enum_type, Enum)
    assert enum_type.name == "asset_attribute_data_type"
    assert defaults._attribute_type.c.data_type.type is enum_type
    for data_type in enum_type.enums:
        statement = insert(defaults._attribute_type).values(data_type=data_type)
        compiled = statement.compile(dialect=psycopg.dialect())
        assert compiled.params["data_type"] == data_type
        assert "%(data_type)s::VARCHAR" not in str(compiled)


def test_missing_asset_types_use_returned_identifiers():
    # Child definitions must receive actual newly generated identities, not driver-specific lastrowid.
    connection = Mock(spec=Connection)
    connection.execute.return_value = MagicMock()
    connection.execute.return_value.all.return_value = []
    connection.execute.return_value.scalar_one.side_effect = range(
        101, 101 + len(defaults.DEFAULT_ASSET_TYPES)
    )
    result = defaults.SeedResult()
    ids = defaults._seed_asset_types(connection, result)
    assert ids == {
        definition.code: identifier
        for identifier, definition in enumerate(defaults.DEFAULT_ASSET_TYPES, 101)
    }
    assert result.asset_types == len(defaults.DEFAULT_ASSET_TYPES)
    for call in connection.execute.call_args_list[1:]:
        assert "RETURNING asset_type.id" in str(
            call.args[0].compile(dialect=psycopg.dialect())
        )


@pytest.mark.parametrize("relationship", ["contains", "data_flow", "field_parent"])
def test_missing_relationship_defaults_link_constraints_to_returned_id(relationship):
    # Every missing relationship must return its identity before permitted Asset pairs are inserted.
    connection = Mock(spec=Connection)
    connection.execute.return_value = MagicMock()
    connection.execute.return_value.one_or_none.return_value = None
    connection.execute.return_value.scalar_one.return_value = 77
    connection.scalar.return_value = None
    ids = {
        definition.code: identifier
        for identifier, definition in enumerate(defaults.DEFAULT_ASSET_TYPES, 1)
    }
    result = defaults.SeedResult()
    if relationship == "contains":
        defaults._seed_contains(connection, ids, result)
    elif relationship == "data_flow":
        defaults._seed_data_flow(connection, ids, result)
    else:
        defaults._seed_field_parent(connection, ids, result)
    inserts = [
        call.args[0].compile(dialect=psycopg.dialect())
        for call in connection.execute.call_args_list
        if call.args[0].is_insert
    ]
    assert "RETURNING asset_relationship_type.id" in str(inserts[0])
    assert all(
        statement.params["relationship_type_id"] == 77 for statement in inserts[1:]
    )
    assert result.relationship_types == 1
    assert result.relationship_type_constraints == len(inserts) - 1
