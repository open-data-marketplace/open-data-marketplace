"""ORM, bulk SQL and direct SQL cannot rewrite retained Asset snapshots."""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, delete, event, func, insert, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.assets.history_model import AssetHistory
from app.assets.model import Asset
from app.audit.model import AuditRecord
from app.source_systems import deletion_service
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.users.model import User
from tests.migrations.test_asset_history_migration import (
    _asset,
    _history_values,
    _source,
)


@pytest.fixture
def history_world(migration_catalogue) -> Iterator[tuple[Engine, int, int, list[int]]]:
    # Each test owns a migrated PostgreSQL schema, with unrelated and sourceless history.
    engine, _ = migration_catalogue
    with engine.begin() as connection:
        source_id = _source(connection, "destroy")
        other_id = _source(connection, "retain")
        asset_ids = [
            _asset(connection, source_id, "Destroy"),
            _asset(connection, other_id, "Retain"),
            _asset(connection, None, "Manual"),
        ]
        actor_id = connection.scalar(
            insert(User.__table__)
            .values(
                username="history-admin",
                email="history@example.test",
                password="unused",
                role="admin",
            )
            .returning(User.id)
        )
        assert actor_id is not None
        connection.execute(
            insert(SourceSystemSyncRun.__table__).values(
                source_system_id=source_id, trigger_type="manual", status="queued"
            )
        )
        for asset_id in asset_ids:
            values = _history_values(asset_id)
            if asset_id == asset_ids[0]:
                # Durable human and run provenance need not resolve to live principal/run rows.
                values.update(
                    actor_kind="user",
                    actor_id="2147483647",
                    user_id=2147483647,
                    change_source="user",
                )
            connection.execute(insert(AssetHistory.__table__).values(**values))
    yield engine, source_id, actor_id, asset_ids


def test_raw_history_guards_and_restrict_foreign_key(history_world):
    # Database guards remain authoritative even when callers bypass all Session listeners.
    engine, source_id, _, asset_ids = history_world
    with engine.begin() as connection:
        for sql in (
            "UPDATE asset_history SET updated_at=updated_at",
            "DELETE FROM asset_history",
            f"DELETE FROM asset WHERE id={asset_ids[0]}",
        ):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(text(sql))
        connection.execute(
            update(SourceSystem.__table__)
            .where(SourceSystem.id == source_id)
            .values(is_deleting=True)
        )
        with pytest.raises(IntegrityError), connection.begin_nested():
            connection.execute(
                update(AssetHistory.__table__).values(actor_id="seed-loader")
            )
        for asset_id in asset_ids[1:]:
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    delete(AssetHistory.__table__).where(
                        AssetHistory.asset_id == asset_id
                    )
                )
        connection.execute(
            delete(AssetHistory.__table__).where(AssetHistory.asset_id == asset_ids[0])
        )
        assert connection.scalar(select(func.count()).select_from(AssetHistory)) == 2


@pytest.mark.parametrize("scan", [False, True])
def test_session_immutability_precedes_audit_exclusions(history_world, scan):
    # Scanner audit exclusion and the explicit purge option must never authorize history UPDATE.
    engine, _, _, _ = history_world
    with Session(engine) as db:
        if scan:
            db.info["source_scan_activity"] = True
        for statement in (
            update(AssetHistory).values(operation_id="rewritten"),
            delete(AssetHistory),
            update(AssetHistory)
            .values(operation_id="rewritten")
            .execution_options(asset_history_source_purge=True),
        ):
            with pytest.raises(ValueError, match="cannot be updated or deleted"):
                db.execute(statement)
            db.rollback()
        row = db.scalars(select(AssetHistory)).first()
        assert row is not None
        row.operation_id = "rewritten"
        with pytest.raises(ValueError, match="cannot be updated or deleted"):
            db.flush()
        db.rollback()
        row = db.scalars(select(AssetHistory)).first()
        assert row is not None
        db.delete(row)
        with pytest.raises(ValueError, match="cannot be updated or deleted"):
            db.flush()
        db.rollback()
        # A forged application purge flag is insufficient without the owning Source flag.
        with pytest.raises(IntegrityError):
            db.execute(
                delete(AssetHistory).execution_options(asset_history_source_purge=True)
            )
        db.rollback()


def test_history_insert_does_not_duplicate_snapshot_into_audit(history_world):
    # Explicit exclusion keeps full historical JSON out of ordinary manual audit payloads.
    engine, _, _, asset_ids = history_world
    with Session(engine) as db:
        before = db.scalar(select(func.count()).select_from(AuditRecord))
        db.add(AssetHistory(**_history_values(asset_ids[0], 2)))
        db.commit()
        assert db.scalar(select(func.count()).select_from(AuditRecord)) == before


def test_source_purge_is_bounded_and_preserves_unrelated_history(history_world):
    # More than one history batch for one Asset proves batching is by history PK, not Asset count.
    engine, source_id, actor_id, asset_ids = history_world
    with engine.begin() as connection:
        connection.execute(
            insert(AssetHistory.__table__),
            [_history_values(asset_ids[0], revision) for revision in range(2, 1003)],
        )
    loaded_json = []
    deleted_sizes = []

    def observe(_connection, _cursor, statement, _parameters, _context, _executemany):
        # Purge queries must retrieve keys only, never full snapshot JSON.
        if (
            statement.lstrip().upper().startswith("SELECT")
            and "asset_history" in statement
        ):
            loaded_json.append(
                "previous_state_json" in statement or "changed_fields_json" in statement
            )
        if (
            statement.lstrip().upper().startswith("DELETE FROM")
            and "asset_history" in statement
        ):
            deleted_sizes.append(_cursor.rowcount)

    event.listen(engine, "after_cursor_execute", observe)
    try:
        with Session(engine, info={"asset_history_required": True}) as db:
            actor = db.get(User, actor_id)
            assert actor is not None
            deletion_service.delete_source_system(source_id, db, actor)
            assert "asset_history_source_purge" not in db.info
    finally:
        event.remove(engine, "after_cursor_execute", observe)
    assert len(loaded_json) >= 3 and not any(loaded_json)
    assert deleted_sizes == [500, 500, 2]
    with engine.connect() as connection:
        assert (
            connection.scalars(
                select(AssetHistory.asset_id).order_by(AssetHistory.asset_id)
            ).all()
            == asset_ids[1:]
        )
        assert (
            connection.scalar(
                select(SourceSystem.id).where(SourceSystem.id == source_id)
            )
            is None
        )
        assert (
            connection.scalar(select(Asset.id).where(Asset.id == asset_ids[0])) is None
        )
        assert (
            connection.scalars(
                select(Asset.id).where(Asset.id.in_(asset_ids[1:])).order_by(Asset.id)
            ).all()
            == asset_ids[1:]
        )


def test_source_purge_rolls_back_with_later_destruction_failure(
    history_world, monkeypatch
):
    # A failure after history removal restores snapshots, Assets, Source flag and queued work.
    engine, source_id, actor_id, asset_ids = history_world
    with engine.begin() as connection:
        # Rollback must restore every purge batch, not merely the last one.
        connection.execute(
            insert(AssetHistory.__table__),
            [_history_values(asset_ids[0], revision) for revision in range(2, 502)],
        )
    original = deletion_service._remove

    def fail_after_purge(db, model, condition):
        # Simulate final transaction failure after history, Assets and Source have been removed.
        original(db, model, condition)
        if model is SourceSystem:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(AssetHistory)
                    .where(AssetHistory.asset_id == asset_ids[0])
                )
                == 0
            )
            assert db.scalar(select(Asset.id).where(Asset.id == asset_ids[0])) is None
            assert (
                db.scalar(select(SourceSystem.id).where(SourceSystem.id == source_id))
                is None
            )
            raise RuntimeError("after-history-purge")

    monkeypatch.setattr(deletion_service, "_remove", fail_after_purge)
    with Session(engine, info={"asset_history_required": True}) as db:
        actor = db.get(User, actor_id)
        assert actor is not None
        with pytest.raises(RuntimeError, match="after-history-purge"):
            deletion_service.delete_source_system(source_id, db, actor)
        assert "asset_history_source_purge" not in db.info
    with engine.connect() as connection:
        assert connection.scalar(select(func.count()).select_from(AssetHistory)) == 503
        assert (
            connection.scalar(select(Asset.id).where(Asset.id == asset_ids[0]))
            == asset_ids[0]
        )
        assert (
            connection.scalar(
                select(SourceSystem.is_deleting).where(SourceSystem.id == source_id)
            )
            is False
        )
        assert (
            connection.scalar(
                select(SourceSystemSyncRun.status).where(
                    SourceSystemSyncRun.source_system_id == source_id
                )
            )
            == "queued"
        )
