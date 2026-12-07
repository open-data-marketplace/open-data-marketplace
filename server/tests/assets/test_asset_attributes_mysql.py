"""Asset attribute behavior against an isolated PostgreSQL 8 database.

Skipped unless DB_NAME ends with "_test"; rows it creates are removed afterwards.
"""

import sys
from collections.abc import Generator
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session, sessionmaker

from app.assets.default_metamodel import seed_default_metamodel
from app.assets.model import (
    ATTRIBUTE_DATA_TYPES,
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetType,
)
from app.core.database.session import SessionLocal, engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User
from tests.asset_history_fixtures import delete_test_asset_history

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)

client = TestClient(app)


@pytest.fixture
def acting(
    mysql_catalogue: tuple[Engine, Config],
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[list[User], None, None]:
    # Metamodel replacement is confined to this module's private catalogue.
    catalogue, _config = mysql_catalogue
    factory = sessionmaker(catalogue, expire_on_commit=False)
    monkeypatch.setattr(sys.modules[__name__], "engine", catalogue)
    monkeypatch.setattr(sys.modules[__name__], "SessionLocal", factory)
    with factory() as db:
        administrator = User(
            username=f"attribute-admin-{uuid4().hex}",
            password="unused",
            email="attribute-admin@example.test",
            role="admin",
        )
        db.add(administrator)
        db.commit()
    user = [administrator]

    def database() -> Generator[Session, None, None]:
        with factory() as db:
            yield db

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = lambda: user[0]
    clear_attribute_types()
    yield user
    app.dependency_overrides.clear()
    clear_attribute_types()
    with engine.begin() as connection:
        seed_default_metamodel(connection)


def clear_attribute_types() -> None:
    # Tests define their own attribute types, which may reuse seeded codes.
    with SessionLocal() as db:
        connection = db.connection()
        # This module replaces its entire private Asset catalogue, including retained revisions.
        delete_test_asset_history(
            connection, list(connection.scalars(select(Asset.id)))
        )
        connection.execute(delete(AssetAttributeValue))
        connection.execute(delete(Asset))
        db.execute(delete(AssetAttributeType))
        db.commit()


def type_id(code: str) -> int:
    with SessionLocal() as db:
        return db.scalars(select(AssetType.id).where(AssetType.code == code)).one()


def define(asset_type: str, code: str, data_type: str, **extra) -> dict:
    response = client.post(
        f"/asset-types/{type_id(asset_type)}/attribute-types",
        json={"code": code, "name": code, "data_type": data_type, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def make_asset(asset_type: str = "column", name: str = "id") -> int:
    response = client.post(
        "/assets", json={"asset_type_id": type_id(asset_type), "name": name}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_types_have_independent_attributes_and_detail_lists_them(acting) -> None:
    define("column", "data_type", "string", is_required=True, sort_order=1)
    define("column", "precision", "integer", sort_order=2)
    define("table", "row_count", "integer")
    column = make_asset("column")
    detail = client.get(f"/assets/{column}").json()
    assert [i["attribute_type"]["code"] for i in detail["attributes"]["items"]] == [
        "data_type",
        "precision",
    ]
    assert detail["attributes"]["missing_required_codes"] == ["data_type"]
    assert all(i["value"] is None for i in detail["attributes"]["items"])

    result = client.patch(
        f"/assets/{column}/attributes",
        json={"values": {"data_type": "varchar", "precision": 10}},
    )
    assert result.status_code == 200, result.text
    values = {i["attribute_type"]["code"]: i["value"] for i in result.json()["items"]}
    assert values == {"data_type": "varchar", "precision": 10}
    assert result.json()["missing_required_codes"] == []
    assert client.get(f"/assets/{column}").json()["metadata_updated_at"] is not None

    unknown = client.put(f"/assets/{column}/attributes/row_count", json={"value": 1})
    assert unknown.status_code == 422


def test_values_are_validated_replaced_and_removed(acting) -> None:
    define("column", "data_type", "string", is_required=True)
    define("column", "scale", "integer")
    define("column", "tags", "string", is_multi_value=True)
    define("column", "ratio", "decimal")
    column = make_asset()
    base = f"/assets/{column}/attributes"
    assert client.put(f"{base}/scale", json={"value": "2"}).status_code == 422
    assert client.put(f"{base}/scale", json={"value": 2}).status_code == 200
    assert client.put(f"{base}/scale", json={"value": 3}).status_code == 200
    assert client.put(f"{base}/tags", json={"value": "a"}).status_code == 422
    result = client.put(f"{base}/tags", json={"value": ["a", "b"]}).json()
    items = {i["attribute_type"]["code"]: i["value"] for i in result["items"]}
    assert items["scale"] == 3 and items["tags"] == ["a", "b"]
    assert client.put(f"{base}/ratio", json={"value": "12.50"}).json()
    ratio = {
        i["attribute_type"]["code"]: i["value"]
        for i in client.get(base).json()["items"]
    }["ratio"]
    assert ratio == "12.5"

    assert client.delete(f"{base}/scale").status_code == 200
    assert client.delete(f"{base}/tags").status_code == 200
    final = {
        i["attribute_type"]["code"]: i["value"]
        for i in client.get(base).json()["items"]
    }
    assert final["scale"] is None and final["tags"] == []
    client.put(f"{base}/data_type", json={"value": "int"})
    assert client.delete(f"{base}/data_type").status_code == 422
    # a failing bulk update changes nothing
    bad = client.patch(base, json={"values": {"scale": 9, "ratio": "abc"}})
    assert bad.status_code == 422
    after = {
        i["attribute_type"]["code"]: i["value"]
        for i in client.get(base).json()["items"]
    }
    assert after["scale"] is None


def test_definition_rules_and_defaults(acting) -> None:
    code = define("column", "nullable", "boolean", default_value=True)
    bad = client.post(
        f"/asset-types/{type_id('column')}/attribute-types",
        json={"code": "x", "name": "x", "data_type": "integer", "default_value": "a"},
    )
    assert bad.status_code == 422
    dup = client.post(
        f"/asset-types/{type_id('column')}/attribute-types",
        json={"code": "nullable", "name": "n", "data_type": "string"},
    )
    assert dup.status_code == 409
    # same code is allowed on another asset type
    define("table", "nullable", "boolean")

    column = make_asset()
    items = client.get(f"/assets/{column}/attributes").json()["items"]
    assert items[0]["value"] is True  # default applied at creation

    attribute_url = f"/asset-attribute-types/{code['id']}"
    assert client.patch(attribute_url, json={"data_type": "string"}).status_code == 409
    assert client.patch(attribute_url, json={"name": "Nullable?"}).status_code == 200
    assert (
        client.patch(attribute_url, json={"default_value": None}).json()[
            "default_value"
        ]
        is None
    )
    other = make_asset("column", "other")
    assert client.get(f"/assets/{other}/attributes").json()["items"][0]["value"] is None

    # changing the asset type of an asset with values is blocked
    response = client.patch(
        f"/assets/{column}", json={"asset_type_id": type_id("table")}
    )
    assert response.status_code == 409
    assert client.delete(attribute_url).json()["is_active"] is False
    assert client.get(f"/assets/{column}/attributes").json()["items"] == []
    listing = client.get(
        f"/asset-types/{type_id('column')}/attribute-types?include_inactive=true"
    )
    assert listing.json()["total"] == 1


def test_permissions_and_database_single_value_constraint(acting) -> None:
    definition = define("column", "scale", "integer")
    column = make_asset()
    acting[0] = User(id=2, role="guest")
    assert (
        client.put(f"/assets/{column}/attributes/scale", json={"value": 1}).status_code
        == 403
    )
    forbidden = client.post(
        f"/asset-types/{type_id('column')}/attribute-types",
        json={"code": "y", "name": "y", "data_type": "string"},
    )
    assert forbidden.status_code == 403
    acting[0] = User(id=3, role="guest")
    assert (
        client.put(f"/assets/{column}/attributes/scale", json={"value": 1}).status_code
        == 403
    )
    assert client.get(f"/assets/{column}/attributes").status_code == 200

    with SessionLocal() as db, pytest.raises(DatabaseError):
        db.connection().execute(
            text(
                "INSERT INTO asset_attribute_value (asset_id, asset_type_id, "
                "attribute_type_id, data_type, position, value_string, value_integer) "
                "VALUES (:a, :asset_type, :t, 'integer', 5, 'x', 1)"
            ),
            {
                "a": column,
                "asset_type": type_id("column"),
                "t": definition["id"],
            },
        )

    with SessionLocal() as db, pytest.raises(DatabaseError):
        db.connection().execute(
            text(
                "INSERT INTO asset_attribute_value (asset_id, asset_type_id, "
                "attribute_type_id, data_type, position, value_integer) "
                "VALUES (:a, :asset_type, :t, 'integer', 6, 1)"
            ),
            {
                "a": column,
                "asset_type": type_id("table"),
                "t": definition["id"],
            },
        )

    with SessionLocal() as db, pytest.raises(DatabaseError):
        db.connection().execute(
            text(
                "INSERT INTO asset_attribute_value (asset_id, asset_type_id, "
                "attribute_type_id, data_type, position, value_string) "
                "VALUES (:a, :asset_type, :t, 'integer', 7, 'not an integer column')"
            ),
            {
                "a": column,
                "asset_type": type_id("column"),
                "t": definition["id"],
            },
        )


def test_administration_lists_definitions_without_grouping_codes(acting) -> None:
    table = define(
        "table", "row_count", "integer", name="Row Count", description="Number of rows"
    )
    view = define("view", "row_count", "integer", name="Row Count", is_active=False)
    define("column", "nullable", "boolean", name="Nullable")
    define("table", "percent", "decimal", name="100% coverage", default_value="1.5")
    url = "/asset-attribute-types"
    assert client.get("/asset-attribute-types/options").json() == {
        "data_types": list(ATTRIBUTE_DATA_TYPES)
    }
    assert client.get(url).json()["total"] == 3
    page = client.get(
        url, params={"include_inactive": True, "search": "row_count"}
    ).json()
    assert page["total"] == 2
    assert {item["id"] for item in page["items"]} == {table["id"], view["id"]}
    assert {item["asset_type"]["name"] for item in page["items"]} == {"Table", "View"}
    assert all(not item["has_values"] for item in page["items"])
    assert all("values" not in item for item in page["items"])
    for search in ("  ROW COUNT  ", "Number of rows", "row_count"):
        result = client.get(url, params={"search": search}).json()
        assert result["total"] == 1
        assert result["items"][0]["id"] == table["id"]
    assert client.get(url, params={"search": "%"}).json()["total"] == 1
    filtered = client.get(
        url,
        params={
            "include_inactive": True,
            "data_type": "integer",
            "active": False,
            "asset_type_id": type_id("view"),
            "search": "row",
        },
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["id"] == view["id"]
    first = client.get(url, params={"include_inactive": True, "limit": 2}).json()
    second = client.get(
        url, params={"include_inactive": True, "offset": 2, "limit": 2}
    ).json()
    assert first["total"] == second["total"] == 4
    ids = [item["id"] for item in first["items"] + second["items"]]
    assert len(ids) == len(set(ids)) == 4
    assert client.get(url, params={"active": False}).json()["total"] == 0
    for query in (
        {"data_type": "binary"},
        {"search": "x" * 256},
        {"limit": 101},
        {"offset": -1},
        {"asset_type_id": 0},
    ):
        assert client.get(url, params=query).status_code == 422


def test_administration_used_settings_and_deactivation_preserve_values(acting) -> None:
    definition = define("column", "scale", "integer", default_value=0, is_required=True)
    asset_id = make_asset()
    definition_url = f"/asset-attribute-types/{definition['id']}"
    params = {"include_inactive": True, "asset_type_id": type_id("column")}
    item = client.get("/asset-attribute-types", params=params).json()["items"][0]
    assert item["has_values"] is True
    assert item["default_value"] == 0
    for changes in ({"data_type": "string"}, {"is_multi_value": True}):
        assert client.patch(definition_url, json=changes).status_code == 409
    assert (
        client.patch(
            definition_url, json={"asset_type_id": type_id("table")}
        ).status_code
        == 422
    )
    assert client.patch(definition_url, json={"code": "renamed"}).status_code == 422
    assert client.delete(definition_url).json()["is_active"] is False
    assert (
        client.get("/asset-attribute-types", params=params).json()["items"][0][
            "has_values"
        ]
        is True
    )
    with SessionLocal() as db:
        row = db.scalars(
            select(AssetAttributeValue).where(
                AssetAttributeValue.attribute_type_id == definition["id"]
            )
        ).one()
        assert row.asset_id == asset_id and row.value_integer == 0
    assert client.patch(definition_url, json={"is_active": True}).status_code == 200
    assert client.get(f"/assets/{asset_id}/attributes").json()["items"][0]["value"] == 0
    acting[0] = User(id=2, role="guest")
    assert client.get("/asset-attribute-types", params=params).status_code == 200
    assert client.get("/asset-attribute-types/options").status_code == 200
    assert client.patch(definition_url, json={"name": "Denied"}).status_code == 403
    assert client.delete(definition_url).status_code == 403
