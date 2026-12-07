from collections.abc import Generator
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User

client = TestClient(app)
timestamp = datetime.fromisoformat("2026-10-14T12:00:00")


def make_type(**overrides) -> AssetType:
    values = {
        "id": 1,
        "code": "table",
        "name": "Table",
        "description": None,
        "icon": None,
        "is_active": True,
        "is_system_default": False,
        "sort_order": 10,
        "created_at": timestamp,
        "updated_at": timestamp,
    }
    return AssetType(**{**values, **overrides})


def make_asset(**overrides) -> Asset:
    values = {
        "id": 5,
        "asset_type_id": 1,
        "name": "orders",
        "display_name": None,
        "description": None,
        "status": "active",
        "origin": "manual",
        "source_system_id": None,
        "external_id": None,
        "external_qualified_name": None,
        "external_url": None,
        "metadata_json": None,
        "created_at": timestamp,
        "updated_at": timestamp,
        "first_discovered_at": None,
        "last_seen_at": None,
        "metadata_updated_at": None,
    }
    return Asset(**{**values, **overrides})


@pytest.fixture
def context(monkeypatch) -> Generator[tuple[MagicMock, list[User]], None, None]:
    # HTTP contract mocks leave database locking/history to the PostgreSQL integration tests.
    from app.assets import service

    session = MagicMock()
    asset_type = make_type()
    asset = make_asset()
    source_system = SourceSystem(
        id=3,
        code="src",
        name="Source",
        source_type="other",
        is_active=True,
        created_at=timestamp,
        updated_at=timestamp,
    )
    records = {
        (AssetType, 1): asset_type,
        (Asset, 5): asset,
        (SourceSystem, 3): source_system,
    }
    session.get.side_effect = lambda model, identifier, **_kwargs: records.get(
        (model, identifier)
    )
    monkeypatch.setattr(
        service,
        "lock_asset",
        lambda db, identifier, **_kwargs: db.get(Asset, identifier),
    )
    monkeypatch.setattr(service, "stage_existing", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(
        service, "finalize_history_unit", lambda *_args, **_kwargs: None
    )
    session.scalar.return_value = None
    session.connection.return_value.execute.return_value.one.return_value = (
        "4MB",
        4 * 1024 * 1024,
    )

    def scalars(statement):
        sql = sql_of(statement) + " "
        if (
            "FROM asset_attribute" in sql
            or "JOIN asset_relationship " in sql
            or "FROM data_product " in sql
        ):
            rows = []
        else:
            rows = [asset] if "FROM asset " in sql else [asset_type]
        return MagicMock(all=lambda: rows)

    session.scalars.side_effect = scalars

    def refresh(record) -> None:
        if record.id is None:
            record.id = 11

    session.refresh.side_effect = refresh
    user = [User(id=1, role="admin")]
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user[0]
    try:
        yield session, user
    finally:
        app.dependency_overrides.clear()


def sql_of(statement) -> str:
    return str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )


def test_requires_authentication() -> None:
    assert client.get("/assets").status_code == 401
    assert client.get("/asset-types").status_code == 401


def test_list_assets_applies_all_filters(context) -> None:
    session, _ = context
    # Search now shares membership/count/page in one ORM result; retain all existing filter assertions.
    session.execute.return_value.all.return_value = [(make_asset(), 1)]
    response = client.get(
        "/assets?asset_type_ids=1&asset_type_ids=2&statuses=active"
        "&source_system_ids=7&search=ord_100%25&limit=10&offset=20"
    )
    assert response.status_code == 200
    sql = sql_of(session.execute.call_args.args[0])
    assert "asset.asset_type_id IN (1, 2)" in sql
    assert "asset.status IN ('active')" in sql
    assert "asset.source_system_id IN (7)" in sql
    assert 'marketplace_search_key(asset.name COLLATE "C") COLLATE "C") LIKE' in sql
    assert "ord/_100/%" in sql
    assert "LIMIT 10 OFFSET 20" in sql
    assert "asset_search_total" in sql and "asset_search_matches" in sql


def test_list_rejects_unknown_status(context) -> None:
    assert client.get("/assets?statuses=bogus").status_code == 422


def test_read_missing_asset_is_404(context) -> None:
    assert client.get("/assets/99").status_code == 404
    assert client.get("/asset-types/99").status_code == 404


def test_optional_data_owner_requires_existing_user_and_can_be_cleared(context) -> None:
    session, _ = context
    original_get = session.get.side_effect
    owner = User(id=7, username="owner", firstname="Alex", lastname="Owner")
    session.get.side_effect = lambda model, identifier, **_kwargs: (
        owner if (model, identifier) == (User, 7) else original_get(model, identifier)
    )
    assert (
        client.post(
            "/assets", json={"asset_type_id": 1, "name": "owned", "data_owner_id": 99}
        ).status_code
        == 422
    )
    created = client.post(
        "/assets", json={"asset_type_id": 1, "name": "owned", "data_owner_id": 7}
    )
    assert created.status_code == 201, created.text
    assert created.json()["data_owner_id"] == 7
    assert created.json()["data_owner_since"] is not None
    assert client.patch("/assets/5", json={"data_owner_id": 99}).status_code == 422
    assert client.patch("/assets/5", json={"data_owner_id": 0}).status_code == 422
    assert client.patch("/assets/5", json={"data_owner_since": None}).status_code == 422
    assigned = client.patch("/assets/5", json={"data_owner_id": 7})
    assert assigned.status_code == 200, assigned.text
    since = assigned.json()["data_owner_since"]
    same = client.patch("/assets/5", json={"data_owner_id": 7})
    assert same.json()["data_owner_since"] == since
    omitted = client.patch("/assets/5", json={"description": "Preserve ownership"})
    assert omitted.json()["data_owner_id"] == 7
    assert omitted.json()["data_owner_since"] == since
    cleared = client.patch("/assets/5", json={"data_owner_id": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["data_owner_id"] is None
    assert cleared.json()["data_owner_since"] is None


@pytest.mark.parametrize("role", ["guest"])
def test_ownership_does_not_grant_asset_management_permissions(context, role) -> None:
    _, users = context
    users[0].role = role
    assert client.patch("/assets/5", json={"data_owner_id": None}).status_code == 403


def test_read_asset_detail_includes_associated_data_product(context) -> None:
    session, _ = context
    asset = session.get(Asset, 5)
    asset.asset_type = make_type()
    product = DataProduct(
        id=42,
        name="Customer 360",
        definition="Trusted customer data for discovery.",
    )
    session.scalar.return_value = product
    original_scalars = session.scalars.side_effect
    session.scalars.side_effect = lambda statement: (
        MagicMock(all=lambda: [product])
        if "FROM data_product " in sql_of(statement) + " "
        else original_scalars(statement)
    )

    response = client.get("/assets/5")

    assert response.status_code == 200, response.text
    assert response.json()["asset_type"]["name"] == "Table"
    assert response.json()["attributes"]["items"] == []
    assert response.json()["data_product"] == {
        "id": 42,
        "name": "Customer 360",
        "definition": "Trusted customer data for discovery.",
        "family_id": None,
        "major_version": 1,
        "current_published_version": None,
    }
    assert response.json()["data_products"] == [response.json()["data_product"]]


def test_read_data_asset_edit_data_includes_direct_owner(context) -> None:
    session, _ = context
    asset = session.get(Asset, 5)
    asset.description = "Orders for reporting"
    asset.data_owner_id = 7
    asset.asset_type = make_type()
    owner = User(
        id=7,
        username="jane",
        firstname="Jane",
        lastname="Doe",
        email="jane@example.com",
    )
    original_get = session.get.side_effect
    session.get.side_effect = lambda model, identifier, **_kwargs: (
        owner if (model, identifier) == (User, 7) else original_get(model, identifier)
    )

    response = client.get("/data-assets/5/edit")

    assert response.status_code == 200, response.text
    assert response.json()["description"] == "Orders for reporting"
    assert response.json()["asset_type"] == {"id": 1, "name": "Table", "code": "table"}
    assert response.json()["owner"] == {
        "id": 7,
        "display_name": "Jane Doe",
        "email": "jane@example.com",
    }


def test_read_data_asset_edit_data_without_owner(context) -> None:
    session, _ = context
    session.get(Asset, 5).asset_type = make_type()

    response = client.get("/data-assets/5/edit")

    assert response.status_code == 200, response.text
    assert response.json()["owner"] is None


def test_update_data_asset_business_metadata_and_clear_owner(context) -> None:
    session, _ = context
    asset = session.get(Asset, 5)
    asset.asset_type = make_type()
    owners = {
        7: User(
            id=7,
            username="jane",
            firstname="Jane",
            lastname="Doe",
            email="jane@example.com",
        ),
        8: User(
            id=8,
            username="alex",
            firstname="Alex",
            lastname="Owner",
            email="alex@example.com",
        ),
    }
    original_get = session.get.side_effect
    session.get.side_effect = lambda model, identifier, **_kwargs: (
        owners[identifier]
        if model is User and identifier in owners
        else original_get(model, identifier)
    )

    description_only = client.patch(
        "/data-assets/5", json={"description": "An initial definition"}
    )
    assert description_only.status_code == 200, description_only.text
    assert description_only.json()["description"] == "An initial definition"
    assert description_only.json()["owner"] is None

    assigned = client.patch(
        "/data-assets/5",
        json={"description": "  Reporting orders  ", "data_owner_id": 7},
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["description"] == "Reporting orders"
    assert assigned.json()["owner"] == {
        "id": 7,
        "display_name": "Jane Doe",
        "email": "jane@example.com",
    }
    assert asset.data_owner_since is not None
    assigned_since = asset.data_owner_since

    replaced = client.patch("/data-assets/5", json={"data_owner_id": 8})
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["owner"] == {
        "id": 8,
        "display_name": "Alex Owner",
        "email": "alex@example.com",
    }
    assert asset.data_owner_since != assigned_since

    cleared = client.patch("/data-assets/5", json={"data_owner_id": None})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["owner"] is None
    assert asset.data_owner_since is None


def test_update_data_asset_business_metadata_rejects_unknown_owner_atomically(
    context,
) -> None:
    session, _ = context
    asset = session.get(Asset, 5)
    asset.description = "Existing description"

    response = client.patch(
        "/data-assets/5", json={"description": "Must not persist", "data_owner_id": 99}
    )

    assert response.status_code == 404
    assert asset.description == "Existing description"
    session.rollback.assert_called_once_with()


def test_data_asset_business_metadata_patch_forbids_scanner_fields(context) -> None:
    assert client.patch("/data-assets/5", json={"name": "changed"}).status_code == 422
    assert (
        client.patch("/data-assets/5", json={"status": "deprecated"}).status_code == 422
    )
    assert client.patch("/data-assets/5", json={"owner_user_id": 7}).status_code == 422
    assert client.patch("/data-assets/5", json={}).status_code == 422
    assert (
        client.patch("/data-assets/5", json={"description": "x" * 1001}).status_code
        == 422
    )
    assert client.patch("/data-assets/99", json={"description": "x"}).status_code == 404


def test_data_asset_business_metadata_update_requires_asset_manager(context) -> None:
    _, users = context
    users[0] = User(id=2, role="guest")

    assert (
        client.patch(
            "/data-assets/5", json={"description": "No permission"}
        ).status_code
        == 403
    )


def test_data_asset_update_openapi_exposes_only_editable_fields(context) -> None:
    schema = client.get("/openapi.json").json()
    operation = schema["paths"]["/data-assets/{asset_id}"]["patch"]
    request_schema = schema["components"]["schemas"]["AssetBusinessMetadataUpdate"]

    assert {"200", "403", "404", "422"} <= operation["responses"].keys()
    assert set(request_schema["properties"]) == {"description", "data_owner_id"}
    assert request_schema["additionalProperties"] is False
    assert request_schema["properties"]["description"]["anyOf"][0]["maxLength"] == 1000


def test_user_owner_search_returns_paginated_lightweight_matches(context) -> None:
    # Owner selectors search display names without turning private email into a lookup.
    session, _ = context
    owner = User(
        id=7,
        username="jane",
        firstname="Jane",
        lastname="Doe",
        email="jane@example.com",
    )
    session.scalar.return_value = 1

    def execute(statement):
        sql = sql_of(statement)
        return MagicMock(all=lambda: [owner] if "FROM users" in sql else [])

    session.execute.side_effect = execute

    response = client.get("/users/search?search=jane&limit=10&active=true")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [{"id": 7, "display_name": "Jane Doe", "email": ""}],
        "total": 1,
    }
    assert "users.email" not in sql_of(session.execute.call_args.args[0])


def test_asset_relationship_page_includes_related_types_and_column_attributes(
    context,
) -> None:
    session, _ = context
    table = session.get(Asset, 5)
    table.asset_type = make_type()
    column = make_asset(id=8, asset_type_id=2, name="customer_id")
    column.asset_type = make_type(id=2, code="column", name="Column")
    relationship_type = AssetRelationshipType(
        id=1,
        code="contains",
        name="Contains",
        description=None,
        allow_self=False,
        is_active=True,
        is_system_default=True,
        created_at=timestamp,
        updated_at=timestamp,
        constraints=[],
    )
    relationship = AssetRelationship(
        id=14,
        relationship_type_id=1,
        source_asset_id=5,
        target_asset_id=8,
        metadata_json=None,
        relationship_type=relationship_type,
        source_asset=table,
        target_asset=column,
        created_at=timestamp,
        updated_at=timestamp,
    )

    def scalars(statement):
        sql = sql_of(statement)
        rows = [relationship] if "FROM asset_relationship " in sql else []
        return MagicMock(all=lambda: rows, unique=lambda: MagicMock(all=lambda: rows))

    session.scalars.side_effect = scalars
    session.scalar.return_value = 1

    response = client.get("/assets/5/relationships?direction=outgoing")

    assert response.status_code == 200, response.text
    related = response.json()["items"][0]["target_asset"]
    assert related["asset_type"]["code"] == "column"
    assert related["external_qualified_name"] is None
    assert related["attributes"]["items"] == []
    assert response.json()["items"][0]["relationship_type"]["name"] == "Contains"


def test_create_asset_sets_metadata_timestamp(context) -> None:
    session, _ = context
    response = client.post(
        "/assets",
        json={"asset_type_id": 1, "name": "orders", "metadata_json": {"owner": "x"}},
    )
    assert response.status_code == 201, response.text
    created = session.add.call_args.args[0]
    assert created.metadata_updated_at is not None
    assert created.status == "active"


def test_create_asset_rejects_inactive_type(context) -> None:
    session, _ = context
    session.get.side_effect = lambda m, i, **_kwargs: make_type(is_active=False)
    response = client.post("/assets", json={"asset_type_id": 1, "name": "x"})
    assert response.status_code == 422


def test_create_asset_rejects_duplicate_external_id(context) -> None:
    session, _ = context
    session.scalar.return_value = 9
    response = client.post(
        "/assets",
        json={
            "asset_type_id": 1,
            "name": "x",
            "source_system_id": 3,
            "external_id": "abc",
        },
    )
    assert response.status_code == 409


def test_update_asset_is_partial_and_null_semantics(context) -> None:
    session, _ = context
    asset = session.get(Asset, 5)
    asset.description = "old"
    response = client.patch(
        "/assets/5", json={"description": None, "display_name": "Orders"}
    )
    assert response.status_code == 200, response.text
    assert asset.description is None
    assert asset.display_name == "Orders"
    assert asset.name == "orders"
    assert client.patch("/assets/5", json={"name": None}).status_code == 422
    assert client.patch("/assets/5", json={"unknown": 1}).status_code == 422


def test_delete_archives_asset(context) -> None:
    session, _ = context
    response = client.delete("/assets/5")
    assert response.status_code == 200
    assert session.get(Asset, 5).status == "archived"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("post", "/assets", {"asset_type_id": 1, "name": "x"}),
        ("patch", "/assets/5", {"name": "y"}),
        ("delete", "/assets/5", None),
    ],
)
def test_guests_cannot_write_assets(context, method, path, body) -> None:
    _, user = context
    user[0] = User(id=2, role="guest")
    response = getattr(client, method)(path, **({"json": body} if body else {}))
    assert response.status_code == 403


def test_only_admins_manage_asset_types(context) -> None:
    _, user = context
    user[0] = User(id=2, role="guest")
    assert (
        client.post("/asset-types", json={"code": "x", "name": "X"}).status_code == 403
    )
    assert client.patch("/asset-types/1", json={"name": "Y"}).status_code == 403
    assert client.delete("/asset-types/1").status_code == 403
    assert client.get("/asset-types").status_code == 200


def test_asset_type_list_filters_sorts_and_returns_asset_counts(context) -> None:
    session, _ = context
    session.scalar.return_value = 1
    session.execute.return_value.all.return_value = [(make_type(), 23)]

    response = client.get(
        "/asset-types?include_inactive=true&search=table&active=true"
        "&system_default=false&sort_by=asset_count&sort_direction=desc&limit=12"
    )

    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["asset_count"] == 23
    statement = sql_of(session.execute.call_args.args[0])
    assert (
        'marketplace_search_key(asset_type.name COLLATE "C") COLLATE "C") LIKE'
        in statement
    )
    assert "asset_type.is_active IS true" in statement
    assert "asset_type.is_system_default IS false" in statement
    assert "asset_type_id" in statement
    assert "DESC" in statement
    assert client.get("/asset-types?sort_by=invalid").status_code == 422


def test_asset_type_code_is_validated_and_unique(context) -> None:
    session, _ = context
    assert (
        client.post("/asset-types", json={"code": "Bad Code", "name": "X"}).status_code
        == 422
    )
    session.scalar.return_value = 1
    assert (
        client.post("/asset-types", json={"code": "table", "name": "T"}).status_code
        == 409
    )
    assert client.patch("/asset-types/1", json={"code": "other"}).status_code == 422


def test_deactivate_asset_type(context) -> None:
    response = client.delete("/asset-types/1")
    assert response.status_code == 200
    assert response.json()["is_active"] is False


def test_system_default_asset_type_cannot_be_deactivated(context) -> None:
    session, _ = context
    session.get.side_effect = lambda m, i, **_kwargs: make_type(is_system_default=True)
    assert client.delete("/asset-types/1").status_code == 409
    assert client.patch("/asset-types/1", json={"is_active": False}).status_code == 409


def test_asset_models_are_generic_single_table() -> None:
    from app.core.database.base import Base

    assert {"asset", "asset_type"} <= set(Base.metadata.tables)
    for name in ("tables", "columns", "views", "schemas"):
        assert name not in Base.metadata.tables


@pytest.mark.parametrize(
    ("in_use", "expected"),
    [
        ([], []),
        (["mysql"], ["mysql"]),
        (["databricks_unity_catalog"], ["unity_catalog"]),
        (
            ["unity_catalog", "databricks_unity_catalog", "mongodb"],
            ["mongodb", "unity_catalog"],
        ),
        (["unknown_connector"], []),
    ],
)
def test_asset_source_types_include_only_families_with_assets(in_use, expected):
    # Browse labels stay canonical while unsupported and unused families remain absent.
    from app.assets.service import list_asset_source_types

    db = MagicMock()
    db.scalars.return_value.all.return_value = in_use
    options = list_asset_source_types(db)
    assert [option.code for option in options] == expected
    assert [option.name for option in options] == sorted(
        [option.name for option in options], key=str.casefold
    )
    statement = sql_of(db.scalars.call_args.args[0])
    assert "SELECT DISTINCT source_system.source_type" in statement
    assert "EXISTS" in statement
    assert "asset.source_system_id = source_system.id" in statement


def test_asset_source_type_endpoint_uses_asset_backed_options(context):
    # The authenticated HTTP contract keeps the same public-safe response fields.
    db, _ = context
    db.scalars.side_effect = None
    db.scalars.return_value.all.return_value = ["mongodb"]
    response = client.get("/assets/source-types")
    assert response.status_code == 200
    assert response.json() == [{"code": "mongodb", "name": "MongoDB"}]


def test_source_type_filters_include_connector_aliases():
    # Existing Unity registrations still match a canonical connector-family selection.
    from sqlalchemy import select

    from app.assets.service import asset_search_conditions

    statement = str(
        select(Asset.id)
        .where(*asset_search_conditions(source_types=["unity_catalog"]))
        .compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )
    assert "unity_catalog" in statement and "databricks_unity_catalog" in statement
    assert "source_system.source_type IN" in statement
