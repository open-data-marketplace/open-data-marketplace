"""Scope receipts are committed facts, not an unbounded per-Asset event stream."""

import json
from datetime import datetime

import pytest
from sqlalchemy import select

from app.connectors.models import DiscoveredAsset, DiscoveryBatch, DiscoveryEnumeration
from app.connectors.mysql.mapping import qualified_name
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress import ScanActivityLog, record_activity
from app.source_systems.scan_history_model import ScanScopeHistory
from app.source_systems.scope_history import (
    ScopeHistoryBatch,
    abandon_discovery_history,
    finish_scope_history,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import scan as mysql_scan
from tests.source_systems.test_scan_policy_mysql import world as world


def receipts(db, run_id):
    # Read a fresh database snapshot, rather than a collector's in-memory counters.
    db.expire_all()
    return list(
        db.scalars(
            select(ScanScopeHistory)
            .where(ScanScopeHistory.run_id == run_id)
            .order_by(ScanScopeHistory.started_at, ScanScopeHistory.id)
        )
    )


def test_mysql_scope_history_records_repeated_scans_and_real_missing_transitions(world):
    # MySQL's database is its namespace; stable re-scans and actual absence have distinct counters.
    first = mysql_scan(world)
    repeated = mysql_scan(world)
    removed = mysql_scan(world, table=False)
    db = world[0]
    for run in (first, repeated, removed):
        assert run.status == "succeeded"
        rows = receipts(db, run.id)
        assert len(rows) == 1
        row = rows[0]
        assert row.kind == "database" and row.name == "finance"
        assert row.parent_scope_id is None and row.status == "completed"
        assert (row.observed, row.created, row.updated, row.unchanged) == (
            run.assets_discovered,
            run.assets_created,
            run.assets_updated,
            run.assets_unchanged,
        )
        assert row.marked_missing == run.assets_marked_missing
        assert row.missing_detection == "performed" and row.missing_reason is None
        assert row.started_at <= row.completed_at <= row.finished_at
        assert datetime.fromisoformat(row.milestones["first_recorded"]) <= (
            datetime.fromisoformat(row.milestones["last_saved"])
        )
        assert "customers" not in json.dumps(row.milestones)
    assert receipts(db, first.id)[0].created == 2
    assert receipts(db, repeated.id)[0].unchanged == 2
    assert receipts(db, removed.id)[0].marked_missing == 1


@pytest.mark.parametrize("discovery", [False, True])
def test_unknown_missing_counts_are_not_reported_as_zero(world, discovery):
    # A partial scan and a names-only listing cannot claim that zero objects disappeared.
    mysql_scan(world)
    run = mysql_scan(world, complete=False, table=False, discovery=discovery)
    row = receipts(world[0], run.id)[0]
    assert row.marked_missing is None
    assert row.missing_detection == ("not_requested" if discovery else "withheld")
    assert row.missing_reason is not None
    assert row.status == "warning"


@pytest.mark.parametrize("terminal", ["failed", "cancelled"])
def test_scope_rollback_terminal_activity_and_bounded_milestones(world, terminal):
    # A rolled-back batch leaves no history; terminal events preserve committed counts exactly once.
    db, _, _, source, _ = world
    run = SourceSystemSyncRun(
        source_system_id=source.id, trigger_type="manual", status="running"
    )
    db.add(run)
    db.commit()
    item = DiscoveredAsset(
        asset_type_code="table",
        name="private_table_name",
        external_qualified_name=qualified_name(
            source.code, "namespace/with.dot", "private_table_name"
        ),
    )
    collector = ScopeHistoryBatch(db, run, source, ("database",))
    collector.listed(item, eligible=True)
    collector.applied(item, "assets_created")
    db.flush()
    db.rollback()
    assert not receipts(db, run.id)
    for _ in range(3):
        collector = ScopeHistoryBatch(db, run, source, ("database",))
        collector.listed(item, eligible=True)
        collector.applied(item, "assets_unchanged")
        collector.enumerated(DiscoveryBatch(is_complete=False))
        db.commit()
    for index in range(110):
        record_activity(run, "saving", f"Batch {index}")
    run.status = terminal
    record_activity(run, terminal, "Scan stopped.")
    db.commit()
    before = receipts(db, run.id)[0]
    assert before.status == terminal and before.name == "namespace/with.dot"
    assert before.observed == before.unchanged == 3
    assert before.marked_missing is None
    assert len(before.milestones) == 4
    assert "private_table_name" not in json.dumps(before.listed_by_type)
    assert len(ScanActivityLog.model_validate(run.progress_json).activities) == 100
    finished_at = before.finished_at
    finish_scope_history(db, run)
    db.commit()
    assert receipts(db, run.id)[0].finished_at == finished_at


@pytest.mark.parametrize("status", ["limited", "forbidden", "excluded"])
def test_scope_evidence_preserves_visibility_and_exclusion_reasons(world, status):
    # Permission-filtered enumeration is information, not a fabricated retrieval failure.
    db, _, _, source, _ = world
    run = SourceSystemSyncRun(
        source_system_id=source.id,
        trigger_type="manual",
        status="running",
    )
    db.add(run)
    db.flush()
    locator = qualified_name(source.code, "finance")
    collector = ScopeHistoryBatch(db, run, source, ("database",))
    collector.enumerated(
        DiscoveryBatch(
            enumerations=(
                DiscoveryEnumeration(
                    container_identity=locator,
                    asset_type_codes=("table", "column"),
                    status=status,
                    diagnostic="visibility_unverified" if status == "limited" else None,
                ),
            ),
            is_complete=False,
        )
    )
    run.status = "succeeded"
    run.inventory_complete = False
    finish_scope_history(db, run)
    db.commit()
    row = receipts(db, run.id)[0]
    assert row.enumeration_counts == {status: 1}
    assert (
        row.status
        == {
            "limited": "completed",
            "forbidden": "failed",
            "excluded": "skipped",
        }[status]
    )
    assert row.marked_missing is None and row.missing_detection == "withheld"
    if status == "limited":
        assert row.diagnostics == {"visibility_unverified": 1}


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_unity_scope_history_matches_committed_totals_and_retains_hierarchy(
    world, monkeypatch, mode
):
    # Both Unity execution paths share the writer, including empty schemas and non-additive parent rows.
    from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    with provider(world):
        run = scan(world)
    rows = receipts(world[0], run.id)
    assert run.status == "succeeded" and len(rows) == 6
    assert {row.kind for row in rows} == {"catalog", "schema"}
    assert all(row.status == "completed" for row in rows)
    for scope_field, run_field in (
        ("observed", "assets_discovered"),
        ("created", "assets_created"),
        ("updated", "assets_updated"),
        ("unchanged", "assets_unchanged"),
    ):
        assert sum(getattr(row, scope_field) for row in rows) == getattr(run, run_field)
    catalog_ids = {row.scope_id for row in rows if row.kind == "catalog"}
    assert all(
        row.parent_scope_id in catalog_ids for row in rows if row.kind == "schema"
    )
    assert all(row.finished_at is not None for row in rows)


def test_schema_names_keep_their_parent_identity_and_exclusions_are_not_zero_missing(
    world,
):
    # Equal schema labels in different databases remain separate; excluded scopes are not assessed.
    from app.connectors.postgresql.mapping import qualified_name as pg_name

    db, _, _, source, _ = world
    run = SourceSystemSyncRun(
        source_system_id=source.id, trigger_type="manual", status="running"
    )
    db.add(run)
    db.flush()
    collector = ScopeHistoryBatch(db, run, source, ("database", "schema"))
    for database in ("one", "two"):
        item = DiscoveredAsset(
            asset_type_code="table",
            name="not_retained_as_a_history_row",
            external_qualified_name=pg_name(
                source.code, database, "same/schema", "not_retained_as_a_history_row"
            ),
        )
        collector.listed(item, eligible=True)
        collector.applied(item, "assets_created")
    excluded = DiscoveredAsset(
        asset_type_code="schema",
        name="excluded",
        external_qualified_name=pg_name(source.code, "one", "excluded"),
    )
    collector.listed(excluded, eligible=False)
    collector.enumerated(DiscoveryBatch(is_complete=True))
    run.status = "succeeded"
    run.inventory_complete = True
    finish_scope_history(db, run)
    db.commit()
    rows = receipts(db, run.id)
    schemas = [row for row in rows if row.name == "same/schema"]
    assert (
        len(schemas) == 2 and schemas[0].parent_scope_id != schemas[1].parent_scope_id
    )
    assert sum(row.created for row in rows) == 2
    held = next(row for row in rows if row.name == "excluded")
    assert held.status == "skipped" and held.excluded == 1
    assert held.marked_missing is None and held.missing_reason == "scope_excluded"


def test_discovery_epoch_restart_retains_abandoned_names_without_counting_them_as_accepted(
    world,
):
    # Discovery retries retain namespace-level evidence, not stale accepted counts or individual object names.
    db, _, _, source, _ = world
    run = SourceSystemSyncRun(
        source_system_id=source.id, trigger_type="manual", status="running"
    )
    db.add(run)
    db.flush()
    items = [
        DiscoveredAsset(
            asset_type_code="table",
            name="not_a_history_record",
            external_qualified_name=qualified_name(
                source.code, database, "not_a_history_record"
            ),
        )
        for database in ("retained", "abandoned")
    ]
    collector = ScopeHistoryBatch(db, run, source, ("database",))
    collector.discovery_page(
        items, locator=None, epoch=1, status="complete", diagnostic=None
    )
    db.flush()
    abandon_discovery_history(db, run.id, 1)
    db.commit()
    db.expire_all()
    collector = ScopeHistoryBatch(db, run, source, ("database",))
    collector.discovery_page(
        items[:1], locator=None, epoch=2, status="complete", diagnostic=None
    )
    run.status = "succeeded"
    run.inventory_complete = True
    finish_scope_history(db, run)
    db.commit()
    rows = {row.name: row for row in receipts(db, run.id)}
    assert rows["retained"].discovery["received_by_type"] == {"table": 1}
    assert rows["retained"].discovery["epoch"] == 2
    assert rows["retained"].discovery["abandoned"] is False
    old = rows["abandoned"]
    assert old.discovery["abandoned"] is True and old.status == "skipped"
    assert (
        old.marked_missing is None and old.missing_reason == "discovery_epoch_abandoned"
    )
    assert "not_a_history_record" not in json.dumps(old.discovery)


@pytest.mark.parametrize("after_commit", [False, True])
def test_application_recovery_does_not_duplicate_history(
    world, monkeypatch, after_commit
):
    # Actual commit-boundary process loss must not replay counts into retained scope receipts.
    from tests.source_systems.test_unity_durable_staging import (
        test_process_loss_at_actual_transaction_commit,
    )

    test_process_loss_at_actual_transaction_commit(
        world, monkeypatch, "application", after_commit
    )
    db, _, _, source, _ = world
    run = db.scalars(
        select(SourceSystemSyncRun)
        .where(SourceSystemSyncRun.source_system_id == source.id)
        .order_by(SourceSystemSyncRun.id.desc())
    ).first()
    assert run is not None
    rows = receipts(db, run.id)
    assert sum(row.created for row in rows) == run.assets_created
    assert sum(row.observed for row in rows) == run.assets_discovered


def test_staged_discovery_is_retained_before_application_and_after_cleanup(
    world, monkeypatch
):
    # Discovery receipts must survive a stop before any Asset batch and eventual temporary-staging cleanup.
    from datetime import UTC, timedelta

    from app.source_systems import sync_service
    from app.unity_catalog.sync.staging_store import cleanup_staging
    from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    original = sync_service._batch

    def interrupt(*args, **kwargs):
        # Discovery has committed, but no Asset application transaction has begun.
        raise CrashedWorker()

    with provider(world):
        monkeypatch.setattr(sync_service, "_batch", interrupt)
        with pytest.raises(CrashedWorker):
            scan(world)
        db, factory, _, source, _ = world
        run = db.scalar(
            select(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.source_system_id == source.id)
            .order_by(SourceSystemSyncRun.id.desc())
        )
        assert run is not None
        rows = receipts(db, run.id)
        assert len(rows) == 6 and all(row.observed == 0 for row in rows)
        assert any(row.discovery.get("received_by_type") for row in rows)
        monkeypatch.setattr(sync_service, "_batch", original)
        result = recover(world)
    before = [
        (row.scope_id, row.observed, row.created, row.discovery)
        for row in receipts(db, result.id)
    ]
    for _ in range(100):
        if not cleanup_staging(
            factory,
            datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1),
            limit=500,
            run_id=result.id,
        ):
            break
    else:
        pytest.fail("Fixture staging did not finish bounded cleanup")
    assert [
        (row.scope_id, row.observed, row.created, row.discovery)
        for row in receipts(db, result.id)
    ] == before


@pytest.mark.parametrize("after_commit", [False, True])
def test_missing_recovery_does_not_duplicate_scope_transitions(
    world, monkeypatch, after_commit
):
    # Positive absence transitions share the existing finalization receipt and recover on both sides of COMMIT.
    from tests.source_systems.test_unity_finalization import (
        test_reconciliation_loss_at_actual_commit,
    )

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_BATCH_SIZE", "2")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    monkeypatch.setenv("UNITY_STAGING_FINALIZATION_BATCH_SIZE", "1")
    test_reconciliation_loss_at_actual_commit(world, monkeypatch, after_commit)
    db, _, _, source, _ = world
    run = db.scalar(
        select(SourceSystemSyncRun)
        .where(SourceSystemSyncRun.source_system_id == source.id)
        .order_by(SourceSystemSyncRun.id.desc())
    )
    assert run is not None
    rows = receipts(db, run.id)
    assert (
        sum(row.marked_missing or 0 for row in rows) == run.assets_marked_missing == 3
    )
