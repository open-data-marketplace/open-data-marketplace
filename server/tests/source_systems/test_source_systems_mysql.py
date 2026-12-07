"""Source systems, provenance and synchronization against isolated PostgreSQL 8.

Skipped unless DB_NAME ends with "_test"; rows it creates are removed afterwards.
"""

import sys
from collections.abc import Generator
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.exc import DatabaseError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.assets import history_service
from app.assets import source_sync_service as sync
from app.assets.model import (
    Asset,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
    AssetRelationshipTypeConstraint,
    AssetType,
)
from app.audit.service import set_audit_actor
from app.core.database.session import SessionLocal, engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.source_systems.model import SourceSystem
from app.unity_catalog.connector.mapping import qualified_name as unity_qualified_name
from app.users.model import User
from tests.asset_history_fixtures import delete_test_assets

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)

client = TestClient(app)


@pytest.fixture
def acting(
    mysql_catalogue, monkeypatch: pytest.MonkeyPatch
) -> Generator[list[User], None, None]:
    # Source cleanup may replace all Assets only inside this module's private catalogue.
    catalogue, _ = mysql_catalogue
    factory = sessionmaker(catalogue, expire_on_commit=False)
    monkeypatch.setattr(sys.modules[__name__], "SessionLocal", factory)
    with factory() as db:
        administrator = User(
            username=f"source-admin-{uuid4().hex}",
            password="unused",
            email="source-admin@example.test",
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
        db.execute(delete(SourceSystem))
        db.commit()


@pytest.fixture
def db(acting) -> Generator:
    with SessionLocal() as session:
        yield session


def create_system(code: str = "dbx", **extra) -> dict:
    response = client.post(
        "/source-systems",
        json={
            "code": code,
            "name": extra.pop("name", code.upper()),
            "source_type": extra.pop("source_type", "databricks_unity_catalog"),
            **extra,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def type_of(db, code: str) -> AssetType:
    return db.scalars(select(AssetType).where(AssetType.code == code)).one()


def admit_source(db: Session, source_id: int, owner: User) -> None:
    # Visible Unity catalogue results require explicit connection ownership in a Data Domain.
    domain = Domain(
        name=f"Source fixture {uuid4().hex}",
        description="Admission scope for source catalogue assertions.",
        functional_owner_id=owner.id,
    )
    db.add(domain)
    db.flush()
    db.get_one(SourceSystem, source_id).data_domain_id = domain.id
    db.commit()


def test_application_owner_persists_and_must_reference_a_user(acting, db) -> None:
    owner = User(
        username="source_application_owner",
        password="unused",
        email="source-owner@example.com",
        role="guest",
    )
    db.add(owner)
    db.commit()
    owner_id = owner.id
    try:
        system = create_system("owned", application_owner_id=owner_id)
        path = f"/source-systems/{system['id']}"
        assert system["application_owner_id"] == owner_id
        assert client.get(path).json()["application_owner_id"] == owner_id
        assert (
            client.patch(path, json={"description": "Updated"}).json()[
                "application_owner_id"
            ]
            == owner_id
        )
        assert (
            client.patch(path, json={"application_owner_id": None}).json()[
                "application_owner_id"
            ]
            is None
        )
        assert (
            client.patch(path, json={"application_owner_id": owner_id}).json()[
                "application_owner_id"
            ]
            == owner_id
        )
        db.delete(owner)
        db.commit()
        assert client.get(path).json()["application_owner_id"] is None
        assert (
            client.patch(path, json={"application_owner_id": owner_id}).status_code
            == 422
        )
        assert (
            client.post(
                "/source-systems",
                json={
                    "code": "invalid_owner",
                    "name": "Invalid owner",
                    "source_type": "api",
                    "application_owner_id": owner_id,
                },
            ).status_code
            == 422
        )
    finally:
        db.execute(delete(SourceSystem).where(SourceSystem.code == "owned"))
        db.execute(delete(User).where(User.id == owner_id))
        db.commit()


def test_source_system_crud_filters_and_asset_counts(acting, db) -> None:
    dbx = create_system("dbx", environment="production", name="Databricks Production")
    admit_source(db, dbx["id"], acting[0])
    sql = create_system("sql", source_type="sql_server", environment="test")
    assert dbx["asset_count"] == 0
    assert (
        client.post(
            "/source-systems",
            json={"code": "dbx", "name": "Other", "source_type": "api"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/source-systems",
            json={
                "code": "other",
                "name": "Databricks Production",
                "source_type": "api",
            },
        ).status_code
        == 409
    )

    with SessionLocal() as session:
        table_id = type_of(session, "table").id
    for index in range(3):
        response = client.post(
            "/assets",
            json={
                "asset_type_id": table_id,
                "name": f"t{index}",
                "source_system_id": dbx["id"],
                "external_qualified_name": unity_qualified_name(
                    dbx["code"], "main", "schema", f"t{index}"
                ),
            },
        )
        assert response.status_code == 201, response.text
    client.post("/assets", json={"asset_type_id": table_id, "name": "manual"})

    page = client.get("/source-systems").json()
    assert {i["code"]: i["asset_count"] for i in page["items"]} == {"dbx": 3, "sql": 0}
    assert client.get(f"/source-systems/{dbx['id']}").json()["asset_count"] == 3
    only = client.get("/source-systems?source_types=sql_server").json()
    assert [i["code"] for i in only["items"]] == ["sql"] and only["total"] == 1
    assert client.get("/source-systems?search=databricks").json()["total"] == 1
    assert client.get("/source-systems?environments=test").json()["total"] == 1
    assert client.get("/source-systems?active=false").json()["total"] == 0

    client.patch(f"/source-systems/{sql['id']}", json={"is_active": False})
    records = client.get("/source-systems").json()["items"]
    for key in (
        "name",
        "source_type",
        "environment",
        "asset_count",
        "is_active",
        "updated_at",
    ):
        for direction in ("asc", "desc"):
            expected = sorted(
                records, key=lambda record: record[key], reverse=direction == "desc"
            )
            # Equal sort values always retain ascending IDs in either direction.
            if expected[0][key] == expected[1][key]:
                expected.sort(key=lambda record: record["id"])
            response = client.get(
                f"/source-systems?sort_by={key}&sort_direction={direction}"
                "&offset=1&limit=1"
            )
            assert response.status_code == 200, response.text
            assert response.json()["total"] == 2
            assert [item["id"] for item in response.json()["items"]] == [
                expected[1]["id"]
            ]

    options = client.get("/source-systems/filter-options").json()
    assert {"power_bi", "sql_server"} <= {o["code"] for o in options["source_types"]}
    assert options["environments"] == ["production", "test"]

    assert (
        client.patch(
            f"/source-systems/{dbx['id']}", json={"source_type": "api"}
        ).status_code
        == 409
    )
    assert (
        client.patch(
            f"/source-systems/{sql['id']}", json={"source_type": "api"}
        ).status_code
        == 200
    )
    renamed = client.patch(
        f"/source-systems/{dbx['id']}", json={"name": "Renamed", "environment": None}
    )
    assert renamed.status_code == 200 and renamed.json()["environment"] is None


def test_deactivating_a_source_system_keeps_its_assets(acting) -> None:
    # Generic source deactivation preserves visible Assets independently of Unity admission policy.
    system = create_system(source_type="api")
    with SessionLocal() as session:
        table_id = type_of(session, "table").id
    asset = client.post(
        "/assets",
        json={"asset_type_id": table_id, "name": "t", "source_system_id": system["id"]},
    ).json()
    response = client.delete(f"/source-systems/{system['id']}")
    assert response.status_code == 200 and response.json()["is_active"] is False
    assert response.json()["asset_count"] == 1
    assert (
        client.get(f"/assets/{asset['id']}").json()["source_system"]["is_active"]
        is False
    )
    new = client.post(
        "/assets",
        json={"asset_type_id": table_id, "name": "n", "source_system_id": system["id"]},
    )
    assert new.status_code == 422
    with SessionLocal() as session, pytest.raises(IntegrityError):
        session.execute(delete(SourceSystem).where(SourceSystem.id == system["id"]))
        session.commit()


def test_permissions_are_enforced_by_the_server(acting) -> None:
    system = create_system()
    acting[0] = User(id=2, role="guest")
    assert client.get("/source-systems").status_code == 200
    assert (
        client.post(
            "/source-systems", json={"code": "x", "name": "X", "source_type": "api"}
        ).status_code
        == 403
    )
    assert (
        client.patch(f"/source-systems/{system['id']}", json={"name": "Y"}).status_code
        == 403
    )
    assert client.delete(f"/source-systems/{system['id']}").status_code == 403


def test_asset_detail_and_filters_expose_provenance(acting, db) -> None:
    system = create_system()
    admit_source(db, system["id"], acting[0])
    source = db.get(SourceSystem, system["id"])
    table = type_of(db, "table")
    # Current Unity namespace identities let the assigned connection admit the discovered Table.
    qualified = unity_qualified_name(system["code"], "main", "customer", "customer")
    result = sync.upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=table,
        name="customer",
        external_id="uc-1",
        external_qualified_name=qualified,
        external_url="https://example.com/t/1",
        metadata_json={"owner": "x"},
    )
    db.commit()
    manual = client.post(
        "/assets", json={"asset_type_id": table.id, "name": "manual"}
    ).json()
    detail = client.get(f"/assets/{result.asset.id}").json()
    assert detail["origin"] == "discovered"
    assert detail["asset_type"]["code"] == "table"
    assert detail["source_system"]["source_type"] == "databricks_unity_catalog"
    assert detail["external_id"] == "uc-1"
    assert detail["external_qualified_name"] == qualified
    assert detail["first_discovered_at"] and detail["last_seen_at"]
    assert detail["metadata_json"] == {"owner": "x"}
    manual_detail = client.get(f"/assets/{manual['id']}").json()
    assert (
        manual_detail["origin"] == "manual" and manual_detail["source_system"] is None
    )
    assert manual_detail["last_seen_at"] is None

    def ids(query: str) -> set[int]:
        return {a["id"] for a in client.get(f"/assets?{query}").json()["items"]}

    assert ids(f"source_system_ids={system['id']}") == {result.asset.id}
    assert ids("origins=discovered") == {result.asset.id}
    assert ids("origins=manual") == {manual["id"]}
    assert ids("origins=discovered&statuses=missing") == set()


def test_database_prevents_duplicate_source_identity(acting, db) -> None:
    system = create_system()
    other = create_system("other")
    table = type_of(db, "table")

    def add(**values) -> None:
        db.add(Asset(asset_type_id=table.id, name="x", **values))
        db.commit()

    add(source_system_id=system["id"], external_id="1", external_qualified_name="a.b")
    # Same qualified name is fine when sources report distinct stable IDs.
    add(source_system_id=system["id"], external_id="2", external_qualified_name="a.b")
    add(source_system_id=other["id"], external_id="1", external_qualified_name="a.b")
    add(source_system_id=system["id"], external_qualified_name="c.d")
    for duplicate in (
        {"source_system_id": system["id"], "external_id": "1"},
        {"source_system_id": system["id"], "external_qualified_name": "c.d"},
    ):
        with pytest.raises(IntegrityError):
            add(**duplicate)
        db.rollback()
    # Manual assets without a source are unconstrained.
    add()
    add()
    response = client.post(
        "/assets",
        json={
            "asset_type_id": table.id,
            "name": "x",
            "source_system_id": system["id"],
            "external_qualified_name": "c.d",
        },
    )
    assert response.status_code == 409


def test_database_requires_identity_for_discovered_assets(acting, db) -> None:
    system = create_system()
    table = type_of(db, "table")
    for values in ({}, {"source_system_id": system["id"]}):
        db.add(Asset(asset_type_id=table.id, name="x", origin="discovered", **values))
        with pytest.raises(DatabaseError):
            db.commit()
        db.rollback()
    db.add(
        Asset(
            asset_type_id=table.id,
            name="x",
            origin="discovered",
            source_system_id=system["id"],
            external_qualified_name="a.b",
        )
    )
    db.commit()


@pytest.mark.parametrize("external_id", [None, "retained-table"])
def test_excluded_assets_keep_their_source_identity(acting, db, external_id) -> None:
    # Exclusion hides discovery results without surrendering the retained object's identity.
    source = db.get_one(SourceSystem, create_system(source_type="api")["id"])
    table = type_of(db, "table")
    values = {
        "source_system": source,
        "asset_type": table,
        "name": "retained",
        "external_id": external_id,
        "external_qualified_name": "retained.table",
    }
    first = sync.upsert_asset_from_source(db, **values)
    history_service.finalize_history_unit(db)
    db.commit()
    first.asset.scan_eligible = False
    db.commit()
    repeated = sync.upsert_asset_from_source(db, **values)
    history_service.finalize_history_unit(db)
    db.commit()
    assert not repeated.created and repeated.asset.id == first.asset.id
    assert not repeated.asset.scan_eligible
    assert db.scalar(select(Asset.id).where(Asset.id == first.asset.id)) is None
    # A user receives the documented conflict instead of a database failure or duplicate Asset.
    response = client.post(
        "/assets",
        json={
            "asset_type_id": table.id,
            "name": "duplicate",
            "source_system_id": source.id,
            "external_id": external_id,
            "external_qualified_name": "retained.table",
        },
    )
    assert response.status_code == 409, response.text


def test_upsert_is_idempotent_and_tracks_changes(acting, db) -> None:
    # Generic synchronization contracts do not depend on Unity Catalog admission rules.
    source = db.get(SourceSystem, create_system(source_type="api")["id"])
    table = type_of(db, "table")
    first_seen = sync._utcnow() - timedelta(days=1)
    kwargs = {
        "source_system": source,
        "asset_type": table,
        "name": "customer",
        "external_id": "uc-1",
        "external_qualified_name": "main.customer.customer",
    }
    created = sync.upsert_asset_from_source(db, seen_at=first_seen, **kwargs)
    history_service.finalize_history_unit(db)
    db.commit()
    assert created.created and created.asset.origin == "discovered"
    assert created.asset.first_discovered_at == first_seen
    assert created.asset.metadata_updated_at == first_seen

    later = first_seen + timedelta(hours=1)
    again = sync.upsert_asset_from_source(db, seen_at=later, **kwargs)
    history_service.finalize_history_unit(db)
    db.commit()
    assert again.asset.id == created.asset.id
    assert not again.created and not again.changed
    assert again.asset.last_seen_at == later
    assert again.asset.first_discovered_at == first_seen
    assert again.asset.metadata_updated_at == first_seen

    # Unreported fields keep curated values; a rename keeps the same Asset.
    set_audit_actor(db, acting[0])
    history_service.stage_existing(db, history_service.lock_asset(db, created.asset.id))
    created.asset.description = "curated"
    history_service.finalize_history_unit(db)
    db.commit()
    renamed = sync.upsert_asset_from_source(
        db,
        seen_at=later + timedelta(hours=1),
        **{**kwargs, "name": "client", "external_qualified_name": "main.client.client"},
    )
    history_service.finalize_history_unit(db)
    db.commit()
    assert renamed.asset.id == created.asset.id and renamed.changed
    assert renamed.asset.description == "curated"
    assert renamed.asset.external_qualified_name == "main.client.client"
    assert renamed.asset.metadata_updated_at == later + timedelta(hours=1)
    assert db.scalar(select(Asset.id).where(Asset.name == "customer")) is None
    assert len(db.scalars(select(Asset)).all()) == 1


def test_upsert_without_external_id_uses_the_qualified_name(acting, db) -> None:
    source = db.get(SourceSystem, create_system()["id"])
    table = type_of(db, "table")
    kwargs = {
        "source_system": source,
        "asset_type": table,
        "name": "t",
        "external_qualified_name": "dbo.t",
    }
    first = sync.upsert_asset_from_source(db, **kwargs)
    history_service.finalize_history_unit(db)
    db.commit()
    second = sync.upsert_asset_from_source(db, **kwargs)
    history_service.finalize_history_unit(db)
    db.commit()
    assert first.created and not second.created
    assert first.asset.id == second.asset.id
    with pytest.raises(HTTPException) as error:
        sync.upsert_asset_from_source(
            db, source_system=source, asset_type=table, name="n"
        )
    assert error.value.status_code == 422


def test_upsert_rejects_inactive_source_and_type_changes(acting, db) -> None:
    source = db.get(SourceSystem, create_system()["id"])
    table, view = type_of(db, "table"), type_of(db, "view")
    sync.upsert_asset_from_source(
        db, source_system=source, asset_type=table, name="t", external_id="1"
    )
    db.commit()
    with pytest.raises(HTTPException) as error:
        sync.upsert_asset_from_source(
            db, source_system=source, asset_type=view, name="t", external_id="1"
        )
    assert error.value.status_code == 409
    db.rollback()
    source.is_active = False
    with pytest.raises(HTTPException) as error:
        sync.upsert_asset_from_source(
            db, source_system=source, asset_type=table, name="t", external_id="1"
        )
    assert error.value.status_code == 409


def test_upsert_attributes_and_relationships_are_idempotent(acting, db) -> None:
    # Exercise generic typed metadata independently of Unity Catalog scope decisions.
    source = db.get(SourceSystem, create_system(source_type="api")["id"])
    table, column = type_of(db, "table"), type_of(db, "column")
    schema = type_of(db, "schema")
    table_asset = sync.upsert_asset_from_source(
        db, source_system=source, asset_type=table, name="t", external_id="t"
    ).asset
    column_asset = sync.upsert_asset_from_source(
        db, source_system=source, asset_type=column, name="id", external_id="t.id"
    ).asset
    schema_asset = sync.upsert_asset_from_source(
        db, source_system=source, asset_type=schema, name="s", external_id="s"
    ).asset
    history_service.finalize_history_unit(db)
    db.commit()

    assert sync.upsert_asset_attributes(db, column_asset, {"data_type": "int"})
    history_service.finalize_history_unit(db)
    db.commit()
    stamp = column_asset.metadata_updated_at
    assert not sync.upsert_asset_attributes(db, column_asset, {"data_type": "int"})
    assert column_asset.metadata_updated_at == stamp
    assert sync.upsert_asset_attributes(db, column_asset, {"data_type": "bigint"})
    with pytest.raises(HTTPException) as error:
        sync.upsert_asset_attributes(db, column_asset, {"unknown": 1})
    assert error.value.status_code == 422
    history_service.finalize_history_unit(db)
    db.commit()
    assert db.scalars(select(AssetAttributeValue)).all().__len__() == 1

    contains = db.scalars(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    ).one()
    for parent, child in ((schema_asset, table_asset), (table_asset, column_asset)):
        first = sync.upsert_asset_relationship(
            db, relationship_type=contains, source=parent, target=child
        )
        again = sync.upsert_asset_relationship(
            db, relationship_type=contains, source=parent, target=child
        )
        assert first.created and not again.created
        assert first.relationship.id == again.relationship.id
    db.commit()
    assert len(db.scalars(select(AssetRelationship)).all()) == 2
    assert client.get(f"/assets/{column_asset.id}/parents").status_code == 200


def test_missing_lifecycle_is_non_destructive(acting, db) -> None:
    # Complete generic source scans reconcile missing metadata within their admitted inventory.
    source = db.get(SourceSystem, create_system(source_type="api")["id"])
    table = type_of(db, "table")
    start = sync._utcnow() - timedelta(hours=2)
    kept = sync.upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=table,
        name="kept",
        external_id="1",
        seen_at=start,
    ).asset
    gone = sync.upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=table,
        name="gone",
        external_id="2",
        seen_at=start,
    ).asset
    archived = sync.upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=table,
        name="arch",
        external_id="3",
        seen_at=start,
    ).asset
    archived.status = "archived"
    manual = Asset(
        asset_type_id=table.id,
        name="manual",
        source_system_id=source.id,
        external_id="4",
    )
    db.add(manual)
    history_service.finalize_history_unit(db)
    db.commit()

    run_started = start + timedelta(hours=1)
    sync.upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=table,
        name="kept",
        external_id="1",
        seen_at=run_started + timedelta(minutes=1),
    )
    history_service.finalize_history_unit(db)
    db.commit()
    candidates = sync.find_unseen_assets(db, source.id, sync_started_at=run_started)
    assert [a.id for a in candidates] == [gone.id]
    assert sync.mark_assets_missing(db, candidates) == 1
    history_service.finalize_history_unit(db)
    db.commit()
    assert gone.status == "missing" and kept.status == "active"
    assert archived.status == "archived" and manual.status == "active"
    assert db.get(Asset, gone.id) is not None
    assert sync.find_unseen_assets(db, source.id, sync_started_at=run_started) == []

    # The source reports it again: it is revived rather than duplicated.
    back = sync.upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=table,
        name="gone",
        external_id="2",
        seen_at=run_started + timedelta(hours=1),
    )
    history_service.finalize_history_unit(db)
    db.commit()
    assert (
        not back.created and back.asset.id == gone.id and back.asset.status == "active"
    )
    assert client.get("/assets?statuses=missing").json()["total"] == 0


def test_same_asset_types_model_every_source_technology(acting, db) -> None:
    unity_id = create_system("uc")["id"]
    mssql_id = create_system("ms", source_type="sql_server")["id"]
    unity, mssql = db.get(SourceSystem, unity_id), db.get(SourceSystem, mssql_id)
    contains = db.scalars(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    ).one()
    tables = []
    for source, chain in (
        (unity, ("catalog", "schema", "table", "column")),
        (mssql, ("system", "database", "schema", "table", "column")),
    ):
        previous = None
        for depth, code in enumerate(chain):
            asset = sync.upsert_asset_from_source(
                db,
                source_system=source,
                asset_type=type_of(db, code),
                name=code,
                external_qualified_name=".".join([code] * (depth + 1)),
            ).asset
            if previous is not None:
                sync.upsert_asset_relationship(
                    db, relationship_type=contains, source=previous, target=asset
                )
            if code == "table":
                tables.append(asset)
            previous = asset
    db.commit()
    assert {t.asset_type_id for t in tables} == {type_of(db, "table").id}
    assert {t.source_system_id for t in tables} == {unity.id, mssql.id}
    assert not hasattr(Asset, "schema_id") and not hasattr(Asset, "catalog_id")


def test_sync_relationship_upsert_honours_multi_pair_constraints(acting, db) -> None:
    # Relationship type constraints apply consistently across ordinary source technologies.
    source = db.get(SourceSystem, create_system(source_type="api")["id"])
    nodes = {
        code: sync.upsert_asset_from_source(
            db,
            source_system=source,
            asset_type=type_of(db, code),
            name=code,
            external_qualified_name=code,
        ).asset
        for code in ("schema", "table", "column")
    }
    holds = AssetRelationshipType(
        code="sync_holds",
        name="Holds",
        constraints=[
            AssetRelationshipTypeConstraint(
                source_asset_type_id=type_of(db, parent).id,
                target_asset_type_id=type_of(db, child).id,
            )
            for parent, child in (("schema", "table"), ("table", "column"))
        ],
    )
    db.add(holds)
    db.flush()
    try:
        for parent, child in (("schema", "table"), ("table", "column")):
            result = sync.upsert_asset_relationship(
                db,
                relationship_type=holds,
                source=nodes[parent],
                target=nodes[child],
            )
            again = sync.upsert_asset_relationship(
                db,
                relationship_type=holds,
                source=nodes[parent],
                target=nodes[child],
            )
            assert result.created and not again.created
        with pytest.raises(HTTPException) as error:
            sync.upsert_asset_relationship(
                db,
                relationship_type=holds,
                source=nodes["schema"],
                target=nodes["column"],
            )
        assert error.value.status_code == 422
    finally:
        db.rollback()
        db.execute(delete(AssetRelationship))
        db.execute(
            delete(AssetRelationshipType).where(
                AssetRelationshipType.code == "sync_holds"
            )
        )
        db.commit()
