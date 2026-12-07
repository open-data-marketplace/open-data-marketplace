"""Asset relationship behavior against an isolated PostgreSQL 8 database.

Skipped unless DB_NAME ends with "_test"; rows it creates are removed afterwards.
"""

import sys
from collections.abc import Generator
from uuid import uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.core.database.session import SessionLocal, engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User
from tests.asset_history_fixtures import delete_test_assets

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
    # Relationship type replacement must not erase Assets protected by another module's evidence.
    catalogue, _config = mysql_catalogue
    factory = sessionmaker(catalogue, expire_on_commit=False)
    monkeypatch.setattr(sys.modules[__name__], "engine", catalogue)
    monkeypatch.setattr(sys.modules[__name__], "SessionLocal", factory)
    with factory() as db:
        administrator = User(
            username=f"relationship-admin-{uuid4().hex}",
            password="unused",
            email="relationship-admin@example.test",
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
    yield user
    app.dependency_overrides.clear()
    with SessionLocal() as db:
        db.execute(delete(AssetRelationship))
        connection = db.connection()
        delete_test_assets(connection, list(connection.scalars(select(Asset.id))))
        db.execute(
            delete(AssetRelationshipType).where(
                AssetRelationshipType.is_system_default.is_(False)
            )
        )
        db.execute(delete(AssetType).where(AssetType.is_system_default.is_(False)))
        db.commit()


def type_id(code: str) -> int:
    with SessionLocal() as db:
        return db.scalars(select(AssetType.id).where(AssetType.code == code)).one()


def make_asset(code: str, name: str) -> int:
    response = client.post(
        "/assets", json={"asset_type_id": type_id(code), "name": name}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def link(type_code: str, source: int, target: int, **extra):
    with SessionLocal() as db:
        rel_type = db.scalars(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == type_code
            )
        ).one()
    return client.post(
        "/asset-relationships",
        json={
            "relationship_type_id": rel_type,
            "source_asset_id": source,
            "target_asset_id": target,
            **extra,
        },
    )


def test_generic_hierarchy_with_constrained_types(acting) -> None:
    created = client.post(
        "/asset-relationship-types",
        json={
            "code": "schema_contains_table",
            "name": "Schema contains table",
            "constraints": [
                {
                    "source_asset_type_id": type_id("schema"),
                    "target_asset_type_id": type_id("table"),
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    schema, table, column = (
        make_asset("schema", "sales"),
        make_asset("table", "orders"),
        make_asset("column", "id"),
    )
    assert link("schema_contains_table", schema, table).status_code == 201
    assert link("schema_contains_table", schema, table).status_code == 409
    assert link("schema_contains_table", table, schema).status_code == 422
    assert link("schema_contains_table", schema, column).status_code == 422
    assert (
        link("contains", table, column, metadata_json={"ordinal": 1}).status_code == 201
    )
    assert link("contains", table, table).status_code == 422

    detail = client.get(f"/assets/{table}?include_relationships=true").json()
    rels = detail["relationships"]
    assert [r["source_asset"]["name"] for r in rels["incoming"]] == ["sales"]
    assert [r["target_asset"]["name"] for r in rels["outgoing"]] == ["id"]
    assert rels["incoming_total"] == rels["outgoing_total"] == 1
    assert client.get(f"/assets/{table}").json()["relationships"] is None

    parents = client.get(f"/assets/{table}/parents").json()
    children = client.get(f"/assets/{table}/children").json()
    assert [a["name"] for a in parents["items"]] == ["sales"]
    assert [a["name"] for a in children["items"]] == ["id"]
    both = client.get(f"/assets/{table}/relationships").json()
    assert both["total"] == 2
    assert (
        client.get(f"/assets/{table}/relationships?direction=incoming").json()["total"]
        == 1
    )


def test_catalog_container_inventory_filters_before_pagination(
    acting, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Catalog inventories exclude unrelated edges and nested objects without losing later pages.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    catalog = make_asset("catalog", "customer_analytics")
    schema = make_asset("schema", "customer_core")
    database = make_asset("database", "warehouse")
    unrelated = make_asset("schema", "referenced_only")
    table = make_asset("table", "customers")
    with SessionLocal() as db:
        contains = db.scalars(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        reference = AssetRelationshipType(code="catalog_reference", name="References")
        db.add(reference)
        db.flush()
        # A leading non-containment edge must not consume the first inventory page.
        db.add(
            AssetRelationship(
                relationship_type_id=reference.id,
                source_asset_id=catalog,
                target_asset_id=unrelated,
                metadata_json={"private": "connector-secret"},
            )
        )
        db.flush()
        for source, target in (
            (catalog, schema),
            (catalog, database),
            (schema, table),
            (catalog, table),
        ):
            db.add(
                AssetRelationship(
                    relationship_type_id=contains,
                    source_asset_id=source,
                    target_asset_id=target,
                )
            )
        db.commit()
    filters = (
        ("direction", "outgoing"),
        ("relationship_type_code", "contains"),
        ("target_asset_type_codes", "database"),
        ("target_asset_type_codes", "schema"),
        ("limit", "1"),
    )
    for prefix in ("", "/api/public"):
        first = client.get(f"{prefix}/assets/{catalog}/relationships", params=filters)
        assert first.status_code == 200, first.text
        assert first.json()["total"] == 2
        assert first.json()["items"][0]["target_asset"]["id"] == schema
        second = client.get(
            f"{prefix}/assets/{catalog}/relationships",
            params=[*filters, ("offset", "1")],
        )
        assert second.status_code == 200, second.text
        assert second.json()["total"] == 2
        assert second.json()["items"][0]["target_asset"]["id"] == database
        assert "connector-secret" not in second.text
        empty = client.get(f"{prefix}/assets/{database}/relationships", params=filters)
        assert empty.json() == {"items": [], "total": 0}
    assert client.get(f"/assets/{catalog}/relationships").json()["total"] == 4


def test_update_revalidates_and_delete(acting) -> None:
    a, b, c = (
        make_asset("schema", "a"),
        make_asset("table", "b"),
        make_asset("table", "c"),
    )
    relationship_id = link("contains", a, b).json()["id"]
    assert link("contains", a, c).status_code == 201
    patched = client.patch(
        f"/asset-relationships/{relationship_id}", json={"metadata_json": {"k": 1}}
    )
    assert patched.status_code == 200 and patched.json()["metadata_json"] == {"k": 1}
    duplicate = client.patch(
        f"/asset-relationships/{relationship_id}", json={"target_asset_id": c}
    )
    assert duplicate.status_code == 409
    own = client.patch(
        f"/asset-relationships/{relationship_id}", json={"target_asset_id": a}
    )
    assert own.status_code == 422
    assert (
        client.patch(
            f"/asset-relationships/{relationship_id}", json={"source_asset_id": None}
        ).status_code
        == 422
    )
    assert client.delete(f"/asset-relationships/{relationship_id}").status_code == 204
    assert client.get(f"/asset-relationships/{relationship_id}").status_code == 404


def pair(source: str, target: str) -> dict[str, int]:
    return {
        "source_asset_type_id": type_id(source),
        "target_asset_type_id": type_id(target),
    }


def test_one_type_with_multiple_allowed_combinations(acting) -> None:
    created = client.post(
        "/asset-relationship-types",
        json={
            "code": "holds",
            "name": "Holds",
            "constraints": [pair("schema", "table"), pair("table", "column")],
        },
    )
    assert created.status_code == 201, created.text
    assert len(created.json()["constraints"]) == 2
    schema, table, column = (
        make_asset("schema", "s"),
        make_asset("table", "t"),
        make_asset("column", "c"),
    )
    assert link("holds", schema, table).status_code == 201
    assert link("holds", table, column).status_code == 201
    assert link("holds", table, column).status_code == 409
    assert link("holds", schema, column).status_code == 422
    assert link("holds", column, table).status_code == 422
    # The constraints are returned on read and list endpoints.
    type_id_ = created.json()["id"]
    read = client.get(f"/asset-relationship-types/{type_id_}").json()
    assert {
        (c["source_asset_type_id"], c["target_asset_type_id"])
        for c in read["constraints"]
    } == {
        (type_id("schema"), type_id("table")),
        (type_id("table"), type_id("column")),
    }


def test_constraint_replacement_rules(acting) -> None:
    created = client.post(
        "/asset-relationship-types",
        json={
            "code": "holds",
            "name": "Holds",
            "constraints": [pair("schema", "table")],
        },
    ).json()
    url = f"/asset-relationship-types/{created['id']}"
    schema, table = make_asset("schema", "s"), make_asset("table", "t")
    assert link("holds", schema, table).status_code == 201

    widened = client.patch(
        url, json={"constraints": [pair("schema", "table"), pair("table", "column")]}
    )
    assert widened.status_code == 200 and len(widened.json()["constraints"]) == 2
    assert (
        client.patch(url, json={"constraints": [pair("table", "column")]}).status_code
        == 409
    )
    assert (
        client.patch(
            url,
            json={"constraints": [pair("table", "column"), pair("table", "column")]},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            url,
            json={
                "constraints": [
                    {"source_asset_type_id": 999999, "target_asset_type_id": 1}
                ]
            },
        ).status_code
        == 422
    )
    assert client.patch(url, json={"constraints": None}).status_code == 422
    cleared = client.patch(url, json={"constraints": []})
    assert cleared.status_code == 200 and cleared.json()["constraints"] == []
    assert link("holds", schema, schema).status_code == 422
    assert link("holds", table, schema).status_code == 201


def test_unconstrained_type_accepts_any_combination(acting) -> None:
    client.post(
        "/asset-relationship-types", json={"code": "relates", "name": "Relates"}
    )
    a, b = make_asset("dashboard", "d"), make_asset("column", "c")
    assert link("relates", a, b).status_code == 201


def test_type_definition_frozen_once_used_and_permissions(acting) -> None:
    a, b = make_asset("schema", "a"), make_asset("table", "b")
    assert link("contains", a, b).status_code == 201
    with SessionLocal() as db:
        contains = db.scalars(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
    assert (
        client.patch(
            f"/asset-relationship-types/{contains}", json={"allow_self": True}
        ).status_code
        == 409
    )
    assert client.delete(f"/asset-relationship-types/{contains}").status_code == 409
    acting[0] = User(id=2, role="guest")
    assert link("contains", a, b).status_code == 403
    assert client.get(f"/assets/{a}/relationships").status_code == 200


def test_administration_search_status_and_pagination(acting) -> None:
    for values in (
        {
            "code": "admin_aaa",
            "name": "Admin alpha",
            "description": "Directional semantics",
        },
        {"code": "admin_bbb", "name": "Admin beta", "is_active": False},
        {"code": "admin_percent", "name": "Admin 100%"},
    ):
        response = client.post("/asset-relationship-types", json=values)
        assert response.status_code == 201, response.text
    url = "/asset-relationship-types"
    for query in ("alpha", "admin_aaa", "semantics", "  ALPHA  "):
        page = client.get(url, params={"search": query}).json()
        assert page["total"] == 1
        assert page["items"][0]["code"] == "admin_aaa"
    page = client.get(
        url, params={"include_inactive": True, "search": "admin_", "limit": 1}
    ).json()
    assert page["total"] == 3
    first_id = page["items"][0]["id"]
    second = client.get(
        url,
        params={"include_inactive": True, "search": "admin_", "limit": 1, "offset": 1},
    ).json()
    assert second["total"] == 3
    assert second["items"][0]["id"] != first_id
    inactive = client.get(
        url, params={"include_inactive": True, "search": "admin_", "active": False}
    ).json()
    assert inactive["total"] == 1
    assert inactive["items"][0]["code"] == "admin_bbb"
    active = client.get(
        url, params={"include_inactive": True, "search": "admin_", "active": True}
    ).json()
    assert active["total"] == 2
    # Search wildcards are literal, and the existing active-only default remains.
    assert client.get(url, params={"search": "%"}).json()["total"] == 1
    assert client.get(url, params={"active": False}).json()["total"] == 0
    assert client.get(url, params={"search": "z" * 256}).status_code == 422


def test_administration_activation_and_write_authorization(acting) -> None:
    created = client.post(
        "/asset-relationship-types", json={"code": "admin_relates", "name": "Relates"}
    ).json()
    url = f"/asset-relationship-types/{created['id']}"
    assert client.delete(url).json()["is_active"] is False
    assert client.patch(url, json={"is_active": True}).json()["is_active"] is True
    with SessionLocal() as db:
        seeded_id = db.scalars(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
    assert (
        client.patch(
            f"/asset-relationship-types/{seeded_id}", json={"is_active": False}
        ).status_code
        == 409
    )
    acting[0] = User(id=2, role="guest")
    assert client.get("/asset-relationship-types").status_code == 200
    assert (
        client.post(
            "/asset-relationship-types", json={"code": "denied", "name": "Denied"}
        ).status_code
        == 403
    )
    assert client.patch(url, json={"name": "Denied"}).status_code == 403
    assert client.delete(url).status_code == 403
