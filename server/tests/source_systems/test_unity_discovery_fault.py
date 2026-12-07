"""Deterministic owned-lease crash capture uses real PostgreSQL and real isolated processes."""

import json
import signal
import subprocess
import sys
from contextlib import contextmanager
from uuid import uuid4

from sqlalchemy import text

from app.unity_catalog.sync.staging_model import StagedCatalogWork
from scripts.unity_discovery_fault import crash_owned_workers
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_identity_validation import input_state


@contextmanager
def sleeping_workers():
    # These owned stand-ins exercise OS signals only; actual scanner takeover is tested in process regressions and live E2E.
    children = [
        subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        for _ in range(3)
    ]
    try:
        yield children
    finally:
        for child in children:
            if child.poll() is None:
                child.send_signal(signal.SIGCONT)
                child.terminate()
            child.wait(timeout=5)


def owned_lease(world):
    # Seed one committed live lease in this random private schema; never change public scanner ownership.
    db = world[0]
    schema = db.scalar(text("SELECT current_schema()"))
    assert schema.startswith("marketplace_fixture_")
    state = input_state(world, [])
    now = db.scalar(text("SELECT timezone('UTC',clock_timestamp())"))
    from datetime import timedelta

    item = StagedCatalogWork(
        run_id=state.run_id,
        source_id=state.source_id,
        epoch=1,
        catalog_key=uuid4().hex,
        catalog="owned_fault",
        status="running",
        attempt=1,
        token=str(uuid4()),
        heartbeat_at=now,
        lease_expires_at=now + timedelta(seconds=60),
    )
    db.add(item)
    db.commit()
    engine = db.get_bind().engine
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT current_schema()")) == schema
    return db, state, item, engine


def finish_fixture(db, state):
    # Terminal cleanup belongs only to the synthetic test run; this is not an ingestion success assertion.
    db.connection().execute(
        text("UPDATE source_system_sync_run SET status='cancelled' WHERE id=:run"),
        {"run": state.run_id},
    )
    db.commit()


def test_kill_captures_locked_committed_lease_without_repair(world, tmp_path):
    # A normal quantum cannot release the captured row between its snapshot and the kill signal.
    db, state, item, engine = owned_lease(world)
    query = text(
        "SELECT status,attempt,token,heartbeat_at,lease_expires_at,updated_at FROM source_staged_catalog_work WHERE id=:id"
    )
    before = dict(db.execute(query, {"id": item.id}).mappings().one())
    db.rollback()
    with sleeping_workers() as children:
        proof = crash_owned_workers(
            engine, state.run_id, 1, [p.pid for p in children], tmp_path / "crash.json"
        )
        assert proof is not None
        killed = proof["killed_pids"]
        assert isinstance(killed, list)
        assert sorted(killed) == sorted(p.pid for p in children)
        assert all(p.wait(timeout=5) == -signal.SIGKILL for p in children)
    after = dict(db.execute(query, {"id": item.id}).mappings().one())
    db.rollback()
    assert before == after
    saved = json.loads((tmp_path / "crash.json").read_text())
    assert (
        saved["active"][0]["id"] == item.id and saved["preparation_signal"] == "SIGSTOP"
    )
    finish_fixture(db, state)


def test_busy_lease_resumes_workers_instead_of_forcing_capture(world, tmp_path):
    # An in-flight page keeps its lock; the controller must resume and retry without killing or changing the row.
    db, state, item, engine = owned_lease(world)
    with engine.begin() as locked:
        locked.execute(
            text("SELECT id FROM source_staged_catalog_work WHERE id=:id FOR UPDATE"),
            {"id": item.id},
        )
        with sleeping_workers() as children:
            result = crash_owned_workers(
                engine,
                state.run_id,
                1,
                [p.pid for p in children],
                tmp_path / "absent.json",
            )
            assert result is None and not (tmp_path / "absent.json").exists()
            assert all(p.poll() is None for p in children)
            states = subprocess.check_output(
                ["ps", "-o", "stat=", "-p", ",".join(str(p.pid) for p in children)],
                text=True,
            ).split()
            assert not any(s.startswith("T") for s in states)
    assert db.get_one(StagedCatalogWork, item.id).attempt == 1
    finish_fixture(db, state)


def test_other_active_scan_is_preserved_without_kill(world, tmp_path):
    # A second source workflow blocks fault injection; owned stand-ins remain alive and no capture is invented.
    db, state, item, engine = owned_lease(world)
    other = input_state(world, [])
    import pytest

    with sleeping_workers() as children:
        with pytest.raises(RuntimeError, match="Another source scan"):
            crash_owned_workers(
                engine,
                state.run_id,
                1,
                [p.pid for p in children],
                tmp_path / "absent.json",
            )
        assert all(p.poll() is None for p in children)
        assert not (tmp_path / "absent.json").exists()
    finish_fixture(db, other)
    finish_fixture(db, state)
