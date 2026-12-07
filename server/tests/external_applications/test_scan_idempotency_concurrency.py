"""Real PostgreSQL lock interleavings for application keys crossing Source boundaries."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from threading import Event, current_thread
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.audit.scan_activity import scan_session
from app.core.config import JobSettings
from app.core.database.session import get_db
from app.external_applications import scan_service as scans
from app.external_applications.scan_model import ApplicationCatalogScanRequest
from app.external_applications.scan_router import router
from app.source_systems.execution_lease import fenced_run
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.sync_service import _claim
from tests.external_applications.test_application_catalog_scans_mysql import (
    scan_world as scan_world,
)
from tests.external_applications.test_application_catalog_scans_mysql import selection
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def capture_wait(factory, request_pid: int, worker_pid: int) -> dict:
    # Observe only process/lock identities; SQL parameters, credentials and source payloads stay private.
    with factory() as db:
        return {
            "activity": [
                dict(row)
                for row in db.execute(
                    text(
                        "SELECT pid,state,wait_event_type,wait_event,pg_blocking_pids(pid) AS blockers FROM pg_stat_activity WHERE pid IN (:request,:worker) ORDER BY pid"
                    ),
                    {"request": request_pid, "worker": worker_pid},
                ).mappings()
            ],
            "locks": [
                dict(row)
                for row in db.execute(
                    text(
                        "SELECT l.pid,l.locktype,c.relname,l.mode,l.granted,l.transactionid::text FROM pg_locks l LEFT JOIN pg_class c ON c.oid=l.relation WHERE l.pid IN (:request,:worker) ORDER BY l.pid,l.locktype,c.relname,l.mode"
                    ),
                    {"request": request_pid, "worker": worker_pid},
                ).mappings()
            ],
        }


@pytest.mark.parametrize(
    "intent", ["different_source", "same_request", "aliased_different_source"]
)
def test_conflicting_source_key_cannot_deadlock_worker_authority(
    scan_world, monkeypatch, intent
):
    # A worker owns the original receipt before authorization; a conflicting retry must wait on that Source first.
    fixture, _, _, _, secret, actor = scan_world
    db, factory, _, source, _ = fixture
    data = selection(scan_world)
    key = "conflicting-" + uuid4().hex
    job = scans.submit(db, actor, data, key)[0]
    if intent == "aliased_different_source":
        # Alias keys must resolve their canonical receipt before acquiring any write lock.
        key = "alias-" + uuid4().hex
        assert scans.submit(db, actor, data, key)[0].id == job.id
    receipt = db.scalars(
        select(ApplicationCatalogScanRequest).where(
            ApplicationCatalogScanRequest.public_id == str(job.id)
        )
    ).one()
    run_id = receipt.run_id
    assert run_id is not None
    other = SourceSystem(
        code=uuid4().hex,
        name="Different requested Source " + uuid4().hex,
        source_type="unity_catalog",
    )
    db.add(other)
    db.commit()
    changed = (
        data
        if intent == "same_request"
        else data.model_copy(update={"source_system_id": other.id})
    )
    db.rollback()
    lease = _claim(run_id, factory, JobSettings(unity_discovery_mode="staged"))
    ready, release = Event(), Event()
    pids: Queue[tuple[str, int]] = Queue()
    original = scans.current_application

    def authorize(*args, **kwargs):
        # Pause the real execution fence after its receipt lock and before its application lock.
        if current_thread().name.startswith("receipt-worker") and not ready.is_set():
            ready.set()
            assert release.wait(10), "Controlled worker authorization was not released"
        return original(*args, **kwargs)

    monkeypatch.setattr(scans, "current_application", authorize)

    def worker():
        # All mutation and before-commit authority checks use the ordinary scanner Session.
        with scan_session(factory) as session, session.begin():
            pids.put(("worker", session.scalar(text("SELECT pg_backend_pid()"))))
            run = fenced_run(session, lease)
            run.assets_discovered += 1

    api = FastAPI()
    api.include_router(router)

    def database():
        # Each HTTP request has its own transaction and genuine bearer authentication.
        with factory() as session:
            pids.put(("request", session.scalar(text("SELECT pg_backend_pid()"))))
            yield session

    api.dependency_overrides[get_db] = database
    evidence = {}
    with (
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="receipt-worker") as wp,
        ThreadPoolExecutor(max_workers=1) as rp,
        TestClient(api, raise_server_exceptions=False) as client,
    ):
        wf = wp.submit(worker)
        try:
            assert ready.wait(10), "Worker did not reach its real authorization fence"
            rf = rp.submit(
                client.post,
                "/application/catalog-scan-jobs",
                json=changed.model_dump(mode="json"),
                headers={"Authorization": "Bearer " + secret, "Idempotency-Key": key},
            )
            workers = dict(pids.get(timeout=5) for _ in range(2))
            deadline = monotonic() + 3
            while monotonic() < deadline:
                evidence = capture_wait(factory, workers["request"], workers["worker"])
                if any(
                    row["pid"] == workers["request"] and row["blockers"]
                    for row in evidence["activity"]
                ):
                    break
                sleep(0.01)
            assert evidence and any(row["blockers"] for row in evidence["activity"])
        finally:
            release.set()
        errors = []
        try:
            wf.result(timeout=10)
        except Exception as error:
            errors.append(
                {
                    "type": type(error).__name__,
                    "sqlstate": getattr(getattr(error, "orig", None), "sqlstate", None),
                }
            )
        response = rf.result(timeout=10)
        evidence["worker_errors"] = errors
        evidence["response_status"] = response.status_code
        destination = os.getenv("SCAN_IDEMPOTENCY_LOCK_EVIDENCE")
        if destination:
            path = Path(destination).resolve()
            assert Path(__file__).resolve().parents[3] / "test-results" in path.parents
            if intent != "different_source":
                path = path.with_stem(path.stem + "-" + intent)
            path.write_text(json.dumps(evidence, indent=2, default=str))
        assert not errors, errors
        if intent == "same_request":
            assert response.status_code == 202 and response.json()["id"] == str(job.id)
        else:
            assert response.status_code == 409, response.text
            assert response.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
    with factory() as session:
        assert session.get_one(SourceSystemSyncRun, run_id).assets_discovered == 1
        assert (
            len(
                list(
                    session.scalars(
                        select(ApplicationCatalogScanRequest).where(
                            ApplicationCatalogScanRequest.application_id
                            == actor.application_id
                        )
                    )
                )
            )
            == 1
        )


@pytest.mark.parametrize("revoke", [False, True])
def test_first_key_creation_race_retargets_after_releasing_all_locks(
    scan_world, monkeypatch, revoke
):
    # A previously invisible winner binds the key to Source A while the losing Source B request waits.
    from sqlalchemy import event

    from app.external_agents.model import ExternalAgentToken
    from app.external_applications.service import current_application

    fixture, _, _, _, secret, actor = scan_world
    db, factory, _, source, _ = fixture
    data = selection(scan_world)
    key = "new-key-race-" + uuid4().hex
    other = SourceSystem(
        code=uuid4().hex,
        name="Racing requested Source " + uuid4().hex,
        source_type="unity_catalog",
    )
    db.add(other)
    db.commit()
    source_id, other_id = source.id, other.id
    changed = data.model_copy(update={"source_system_id": other_id})
    db.rollback()
    winner_ready, release_winner = Event(), Event()
    retargeted, continue_request = Event(), Event()
    original = scans.projection
    backend: Queue[int] = Queue()
    source_locks = []

    def project(*args, **kwargs):
        # The real first receipt is flushed but invisible until its ordinary service commit.
        result = original(*args, **kwargs)
        if current_thread().name.startswith("key-winner"):
            winner_ready.set()
            assert release_winner.wait(10)
        return result

    monkeypatch.setattr(scans, "projection", project)

    def winner():
        # The winner owns Source A and the application in the usual submission order.
        with factory() as session:
            return scans.submit(session, actor, data, key)[0]

    api = FastAPI()
    api.include_router(router)

    def database():
        # Observe the losing Session across rollback/connection replacement, without caching its authority.
        with factory() as session:
            backend.put(session.scalar(text("SELECT pg_backend_pid()")))

            @event.listens_for(session, "after_rollback")
            def rollback(_session):
                # The coordinator may retarget only after releasing the application and wrong Source locks.
                if not retargeted.is_set():
                    retargeted.set()
                    assert continue_request.wait(10)

            @event.listens_for(session, "do_orm_execute")
            def read(state):
                # Capture only primary-key Source lock identities, never arbitrary SQL or credential parameters.
                if (
                    state.bind_mapper is not None
                    and state.bind_mapper.class_ is SourceSystem
                    and state.statement._for_update_arg is not None
                    and isinstance(state.parameters, dict)
                    and "pk_1" in state.parameters
                ):
                    source_locks.append(state.parameters["pk_1"])

            yield session

    api.dependency_overrides[get_db] = database
    with (
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="key-winner") as wp,
        ThreadPoolExecutor(max_workers=1) as rp,
        TestClient(api, raise_server_exceptions=False) as client,
    ):
        wf = wp.submit(winner)
        try:
            assert winner_ready.wait(10)
            rf = rp.submit(
                client.post,
                "/application/catalog-scan-jobs",
                json=changed.model_dump(mode="json"),
                headers={"Authorization": "Bearer " + secret, "Idempotency-Key": key},
            )
            request_pid = backend.get(timeout=5)
            deadline = monotonic() + 3
            while monotonic() < deadline:
                with factory() as observer:
                    waiting = observer.scalar(
                        text("SELECT cardinality(pg_blocking_pids(:pid))"),
                        {"pid": request_pid},
                    )
                if waiting:
                    break
                sleep(0.01)
            assert waiting
            release_winner.set()
            winning_job = wf.result(timeout=10)
            assert retargeted.wait(10)
            # A legitimate Source-first writer must acquire application authority while the loser retargets.
            with factory() as authority, authority.begin():
                authority.scalar(
                    select(SourceSystem.id)
                    .where(SourceSystem.id == source_id)
                    .with_for_update()
                )
                current_application(
                    authority,
                    actor.application_id,
                    actor.credential_id,
                    actor.domain_id,
                    {"catalog_scan_submit"},
                    lock=True,
                )
                if revoke:
                    # Revocation after authentication must still veto the retried transaction's live authority check.
                    from datetime import UTC, datetime

                    authority.get_one(
                        ExternalAgentToken, actor.credential_id
                    ).revoked_at = datetime.now(UTC).replace(tzinfo=None)
            continue_request.set()
            response = rf.result(timeout=10)
            assert response.status_code == (401 if revoke else 409), response.text
            if not revoke:
                assert response.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
            assert source_locks[:2] == [other_id, source_id], source_locks
        finally:
            release_winner.set()
            continue_request.set()
    with factory() as session:
        receipts = list(
            session.scalars(
                select(ApplicationCatalogScanRequest).where(
                    ApplicationCatalogScanRequest.application_id == actor.application_id
                )
            )
        )
        assert len(receipts) == 1 and receipts[0].public_id == str(winning_job.id)
