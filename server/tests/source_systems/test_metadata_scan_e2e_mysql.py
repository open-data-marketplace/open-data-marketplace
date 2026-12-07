"""Real API -> durable worker -> MySQL connector -> generic catalogue lifecycle."""

from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import delete, func, select, text

from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
)
from app.connectors.mysql.mapping import qualified_name
from app.core.credentials import decrypt_password
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.jobs import process_next_sync
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.users.model import User
from tests.asset_history_fixtures import delete_test_assets

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@pytest.fixture
def live_catalogue(
    external_mysql_engine,
) -> Generator[tuple[TestClient, str, str, str], None, None]:
    source_engine = external_mysql_engine
    code = f"e2e_{uuid4().hex[:12]}"
    table = f"{code}_source"
    database = source_engine.url.database
    quoted_database = source_engine.dialect.identifier_preparer.quote_identifier(
        database
    )
    quoted = f"{quoted_database}.{source_engine.dialect.identifier_preparer.quote_identifier(table)}"
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    try:
        # The remote Source owns a separate tiny schema; repository tables are never part of discovery.
        with source_engine.begin() as db:
            db.execute(
                text(
                    f"CREATE TABLE {quoted} (id INT NOT NULL PRIMARY KEY, label VARCHAR(40) NULL)"
                )
            )
        with TestClient(app) as client:
            yield client, code, table, database
    finally:
        app.dependency_overrides.clear()
        with SessionLocal() as db, db.begin():
            source_id = db.scalar(
                select(SourceSystem.id).where(SourceSystem.code == code)
            )
            if source_id is not None:
                # Release the active scan snapshot before deleting this fixture’s Source and policies.
                source = db.get_one(SourceSystem, source_id)
                source.active_scan_policy_id = None
                db.flush()
                asset_ids = select(Asset.id).where(Asset.source_system_id == source_id)
                db.execute(
                    delete(AssetRelationship).where(
                        AssetRelationship.source_asset_id.in_(asset_ids)
                        | AssetRelationship.target_asset_id.in_(asset_ids)
                    )
                )
                connection = db.connection()
                delete_test_assets(connection, list(connection.scalars(asset_ids)))
                for model in (
                    SourceSystemSyncRun,
                    SourceSystemSyncSchedule,
                    SourceSystemConnection,
                ):
                    db.execute(delete(model).where(model.source_system_id == source_id))
                db.execute(delete(SourceSystem).where(SourceSystem.id == source_id))
        with source_engine.begin() as db:
            db.execute(text(f"DROP TABLE IF EXISTS {quoted}"))


def test_mysql_api_worker_idempotency_and_missing_column(
    live_catalogue, external_mysql_engine
) -> None:
    source_engine = external_mysql_engine
    client, code, table, source_database = live_catalogue
    created = client.post(
        "/source-systems",
        json={
            "code": code,
            "name": code,
            "source_type": "mysql",
        },
    )
    assert created.status_code == 201
    source_id = created.json()["id"]
    url = f"/source-systems/{source_id}"
    source_url = source_engine.url
    password = SecretStr(source_url.password or "")
    configured = client.put(
        f"{url}/connection",
        json={
            "connector_type": "mysql",
            "host": source_url.host,
            "port": source_url.port or 3306,
            "database_name": source_url.database,
            "username": source_url.username,
            "password": password.get_secret_value(),
            "ssl_mode": "disabled",
            "is_enabled": True,
        },
    )
    assert configured.status_code == 200
    assert configured.json()["credentials_configured"]
    assert not {"password", "encrypted_password"} & configured.json().keys()
    with SessionLocal() as db:
        stored = db.scalars(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source_id
            )
        ).one()
        assert stored.encrypted_password is not None
        round_tripped = decrypt_password(stored.encrypted_password) == password
        assert round_tripped
        assert stored.encrypted_password.startswith("gAAAA")
    health = client.post(f"{url}/connection/test")
    assert health.status_code == 200 and health.json()["success"]

    def scan() -> dict:
        accepted = client.post(f"{url}/sync")
        assert accepted.status_code == 202 and accepted.json()["status"] == "queued"
        run_id = accepted.json()["id"]
        with SessionLocal() as db:
            stored_run = db.get_one(SourceSystemSyncRun, run_id)
            assert stored_run.started_at is None and stored_run.assets_discovered == 0
        assert process_next_sync()
        finished = client.get(f"{url}/sync-runs/{run_id}")
        assert finished.status_code == 200
        result = finished.json()
        assert result["status"] == "succeeded", result
        assert (
            result["started_at"] and result["completed_at"] and result["heartbeat_at"]
        )
        return result

    initial = scan()
    database_name = source_url.database
    assert database_name is not None
    names = [
        qualified_name(code, database_name),
        qualified_name(code, database_name, table),
        qualified_name(code, database_name, table, "id"),
        qualified_name(code, database_name, table, "label"),
    ]
    with SessionLocal() as db, db.begin():
        assets = {
            asset.external_qualified_name: asset
            for asset in db.scalars(
                select(Asset).where(Asset.source_system_id == source_id)
            )
        }
        identities = {name: asset.id for name, asset in assets.items()}
        assert all(name in assets for name in names)
        assert [assets[name].asset_type.code for name in names] == [
            "database",
            "table",
            "column",
            "column",
        ]
        assert all(assets[name].status == "active" for name in names)
        contains = db.scalars(
            select(AssetRelationship)
            .join(AssetRelationshipType)
            .where(
                AssetRelationshipType.code == "contains",
                AssetRelationship.source_asset_id.in_(
                    [assets[name].id for name in names]
                ),
            )
        ).all()
        pairs = {(edge.source_asset_id, edge.target_asset_id) for edge in contains}
        assert {
            (assets[names[0]].id, assets[names[1]].id),
            (assets[names[1]].id, assets[names[2]].id),
            (assets[names[1]].id, assets[names[3]].id),
        } <= pairs
        assets[names[3]].description = "Curated column description"
        relationship_count = db.scalar(
            select(func.count())
            .select_from(AssetRelationship)
            .where(AssetRelationship.source_asset_id.in_(list(identities.values())))
        )
    detail = client.get(url)
    assert detail.status_code == 200
    assert detail.json()["connection_health"] == "succeeded"
    assert detail.json()["asset_counts"]["database"] == 1
    assert detail.json()["asset_counts"]["column"] >= 2
    assert detail.json()["latest_sync_run"]["id"] == initial["id"]
    history = client.get(f"{url}/sync-runs", params={"limit": 1})
    assert history.status_code == 200 and history.json()["total"] == 1

    repeated = scan()
    assert repeated["assets_created"] == repeated["relationships_created"] == 0
    assert repeated["assets_marked_missing"] == 0
    # Repeated discovery keeps the external Source’s structural identities stable.
    with SessionLocal() as db:
        repeated_ids = {
            asset.external_qualified_name: asset.id
            for asset in db.scalars(
                select(Asset).where(Asset.source_system_id == source_id)
            )
        }
        assert repeated_ids == identities
        assert (
            db.scalar(
                select(func.count())
                .select_from(AssetRelationship)
                .where(AssetRelationship.source_asset_id.in_(list(identities.values())))
            )
            == relationship_count
        )
        assert (
            db.get_one(Asset, identities[names[3]]).description
            == "Curated column description"
        )
    quote = source_engine.dialect.identifier_preparer.quote_identifier
    quoted = f"{quote(source_database)}.{quote(table)}"
    with source_engine.begin() as db:
        db.execute(text(f"ALTER TABLE {quoted} DROP COLUMN label"))
    completed = scan()
    assert completed["assets_marked_missing"] == 1
    with SessionLocal() as db:
        missing = db.get_one(Asset, identities[names[3]])
        assert missing.status == "missing"
        assert missing.description == "Curated column description"
        assert db.get_one(Asset, identities[names[2]]).status == "active"
    history = client.get(f"{url}/sync-runs", params={"limit": 2})
    assert history.json()["total"] == 3
    assert [run["id"] for run in history.json()["items"]] == [
        completed["id"],
        repeated["id"],
    ]
