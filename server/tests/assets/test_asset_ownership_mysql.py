"""Exercise inherited ownership and schema integrity on isolated PostgreSQL only."""

from collections.abc import Generator

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import delete, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split

from app.assets.history_service import stage_existing
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.assets.source_sync_service import upsert_asset_from_source
from app.core.database.session import SessionLocal, engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.asset_history_fixtures import delete_test_asset_history

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database ending in _test; run sequentially",
)
client = TestClient(app)


@pytest.fixture
def world() -> Generator[tuple[Session, list[Asset], list[User]], None, None]:
    with SessionLocal() as db:
        users = [
            User(
                username=f"asset_owner_test_{i}",
                password="unused",
                email=f"owner{i}@example.test",
                firstname=f"Owner{i}",
                lastname="Test",
                role="admin",
            )
            for i in range(2)
        ]
        kind = AssetType(code="asset_owner_test", name="Ownership test")
        contains = AssetRelationshipType(
            code="asset_owner_test_edge", name="Other edge"
        )
        db.add_all([*users, kind, contains])
        db.flush()
        nodes = [
            Asset(asset_type_id=kind.id, name=f"owner_test_{i}", origin="manual")
            for i in range(6)
        ]
        db.add_all(nodes)
        db.flush()
        contains_id = db.scalars(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        edges = [(0, 1), (1, 2), (2, 3), (2, 4)]
        db.add_all(
            [
                AssetRelationship(
                    relationship_type_id=contains_id,
                    source_asset_id=nodes[a].id,
                    target_asset_id=nodes[b].id,
                )
                for a, b in edges
            ]
        )
        db.commit()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: users[0]
        try:
            yield db, nodes, users
        finally:
            app.dependency_overrides.clear()
            db.rollback()
            ids = [node.id for node in nodes]
            db.connection().execute(
                delete(AssetRelationship).where(
                    AssetRelationship.source_asset_id.in_(ids)
                    | AssetRelationship.target_asset_id.in_(ids)
                )
            )
            # Remove only this scenario's retained revisions; other fixture history stays protected.
            connection = db.connection()
            delete_test_asset_history(connection, ids)
            connection.execute(delete(Asset).where(Asset.id.in_(ids)))
            db.delete(kind)
            db.delete(contains)
            for user in users:
                db.delete(user)
            db.commit()


def test_hierarchy_override_clear_reassign_conflict_and_cycle(world) -> None:
    db, nodes, users = world

    def assign(index: int, user: User | None):
        response = client.patch(
            f"/assets/{nodes[index].id}",
            json={"data_owner_id": user.id if user else None},
        )
        assert response.status_code == 200, response.text
        return response.json()

    def ownership(index: int):
        response = client.get(f"/assets/{nodes[index].id}")
        assert response.status_code == 200, response.text
        return response.json()["ownership"]

    assert ownership(3)["effective"] is None
    assigned = assign(0, users[0])
    assert ownership(3)["effective"]["asset_id"] == nodes[0].id
    assert ownership(3)["effective"]["owner_since"] == assigned["data_owner_since"]
    assert all(node.data_owner_id is None for node in nodes[1:])
    assert (
        list(
            db.scalars(
                select(Asset.data_owner_id).where(
                    Asset.id.in_([node.id for node in nodes[1:]])
                )
            )
        )
        == [None] * 5
    )
    assert assign(0, users[0])["data_owner_since"] == assigned["data_owner_since"]
    replacement = assign(0, users[1])
    assert replacement["data_owner_since"] != assigned["data_owner_since"]
    assert ownership(3)["effective"]["owner"]["id"] == users[1].id
    assign(0, users[0])
    # Tables override the database for their own columns, not sibling tables.
    assign(2, users[1])
    assert ownership(3)["effective"]["owner"]["id"] == users[1].id
    assert ownership(1)["effective"]["owner"]["id"] == users[0].id
    assign(3, users[0])
    assert ownership(3)["effective"]["asset_id"] == nodes[3].id
    assign(3, None)
    assert ownership(3)["effective"]["asset_id"] == nodes[2].id
    assign(2, None)
    assert ownership(3)["effective"]["asset_id"] == nodes[0].id
    assign(0, None)
    assert ownership(3)["effective"] is None
    assign(2, users[0])
    assign(5, users[1])
    contains_id = db.scalars(
        select(AssetRelationshipType.id).where(AssetRelationshipType.code == "contains")
    ).one()
    db.add(
        AssetRelationship(
            relationship_type_id=contains_id,
            source_asset_id=nodes[5].id,
            target_asset_id=nodes[3].id,
        )
    )
    db.commit()
    assert len(ownership(3)["conflicts"]) == 2
    assign(3, users[0])
    assert ownership(3)["conflicts"] == []
    assign(3, None)
    assign(2, None)
    assign(5, None)
    # Existing generic relationships can form cycles; inheritance must terminate.
    db.add(
        AssetRelationship(
            relationship_type_id=contains_id,
            source_asset_id=nodes[3].id,
            target_asset_id=nodes[0].id,
        )
    )
    db.commit()
    assert ownership(3) == {"effective": None, "conflicts": []}
    other = db.scalars(
        select(AssetRelationshipType).where(
            AssetRelationshipType.code == "asset_owner_test_edge"
        )
    ).one()
    assign(5, users[1])
    db.connection().execute(
        delete(AssetRelationship).where(
            AssetRelationship.source_asset_id == nodes[5].id,
            AssetRelationship.target_asset_id == nodes[3].id,
        )
    )
    db.add(
        AssetRelationship(
            relationship_type_id=other.id,
            source_asset_id=nodes[5].id,
            target_asset_id=nodes[4].id,
        )
    )
    db.commit()
    assert ownership(4)["effective"] is None
    with pytest.raises(IntegrityError):
        db.execute(delete(User).where(User.id == users[1].id))
    db.rollback()
    with pytest.raises(IntegrityError):
        db.connection().execute(
            text("UPDATE asset SET data_owner_id=2147483647 WHERE id=:id"),
            {"id": nodes[4].id},
        )
    db.rollback()


def test_current_schema_preserves_assets_with_optional_owner(
    migration_catalogue,
) -> None:
    engine, config = migration_catalogue
    # Ownership defaults and constraints must hold on the fully migrated schema.
    command.upgrade(config, "head")
    try:
        with engine.begin() as db:
            kind_id = db.execute(
                text(
                    "INSERT INTO asset_type (code,name) VALUES ('owner_migration_test','Owner migration') RETURNING id"
                )
            ).scalar_one()
            db.execute(
                text(
                    "INSERT INTO asset (asset_type_id,name) VALUES (:kind,'owner_migration_test')"
                ),
                {"kind": kind_id},
            )
        command.upgrade(config, "head")
        columns = {
            column["name"]: column for column in inspect(engine).get_columns("asset")
        }
        assert columns["data_owner_id"]["nullable"]
        assert columns["data_owner_since"]["nullable"]
        with engine.connect() as db:
            row = db.execute(
                text(
                    "SELECT data_owner_id,data_owner_since FROM asset WHERE name='owner_migration_test'"
                )
            ).one()
            assert tuple(row) == (None, None)
        assert any(
            fk["name"] == "fk_asset_data_owner"
            for fk in inspect(engine).get_foreign_keys("asset")
        )
    finally:
        command.upgrade(config, "head")
        with engine.begin() as db:
            db.execute(text("DELETE FROM asset WHERE name='owner_migration_test'"))
            db.execute(text("DELETE FROM asset_type WHERE code='owner_migration_test'"))


def test_source_refresh_preserves_curated_data_owner(world) -> None:
    db, nodes, users = world
    source = SourceSystem(
        code="asset_owner_sync_test", name="Owner sync test", source_type="mysql"
    )
    db.add(source)
    db.flush()
    node = nodes[0]
    stage_existing(db, node)
    node.source_system_id = source.id
    node.external_id = "owner-sync"
    node.data_owner_id = users[0].id
    node.data_owner_since = users[0].created_at
    db.flush()
    refreshed = upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=node.asset_type,
        name="Refreshed source name",
        external_id="owner-sync",
    )
    assert refreshed.asset.id == node.id
    assert refreshed.asset.data_owner_id == users[0].id
    assert refreshed.asset.data_owner_since == users[0].created_at
