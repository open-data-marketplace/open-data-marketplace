"""Source Overview totals and visibility against isolated PostgreSQL metadata."""

from collections.abc import Iterator
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_quality.model import DataQualityCheck
from app.main import app
from app.source_systems import overview_service
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.users.model import User

NOW = datetime(2026, 11, 15, 12)


@pytest.fixture
def world(mysql_catalogue, monkeypatch) -> Iterator[tuple[Session, SourceSystem]]:
    # Every test owns a rollback-only source inside the fixture's migrated PostgreSQL schema.
    isolated, _ = mysql_catalogue
    with Session(isolated) as db:
        source = SourceSystem(
            code="overview_source", name="Overview source", source_type="mysql"
        )
        db.add(source)
        db.flush()
        monkeypatch.setattr(overview_service, "_utcnow", lambda: NOW)
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: User(id=1, role="guest")
        try:
            yield db, source
        finally:
            app.dependency_overrides.clear()
            db.rollback()


def add_scan(db, source, *, days=1, status="succeeded", added=2, job="sync"):
    # Terminal outcomes can retain committed additions even when their scan failed later.
    completed = NOW - timedelta(days=days)
    run = SourceSystemSyncRun(
        source_system_id=source.id,
        trigger_type="manual",
        status=status,
        job_kind=job,
        created_at=completed - timedelta(minutes=2),
        started_at=completed - timedelta(minutes=2),
        completed_at=None if status in {"running", "queued"} else completed,
        assets_created=added,
        mapping_snapshot={"private": "do-not-expose"},
        scope_json={"private": "do-not-expose"},
        error_message="do-not-expose",
    )
    db.add(run)
    db.flush()
    return run


def test_overview_totals_are_complete_but_chart_and_recent_rows_are_bounded(world):
    # More than one chart's worth of runs must not undercount KPIs or leak private snapshots.
    db, source = world
    for index in range(12):
        add_scan(db, source, days=index + 1)
    add_scan(db, source, days=13, status="partially_succeeded", added=5)
    add_scan(db, source, days=14, status="failed", added=3)
    add_scan(db, source, days=15, status="cancelled", added=1)
    add_scan(db, source, days=30, added=7)
    add_scan(db, source, days=31, added=999)
    add_scan(db, source, days=-1, added=999)
    add_scan(db, source, days=0, status="running", added=999)
    add_scan(db, source, days=0, job="discovery", added=999)
    other = SourceSystem(code="other_source", name="Other source", source_type="mysql")
    db.add(other)
    db.flush()
    add_scan(db, other, added=999)
    response = TestClient(app).get(f"/source-systems/{source.id}/overview")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["scans_total"] == 16
    assert body["scans_succeeded"] == 13
    assert body["scans_partial"] == 1
    assert body["assets_created"] == 40
    assert len(body["chart_scans"]) == 10
    assert len(body["recent_scans"]) == 3
    assert (
        body["chart_scans"][0]["completed_at"] < body["chart_scans"][-1]["completed_at"]
    )
    assert body["latest_completed_scan"]["status"] == "succeeded"
    assert body["last_successful_scan"]["status"] == "succeeded"
    assert "do-not-expose" not in response.text
    assert "mapping_snapshot" not in response.text
    assert "scope_json" not in response.text


def test_overview_empty_period_retains_all_time_latest_scan(world):
    # A quiet reporting period is not the absence of historical scan evidence.
    db, source = world
    old = add_scan(db, source, days=40)
    body = TestClient(app).get(f"/source-systems/{source.id}/overview?days=7").json()
    assert body["days"] == 7
    assert body["scans_total"] == body["assets_created"] == 0
    assert body["chart_scans"] == []
    assert body["latest_completed_scan"]["id"] == old.id
    assert body["last_successful_scan"]["id"] == old.id


def test_overview_empty_source_and_http_contract(world):
    # Ordinary signed-in readers can inspect safe summaries; invalid periods and unknown sources fail deliberately.
    _, source = world
    client = TestClient(app)
    response = client.get(f"/source-systems/{source.id}/overview")
    assert response.status_code == 200
    assert response.json()["latest_completed_scan"] is None
    assert response.json()["last_successful_scan"] is None
    for days in (0, 91, "bad"):
        assert (
            client.get(f"/source-systems/{source.id}/overview?days={days}").status_code
            == 422
        )
    assert client.get("/source-systems/2147483647/overview").status_code == 404
    app.dependency_overrides.pop(get_current_user)
    assert client.get(f"/source-systems/{source.id}/overview").status_code == 401


def test_quality_overview_uses_provider_instance_inventory_and_committed_quality_counters(
    world,
):
    db, source = world
    source.source_type = "soda"
    physical = SourceSystem(
        code="quality_physical", name="Physical", source_type="mysql"
    )
    db.add(physical)
    db.flush()
    asset_type = db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    table = Asset(
        source_system_id=physical.id, asset_type_id=asset_type.id, name="Table"
    )
    db.add(table)
    db.flush()
    db.add_all(
        [
            DataQualityCheck(
                asset_id=table.id,
                name="Included",
                provider="soda",
                external_instance=f"source-system:{source.id}",
            ),
            DataQualityCheck(
                asset_id=table.id,
                name="Other instance",
                provider="soda",
                external_instance="source-system:2147483647",
            ),
            DataQualityCheck(
                asset_id=table.id,
                name="Other provider",
                provider="custom",
                external_instance=f"source-system:{source.id}",
            ),
        ]
    )
    for index in range(12):
        run = add_scan(db, source, days=index + 1, job="quality", added=999)
        run.quality_metrics_json = {"checks_created": 2, "results_created": 3}
    failed = add_scan(db, source, days=13, status="failed", job="quality")
    failed.quality_metrics_json = {"checks_created": 1, "results_duplicate": 5}
    add_scan(db, source, days=40, job="quality")
    add_scan(db, source, job="sync", added=999)
    add_scan(db, source, job="quality", status="running", added=999)
    db.flush()
    response = TestClient(app).get(f"/source-systems/{source.id}/overview")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["quality_check_count"] == 1
    assert body["scans_total"] == 13 and body["scans_succeeded"] == 12
    assert body["quality_metrics_json"] == {
        "checks_created": 25,
        "results_created": 36,
        "results_duplicate": 5,
    }
    assert len(body["chart_scans"]) == 10
    assert all(
        row["quality_metrics_json"]["checks_created"] == 2
        for row in body["chart_scans"]
    )
    assert "do-not-expose" not in response.text


def test_quality_overview_does_not_fabricate_missing_measurements(world):
    db, source = world
    source.source_type = "soda"
    add_scan(db, source, job="quality", status="failed")
    measured = add_scan(db, source, days=2, job="quality")
    measured.quality_metrics_json = {"checks_seen": 5_000_000_000, "checks_created": 0}
    db.flush()
    response = TestClient(app).get(f"/source-systems/{source.id}/overview")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["quality_metrics_json"] == {
        "checks_seen": 5_000_000_000,
        "checks_created": 0,
    }
    assert body["recent_scans"][0]["quality_metrics_json"] is None
    assert body["recent_scans"][1]["quality_metrics_json"]["checks_created"] == 0
