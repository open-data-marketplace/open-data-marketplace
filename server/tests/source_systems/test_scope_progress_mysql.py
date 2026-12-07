"""Durable, authorized scope snapshots over real PostgreSQL and a disposable Unity provider."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.connectors.models import DiscoveryBatch, DiscoveryEnumeration
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress import ScanActivityLog
from app.unity_catalog.connector.mapping import qualified_name, table_asset
from app.unity_catalog.sync.scope_progress import ScopeTracker, read_scopes
from app.users.model import User
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_committed_scope_totals_survive_reopen_and_filters(world, monkeypatch, mode):
    # Both application paths use the same receipt-backed scope writer without real Databricks credentials.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    with provider(world):
        first = scan(world)
        repeated = scan(world)
    assert first.status == repeated.status == "succeeded"
    assert repeated.scope_json is not None
    assert repeated.scope_json["unity_discovery_mode"] == mode
    db, _, admin, source, _ = world
    for run in (first, repeated):
        if mode == "legacy":
            # Batches may combine scopes; retain named activity alongside the durable per-scope totals below.
            activities = ScanActivityLog.model_validate(
                db.scalar(
                    select(SourceSystemSyncRun.progress_json).where(
                        SourceSystemSyncRun.id == run.id
                    )
                )
            ).activities
            assert any(
                entry.message.startswith("Received metadata batch (")
                and 'catalog "main", schema "sales"' in entry.message
                for entry in activities
            )
            assert any(
                entry.message.startswith("Saved batch (")
                and 'catalog "main", schema "sales"' in entry.message
                for entry in activities
            )
            assert any(
                entry.message.startswith("Container enumeration (")
                and 'catalog "main"' in entry.message
                and "complete." in entry.message
                for entry in activities
            )
        page = read_scopes(source.id, run.id, db, admin)
        assert page.available and page.total == 6
        assert all(scope.status == "completed" for scope in page.items)
        assert sum(scope.discovered for scope in page.items) == run.assets_discovered
        assert sum(scope.created for scope in page.items) == run.assets_created
        assert sum(scope.updated for scope in page.items) == run.assets_updated
        assert sum(scope.unchanged for scope in page.items) == run.assets_unchanged
        assert read_scopes(source.id, run.id, db, admin) == page
    matches = read_scopes(source.id, repeated.id, db, admin, search="SALES")
    assert matches.total == 2
    assert read_scopes(source.id, repeated.id, db, admin, changes_only=True).total == 0
    assert (
        read_scopes(source.id, repeated.id, db, admin, status="processing").total == 0
    )
    assert (
        len(read_scopes(source.id, repeated.id, db, admin, limit=1, offset=1).items)
        == 1
    )


def test_scope_endpoint_legacy_permissions_and_parameter_bounds(world):
    # Source operations authorization and bounded paging match the existing progress endpoint.
    db, _, admin, source, _ = world
    run = SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual")
    db.add(run)
    db.commit()
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        with TestClient(app) as client:
            path = f"/source-systems/{source.id}/sync-runs/{run.id}/scopes"
            assert client.get(path).json() == {
                "items": [],
                "total": 0,
                "available": False,
            }
            assert client.get(path + "?limit=101").status_code == 422
            assert client.get(path + "?scope_status=made-up").status_code == 422
            assert (
                client.get(
                    path.replace(f"/{run.id}/scopes", "/999999999/scopes")
                ).status_code
                == 404
            )
            app.dependency_overrides[get_current_user] = lambda: User(
                id=999999, role="guest"
            )
            assert client.get(path).status_code == 403
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize("after_commit", [False, True])
def test_scope_receipts_survive_lost_application_acknowledgements(
    world, monkeypatch, after_commit
):
    # Recovery on either side of COMMIT must retain exactly the same scope/run outcome totals.
    from tests.source_systems.test_unity_durable_staging import (
        test_process_loss_at_actual_transaction_commit,
    )

    test_process_loss_at_actual_transaction_commit(
        world, monkeypatch, "application", after_commit
    )
    db, _, admin, source, _ = world
    run = db.scalars(
        select(SourceSystemSyncRun)
        .where(
            SourceSystemSyncRun.source_system_id == source.id,
        )
        .order_by(SourceSystemSyncRun.id.desc())
    ).first()
    assert run is not None
    page = read_scopes(source.id, run.id, db, admin)
    assert sum(scope.created for scope in page.items) == run.assets_created
    assert sum(scope.discovered for scope in page.items) == run.assets_discovered


@pytest.mark.parametrize("terminal", ["succeeded", "failed", "cancelled"])
def test_rollback_terminal_scopes_and_zero_change_warnings(world, terminal):
    # A quiet or terminal scan cannot certify an unfinished schema, and warnings survive changes-only.
    db, _, admin, source, _ = world
    run = SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual")
    db.add(run)
    db.commit()
    tracker = ScopeTracker(run)
    tracker.asset(
        table_asset(
            source.code,
            "finance",
            "customer",
            {"name": "first", "table_type": "EXTERNAL"},
            include_relationships=False,
        ),
        "assets_unchanged",
    )
    tracker.finish(DiscoveryBatch(is_complete=False))
    db.flush()
    db.rollback()
    assert not read_scopes(source.id, run.id, db, admin).available
    tracker = ScopeTracker(run)
    tracker.asset(
        table_asset(
            source.code,
            "finance",
            "customer",
            {"name": "first", "table_type": "EXTERNAL"},
            include_relationships=False,
        ),
        "assets_unchanged",
    )
    tracker.finish(
        DiscoveryBatch(
            enumerations=(
                DiscoveryEnumeration(
                    container_identity=qualified_name(
                        source.code, "finance", "restricted"
                    ),
                    asset_type_codes=("table",),
                    status="forbidden",
                ),
            ),
            is_complete=False,
        )
    )
    run.status = terminal
    db.commit()
    page = read_scopes(source.id, run.id, db, admin)
    customer = next(scope for scope in page.items if scope.schema_name == "customer")
    assert customer.status == ("warning" if terminal == "succeeded" else terminal)
    warnings = read_scopes(source.id, run.id, db, admin, changes_only=True)
    assert any(
        scope.schema_name == "restricted"
        and scope.discovered == scope.created == scope.updated == 0
        for scope in warnings.items
    )
