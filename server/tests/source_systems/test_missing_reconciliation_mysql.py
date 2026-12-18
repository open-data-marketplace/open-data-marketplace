"""Non-staged absence decisions must commit once, with the right scope and owner."""

from collections.abc import Iterator, Sequence
from contextlib import closing
from datetime import timedelta
from threading import Event

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets import history_service, source_sync_service
from app.assets.history_model import AssetHistory
from app.assets.model import Asset
from app.connectors.models import DiscoveryBatch, DiscoveryEnumeration, DiscoveryScope
from app.connectors.mysql.mapping import qualified_name
from app.core.config import JobSettings
from app.core.database.session import SessionLocal
from app.source_systems import sync_service
from app.source_systems.execution_lease import database_now
from app.source_systems.jobs import fail_stale_syncs
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.scan_context import RunContext
from app.source_systems.scan_history_model import ScanScopeHistory
from tests.source_systems.test_sync_orchestration_mysql import Context
from tests.source_systems.test_sync_orchestration_mysql import context as context
from tests.source_systems.test_sync_orchestration_mysql import (
    pytestmark as database_required,
)

# Recovery examines every stale claim, so give these tests their own catalogue.
pytestmark = [database_required, pytest.mark.usefixtures("mysql_catalogue")]


def assert_absence(context: Context, run_id: int, expected: set[int]) -> None:
    # Read committed lifecycle changes and both history ledgers independently of the worker.
    with SessionLocal() as db:
        missing = set(
            db.scalars(
                select(Asset.id).where(
                    Asset.source_system_id == context.source_id,
                    Asset.status == "missing",
                )
            )
        )
        revisions = list(
            db.scalars(
                select(AssetHistory.asset_id).where(
                    AssetHistory.scan_run_id == run_id,
                    AssetHistory.provenance_json["stage"].as_string() == "missing",
                )
            )
        )
        receipts = db.scalars(
            select(ScanScopeHistory).where(ScanScopeHistory.run_id == run_id)
        )
        assert missing == expected
        assert sorted(revisions) == sorted(expected)
        assert sum(row.marked_missing or 0 for row in receipts) == len(expected)
        assert db.get_one(SourceSystemSyncRun, run_id).assets_marked_missing == len(
            expected
        )


@pytest.mark.parametrize("outcome", ["retry", "cancel", "expiry"])
def test_missing_windows_remain_one_transaction(
    context: Context, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    # Three history windows expose partial commits and duplicate replay without a scale fixture.
    columns = ("id", "a", "b", "c", "d", "e")
    assert context.run(context.batches(columns=columns)).status == "succeeded"
    gone = {
        asset.id for asset in context.assets().values() if asset.name in columns[1:]
    }
    assert len(gone) == 5
    run_id = context.enqueue()
    stopped = Event()
    windows: list[tuple[int, ...]] = []
    finalize = history_service.finalize_history_unit
    monkeypatch.setattr(history_service, "WINDOW_SIZE", 2)

    def interrupt(
        db: Session,
        *,
        asset_ids: Sequence[int] | None = None,
        seal_source_id: int | None = None,
    ) -> None:
        # Interrupt only after the worker has actually written its first missing history.
        finalize(db, asset_ids=asset_ids, seal_source_id=seal_source_id)
        if (
            db.info.get("asset_history_provenance", {}).get("stage") != "missing"
            or not asset_ids
        ):
            return
        windows.append(tuple(asset_ids))
        if len(windows) != 1:
            return
        if outcome == "retry":
            # A PostgreSQL serialization failure aborts this transaction before retry_unit replays it.
            db.connection().exec_driver_sql(
                "DO $$ BEGIN RAISE serialization_failure; END $$"
            )
        elif outcome == "cancel":
            stopped.set()
        else:
            # Expire the claim inside the write unit so the real commit fence must reject it.
            run = db.get_one(SourceSystemSyncRun, run_id)
            run.lease_expires_at = database_now(db) - timedelta(seconds=1)
            db.flush()

    monkeypatch.setattr(history_service, "finalize_history_unit", interrupt)
    result = context.run(run_id=run_id, should_stop=stopped.is_set)
    assert windows and len(windows[0]) == 2
    if outcome == "retry":
        assert result.status == "succeeded"
        assert windows[0] == windows[1]
        assert [identity for window in windows[1:] for identity in window] == sorted(
            gone
        )
        assert_absence(context, run_id, gone)
    else:
        assert result.status == ("cancelled" if outcome == "cancel" else "failed")
        assert result.error_code == (
            "worker_shutdown" if outcome == "cancel" else "execution_lease_lost"
        )
        assert_absence(context, run_id, set())
        # A fresh worker must still be able to record each rolled-back disappearance.
        recovered = context.run()
        assert recovered.status == "succeeded"
        assert_absence(context, recovered.id, gone)


def test_partial_scan_only_reconciles_certified_siblings(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each sibling has its own read window, including one with no authorized writes.
    monkeypatch.setattr(history_service, "WINDOW_SIZE", 1)
    # The similar table names also check that coverage ends at a path component boundary.
    initial = [
        *list(context.batches(table="t"))[:-1],
        *list(context.batches(table="t2"))[1:],
    ]
    assert context.run(initial).status == "succeeded"
    gone = context.assets()[qualified_name(context.code, "one", "t", "id")]
    # Only the first table reported an authoritative, empty column population.
    partial = DiscoveryBatch(
        assets=(
            context.item("database", "one"),
            context.item("table", "one", "t"),
            context.item("table", "one", "t2"),
        ),
        enumerations=(
            DiscoveryEnumeration(
                container_identity=qualified_name(context.code, "one", "t"),
                asset_type_codes=("column",),
                status="complete",
            ),
            DiscoveryEnumeration(
                container_identity=qualified_name(context.code, "one", "t2"),
                asset_type_codes=("column",),
                status="forbidden",
                diagnostic="permission_denied",
            ),
        ),
        is_complete=False,
    )
    result = context.run([partial])
    assert result.status == "partially_succeeded"
    assert_absence(context, result.id, {gone.id})
    assert (
        context.assets()[qualified_name(context.code, "one", "t2", "id")].status
        == "active"
    )


def test_replaced_worker_cannot_finalize_an_older_inventory(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Pause before the old worker takes the final Source lock and let a new generation observe all columns.
    columns = ("id", "still_here")
    assert context.run(context.batches(columns=columns)).status == "succeeded"
    stale_id = context.enqueue()
    finish = sync_service._finish
    replacements: list[int] = []

    def replace_before_finish(run: RunContext, *args, **kwargs) -> None:
        # Advance only the stale claim through the normal database recovery protocol.
        if run.run_id == stale_id:
            with SessionLocal() as db, db.begin():
                db.get_one(SourceSystemSyncRun, stale_id).lease_expires_at = (
                    database_now(db) - timedelta(seconds=1)
                )
            assert fail_stale_syncs(JobSettings(stale_run_seconds=60)) == 1
            replacement = context.run(context.batches(columns=columns))
            assert replacement.status == "succeeded"
            replacements.append(replacement.id)
        finish(run, *args, **kwargs)

    monkeypatch.setattr(sync_service, "_finish", replace_before_finish)
    result = context.run(run_id=stale_id)
    assert result.status == "failed" and result.error_code == "stale_worker"
    assert len(replacements) == 1
    assert_absence(context, stale_id, set())
    assert_absence(context, replacements[0], set())


def test_concurrent_refresh_and_locked_changes(
    context: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A separate observation exactly at the scan boundary must survive an scan that did not report this field.
    assert (
        context.run(context.batches(columns=("id", "fresh", "gone"))).status
        == "succeeded"
    )
    ids = {asset.name: asset.id for asset in context.assets().values()}
    run_id = context.enqueue()

    def discovery(_scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Commit a refresh after the claim and before the worker collects disappearance candidates.
        with SessionLocal() as db, db.begin():
            started_at = db.get_one(SourceSystemSyncRun, run_id).started_at
            assert started_at is not None
            source_sync_service.mark_asset_seen(
                db, db.get_one(Asset, ids["fresh"]), started_at
            )
        yield from context.batches()

    mark = source_sync_service.mark_assets_missing
    locked: list[int] = []

    def observe(db: Session, assets: list[Asset]) -> int:
        # Another session still sees the old state and cannot acquire the uncommitted row.
        count = mark(db, assets)
        with SessionLocal() as reader:
            for asset in assets:
                assert reader.get_one(Asset, asset.id).status == "active"
                assert (
                    reader.scalar(
                        select(Asset.id)
                        .where(Asset.id == asset.id)
                        .with_for_update(skip_locked=True)
                    )
                    is None
                )
                locked.append(asset.id)
        return count

    monkeypatch.setattr(source_sync_service, "mark_assets_missing", observe)
    result = context.run(run_id=run_id, callback=discovery)
    assert result.status == "succeeded"
    assert locked == [ids["gone"]]
    assert_absence(context, run_id, {ids["gone"]})
    with SessionLocal() as reader:
        assert (
            reader.scalar(
                select(Asset.status)
                .where(Asset.id == ids["gone"])
                .with_for_update(nowait=True)
            )
            == "missing"
        )


def test_full_history_window_plus_one_and_repeat(context: Context) -> None:
    # Real connector ownership and a final short window must produce one revision per absence.
    names = tuple(f"gone_{number}" for number in range(501))
    assert context.run(context.batches(columns=("id", *names))).status == "succeeded"
    gone = {
        asset.id
        for asset in context.assets().values()
        if asset.name.startswith("gone_")
    }
    assert len(gone) == 501
    removed = context.run()
    assert removed.status == "succeeded"
    assert_absence(context, removed.id, gone)
    # A second successful scan has no new absences to record.
    repeated = context.run()
    assert repeated.status == "succeeded" and repeated.assets_marked_missing == 0
    with SessionLocal() as db:
        assert (
            db.scalar(
                select(AssetHistory.id).where(
                    AssetHistory.scan_run_id == repeated.id,
                    AssetHistory.asset_id.in_(gone),
                )
            )
            is None
        )
    assert_absence(context, removed.id, gone)


def test_unseen_cursor_excludes_late_inserts_and_rechecks_refreshes(
    context: Context,
) -> None:
    # Exercise the locking query alone so a competing writer can insert on the same Source.
    names = tuple(f"field_{index}" for index in range(9))
    assert context.run(context.batches(columns=names)).status == "succeeded"
    columns = sorted(
        (item for item in context.assets().values() if item.name in names),
        key=lambda item: item.id,
    )
    assert len(columns) == len(names)
    last = columns[-1]
    with SessionLocal() as db, db.begin():
        cutoff = database_now(db)
        with closing(
            source_sync_service.unseen_asset_windows(
                db,
                context.source_id,
                sync_started_at=cutoff,
                asset_type_ids=[last.asset_type_id],
                window_size=2,
            )
        ) as windows:
            first = next(windows)
            assert len(first) == 2
            # A refresh committed before its row is locked invalidates the stale absence.
            with SessionLocal() as writer, writer.begin():
                pending = writer.scalars(
                    select(Asset)
                    .where(Asset.id == last.id)
                    .with_for_update(of=Asset, nowait=True)
                ).one()
                source_sync_service.mark_asset_seen(writer, pending, cutoff)
                writer.add(
                    Asset(
                        asset_type_id=last.asset_type_id,
                        name="late",
                        source_system_id=context.source_id,
                        origin="discovered",
                        external_qualified_name=qualified_name(
                            context.code, "one", "t", "late"
                        ),
                    )
                )
            # A new row with no observation timestamp must not enter this scan's open cursor.
            selected = [asset.id for asset in first]
            for batch in windows:
                assert 0 < len(batch) <= 2
                selected.extend(asset.id for asset in batch)
            assert selected == [asset.id for asset in columns[:-1]]
        # Closing the cursor cannot release locks from the completed windows.
        with SessionLocal() as reader:
            assert (
                reader.scalar(
                    select(Asset.id)
                    .where(Asset.id.in_(selected))
                    .with_for_update(skip_locked=True)
                )
                is None
            )
