"""Source browsing uses persisted generic Assets and bounded grouped queries."""

from collections import Counter
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select
from structlog.contextvars import get_contextvars

from app.assets import history_service
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.assets.source_sync_service import upsert_asset_attributes
from app.audit.service import set_audit_actor
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.core.request_logging import REQUEST_ID_HEADER
from app.domains.model import Domain
from app.main import app
from app.source_systems.model import SourceSystem
from app.unity_catalog.connector.mapping import qualified_name
from app.users.model import User
from tests.asset_history_fixtures import delete_test_assets

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)


@pytest.fixture
def browser():
    actor = User(id=1, role="admin")
    app.dependency_overrides[get_current_user] = lambda: actor
    with SessionLocal() as db, db.begin():
        source = SourceSystem(
            code=f"browse_{uuid4().hex[:10]}", name=uuid4().hex, source_type="mysql"
        )
        db.add(source)
        db.flush()
        source_id = source.id
        types = dict(db.execute(select(AssetType.code, AssetType.id)).all())
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        database = Asset(
            name="analytics",
            asset_type_id=types["database"],
            source_system_id=source_id,
        )
        db.add(database)
        db.flush()
        for index in range(12):
            table = Asset(
                name=f"table_{index:02}",
                asset_type_id=types["table"],
                source_system_id=source_id,
                metadata_json={
                    "_source_sync": {"properties": {"row_count_is_estimated": True}}
                },
            )
            db.add(table)
            db.flush()
            column = Asset(
                name=f"id_{index:02}",
                asset_type_id=types["column"],
                source_system_id=source_id,
            )
            db.add(column)
            db.flush()
            db.add_all(
                [
                    AssetRelationship(
                        source_asset_id=database.id,
                        target_asset_id=table.id,
                        relationship_type_id=contains,
                    ),
                    AssetRelationship(
                        source_asset_id=table.id,
                        target_asset_id=column.id,
                        relationship_type_id=contains,
                    ),
                ]
            )
        database_id = database.id
    try:
        with TestClient(app) as client:
            yield client, source_id, database_id, actor
    finally:
        app.dependency_overrides.clear()
        with SessionLocal() as db, db.begin():
            ids = select(Asset.id).where(Asset.source_system_id == source_id)
            db.execute(
                delete(AssetRelationship).where(
                    AssetRelationship.source_asset_id.in_(ids)
                    | AssetRelationship.target_asset_id.in_(ids)
                )
            )
            connection = db.connection()
            delete_test_assets(connection, list(connection.scalars(ids)))
            db.execute(delete(SourceSystem).where(SourceSystem.id == source_id))


def test_grouped_counts_and_paginated_source_hierarchy(browser):
    client, source_id, database_id, _ = browser
    base = f"/source-systems/{source_id}/assets"
    database = client.get(
        base, params={"asset_type_codes": "database", "limit": 1}
    ).json()
    assert database["total"] == 1
    assert database["items"][0]["descendant_counts"]["table"] == 12
    assert database["items"][0]["descendant_counts"]["column"] == 12
    tables = client.get(
        base,
        params={"asset_type_codes": "table", "container_id": database_id, "limit": 8},
    ).json()
    assert tables["total"] == 12 and len(tables["items"]) == 8
    assert tables["items"][0]["database_name"] == "analytics"
    assert tables["items"][0]["descendant_counts"]["column"] == 1
    assert tables["items"][0]["row_count_estimated"] is True
    next_page = client.get(
        base, params={"asset_type_codes": "table", "offset": 8, "limit": 8}
    ).json()
    assert len(next_page["items"]) == 4
    assert next_page["items"][0]["id"] not in {item["id"] for item in tables["items"]}
    columns = client.get(
        base, params={"asset_type_codes": "column", "search": "id_00"}
    ).json()
    assert columns["total"] == 1
    assert columns["items"][0]["table_name"] == "table_00"
    assert columns["items"][0]["database_id"] == database_id
    options = client.get(f"/source-systems/{source_id}/asset-containers").json()
    assert options == [
        {"id": database_id, "name": "analytics", "asset_type_code": "database"}
    ]


def test_scope_validation_and_relationships(browser):
    client, source_id, _, _ = browser
    url = f"/source-systems/{source_id}"
    assert (
        client.get(f"{url}/assets", params={"container_id": 2147483647}).status_code
        == 404
    )
    assert (
        client.get(f"{url}/assets", params={"asset_type_codes": "invented"}).status_code
        == 422
    )
    assert client.get(f"{url}/assets", params={"limit": 101}).status_code == 422
    relationships = client.get(
        f"{url}/relationships", params={"search": "table_00", "limit": 1}
    ).json()
    assert relationships["total"] == 2 and len(relationships["items"]) == 1
    assert relationships["items"][0]["relationship_type_code"] == "contains"
    assert "metadata_json" not in relationships["items"][0]


def test_unity_catalog_containers_expose_schemas_as_browse_roots(browser):
    client, source_id, _, _ = browser
    with SessionLocal() as db, db.begin():
        source = db.get(SourceSystem, source_id)
        assert source is not None
        source.source_type = "databricks_unity_catalog"
        # Unity browsing requires admitted namespace metadata in an explicitly owned connection.
        owner = User(username=uuid4().hex, email="", password="fixture", role="admin")
        db.add(owner)
        db.flush()
        domain = Domain(
            name=uuid4().hex,
            description="Governance scope for the Unity browser fixture.",
            functional_owner_id=owner.id,
        )
        db.add(domain)
        db.flush()
        source.data_domain_id = domain.id
        schema = Asset(
            name="bronze_crm",
            asset_type_id=db.scalars(
                select(AssetType.id).where(AssetType.code == "schema")
            ).one(),
            source_system_id=source_id,
            external_qualified_name=qualified_name(source.code, "main", "bronze_crm"),
        )
        db.add(schema)
        db.flush()
        table = Asset(
            name="customers",
            asset_type_id=db.scalars(
                select(AssetType.id).where(AssetType.code == "table")
            ).one(),
            source_system_id=source_id,
            external_qualified_name=qualified_name(
                source.code, "main", "bronze_crm", "customers"
            ),
        )
        db.add(table)
        db.flush()
        contains_id = db.scalars(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        db.add(
            AssetRelationship(
                source_asset_id=schema.id,
                target_asset_id=table.id,
                relationship_type_id=contains_id,
            )
        )
        schema_id = schema.id

    containers = client.get(f"/source-systems/{source_id}/asset-containers")
    assert containers.status_code == 200
    assert containers.json() == [
        {"id": schema_id, "name": "bronze_crm", "asset_type_code": "schema"}
    ]
    schemas = client.get(
        f"/source-systems/{source_id}/assets",
        params={"asset_type_codes": "schema"},
    )
    assert schemas.status_code == 200
    assert schemas.json()["total"] == 1
    assert schemas.json()["items"][0]["name"] == "bronze_crm"
    tables = client.get(
        f"/source-systems/{source_id}/assets",
        params={"asset_type_codes": "table", "container_id": schema_id},
    )
    assert tables.status_code == 200
    assert tables.json()["total"] == 1
    assert tables.json()["items"][0]["name"] == "customers"


def test_browse_queries_do_not_grow_per_asset(browser):
    client, source_id, _, _ = browser
    statements: Counter[str] = Counter()

    def record(*_args):
        # Count statements from the browse request, excluding concurrent background work.
        if request_id := get_contextvars().get("correlation_id"):
            statements[request_id] += 1

    event.listen(engine, "before_cursor_execute", record)
    try:
        path = f"/source-systems/{source_id}/assets"
        small = client.get(path, params={"limit": 1})
        large = client.get(path, params={"limit": 100})
        assert small.status_code == large.status_code == 200
        assert 1 == len(small.json()["items"]) < len(large.json()["items"])
        assert (
            0
            < statements[small.headers[REQUEST_ID_HEADER]]
            == statements[large.headers[REQUEST_ID_HEADER]]
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)


@pytest.mark.parametrize("role", ["guest", "steward"])
def test_catalogue_readers_can_browse_without_access_to_operations(browser, role):
    # Signed-in readers use the same stored inventory as administrators.
    client, source_id, database_id, actor = browser
    actor.role = role
    base = f"/source-systems/{source_id}"
    listing = client.get("/source-systems", params={"managed": "false"})
    assert listing.status_code == 200
    assert any(item["id"] == source_id for item in listing.json()["items"])
    containers = client.get(f"{base}/asset-containers")
    assert containers.status_code == 200
    assert containers.json()[0]["id"] == database_id
    for kind, total in (("database", 1), ("table", 12), ("column", 12)):
        assets = client.get(f"{base}/assets", params={"asset_type_codes": kind})
        assert assets.status_code == 200
        assert assets.json()["total"] == total
    for path in (
        "relationships",
        "connection",
        "schedule",
        "sync-runs",
        "scan-history",
    ):
        assert client.get(f"{base}/{path}").status_code == 403


def test_browser_requires_authentication(browser):
    client, source_id, _, _ = browser
    app.dependency_overrides.clear()
    assert client.get(f"/source-systems/{source_id}/assets").status_code == 401


def test_browse_reads_typed_attributes_and_distinct_cyclic_containment(browser):
    client, source_id, database_id, actor = browser
    with SessionLocal() as db, db.begin():
        set_audit_actor(db, actor)
        column = db.scalars(
            select(Asset).where(
                Asset.source_system_id == source_id, Asset.name == "id_00"
            )
        ).one()
        table = db.scalars(
            select(Asset).where(
                Asset.source_system_id == source_id, Asset.name == "table_00"
            )
        ).one()
        # The fixture owns one accepted attribute transition before it exposes the browse result.
        assets = [
            history_service.lock_asset(db, asset.id)
            for asset in sorted((column, table), key=lambda asset: asset.id)
        ]
        history_service.stage_existing_many(db, assets)
        upsert_asset_attributes(
            db, column, {"native_type": "bigint unsigned", "nullable": False}
        )
        upsert_asset_attributes(db, table, {"row_count": 420})
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        db.add(
            AssetRelationship(
                source_asset_id=column.id,
                target_asset_id=database_id,
                relationship_type_id=contains,
            )
        )
        history_service.finalize_history_unit(db)
    base = f"/source-systems/{source_id}/assets"
    response = client.get(
        base, params={"asset_type_codes": "column", "search": "id_00"}
    )
    assert response.status_code == 200
    assert response.json()["items"][0]["attributes"] == {
        "native_type": "bigint unsigned",
        "nullable": False,
    }
    database = client.get(base, params={"asset_type_codes": "database"}).json()[
        "items"
    ][0]
    assert database["descendant_counts"]["table"] == 12
    assert database["descendant_counts"]["column"] == 12
    assert database["descendant_counts"]["database"] == 0


def test_scoped_browsing_does_not_mix_databases_and_preserves_missing_status(browser):
    client, source_id, database_id, _ = browser
    with SessionLocal() as db, db.begin():
        types = dict(db.execute(select(AssetType.code, AssetType.id)).all())
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        other = Asset(
            name="another_database",
            source_system_id=source_id,
            asset_type_id=types["database"],
        )
        db.add(other)
        db.flush()
        table = Asset(
            name="outside_scope",
            source_system_id=source_id,
            asset_type_id=types["table"],
            status="missing",
            metadata_json={"_source_sync": "not_an_object"},
        )
        db.add(table)
        db.flush()
        db.add(
            AssetRelationship(
                source_asset_id=other.id,
                target_asset_id=table.id,
                relationship_type_id=contains,
            )
        )
    url = f"/source-systems/{source_id}/assets"
    assert (
        client.get(
            url, params={"asset_type_codes": "table", "container_id": database_id}
        ).json()["total"]
        == 12
    )
    missing = client.get(url, params={"status": "missing"}).json()
    assert missing["total"] == 1 and missing["items"][0]["name"] == "outside_scope"
    assert missing["items"][0]["status"] == "missing"


def test_catalog_filter_counts_and_pagination(browser):
    """Catalog browsing stays source-bound and reports schemas through the API alias."""
    client, source_id, database_id, actor = browser
    with SessionLocal() as db, db.begin():
        set_audit_actor(db, actor)
        types = dict(db.execute(select(AssetType.code, AssetType.id)).all())
        root = history_service.lock_asset(db, database_id)
        history_service.stage_existing(db, root)
        root.asset_type_id = types["catalog"]
        schema = Asset(
            name="real_schema",
            asset_type_id=types["schema"],
            source_system_id=source_id,
        )
        db.add(schema)
        db.flush()
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        db.add(
            AssetRelationship(
                source_asset_id=root.id,
                target_asset_id=schema.id,
                relationship_type_id=contains,
            )
        )
        history_service.finalize_history_unit(db)
    response = client.get(
        f"/source-systems/{source_id}/assets",
        params={"asset_type_codes": "catalog", "limit": 1},
    )
    assert response.status_code == 200
    page = response.json()
    assert page["total"] == 1
    assert page["items"][0]["id"] == database_id
    assert page["items"][0]["descendant_counts"]["schema"] == 1
    assert page["items"][0]["descendant_counts"]["table"] == 12
    assert (
        client.get(
            f"/source-systems/{source_id}/assets",
            params={"asset_type_codes": "catalog", "offset": 1},
        ).json()["items"]
        == []
    )


def test_overview_search_prioritizes_catalog_name_over_description_mentions(browser):
    """Searching all kinds surfaces the named catalog before alphabetically earlier columns."""
    client, source_id, root_id, actor = browser
    with SessionLocal() as db, db.begin():
        set_audit_actor(db, actor)
        root = history_service.lock_asset(db, root_id)
        catalog_type = db.scalar(
            select(AssetType.id).where(AssetType.code == "catalog")
        )
        assert catalog_type is not None
        other = db.scalar(
            select(Asset).where(
                Asset.source_system_id == source_id, Asset.name == "id_00"
            )
        )
        assert other is not None
        other = history_service.lock_asset(db, other.id)
        history_service.stage_existing_many(db, [root, other])
        root.name = "banking_data"
        root.asset_type_id = catalog_type
        other.name = "account_reference"
        other.description = "Banking reference metadata"
        history_service.finalize_history_unit(db)
    response = client.get(
        f"/source-systems/{source_id}/assets", params={"search": "banking ", "limit": 1}
    )
    assert response.status_code == 200
    page = response.json()
    assert page["total"] == 2
    assert page["items"][0]["id"] == root_id
    assert page["items"][0]["asset_type_code"] == "catalog"
    second = client.get(
        f"/source-systems/{source_id}/assets",
        params={"search": "banking", "limit": 1, "offset": 1},
    ).json()
    assert second["items"][0]["name"] == "account_reference"
