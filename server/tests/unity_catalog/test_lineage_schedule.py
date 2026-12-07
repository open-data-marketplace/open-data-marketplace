"""Independent lineage timing uses real Source authorization and the existing durable queue."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.assets.service import _utcnow
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import (
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.unity_catalog.lineage import schedule_service
from app.unity_catalog.lineage.model import LineageSchedule
from app.unity_catalog.lineage.schemas import LineageScheduleWrite
from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def test_schedule_defaults_save_and_disable_are_independent(world):
    # Editing lineage timing must neither queue extraction nor change metadata scan timing.
    configure(world, namespace_exclusions=False)
    db, _, actor, source, _ = world
    metadata = SourceSystemSyncSchedule(
        source_system_id=source.id,
        is_enabled=True,
        interval_minutes=120,
        next_run_at=_utcnow() + timedelta(hours=2),
    )
    db.add(metadata)
    db.commit()
    initial = schedule_service.read_schedule(db, actor, source.id)
    assert initial.is_enabled is False and initial.interval_minutes == 60
    assert db.get(LineageSchedule, source.id) is None
    saved = schedule_service.write_schedule(
        db, actor, source.id, LineageScheduleWrite(is_enabled=True, interval_minutes=15)
    )
    assert (
        saved.is_enabled
        and saved.interval_minutes == 15
        and saved.next_run_at is not None
    )
    assert saved.created_at is not None and saved.updated_at is not None
    assert metadata.is_enabled and metadata.interval_minutes == 120
    assert (
        db.scalar(
            select(func.count())
            .select_from(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.source_system_id == source.id)
        )
        == 0
    )
    same = schedule_service.write_schedule(
        db, actor, source.id, LineageScheduleWrite(is_enabled=True, interval_minutes=15)
    )
    assert same.next_run_at == saved.next_run_at
    source.import_lineage = False
    db.commit()
    with pytest.raises(HTTPException) as failed:
        schedule_service.write_schedule(
            db,
            actor,
            source.id,
            LineageScheduleWrite(is_enabled=True, interval_minutes=30),
        )
    assert failed.value.status_code == 422
    db.rollback()
    disabled = schedule_service.write_schedule(
        db,
        actor,
        source.id,
        LineageScheduleWrite(is_enabled=False, interval_minutes=15),
    )
    assert disabled.is_enabled is False and disabled.next_run_at is None
    assert metadata.is_enabled and metadata.interval_minutes == 120


def test_due_schedule_atomic_once_even_with_metadata_work(world, monkeypatch):
    # Concurrent ticks serialize on the Source and accept one occurrence without replacing a queued metadata job.
    configure(world, namespace_exclusions=False)
    db, factory, actor, source, _ = world
    saved = schedule_service.write_schedule(
        db, actor, source.id, LineageScheduleWrite(is_enabled=True, interval_minutes=1)
    )
    due = saved.next_run_at
    assert due is not None
    monkeypatch.setattr(schedule_service, "SessionLocal", factory)
    assert schedule_service.schedule_due_lineage(now=due - timedelta(seconds=1)) == 0
    with ThreadPoolExecutor(max_workers=2) as executor:
        counts = list(
            executor.map(
                lambda _: schedule_service.schedule_due_lineage(now=due), range(2)
            )
        )
    assert sum(counts) == 1
    assert schedule_service.schedule_due_lineage(now=due) == 0
    db.expire_all()
    jobs = list(
        db.scalars(
            select(SourceSystemSyncRun).where(
                SourceSystemSyncRun.source_system_id == source.id
            )
        )
    )
    assert (
        len(jobs) == 1
        and jobs[0].job_kind == "lineage"
        and jobs[0].trigger_type == "scheduled"
    )
    state = db.get_one(LineageSchedule, source.id)
    assert state.last_enqueued_at == due and state.next_run_at == due + timedelta(
        minutes=1
    )

    # This fixture retains earlier Sources; finish this schedule before another test advances the clock.
    schedule_service.write_schedule(
        db, actor, source.id, LineageScheduleWrite(is_enabled=False, interval_minutes=1)
    )


def test_unavailable_lineage_does_not_queue_or_backfill_occurrences(world, monkeypatch):
    # Losing a configured provider capability skips that occurrence while retained metadata remains untouched.
    configure(world, namespace_exclusions=False)
    db, factory, actor, source, _ = world
    saved = schedule_service.write_schedule(
        db, actor, source.id, LineageScheduleWrite(is_enabled=True, interval_minutes=10)
    )
    source.import_lineage = False
    db.commit()
    due = saved.next_run_at
    assert due is not None
    monkeypatch.setattr(schedule_service, "SessionLocal", factory)
    assert schedule_service.schedule_due_lineage(now=due) == 0
    db.expire_all()
    assert db.get_one(LineageSchedule, source.id).next_run_at == due + timedelta(
        minutes=10
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.source_system_id == source.id)
        )
        == 0
    )


def test_lineage_api_permissions_validation_and_acceptance(world, monkeypatch):
    # HTTP authorization and interval validation protect both schedule changes and manual extraction.
    configure(world, namespace_exclusions=False)
    db, _, actor, source, _ = world
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    prefix = f"/api/source-systems/{source.id}/lineage"
    headers = {"X-Marketplace-CSRF": "1"}
    try:
        client = TestClient(app)
        response = client.get(prefix + "/schedule")
        assert response.status_code == 200 and response.json()["is_enabled"] is False
        for interval in (0, 10081):
            response = client.put(
                prefix + "/schedule",
                json={"is_enabled": True, "interval_minutes": interval},
                headers=headers,
            )
            assert response.status_code == 422
        response = client.put(
            prefix + "/schedule",
            json={"is_enabled": True, "interval_minutes": 60},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        response = client.post(prefix + "/extract", headers=headers)
        assert response.status_code == 202, response.text
        assert response.json()["job_kind"] == "lineage"
        actor.role = "guest"
        db.commit()
        assert client.get(prefix + "/schedule").status_code == 403
        assert (
            client.put(
                prefix + "/schedule",
                json={"is_enabled": False, "interval_minutes": 60},
                headers=headers,
            ).status_code
            == 403
        )
        assert client.post(prefix + "/extract", headers=headers).status_code == 403
        assert client.post(prefix + "/test", headers=headers).status_code == 403
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def test_rest_lineage_test_discloses_unverified_dependency_visibility(
    world, monkeypatch
):
    # Successful catalog transport access must not be presented as proof of declared dependencies.
    from app.connectors.models import ConnectionTestResult
    from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector

    configure(world, namespace_exclusions=False)
    db, _, actor, source, _ = world
    monkeypatch.setattr(
        UnityCatalogMetadataConnector,
        "test_connection",
        lambda _: ConnectionTestResult(
            success=True, catalogs_visible=True, checked_at=_utcnow()
        ),
    )
    response = schedule_service.test_lineage(db, actor, source.id)
    assert response.success and response.rows == 0
    assert "has not been verified" in response.message
    assert "Run lineage extraction" in response.action


def test_scheduler_tick_always_runs_metadata_and_lineage(monkeypatch):
    # A truthy metadata result must not short-circuit independent lineage scheduling.
    from app.core.config import JobSettings
    from scripts import sync_scheduler

    calls = []
    monkeypatch.setattr(sync_scheduler, "fail_stale_syncs", lambda settings: 0)
    monkeypatch.setattr(
        sync_scheduler, "schedule_due_syncs", lambda: calls.append("metadata") or 1
    )
    monkeypatch.setattr(
        sync_scheduler, "schedule_due_lineage", lambda: calls.append("lineage") or 1
    )
    assert sync_scheduler.tick(JobSettings(), lambda: False)
    assert calls == ["metadata", "lineage"]
