"""Default metamodel seed against an isolated PostgreSQL database.

Skipped unless DB_NAME ends with "_test". Administrator-style edits are made
inside a transaction that is rolled back, so the seeded defaults stay intact.
"""

from collections.abc import Generator

import pytest
from sqlalchemy import Connection, delete, func, select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split

from app.assets.default_metamodel import (
    CONTAINS_CODE,
    DATA_FLOW_CODE,
    DATA_FLOW_DESCRIPTION,
    DATA_FLOW_NAME,
    DEFAULT_ASSET_TYPES,
    DEFAULT_ATTRIBUTE_TYPES,
    DEFAULT_CONTAINS_PAIRS,
    DEFAULT_DATA_FLOW_PAIRS,
    seed_default_metamodel,
)
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.core.database.session import engine

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)

BUSINESS_CODES = {
    "data_product",
    "data_domain",
    "use_case",
    "business_term",
    "glossary",
    "policy",
}


@pytest.fixture
def conn(mysql_catalogue) -> Generator[Connection, None, None]:
    """A connection whose changes are always rolled back."""
    engine, _ = mysql_catalogue
    with engine.connect() as connection:
        transaction = connection.begin()
        # This owned catalogue has no Assets; rebuild only the metamodel, not every unrelated index.
        assert count(connection, Asset) == 0
        for model in (
            AssetRelationshipTypeConstraint,
            AssetAttributeType,
            AssetRelationshipType,
            AssetType,
        ):
            connection.execute(delete(model))
        seed_default_metamodel(connection)
        yield connection
        transaction.rollback()


def count(connection: Connection, model) -> int:
    return connection.scalar(select(func.count()).select_from(model)) or 0


def asset_types(connection: Connection) -> dict[str, AssetType]:
    """Read complete metamodel definitions inside the fixture's transaction."""
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        return {
            asset_type.code: asset_type
            for asset_type in session.scalars(select(AssetType))
        }


def test_all_default_asset_types_exist_with_expected_properties(conn) -> None:
    types = asset_types(conn)
    assert set(types) == {default.code for default in DEFAULT_ASSET_TYPES}
    for position, default in enumerate(DEFAULT_ASSET_TYPES, start=1):
        row = types[default.code]
        assert row.name == default.name
        assert row.description == default.description
        assert row.sort_order == position
        assert row.is_active and row.is_system_default
    assert [d.code for d in DEFAULT_ASSET_TYPES] == [
        "system",
        "database",
        "catalog",
        "schema",
        "table",
        "view",
        "column",
        "file",
        "dashboard",
        "report",
        "api",
        "ai_model",
        "collection",
        "field",
        "volume",
        "directory",
    ]


def test_codes_are_unique_and_no_business_types(conn) -> None:
    codes = list(conn.scalars(select(AssetType.code)))
    assert len(codes) == len(set(codes))
    assert not BUSINESS_CODES & set(codes)


def test_contains_relationship_type_and_pairs(conn) -> None:
    contains = conn.execute(
        select(AssetRelationshipType).where(AssetRelationshipType.code == CONTAINS_CODE)
    ).one()
    assert contains.name == "Contains"
    assert contains.is_active and contains.is_system_default
    assert not contains.allow_self
    ids = {code: row.id for code, row in asset_types(conn).items()}
    stored = set(
        conn.execute(
            select(
                AssetRelationshipTypeConstraint.source_asset_type_id,
                AssetRelationshipTypeConstraint.target_asset_type_id,
            ).where(AssetRelationshipTypeConstraint.relationship_type_id == contains.id)
        )
    )
    expected = {(ids[s], ids[t]) for s, t in DEFAULT_CONTAINS_PAIRS}
    assert stored == expected


def test_data_flow_relationship_type_and_pairs(conn) -> None:
    data_flow = conn.execute(
        select(AssetRelationshipType).where(
            AssetRelationshipType.code == DATA_FLOW_CODE
        )
    ).one()
    assert data_flow.name == DATA_FLOW_NAME
    assert data_flow.description == DATA_FLOW_DESCRIPTION
    assert data_flow.is_active and data_flow.is_system_default
    assert not data_flow.allow_self

    ids = {code: row.id for code, row in asset_types(conn).items()}
    stored = set(
        conn.execute(
            select(
                AssetRelationshipTypeConstraint.source_asset_type_id,
                AssetRelationshipTypeConstraint.target_asset_type_id,
            ).where(
                AssetRelationshipTypeConstraint.relationship_type_id == data_flow.id
            )
        )
    )
    assert stored == {
        (ids["table"], ids["table"]),
        (ids["table"], ids["view"]),
        (ids["view"], ids["table"]),
        (ids["view"], ids["view"]),
        (ids["column"], ids["column"]),
        (ids["collection"], ids["collection"]),
        (ids["collection"], ids["view"]),
        (ids["view"], ids["collection"]),
    }


def test_no_technology_specific_relationship_types(conn) -> None:
    codes = set(conn.scalars(select(AssetRelationshipType.code)))
    assert not {c for c in codes if c.endswith("_contains")}


def test_default_attribute_types_exist_on_their_asset_types(conn) -> None:
    ids = {code: row.id for code, row in asset_types(conn).items()}
    stored = {
        (row.asset_type_id, row.code): row
        for row in conn.execute(select(AssetAttributeType))
    }
    assert len(stored) == len(DEFAULT_ATTRIBUTE_TYPES)
    for default in DEFAULT_ATTRIBUTE_TYPES:
        row = stored[(ids[default.asset_type_code], default.code)]
        assert row.name == default.name
        assert row.data_type == default.data_type
        assert row.is_active and not row.is_required and not row.is_multi_value
    expected_by_type = {
        "column": {"data_type", "native_type", "nullable", "precision", "scale"},
        "table": {"table_type", "row_count"},
        "view": {"view_type"},
        "file": {"file_format", "file_size"},
        "api": {"protocol"},
        "ai_model": {"model_type"},
        "field": {"data_type", "native_type"},
    }
    for asset_type, codes in expected_by_type.items():
        assert {c for (t, c) in stored if t == ids[asset_type]} == codes


def test_no_source_specific_attributes(conn) -> None:
    codes = set(conn.scalars(select(AssetAttributeType.code)))
    assert not {c for c in codes if "databricks" in c or "sql_server" in c}


def test_seed_twice_creates_no_duplicates(conn) -> None:
    before = (
        count(conn, AssetType),
        count(conn, AssetRelationshipType),
        count(conn, AssetRelationshipTypeConstraint),
        count(conn, AssetAttributeType),
    )
    again = seed_default_metamodel(conn)
    assert (
        again.asset_types,
        again.relationship_types,
        again.relationship_type_constraints,
        again.attribute_types,
    ) == (0, 0, 0, 0)
    assert before == (
        count(conn, AssetType),
        count(conn, AssetRelationshipType),
        count(conn, AssetRelationshipTypeConstraint),
        count(conn, AssetAttributeType),
    )


def test_seed_creates_everything_on_an_empty_metamodel(conn) -> None:
    assert count(conn, Asset) == 0
    conn.execute(delete(AssetRelationshipTypeConstraint))
    conn.execute(delete(AssetAttributeType))
    conn.execute(delete(AssetRelationshipType))
    conn.execute(delete(AssetType))
    result = seed_default_metamodel(conn)
    assert result.asset_types == len(DEFAULT_ASSET_TYPES)
    relationship_codes = {CONTAINS_CODE, DATA_FLOW_CODE, "field_parent"}
    assert result.relationship_types == len(relationship_codes)
    assert set(conn.scalars(select(AssetRelationshipType.code))) == relationship_codes
    assert result.relationship_type_constraints == (
        len(DEFAULT_CONTAINS_PAIRS) + len(DEFAULT_DATA_FLOW_PAIRS) + 1
    )
    assert result.attribute_types == len(DEFAULT_ATTRIBUTE_TYPES)
    assert count(conn, Asset) == 0


def test_custom_objects_survive_reseeding(conn) -> None:
    conn.execute(
        AssetType.__table__.insert().values(
            code="notebook",
            name="Notebook",
            sort_order=99,
            is_active=True,
            is_system_default=False,
        )
    )
    notebook = asset_types(conn)["notebook"].id
    conn.execute(
        AssetAttributeType.__table__.insert().values(
            asset_type_id=notebook,
            code="language",
            name="Language",
            data_type="string",
            is_required=False,
            is_multi_value=False,
            is_active=True,
            sort_order=1,
        )
    )
    conn.execute(
        AssetAttributeType.__table__.insert().values(
            asset_type_id=asset_types(conn)["table"].id,
            code="owner_team",
            name="Owner team",
            data_type="string",
            is_required=False,
            is_multi_value=False,
            is_active=True,
            sort_order=50,
        )
    )
    conn.execute(
        AssetRelationshipType.__table__.insert().values(
            code="derives_from",
            name="Derives from",
            allow_self=False,
            is_active=True,
            is_system_default=False,
        )
    )
    seed_default_metamodel(conn)
    assert "notebook" in asset_types(conn)
    codes = set(conn.scalars(select(AssetAttributeType.code)))
    assert {"language", "owner_team"} <= codes
    relationship_codes = set(conn.scalars(select(AssetRelationshipType.code)))
    assert {"derives_from", CONTAINS_CODE} <= relationship_codes


def test_administrator_changes_are_not_reset(conn) -> None:
    ids = {code: row.id for code, row in asset_types(conn).items()}
    conn.execute(
        AssetType.__table__.update()
        .where(AssetType.code == "table")
        .values(
            name="Relation",
            description="Custom text",
            icon="grid",
            sort_order=42,
            is_active=False,
        )
    )
    conn.execute(
        AssetRelationshipType.__table__.update()
        .where(AssetRelationshipType.code == CONTAINS_CODE)
        .values(name="Holds", description="Custom", is_active=False)
    )
    conn.execute(
        delete(AssetRelationshipTypeConstraint).where(
            AssetRelationshipTypeConstraint.source_asset_type_id == ids["system"],
            AssetRelationshipTypeConstraint.target_asset_type_id == ids["api"],
        )
    )
    conn.execute(
        AssetAttributeType.__table__.update()
        .where(AssetAttributeType.code == "row_count")
        .values(name="Rows", is_required=True)
    )
    result = seed_default_metamodel(conn)
    assert result.relationship_type_constraints == 0

    table = asset_types(conn)["table"]
    assert (table.name, table.description, table.sort_order, table.is_active) == (
        "Relation",
        "Custom text",
        42,
        False,
    )
    contains = conn.execute(
        select(AssetRelationshipType).where(AssetRelationshipType.code == CONTAINS_CODE)
    ).one()
    assert (contains.name, contains.description, contains.is_active) == (
        "Holds",
        "Custom",
        False,
    )
    # The nested-field pair remains; reseeding never restores the removed containment pair.
    assert count(conn, AssetRelationshipTypeConstraint) == (
        len(DEFAULT_CONTAINS_PAIRS) + len(DEFAULT_DATA_FLOW_PAIRS) + 1 - 1
    )
    row_count = conn.execute(
        select(AssetAttributeType).where(AssetAttributeType.code == "row_count")
    ).one()
    assert row_count.name == "Rows" and row_count.is_required


def test_data_flow_administrator_changes_are_not_reset(conn) -> None:
    ids = {code: row.id for code, row in asset_types(conn).items()}
    data_flow = conn.execute(
        select(AssetRelationshipType).where(
            AssetRelationshipType.code == DATA_FLOW_CODE
        )
    ).one()
    conn.execute(
        AssetRelationshipType.__table__.update()
        .where(AssetRelationshipType.id == data_flow.id)
        .values(name="Custom flow", description="Custom description", is_active=False)
    )
    conn.execute(
        delete(AssetRelationshipTypeConstraint).where(
            AssetRelationshipTypeConstraint.relationship_type_id == data_flow.id,
            AssetRelationshipTypeConstraint.source_asset_type_id == ids["column"],
        )
    )

    result = seed_default_metamodel(conn)

    assert result.relationship_type_constraints == 0
    assert conn.execute(
        select(
            AssetRelationshipType.name,
            AssetRelationshipType.description,
            AssetRelationshipType.is_active,
        ).where(AssetRelationshipType.id == data_flow.id)
    ).one() == ("Custom flow", "Custom description", False)
    # Removing column flows preserves every existing relational and document-dataset pairing.
    remaining_pairs = conn.execute(
        select(
            AssetRelationshipTypeConstraint.source_asset_type_id,
            AssetRelationshipTypeConstraint.target_asset_type_id,
        ).where(AssetRelationshipTypeConstraint.relationship_type_id == data_flow.id)
    )
    assert set(remaining_pairs) == {
        (ids["table"], ids["table"]),
        (ids["table"], ids["view"]),
        (ids["view"], ids["table"]),
        (ids["view"], ids["view"]),
        (ids["collection"], ids["collection"]),
        (ids["collection"], ids["view"]),
        (ids["view"], ids["collection"]),
    }


def test_seeding_creates_no_assets(conn) -> None:
    before = count(conn, Asset)
    seed_default_metamodel(conn)
    assert count(conn, Asset) == before
