"""Durable discovery and replay use disposable provider/PG fixtures, never the benchmark dataset."""

from datetime import UTC, datetime, timedelta
from threading import Event

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.core.config import JobSettings
from app.source_systems import sync_service
from app.source_systems.jobs import enqueue_source_sync, fail_stale_syncs
from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.connector.client import (
    PageTokenRejected,
    UnityCatalogRestClient,
)
from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
from app.unity_catalog.sync.staging_model import (
    StagedDiscovery,
    StagedObservation,
    StagedPage,
)
from app.unity_catalog.sync.staging_store import StagingStore, cleanup_staging
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_scan_benchmark_mysql import inventory


class CrashedWorker(BaseException):
    """Bypass the normal job error handler as a process crash would."""


def recover(world):
    # Expire only this fixture-owned lease and use the real queue's stale-owner recovery.
    db, factory, _, source, _ = world
    db.rollback()
    with factory() as session, session.begin():
        run = session.scalar(
            select(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.source_system_id == source.id)
            .order_by(SourceSystemSyncRun.id.desc())
        )
        assert run is not None and run.status == "running"
        identifier, started = run.id, run.started_at
        run.lease_expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(
            seconds=120
        )
    # Recovery sweeps the entire queue, which can include stale work from other fixtures.
    fail_stale_syncs(JobSettings(stale_run_seconds=60), session_factory=factory)
    with factory() as session:
        recovered = session.get_one(SourceSystemSyncRun, identifier)
        assert recovered.status == "queued"
        assert recovered.lease_token is None
    result = sync_service.run_source_system_sync(identifier, session_factory=factory)
    assert result.started_at == started
    db.expire_all()
    return result


@pytest.mark.parametrize("source_type", ["unity_catalog"])
def test_staged_observations_and_application_equal_legacy(
    world, monkeypatch, source_type
):
    # Capture actual legacy normalization, then prove staged mode never calls the legacy apply stream.
    # REST legacy and staged scans must normalize identically; native SQL has separate extractor parity contracts.
    db, _, _, source, _ = world
    observed = {}
    original = UnityCatalogMetadataConnector.discover

    def capture(connector, scope):
        # Deduplicate by canonical identity just as the original selected-scope barrier does.
        for batch in original(connector, scope):
            for row in batch.assets:
                observed[row.external_id or row.external_qualified_name] = (
                    row.model_dump(mode="json", exclude_unset=True)
                )
            yield batch

    monkeypatch.setattr(UnityCatalogMetadataConnector, "discover", capture)
    with provider(world):
        source.source_type = source_type
        db.commit()
        first = scan(world)
        assert first.status == "succeeded"
        identities = {row.external_id: row.id for row in assets(world)}
        before = inventory(world)
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")

        def forbidden(*args):
            # Dual discovery/application would make a rollback comparison meaningless.
            raise AssertionError("Staged mode must not invoke legacy discovery")

        monkeypatch.setattr(UnityCatalogMetadataConnector, "discover", forbidden)
        result = scan(world)
        assert result.status == "succeeded"
        assert (
            result.assets_created
            == result.assets_updated
            == result.assets_marked_missing
            == 0
        )
        assert {row.external_id: row.id for row in assets(world)} == identities
        assert inventory(world) == before
        db = world[0]
        rows = db.scalars(
            select(StagedObservation).where(StagedObservation.run_id == result.id)
        ).all()
        assert {
            row.payload.get("external_id") or row.locator: row.payload for row in rows
        } == observed
        assert all("name" in row.availability for row in rows)
        assert all(row.parent_identity for row in rows if row.object_type != "catalog")
        assert db.get_one(StagedDiscovery, result.id).phase == "finished"


@pytest.mark.parametrize("after_commit", [False, True])
def test_crash_at_page_commit_recovers_without_reapplying_or_refetching_committed_pages(
    world, monkeypatch, after_commit
):
    # Every crash target is isolated from real Unity and the development Marketplace database.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    original = StagingStore.commit_page
    crashed = False

    def commit(store, checkpoint, *args, **kwargs):
        # A process can disappear on either side of the durable page/receipt/checkpoint commit.
        nonlocal crashed
        if not crashed:
            crashed = True
            if after_commit:
                original(store, checkpoint, *args, **kwargs)
            raise CrashedWorker()
        return original(store, checkpoint, *args, **kwargs)

    monkeypatch.setattr(StagingStore, "commit_page", commit)
    with provider(world) as state:
        with pytest.raises(CrashedWorker):
            scan(world)
        assert not assets(world)
        # Rollout changes cannot switch an already staged run onto the legacy path.
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "legacy")
        result = recover(world)
        assert result.status == "succeeded"
        assert result.assets_discovered == result.assets_created == len(assets(world))
        first_pages = [
            path
            for path in state["requests"]
            if "/catalogs?" in path and "page_token" not in path
        ]
        assert len(first_pages) == (1 if after_commit else 2)


@pytest.mark.parametrize("after_commit", [False, True])
def test_application_cursor_and_asset_commit_recover_atomically(
    world, monkeypatch, after_commit
):
    # Recovery must preserve seen timestamps, audit-producing writes and counters exactly once.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    original = sync_service._batch
    crashed = False

    def apply(context, batch, *args, **kwargs):
        # Throwing before the domain transaction commits simulates loss before a safe unit.
        nonlocal crashed
        if batch.assets and not crashed:
            crashed = True
            if after_commit:
                original(context, batch, *args, **kwargs)
            raise CrashedWorker()
        return original(context, batch, *args, **kwargs)

    monkeypatch.setattr(sync_service, "_batch", apply)
    with provider(world) as state:
        with pytest.raises(CrashedWorker):
            scan(world)
        requests = len(state["requests"])
        result = recover(world)
        assert result.status == "succeeded"
        assert result.assets_discovered == result.assets_created == len(assets(world))
        assert result.assets_unchanged == result.assets_marked_missing == 0
        assert len(state["requests"]) == requests


def test_expired_token_abandons_old_epoch_before_acceptance(world, monkeypatch):
    # An old epoch's observations cannot leak into accepted inventory or authoritative coverage.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    original = UnityCatalogRestClient.read_page
    expired = False

    def read(client, operation, **kwargs):
        # Insert a contradictory old-epoch catalog and reject its continuation before any child traversal.
        nonlocal expired
        if operation == "catalogs" and not expired:
            if kwargs.get("token") is None:
                return [{"name": "abandoned", "id": "old-epoch-only"}], "expired"
            expired = True
            raise PageTokenRejected()
        return original(client, operation, **kwargs)

    monkeypatch.setattr(UnityCatalogRestClient, "read_page", read)
    with provider(world):
        result = scan(world)
        assert result.status == "succeeded"
        db = world[0]
        assert db.get_one(StagedDiscovery, result.id).epoch == 2
        assert (
            db.scalar(
                select(func.count(StagedObservation.id)).where(
                    StagedObservation.run_id == result.id, StagedObservation.epoch == 1
                )
            )
            == 1
        )
        assert all(row.name != "abandoned" for row in assets(world))


def test_safe_cleanup_retains_incomplete_and_active_work(world, monkeypatch):
    # A stopped or failed run remains recoverable regardless of its age.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")

    def crash(*args, **kwargs):
        # Leave only initialized staging, with no authoritative metadata application.
        raise CrashedWorker()

    monkeypatch.setattr(StagingStore, "next_population", crash)
    with provider(world):
        with pytest.raises(CrashedWorker):
            scan(world)
        db = world[0]
        identifier = db.scalar(
            select(StagedDiscovery.run_id).where(
                StagedDiscovery.source_id == world[3].id
            )
        )
        assert identifier is not None
        cleanup_staging(
            world[1], datetime.now(UTC).replace(tzinfo=None) + timedelta(days=100)
        )
        db.expire_all()
        assert db.get_one(StagedDiscovery, identifier).phase == "discovery"


@pytest.mark.parametrize("phase", ["page", "application"])
@pytest.mark.parametrize("after_commit", [False, True])
def test_process_loss_at_actual_transaction_commit(
    world, monkeypatch, phase, after_commit
):
    # SQLAlchemy commit events inject loss after all SQL was issued, on either side of the actual COMMIT.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    crashed = False

    def interrupt(session):
        # SAVEPOINT release is not a durable batch commit and must not satisfy the after-COMMIT case.
        nonlocal crashed
        if crashed or session.in_nested_transaction():
            return
        target = (
            any(isinstance(row, StagedPage) for row in session.identity_map.values())
            if phase == "page"
            else session.info.get("source_import_batch") is not None
        )
        if target:
            crashed = True
            raise CrashedWorker()

    with provider(world):
        event_name = "after_commit" if after_commit else "before_commit"
        event.listen(Session, event_name, interrupt)
        try:
            with pytest.raises(CrashedWorker):
                scan(world)
        finally:
            event.remove(Session, event_name, interrupt)
        assert crashed
        if phase == "page":
            db = world[0]
            count = db.scalar(
                select(func.count(StagedPage.id))
                .join(StagedDiscovery, StagedDiscovery.run_id == StagedPage.run_id)
                .where(StagedDiscovery.source_id == world[3].id)
            )
            assert count == (1 if after_commit else 0)
            assert not assets(world)
        result = recover(world)
        assert result.status == "succeeded"
        assert result.assets_discovered == result.assets_created == len(assets(world))
        assert result.assets_unchanged == result.assets_marked_missing == 0


def test_graceful_shutdown_retains_same_run_for_replay(world, monkeypatch):
    # Worker shutdown retains committed discovery without authorizing missing detection.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    db, factory, _, source, _ = world
    stopped = Event()
    original = StagingStore.commit_page

    def stop_after_page(store, *args, **kwargs):
        # Stop after a durable receipt, so the next worker must reuse that page checkpoint.
        original(store, *args, **kwargs)
        stopped.set()

    monkeypatch.setattr(StagingStore, "commit_page", stop_after_page)
    with provider(world):
        run = enqueue_source_sync(source, db)
        db.commit()
        result = sync_service.run_source_system_sync(
            run.id, session_factory=factory, should_stop=stopped.is_set
        )
        assert result.status == "queued" and result.error_code is None
        assert result.assets_discovered == result.assets_marked_missing == 0
        db.expire_all()
        assert (
            db.scalar(
                select(func.count(StagedPage.id)).where(StagedPage.run_id == run.id)
            )
            == 1
        )
        monkeypatch.setattr(StagingStore, "commit_page", original)
        resumed = sync_service.run_source_system_sync(run.id, session_factory=factory)
        assert resumed.id == result.id and resumed.status == "succeeded"
        assert resumed.started_at == result.started_at
        assert resumed.assets_marked_missing == 0


def test_staged_path_preserves_unsupported_database_scope_rejection(world, monkeypatch):
    # A connector-specific invalid scope cannot silently widen into a full Unity scan.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    db, factory, _, source, _ = world
    with provider(world):
        run = enqueue_source_sync(source, db)
        run.scope_json = {"databases": ["unsupported"]}
        db.commit()
        result = sync_service.run_source_system_sync(run.id, session_factory=factory)
        assert result.status == "failed"
        assert result.error_code == "invalid_configuration"
        db.expire_all()
        assert (
            db.scalar(
                select(func.count(StagedDiscovery.run_id)).where(
                    StagedDiscovery.run_id == run.id
                )
            )
            == 0
        )
        assert result.assets_discovered == result.assets_marked_missing == 0
