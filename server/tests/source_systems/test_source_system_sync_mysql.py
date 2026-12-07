"""Persistence and migration checks against an isolated PostgreSQL 8 test database.

The migration round-trip drops only the three new, empty tables. Other tests
roll back their own rows and never reset existing tables.
"""

from collections.abc import Generator

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.core.database.session import SessionLocal, engine
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)

MODELS = (SourceSystemConnection, SourceSystemSyncSchedule, SourceSystemSyncRun)
COUNTERS = (
    "assets_discovered",
    "assets_created",
    "assets_updated",
    "assets_unchanged",
    "relationships_created",
    "attributes_updated",
    "assets_marked_missing",
    "databases_discovered",
    "schemas_discovered",
    "tables_discovered",
    "views_discovered",
    "columns_discovered",
)


@pytest.fixture
def context() -> Generator[tuple[Session, SourceSystem], None, None]:
    with SessionLocal() as db:
        source = SourceSystem(
            code="sync_persistence_test",
            name="Sync persistence test",
            source_type="mysql",
        )
        db.add(source)
        db.flush()
        try:
            yield db, source
        finally:
            db.rollback()


def connection_for(source_system_id: int) -> SourceSystemConnection:
    return SourceSystemConnection(
        source_system_id=source_system_id,
        connector_type="mysql",
        host="localhost",
        port=3306,
        username="metadata_reader",
        encrypted_password="synthetic-ciphertext",
    )


def test_database_defaults_round_trip_and_many_runs(context) -> None:
    db, source = context
    connection = connection_for(source.id)
    schedule = SourceSystemSyncSchedule(source_system_id=source.id)
    runs = [
        SourceSystemSyncRun(source_system_id=source.id, trigger_type=trigger)
        for trigger in ("manual", "scheduled", "api")
    ]
    db.add_all([connection, schedule, *runs])
    db.flush()
    db.refresh(connection)
    db.refresh(schedule)
    assert source.connection is connection
    assert source.sync_schedule is schedule
    assert connection.credential_version == 1
    assert not connection.is_enabled and not schedule.is_enabled
    assert schedule.timezone == "UTC"
    for run in runs:
        db.refresh(run)
        assert run.status == "queued"
        assert all(getattr(run, name) == 0 for name in COUNTERS)
        assert run.created_at is not None and run.updated_at is not None


@pytest.mark.parametrize("model", (SourceSystemConnection, SourceSystemSyncSchedule))
def test_database_enforces_one_configuration_per_source_system(context, model) -> None:
    db, source = context
    first = (
        connection_for(source.id)
        if model is SourceSystemConnection
        else SourceSystemSyncSchedule(source_system_id=source.id)
    )
    db.add(first)
    db.flush()
    with pytest.raises(IntegrityError), db.begin_nested():
        duplicate = (
            connection_for(source.id)
            if model is SourceSystemConnection
            else SourceSystemSyncSchedule(source_system_id=source.id)
        )
        db.add(duplicate)
        db.flush()


@pytest.mark.parametrize("model", MODELS)
def test_database_rejects_unknown_source_system(context, model) -> None:
    db, _ = context
    missing_id = db.scalar(select(func.max(SourceSystem.id))) + 1
    with pytest.raises(IntegrityError), db.begin_nested():
        if model is SourceSystemConnection:
            row = connection_for(missing_id)
        elif model is SourceSystemSyncSchedule:
            row = SourceSystemSyncSchedule(source_system_id=missing_id)
        else:
            row = SourceSystemSyncRun(
                source_system_id=missing_id, trigger_type="manual"
            )
        db.add(row)
        db.flush()


@pytest.mark.parametrize("model", MODELS)
def test_references_prevent_source_system_deletion_even_when_loaded(
    context, model
) -> None:
    db, source = context
    if model is SourceSystemConnection:
        db.add(connection_for(source.id))
        db.flush()
        assert source.connection is not None
    elif model is SourceSystemSyncSchedule:
        db.add(SourceSystemSyncSchedule(source_system_id=source.id))
        db.flush()
        assert source.sync_schedule is not None
    else:
        db.add(SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual"))
        db.flush()
    source_id = source.id
    with pytest.raises(IntegrityError), db.begin_nested():
        db.delete(source)
        db.flush()
    assert db.get(SourceSystem, source_id) is not None


def test_deactivation_keeps_connection_schedule_runs_and_discovered_assets(
    context,
) -> None:
    db, source = context
    connection = connection_for(source.id)
    schedule = SourceSystemSyncSchedule(source_system_id=source.id)
    run = SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual")
    asset = Asset(
        asset_type_id=db.scalar(select(AssetType.id).where(AssetType.code == "table")),
        source_system_id=source.id,
        name="source_table",
        origin="discovered",
        external_id="persistence-test-table",
    )
    db.add_all([connection, schedule, run, asset])
    db.flush()
    source.is_active = False
    db.flush()
    assert db.get(Asset, asset.id) is asset
    assert asset.status == "active"
    assert db.get(SourceSystemConnection, connection.id) is connection
    assert db.get(SourceSystemSyncSchedule, schedule.id) is schedule
    assert db.get(SourceSystemSyncRun, run.id) is run
