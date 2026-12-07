"""Independent worker writes, API replay, transaction rollback and migration preservation."""

import multiprocessing
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.connectors import ConnectorRegistry
from app.connectors.models import DiscoveryBatch, ScanWorkProgress
from app.connectors.mysql.mapping import MySQLSyncPolicy
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress import catalog_progress, read_progress, record_activity
from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.sync.staging_model import StagedCatalogWork, StagedPopulation
from app.unity_catalog.sync.staging_store import digest, population
from app.users.model import User
from tests.source_systems.test_scan_execution_process_mysql import child_factory
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_sync_orchestration_mysql import Context, FakeConnector
from tests.source_systems.test_sync_orchestration_mysql import context as context
from tests.source_systems.test_unity_identity_validation import input_state

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL _test database",
)


def progress_worker(url, run_id, code, committed, resume):
    # A spawned process exercises the production pipeline without contacting a real source.
    child_engine, factory = child_factory(url)
    ctx = Context(0, code)

    def discovery(_scope):
        # The synchronization signal is reached only after the first yielded batch commits.
        yield DiscoveryBatch(
            assets=(ctx.item("database", "controlled"),),
            work=ScanWorkProgress(unit="tables", total=1, completed=0),
            is_complete=False,
        )
        committed.set()
        if not resume.wait(20):
            raise RuntimeError("bounded test synchronization timeout")
        yield DiscoveryBatch(
            assets=(ctx.item("table", "controlled", "orders"),), is_complete=False
        )
        yield DiscoveryBatch(is_complete=True)

    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        lambda **_kwargs: FakeConnector(discovery),
        sync_policy_factory=MySQLSyncPolicy,
    )
    try:
        run_source_system_sync(run_id, registry=registry, session_factory=factory)
    finally:
        child_engine.dispose()


def test_separate_worker_progress_is_observable_and_replayed_through_api(context):
    # No role on a real user changes; a fixture-owned administrator observes this source only in _test.
    name = "progress_admin_" + uuid4().hex[:10]
    with SessionLocal() as db, db.begin():
        actor = User(
            username=name,
            password="!controlled-progress-test-no-login",
            firstname="Progress",
            lastname="Fixture",
            email=name + "@example.test",
            role="admin",
            is_disabled=False,
        )
        db.add(actor)
        db.flush()
        actor_id = actor.id
    run_id = context.enqueue()
    mp = multiprocessing.get_context("spawn")
    committed, resume = mp.Event(), mp.Event()
    worker = mp.Process(
        target=progress_worker,
        args=(
            engine.url.render_as_string(hide_password=False),
            run_id,
            context.code,
            committed,
            resume,
        ),
    )
    app.dependency_overrides[get_current_user] = lambda: User(
        id=actor_id, role="admin", session_version=0
    )
    worker.start()
    try:
        assert committed.wait(20), "worker did not commit its controlled batch"
        with TestClient(app) as client:
            path = f"/source-systems/{context.source_id}/sync-runs/{run_id}"
            snapshot = client.get(path + "/progress")
            assert snapshot.status_code == 200
            body = snapshot.json()
            assert body["status"] == "running"
            assert body["assets_discovered"] == body["assets_created"] == 1
            assert body["assets_updated"] == 0
            assert body["work"] == {"unit": "tables", "total": 1, "completed": 0}
            assert any(
                "Saved batch: 1 created, 0 updated" in item["message"]
                for item in body["activities"]
            )
            assert "lease_token" not in body and "scope_json" not in body
            with ThreadPoolExecutor(max_workers=1) as pool:
                # The actual SSE route streams committed state while a separate worker resumes.
                stream = pool.submit(client.get, path + "/events")
                resume.set()
                result = stream.result(timeout=20)
            assert result.status_code == 200
            assert result.headers["content-type"].startswith("text/event-stream")
            assert '"status":"succeeded"' in result.text
            assert '"assets_created":2' in result.text
            assert '"work":{"unit":"tables","total":1,"completed":1}' in result.text
            assert "synthetic-test-password" not in result.text
            replay = client.get(path + "/events")
            assert replay.status_code == 200
            assert replay.text.count("event: progress") == 1
            assert (
                client.get(
                    f"/source-systems/{context.source_id + 1000000}/sync-runs/{run_id}/progress"
                ).status_code
                == 404
            )
            # The same resource is denied through both read and live paths to an unrelated team member.
            app.dependency_overrides[get_current_user] = lambda: User(
                id=actor_id + 1000000, role="guest"
            )
            assert client.get(path + "/progress").status_code == 403
            assert client.get(path + "/events").status_code == 403
            assert (
                client.post(f"/source-systems/{context.source_id}/sync").status_code
                == 403
            )
        worker.join(timeout=10)
        assert worker.exitcode == 0
    finally:
        resume.set()
        worker.join(timeout=5)
        if worker.is_alive():
            worker.terminate()
            worker.join(timeout=5)
        app.dependency_overrides.clear()
        with SessionLocal() as db, db.begin():
            db.execute(delete(User).where(User.id == actor_id))


def test_progress_rolls_back_with_its_unit_and_unchanged_scan_stays_unchanged(context):
    # Committed-change messages must never survive a rolled-back metadata transaction.
    run_id = context.enqueue()
    with SessionLocal() as db:
        run = db.get_one(SourceSystemSyncRun, run_id)
        record_activity(run, "saving", "Saved batch: 1 created.")
        run.assets_created = 1
        db.flush()
        db.rollback()
    with SessionLocal() as db:
        run = db.get_one(SourceSystemSyncRun, run_id)
        assert run.assets_created == 0 and run.progress_json is None
    initial = context.run(run_id=run_id)
    repeated = context.run()
    assert initial.assets_created == 3
    assert repeated.assets_created == repeated.assets_updated == 0
    assert repeated.assets_discovered == repeated.assets_unchanged == 3
    with SessionLocal() as db:
        actor = User(id=1, role="admin")
        state = read_progress(context.source_id, repeated.id, db, actor)
        assert state.status == "succeeded"
        assert any(
            "0 created, 0 updated, 1 unchanged" in item.message
            for item in state.activities
        )


@pytest.mark.parametrize("change", ["permission", "session"])
def test_live_stream_rechecks_revocation_without_changing_the_job(
    context, monkeypatch, change
):
    # Only this fixture's synthetic actor loses access; the queued job must remain untouched.
    from app.source_systems import progress

    name = "progress_revoke_" + uuid4().hex[:10]
    with SessionLocal() as db, db.begin():
        actor = User(
            username=name,
            firstname="Progress",
            lastname="Fixture",
            email=name + "@example.test",
            password="!controlled-test-no-login",
            role="admin",
        )
        db.add(actor)
        db.flush()
        actor_id = actor.id
    run_id = context.enqueue()
    original = progress.read_progress
    changed = False

    def snapshot(*args, **kwargs):
        # Revoke immediately after initial authorization, before the next independent observation.
        nonlocal changed
        result = original(*args, **kwargs)
        if not changed:
            changed = True
            with SessionLocal() as session, session.begin():
                current = session.get_one(User, actor_id)
                if change == "permission":
                    current.role = "guest"
                else:
                    current.session_version += 1
        return result

    monkeypatch.setattr(progress, "read_progress", snapshot)
    app.dependency_overrides[get_current_user] = lambda: User(
        id=actor_id, role="admin", session_version=0
    )
    try:
        with TestClient(app) as client:
            response = client.get(
                f"/source-systems/{context.source_id}/sync-runs/{run_id}/events"
            )
        assert response.status_code == 200
        assert "event: access_lost" in response.text
        assert response.text.count("event: progress") == 1
        with SessionLocal() as db:
            retained = db.get_one(SourceSystemSyncRun, run_id)
            assert retained.status == "queued" and retained.assets_created == 0
    finally:
        app.dependency_overrides.clear()
        with SessionLocal() as db, db.begin():
            db.execute(delete(User).where(User.id == actor_id))


def test_catalog_progress_weights_pinned_schema_lists_independently(world):
    # Only committed, eligible schema listings earn a fraction of each catalog's share.
    db = world[0]
    state = input_state(world, [])
    state.dispatch = {"enabled": True}
    for catalog, work_status, listing_status, schema_statuses in [
        ("finished", "complete", "complete", ("complete",)),
        ("finance", "running", "complete", ("complete", "pending", "excluded")),
        ("risk", "queued", "complete", ("complete", "failed", "pending", "pending")),
        ("unlisted", "running", "pending", ("complete",)),
        ("empty", "running", "complete", ("excluded",)),
    ]:
        db.add(
            StagedCatalogWork(
                run_id=state.run_id,
                source_id=state.source_id,
                epoch=state.epoch,
                catalog_key=digest(catalog),
                catalog=catalog,
                status=work_status,
                attempt=1,
            )
        )
        for operation, schema, status in [
            ("schemas", None, listing_status),
            *(
                ("tables", str(index), status)
                for index, status in enumerate(schema_statuses)
            ),
        ]:
            db.add(
                StagedPopulation(
                    run_id=state.run_id,
                    epoch=state.epoch,
                    **population(operation, catalog, schema, None, [], status),
                )
            )
    db.flush()

    progress = catalog_progress(db, state.run_id)
    assert progress is not None and progress.catalogs_pinned
    assert (progress.total, progress.complete, progress.attempts) == (5, 1, 5)
    assert progress.partial_catalogs == 0.75
