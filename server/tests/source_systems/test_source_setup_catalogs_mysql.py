"""Atomic setup cancellation and immediate, catalogs-only provider inventory."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.model import Asset
from app.connectors.errors import ConnectorPermissionError
from app.core.config import JobSettings
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.execution_lease import LeaseLost, fenced_run
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.scan_model import DiscoveredContainer, ScanPolicy
from app.source_systems.setup_service import SourceSetupSave, save_setup
from app.source_systems.sync_service import _claim
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.connector.mapping import qualified_name
from app.users.model import User
from tests.asset_history_fixtures import delete_test_assets
from tests.source_systems.test_sync_orchestration_mysql import context as scan_context  # noqa: F401

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


@pytest.fixture
def configured(scan_context):  # noqa: F811
    # The fixture owns its source and actor; no real account, connection or development queue changes.
    name = "setup_admin_" + uuid4().hex[:12]
    with SessionLocal() as db, db.begin():
        actor = User(
            username=name,
            email=name + "@example.test",
            password="!no-login-test",
            role="admin",
        )
        db.add(actor)
        db.flush()
        actor_id = actor.id
    app.dependency_overrides[get_current_user] = lambda: User(
        id=actor_id, role="admin", session_version=0
    )
    try:
        with TestClient(app) as client:
            yield client, scan_context, actor_id
    finally:
        app.dependency_overrides.clear()
        with SessionLocal() as db, db.begin():
            # Dispose this Source's fixture Assets before their inventory/policy references.
            connection = db.connection()
            delete_test_assets(
                connection,
                list(
                    connection.scalars(
                        select(Asset.id).where(
                            Asset.source_system_id == scan_context.source_id
                        )
                    )
                ),
            )
            db.execute(
                delete(DiscoveredContainer).where(
                    DiscoveredContainer.source_system_id == scan_context.source_id
                )
            )
            db.execute(
                delete(ScanPolicy).where(
                    ScanPolicy.source_system_id == scan_context.source_id
                )
            )
            db.execute(
                delete(SourceSystemSyncSchedule).where(
                    SourceSystemSyncSchedule.source_system_id == scan_context.source_id
                )
            )
            db.execute(delete(User).where(User.id == actor_id))


def unity(context):
    # Anonymous local REST is the real connector's supported metadata-only configuration.
    with SessionLocal() as db, db.begin():
        db.get_one(SourceSystem, context.source_id).source_type = "unity_catalog"
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == context.source_id
            )
        )
        assert connection is not None
        connection.connector_type = "unity_catalog"
        connection.username = "metadata_reader"
        connection.encrypted_password = None
        connection.connection_options_json = {
            "protocol": "http",
            "authentication": "none",
        }


def test_setup_cancels_and_fences_running_work_but_preserves_assets(configured):
    client, context, _ = configured
    initial = context.run()
    run_id = context.enqueue()
    lease = _claim(run_id, SessionLocal)
    response = client.put(
        f"/source-systems/{context.source_id}/setup",
        json={
            "source": {"name": "Configured " + context.code, "data_domain_id": None},
            "schedule": {"is_enabled": False},
            "lineage": {"import_lineage": False},
        },
    )
    assert response.status_code == 200
    with SessionLocal() as db:
        run = db.get_one(SourceSystemSyncRun, run_id)
        assert run.status == "cancelled" and run.error_code == "setup_changed"
        assert run.lease_token is None and run.completed_at is not None
        assert (
            db.scalar(
                select(func.count(Asset.id)).where(
                    Asset.source_system_id == context.source_id
                )
            )
            == initial.assets_created
        )
        assert (
            db.get_one(SourceSystem, context.source_id).name
            == "Configured " + context.code
        )
    with SessionLocal() as db, db.begin(), pytest.raises(LeaseLost):
        fenced_run(db, lease)


def test_invalid_setup_rolls_back_job_cancellation_and_source_edits(configured):
    client, context, _ = configured
    run_id = context.enqueue()
    response = client.put(
        f"/source-systems/{context.source_id}/setup",
        json={
            "source": {"name": "Must roll back"},
            "connection": {
                "connector_type": "unity_catalog",
                "host": "localhost",
                "port": 8081,
                "connection_options_json": {
                    "protocol": "http",
                    "authentication": "none",
                },
            },
        },
    )
    assert response.status_code == 422
    with SessionLocal() as db:
        assert db.get_one(SourceSystemSyncRun, run_id).status == "queued"
        source = db.get_one(SourceSystem, context.source_id)
        assert source.name != "Must roll back" and source.execution_generation == 0


def test_unchanged_domain_does_not_block_an_ordinary_source_save(configured):
    client, context, _ = configured
    run_id = context.enqueue()
    response = client.patch(
        f"/source-systems/{context.source_id}", json={"data_domain_id": None}
    )
    assert response.status_code == 200
    with SessionLocal() as db:
        assert db.get_one(SourceSystemSyncRun, run_id).status == "queued"


@pytest.mark.parametrize("active", [False, True])
def test_catalog_request_follows_catalog_pages_only_and_never_creates_assets(
    configured, monkeypatch, active
):
    client, context, _ = configured
    unity(context)
    old_run = context.enqueue()
    lease = _claim(old_run, SessionLocal) if active else None
    if active:
        # The only configured scan worker is occupied; catalog HTTP requests must not wait for it.
        monkeypatch.setattr(
            "app.unity_catalog.catalog_discovery.job_settings",
            lambda: JobSettings(worker_processes=1, worker_autostart=False),
        )

    def reject_queue(*_args, **_kwargs):
        # Catalog browsing is immediate even when no worker can accept another job.
        pytest.fail("Catalog listing must not enqueue scan work")

    monkeypatch.setattr("app.source_systems.jobs.enqueue_source_sync", reject_queue)
    with SessionLocal() as db:
        generation = db.get_one(SourceSystem, context.source_id).execution_generation
    calls = []

    def page(_self, path, query, **_kwargs):
        # Fail the test if the implementation traverses schemas, tables, views or columns.
        assert path == "/api/2.1/unity-catalog/catalogs"
        calls.append(query)
        return (
            {"catalogs": [{"name": "catalog_b", "id": "b"}]}
            if query.get("page_token")
            else {
                "catalogs": [{"name": "catalog_a", "id": "a"}],
                "next_page_token": "second",
            }
        )

    monkeypatch.setattr(UnityCatalogRestClient, "_get", page)
    response = client.post(f"/source-systems/{context.source_id}/catalog-discovery")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "succeeded" and result["containers_discovered"] == 2
    assert result["assets_created"] == result["assets_discovered"] == 0
    assert len(calls) == 2 and calls[1]["page_token"] == "second"
    with SessionLocal() as db:
        assert db.get_one(SourceSystemSyncRun, old_run).status == (
            "running" if active else "queued"
        )
        assert (
            db.get_one(SourceSystem, context.source_id).execution_generation
            == generation
        )
        if lease is not None:
            # The scan retains execution authority even though a listing completed in parallel.
            assert fenced_run(db, lease).id == old_run
        rows = list(
            db.scalars(
                select(DiscoveredContainer).where(
                    DiscoveredContainer.source_system_id == context.source_id
                )
            )
        )
        assert {row.name for row in rows} == {"catalog_a", "catalog_b"}
        assert all(
            row.kind == "catalog" and not row.enumeration_complete for row in rows
        )
        assert not db.scalar(
            select(func.count(Asset.id)).where(
                Asset.source_system_id == context.source_id
            )
        )
    policy = client.post(
        f"/source-systems/{context.source_id}/scan-policies",
        json={"default_scan_action": "include"},
    ).json()
    listing = client.get(
        f"/source-systems/{context.source_id}/scan-policies/{policy['id']}/containers",
        params={"kind": "catalog"},
    ).json()
    # A legacy Include default cannot replace explicit catalog admission.
    assert listing["total"] == 2 and listing["summary"]["included"] == 0
    assert listing["summary"]["pending"] == 2
    assert all(row["catalog_only"] for row in listing["items"])


def test_failed_page_preserves_inventory_without_partial_import(
    configured, monkeypatch
):
    client, context, _ = configured
    unity(context)

    def page(_self, path, query, **_kwargs):
        # A later page failure must not announce a complete listing or persist only page one.
        if query.get("page_token"):
            raise ConnectorPermissionError()
        return {
            "catalogs": [{"name": "partial", "id": "partial"}],
            "next_page_token": "denied",
        }

    monkeypatch.setattr(UnityCatalogRestClient, "_get", page)
    response = client.post(f"/source-systems/{context.source_id}/catalog-discovery")
    assert (
        response.status_code == 502 and "private-provider-detail" not in response.text
    )
    with SessionLocal() as db:
        assert not db.scalar(
            select(func.count(DiscoveredContainer.id)).where(
                DiscoveredContainer.source_system_id == context.source_id
            )
        )


def test_setup_during_catalog_fetch_rejects_obsolete_results(configured, monkeypatch):
    client, context, actor_id = configured
    unity(context)

    def page(_self, _path, _query, **_kwargs):
        # Another request wins setup ownership while this request is reading the remote provider.
        with SessionLocal() as db:
            actor = db.get_one(User, actor_id)
            save_setup(
                context.source_id,
                SourceSetupSave.model_validate(
                    {"source": {"code": "changed_" + context.code}}
                ),
                db,
                actor,
            )
        return {"catalogs": [{"name": "old_configuration", "id": "old"}]}

    monkeypatch.setattr(UnityCatalogRestClient, "_get", page)
    response = client.post(f"/source-systems/{context.source_id}/catalog-discovery")
    assert response.status_code == 409
    with SessionLocal() as db:
        assert not db.scalar(
            select(func.count(DiscoveredContainer.id)).where(
                DiscoveredContainer.source_system_id == context.source_id
            )
        )


def test_unrelated_users_cannot_cancel_jobs_or_discover_names(configured, monkeypatch):
    client, context, actor_id = configured
    unity(context)
    run_id = context.enqueue()
    app.dependency_overrides[get_current_user] = lambda: User(id=actor_id, role="guest")
    response = client.put(
        f"/source-systems/{context.source_id}/setup",
        json={"source": {"name": "Unauthorized"}},
    )
    assert response.status_code == 403
    assert (
        client.post(
            f"/source-systems/{context.source_id}/catalog-discovery"
        ).status_code
        == 403
    )
    with SessionLocal() as db:
        assert db.get_one(SourceSystemSyncRun, run_id).status == "queued"


def test_catalog_listing_survives_scan_claim_and_preserves_scan_coverage(
    configured, monkeypatch
):
    # A scan can start during provider I/O without making a valid listing stale or losing its coverage.
    client, context, _ = configured
    unity(context)
    run_id = context.enqueue()
    leases = []

    def page(_self, _path, _query, **_kwargs):
        leases.append(_claim(run_id, SessionLocal))
        with SessionLocal() as db, db.begin():
            db.add(
                DiscoveredContainer(
                    source_system_id=context.source_id,
                    kind="catalog",
                    name="shared",
                    canonical_identity=qualified_name(context.code, "shared"),
                    qualified_name=qualified_name(context.code, "shared"),
                    first_seen_at=db.get_one(SourceSystemSyncRun, run_id).created_at,
                    last_seen_at=db.get_one(SourceSystemSyncRun, run_id).created_at,
                    discovery_run_id=run_id,
                    enumeration_complete=True,
                    diagnostics={"scan_evidence": "retained"},
                )
            )
        return {"catalogs": [{"name": "shared", "id": "shared"}]}

    monkeypatch.setattr(UnityCatalogRestClient, "_get", page)
    response = client.post(f"/source-systems/{context.source_id}/catalog-discovery")
    assert response.status_code == 200, response.text
    with SessionLocal() as db, db.begin():
        assert fenced_run(db, leases[0]).status == "running"
        row = db.scalar(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == context.source_id
            )
        )
        assert row is not None
        assert row.discovery_run_id == run_id
        assert row.enumeration_complete is True
        assert row.diagnostics == {"scan_evidence": "retained"}
