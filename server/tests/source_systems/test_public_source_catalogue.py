"""Guests can read source metadata and scan outcomes without connector authority."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.unity_catalog.connector.mapping import VOLUME_MARKER, qualified_name
from app.users.model import User


@pytest.fixture
def public_sources(mysql_catalogue, monkeypatch):
    # Source membership, history and hierarchy live only in a fixture-owned PostgreSQL schema.
    engine, _ = mysql_catalogue
    with Session(engine) as db:
        # Public Unity metadata is admitted through an explicitly owned connection and canonical namespaces.
        owner = User(
            username="guest_source_owner", email="", password="fixture", role="admin"
        )
        db.add(owner)
        db.flush()
        domain = Domain(
            name="Guest catalogue",
            description="Governance scope for public source metadata.",
            functional_owner_id=owner.id,
        )
        db.add(domain)
        db.flush()
        source = SourceSystem(
            code="guest_source",
            name="Guest source",
            source_type="unity_catalog",
            data_domain_id=domain.id,
        )
        other = SourceSystem(
            code="other_source", name="Other source", source_type="mysql"
        )
        db.add_all([source, other])
        db.flush()
        types = dict(db.execute(select(AssetType.code, AssetType.id)).all())
        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        nodes = []
        for depth, kind in enumerate(["catalog", "schema", "table", "column"]):
            asset = Asset(
                name=f"Guest {kind}",
                asset_type_id=types[kind],
                source_system_id=source.id,
                external_qualified_name=qualified_name(
                    source.code, *["main", "schema", "table", "column"][: depth + 1]
                ),
            )
            db.add(asset)
            db.flush()
            nodes.append(asset)
        for parent, child in zip(nodes, nodes[1:], strict=False):
            db.add(
                AssetRelationship(
                    source_asset_id=parent.id,
                    target_asset_id=child.id,
                    relationship_type_id=contains,
                )
            )
        # Storage inventory counts each physical kind and stays within the requested source.
        volume = (
            qualified_name(source.code, "main", "schema") + f"/{VOLUME_MARKER}storage"
        )
        for kind, locators in (
            ("volume", [volume]),
            ("directory", [f"{volume}/folder-{index}" for index in range(2)]),
            ("file", [f"{volume}/folder-0/file-{index}" for index in range(3)]),
        ):
            db.add_all(
                Asset(
                    name=locator.rsplit("/", 1)[-1],
                    asset_type_id=types[kind],
                    source_system_id=source.id,
                    external_qualified_name=locator,
                )
                for locator in locators
            )
        db.add(
            Asset(
                name="Foreign file",
                asset_type_id=types["file"],
                source_system_id=other.id,
            )
        )
        foreign = Asset(
            name="Foreign schema",
            asset_type_id=types["schema"],
            source_system_id=other.id,
        )
        db.add(foreign)
        # Plant private nested evidence and newer operational-only runs beside a public outcome.
        now = datetime.now(UTC).replace(tzinfo=None)
        db.add_all(
            [
                SourceSystemConnection(
                    source_system_id=source.id,
                    connector_type="unity_catalog",
                    host="private-warehouse.example",
                    port=443,
                    username="fixture",
                    encrypted_password="PRIVATE_CONNECTOR_SECRET",
                    last_connection_test_status="succeeded",
                    last_connection_test_at=now,
                ),
                SourceSystemSyncSchedule(
                    source_system_id=source.id,
                    is_enabled=True,
                    interval_minutes=60,
                    next_run_at=now + timedelta(hours=1),
                ),
                SourceSystemSyncRun(
                    source_system_id=source.id,
                    trigger_type="scheduled",
                    status="failed",
                    created_at=now - timedelta(minutes=10),
                    started_at=now - timedelta(minutes=9),
                    completed_at=now - timedelta(minutes=8),
                    heartbeat_at=now - timedelta(minutes=8),
                    tables_discovered=7,
                    assets_created=2,
                    containers_excluded=4,
                    inventory_complete=False,
                    scope_json={"secret": "PRIVATE_CONNECTOR_SECRET"},
                    mapping_snapshot={"secret": "PRIVATE_CONNECTOR_SECRET"},
                    diagnostics_json=[{"message": "PRIVATE_CONNECTOR_SECRET"}],
                    error_message="PRIVATE_CONNECTOR_SECRET",
                    sql_warehouse_result={
                        "phases": [
                            {
                                "phase": "context",
                                "status": "succeeded",
                                "context": {
                                    "current_catalog": "PRIVATE_WAREHOUSE_CATALOG",
                                    "current_schema": "PRIVATE_WAREHOUSE_SCHEMA",
                                    "execution_identity_fingerprint": "PRIVATE_WAREHOUSE_IDENTITY",
                                },
                            }
                        ]
                    },
                    runtime_lineage_result={
                        "status": "success",
                        "window_start": "PRIVATE_LINEAGE_WINDOW",
                    },
                ),
                SourceSystemSyncRun(
                    source_system_id=source.id,
                    trigger_type="api",
                    job_kind="sql_enrichment",
                    status="succeeded",
                    created_at=now - timedelta(minutes=5),
                    completed_at=now - timedelta(minutes=4),
                ),
                SourceSystemSyncRun(
                    source_system_id=source.id,
                    trigger_type="scheduled",
                    status="queued",
                    created_at=now,
                ),
            ]
        )
        db.flush()
        monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
        previous = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = lambda: db
        try:
            yield TestClient(app), source, nodes, foreign
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)
            db.rollback()


@pytest.mark.parametrize("prefix", ["/public", "/api/public"])
def test_guest_source_list_detail_assets_and_history(public_sources, prefix):
    # Every allowed tab receives bounded metadata while saved scan snapshots remain undisclosed.
    client, source, nodes, foreign = public_sources
    response = client.get(f"{prefix}/source-systems?search=Guest&limit=1")
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["id"] == source.id
    assert "active_scan_policy_id" not in response.json()["items"][0]
    base = f"{prefix}/source-systems/{source.id}"
    for path in [
        "catalogue-detail",
        "overview",
        "relationship-count",
        "asset-containers",
        "assets?asset_type_codes=catalog",
        "sync-runs",
    ]:
        response = client.get(f"{base}/{path}")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        assert "PRIVATE_" not in response.text
    detail = client.get(f"{base}/catalogue-detail").json()
    assert detail["asset_counts"]["catalog"] == 1
    assert {
        kind: detail["asset_counts"][kind] for kind in ("volume", "directory", "file")
    } == {
        "volume": 1,
        "directory": 2,
        "file": 3,
    }
    assert detail["latest_sync_run"]["status"] == "failed"
    history = client.get(f"{base}/sync-runs?status=failed&limit=1").json()
    assert history["total"] == 1
    run = history["items"][0]
    assert set(run) == {
        "id",
        "status",
        "created_at",
        "started_at",
        "completed_at",
        "schemas_discovered",
        "tables_discovered",
        "columns_discovered",
        "collections_discovered",
        "fields_discovered",
        "assets_created",
        "assets_updated",
        "assets_marked_missing",
        "quality_metrics_json",
    }
    assert run == detail["latest_sync_run"]
    assert run["tables_discovered"] == 7
    assert detail["last_successful_sync_at"] is None
    assert {
        "active_sync_run",
        "active_scan_policy_id",
        "connection_configured",
        "credentials_configured",
        "connection_health",
        "last_connection_test_at",
        "next_scheduled_sync_at",
    }.isdisjoint(detail)
    assert client.get(f"{base}/sync-runs").json()["total"] == 1
    assert client.get(f"{base}/sync-runs?status=queued").json() == {
        "items": [],
        "total": 0,
    }
    assert [
        item["id"] for item in client.get(f"{base}/overview").json()["recent_scans"]
    ] == [run["id"]]
    page = client.get(
        f"{base}/assets?container_id={nodes[0].id}&asset_type_codes=table"
    ).json()
    assert page["total"] == 1
    assert page["items"][0]["id"] == nodes[2].id
    assert client.get(f"{base}/assets?container_id={foreign.id}").status_code == 404
    assert client.get(f"{prefix}/source-systems/filter-options").status_code == 200


def test_guest_source_reads_never_grant_configuration_or_operations(
    public_sources, monkeypatch
):
    # Public projections cannot expose connection settings, diagnostic streams or mutation routes.
    client, source, *_ = public_sources
    base = f"/api/public/source-systems/{source.id}"
    for path in [
        "connection",
        "schedule",
        "lineage-settings",
        "sync-runs/1/progress",
        "sync-runs/1/events",
    ]:
        assert client.get(f"{base}/{path}").status_code == 404
    assert client.post(f"/api/source-systems/{source.id}/sync").status_code == 401
    assert (
        client.patch(
            f"/api/source-systems/{source.id}", json={"name": "Changed"}
        ).status_code
        == 401
    )
    assert (
        client.get("/api/public/source-systems/999999/catalogue-detail").status_code
        == 404
    )
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    assert client.get(f"{base}/catalogue-detail").status_code == 401
    assert client.get("/api/public/source-systems").status_code == 401


def test_signed_in_guest_can_browse_schemas_without_scan_diagnostics(
    public_sources, monkeypatch
):
    # Private installations still give authenticated readers the stored hierarchy.
    client, source, nodes, foreign = public_sources
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "private")
    app.dependency_overrides[get_current_user] = lambda: User(id=987, role="guest")
    base = f"/api/source-systems/{source.id}"
    detail = client.get(base)
    assert detail.status_code == 200
    assert detail.json()["asset_counts"]["schema"] == 1
    assert "diagnostics_json" not in detail.json()["latest_sync_run"]
    assert detail.json()["latest_sync_run"]["status"] == "failed"
    assert "connection_health" not in detail.json()
    assert "PRIVATE_" not in detail.text
    schemas = client.get(
        f"{base}/assets",
        params={"asset_type_codes": "schema", "container_id": nodes[0].id},
    )
    assert schemas.status_code == 200
    assert [item["id"] for item in schemas.json()["items"]] == [nodes[1].id]
    assert client.get(f"{base}/assets?container_id={foreign.id}").status_code == 404


def test_operator_keeps_connection_schedule_and_execution_evidence(public_sources):
    # This evidence remains available through the scoped operator endpoints for troubleshooting.
    client, source, *_ = public_sources
    app.dependency_overrides[get_current_user] = lambda: User(id=987, role="admin")
    base = f"/api/source-systems/{source.id}"
    detail = client.get(base).json()
    assert detail["credentials_configured"]
    assert detail["connection_health"] == "succeeded"
    assert detail["active_sync_run"]["status"] == "queued"
    assert detail["next_scheduled_sync_at"] is not None
    history = client.get(f"{base}/sync-runs").json()
    assert history["total"] == 3
    finished = next(item for item in history["items"] if item["status"] == "failed")
    assert finished["trigger_type"] == "scheduled"
    assert finished["heartbeat_at"] is not None
    assert (
        finished["sql_warehouse_result"]["phases"][0]["context"]["current_catalog"]
        == "PRIVATE_WAREHOUSE_CATALOG"
    )
    assert (
        finished["runtime_lineage_result"]["window_start"] == "PRIVATE_LINEAGE_WINDOW"
    )
