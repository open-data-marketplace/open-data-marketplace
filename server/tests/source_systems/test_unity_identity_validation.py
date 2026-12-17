"""Global identity streams use real PostgreSQL and disposable source-owned fixtures."""

from hashlib import sha256
from itertools import count

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.sync import identity_validation as validator
from app.unity_catalog.sync.staging_model import (
    StagedConflict,
    StagedDiscovery,
    StagedObservation,
    StagedPage,
    StagedPopulation,
)
from app.unity_catalog.sync.staging_store import digest
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def input_state(world, claims):
    # Construct independent accepted-epoch assertions without importing any Marketplace Assets.
    db, _, _, source, _ = world
    run = SourceSystemSyncRun(
        source_system_id=source.id, trigger_type="manual", status="running"
    )
    db.add(run)
    db.flush()
    state = StagedDiscovery(
        run_id=run.id, source_id=source.id, input_hash=digest([run.id]), scope={}
    )
    db.add(state)
    db.flush()
    population = StagedPopulation(
        run_id=run.id,
        epoch=1,
        key=digest("root"),
        operation="catalogs",
        kinds=[],
        status="complete",
    )
    db.add(population)
    db.flush()
    page = StagedPage(
        run_id=run.id,
        population_id=population.id,
        epoch=1,
        ordinal=0,
        request_hash=digest("request"),
        content_hash=digest("content"),
        observed=len(claims),
        replayed=0,
        lineage={},
    )
    db.add(page)
    db.flush()
    for index, (identity, locator) in enumerate(claims):
        db.add(
            StagedObservation(
                run_id=run.id,
                source_id=source.id,
                epoch=1,
                page_id=page.id,
                identity_key=digest(identity or locator),
                provider_identity=identity,
                locator_key=digest(locator),
                locator=locator,
                object_type="table",
                payload_hash=digest([identity, locator, index]),
                payload={},
                availability=[],
                lineage={},
            )
        )
    db.commit()
    return state


def finish(db, state, *, size=2):
    # Restart each transaction through durable checkpoint/receipt reads, including groups split at every row boundary.
    validator.freeze(db, state)
    db.commit()
    v = validator._load(db, state)
    v.batch_rows = size
    v.units += 1
    validator._save(db, state, v)
    db.commit()
    for _ in range(1000):
        db.expire_all()
        state = db.get_one(StagedDiscovery, state.run_id)
        v, _ = validator.step(db, state)
        db.commit()
        if v.complete:
            return v
    raise AssertionError("validation did not converge")


@pytest.mark.parametrize("size", [1, 2, 7])
def test_global_keys_and_exact_case_match_previous_validator(world, size):
    # Conflicts span catalogs, pages and batches; table/view locators intentionally share one namespace.
    claims = [
        ("same", "catalogA/schema/table"),
        ("other", "catalogB/schema/table"),
        ("same", "catalogB/schema/moved"),
        ("view", "catalogB/schema/table"),
        ("upper", "catalog/Schema/Table"),
        ("lower", "catalog/schema/table"),
        (None, "catalog/schema/no-id"),
    ]
    state = input_state(world, claims)
    db = world[0]
    expected = set(
        db.execute(
            text("""WITH bad AS (SELECT identity_key FROM source_staged_observation WHERE run_id=:run AND epoch=1 GROUP BY identity_key HAVING count(*)>1)
      SELECT 'identity_content',o.locator FROM source_staged_observation o JOIN bad USING(identity_key) WHERE o.run_id=:run AND o.epoch=1
      UNION SELECT 'locator_identity',locator FROM source_staged_observation WHERE run_id=:run AND epoch=1 GROUP BY locator HAVING count(DISTINCT identity_key)>1"""),
            {"run": state.run_id},
        )
    )
    v = finish(db, state, size=size)
    actual = set(
        db.execute(
            select(StagedConflict.reason, StagedConflict.locator).where(
                StagedConflict.run_id == state.run_id
            )
        )
    )
    assert actual == expected
    assert v.identity_rows == v.locator_rows == len(claims)
    assert v.conflicts == len(expected)
    assert state.phase == "accepted"
    assert not any("Schema" in locator for _, locator in actual)


def test_hot_key_is_bounded_and_all_conflicting_locators_are_retained(world):
    # A wide/conflicting parent group carries one representative instead of buffering all descendants.
    state = input_state(world, [("hot", f"cat{i}/schema/table") for i in range(101)])
    v = finish(world[0], state, size=7)
    assert v.conflicts == 101 and v.units > 30
    assert v.complete


def test_freeze_rejects_late_rows_and_rollbacks_leave_no_effects(world):
    # A partially committed validator cannot permit a stale discovery writer to alter its accepted evidence.
    db = world[0]
    state = input_state(world, [("A", "a/table"), ("A", "b/table")])
    validator.freeze(db, state)
    db.commit()
    validator.step(db, state)
    db.rollback()
    db.expire_all()
    assert validator._load(db, state).units == 0
    assert (
        list(
            db.scalars(
                select(StagedConflict).where(StagedConflict.run_id == state.run_id)
            )
        )
        == []
    )
    with pytest.raises(IntegrityError):
        db.execute(
            text(
                "UPDATE source_staged_observation SET locator='late' WHERE run_id=:run"
            ),
            {"run": state.run_id},
        )
    db.rollback()
    result = finish(db, state)
    # A lost acknowledgement can safely read the committed receipt and does not duplicate evidence.
    again, _ = validator.step(db, state)
    db.commit()
    assert again == result
    assert (
        len(
            list(
                db.scalars(
                    select(StagedConflict).where(StagedConflict.run_id == state.run_id)
                )
            )
        )
        == 2
    )


def test_empty_input_and_unknown_receipt_fail_closed(world):
    # Empty selected scope is valid, but a missing receipt never substitutes for completed validation.
    db = world[0]
    state = input_state(world, [])
    v = finish(db, state)
    assert v.complete and v.identity_rows == v.locator_rows == 0
    db.execute(
        text(
            "DELETE FROM source_staged_finalization_receipt WHERE run_id=:run AND stage='identity_validation'"
        ),
        {"run": state.run_id},
    )
    db.commit()
    with pytest.raises(validator.ValidationIncomplete):
        validator.step(db, state)


def test_digest_collisions_use_exact_keys(world, monkeypatch):
    # Artificial collisions prove digests cannot merge unrelated identities or hide genuine conflicts.
    db = world[0]
    state = input_state(
        world, [("A", "a/table"), ("B", "b/table"), ("B", "c/table"), ("C", "d/table")]
    )
    fake = sha256(b"collision").hexdigest()
    db.execute(
        text(
            "UPDATE source_staged_observation SET identity_key=:key WHERE run_id=:run"
        ),
        {"run": state.run_id, "key": fake},
    )
    db.commit()
    real = validator._assertion_digest
    monkeypatch.setattr(
        validator,
        "_assertion_digest",
        lambda value: fake if value in {"A", "B", "C"} else real(value),
    )
    v = finish(db, state, size=1)
    assert v.complete
    actual = set(
        db.execute(
            select(StagedConflict.reason, StagedConflict.locator).where(
                StagedConflict.run_id == state.run_id
            )
        )
    )
    assert actual == {("identity_content", "b/table"), ("identity_content", "c/table")}


@pytest.mark.parametrize("point", ["before_commit", "lost_ack"])
def test_validation_crash_restarts_from_atomic_receipt(world, monkeypatch, point):
    # Interrupt only an owned validation unit; the real queue recovers the parent without duplicate Assets or evidence.
    from contextlib import contextmanager

    from app.unity_catalog.sync.staging_store import StagingStore
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        provider,
        scan,
    )
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    original_step = validator.step
    original_transaction = StagingStore.transaction
    interrupted = False

    def crash_before(db, state):
        # An exception after effects but before commit must roll back both cursor and conflict evidence.
        nonlocal interrupted
        result = original_step(db, state)
        if not interrupted:
            interrupted = True
            raise CrashedWorker()
        return result

    @contextmanager
    def lose_ack(store, **kwargs):
        # Losing the response after a successful commit must resume from the committed unit receipt.
        nonlocal interrupted
        with original_transaction(store, **kwargs) as (db, run):
            yield db, run
            state = db.get(StagedDiscovery, run.id)
            sequence = state.validation.get("units", 0) if state is not None else 0
            committed_unit = isinstance(sequence, int) and sequence > 0
        if committed_unit and not interrupted:
            interrupted = True
            raise CrashedWorker()

    monkeypatch.setattr(
        validator, "step", crash_before if point == "before_commit" else original_step
    )
    if point == "lost_ack":
        monkeypatch.setattr(StagingStore, "transaction", lose_ack)
    with provider(world):
        with pytest.raises(CrashedWorker):
            scan(world)
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        ids = {a.external_id: a.id for a in assets(world)}
        assert len(ids) == len(assets(world))
        db = world[0]
        state = db.get_one(StagedDiscovery, result.id)
        assert state.validation["complete"] is True
        assert state.validation["identity_rows"] == state.validation["locator_rows"]


def test_timeout_reduces_unit_without_certifying_skipped_work(world, monkeypatch):
    # The next transaction retries a smaller unit from its last durable cursor; no timeout is treated as success.
    from psycopg.errors import QueryCanceled
    from sqlalchemy.exc import DBAPIError

    from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    original = validator._rows
    attempted = False

    def timeout_once(*args, **kwargs):
        # Inject the same SQLSTATE as the operational five-second budget, without changing that budget.
        nonlocal attempted
        if not attempted:
            attempted = True
            raise DBAPIError("bounded assertion query", None, QueryCanceled())
        return original(*args, **kwargs)

    monkeypatch.setattr(validator, "_rows", timeout_once)
    with provider(world):
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        v = world[0].get_one(StagedDiscovery, result.id).validation
        assert v["retries"] == 1 and v["batch_rows"] == 500 and v["complete"]


def test_abandoned_epoch_cannot_create_current_conflict(world):
    # Rejected prior enumeration versions remain retained but cannot contaminate the accepted epoch.
    db = world[0]
    state = input_state(world, [("A", "a/table")])
    row = db.scalar(
        select(StagedObservation).where(StagedObservation.run_id == state.run_id)
    )
    assert row is not None
    db.add(
        StagedObservation(
            run_id=state.run_id,
            source_id=state.source_id,
            epoch=0,
            page_id=row.page_id,
            identity_key=row.identity_key,
            provider_identity="A",
            locator_key=digest("old/table"),
            locator="old/table",
            object_type="table",
            payload_hash=digest("old"),
            payload={},
            availability=[],
            lineage={},
        )
    )
    db.commit()
    v = finish(db, state, size=1)
    assert v.complete and v.conflicts == 0 and v.identity_rows == 1


def test_incomplete_row_counter_and_changed_algorithm_fail_closed(world):
    # A missing accepted row or changed validation version must block the parent-wide barrier.
    db = world[0]
    state = input_state(world, [("A", "a/table")])
    state.dispatch = {"enabled": True, "observation_versions": 2}
    db.commit()
    with pytest.raises(validator.ValidationIncomplete):
        finish(db, state)
    db.rollback()
    state.validation = {**state.validation, "version": 999}
    db.commit()
    with pytest.raises(validator.ValidationIncomplete):
        validator.step(db, state)


@pytest.mark.parametrize("revocation", ["cancel", "takeover", "configuration"])
def test_validation_revalidates_live_execution_between_units(
    world, monkeypatch, revocation
):
    # Each committed unit releases locks; a subsequent cancellation/takeover/setup change must veto all later work.
    from contextlib import contextmanager

    from app.source_systems.model import SourceSystem
    from app.source_systems.progress import cancel_scan
    from app.unity_catalog.sync.staging_store import StagingStore
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        provider,
        scan,
    )

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    original = StagingStore.transaction
    changed = False
    db, factory, admin, source, _ = world

    @contextmanager
    def revoke_between_units(store, **kwargs):
        # The independent transaction occurs after unit commit, never while its source lock is held.
        nonlocal changed
        with original(store, **kwargs) as (session, run):
            yield session, run
            state = session.get(StagedDiscovery, run.id)
            sequence = state.validation.get("units", 0) if state is not None else 0
            eligible = isinstance(sequence, int) and sequence > 0
            run_id = run.id
        if eligible and not changed:
            changed = True
            with factory() as current:
                if revocation == "cancel":
                    cancel_scan(
                        source.id,
                        run_id,
                        current,
                        current.get_one(type(admin), admin.id),
                    )
                elif revocation == "takeover":
                    current.get_one(
                        SourceSystemSyncRun, run_id
                    ).lease_token = "new-owner"
                    current.commit()
                else:
                    current.get_one(SourceSystem, source.id).execution_generation += 1
                    current.commit()

    monkeypatch.setattr(StagingStore, "transaction", revoke_between_units)
    with provider(world):
        result = scan(world)
        assert changed
        db.expire_all()
        state = db.get_one(StagedDiscovery, result.id)
        assert not state.validation["complete"]
        assert state.phase == "validation"
        assert assets(world) == []
        if revocation == "cancel":
            assert result.status == "cancelled"


def test_parent_queue_resumes_multiple_validation_quanta(world, monkeypatch):
    # Force tiny units to exercise ordinary coordinator yield/takeover without a separate scheduler or dual application.
    from app.source_systems.sync_service import run_source_system_sync
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        provider,
        scan,
    )

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    original = validator.freeze

    def tiny_units(db, state):
        # Only this isolated fixture changes unit size; persisted cursors remain bound to the original immutable input.
        original(db, state)
        v = validator._load(db, state)
        if v.units == 0:
            v.batch_rows = 1
            v.units += 1
            validator._save(db, state, v)

    monkeypatch.setattr(validator, "freeze", tiny_units)
    # Expire the quantum after each unit so queue takeover is tested even on fast databases.
    monkeypatch.setattr(validator, "monotonic", count(step=3).__next__)
    with provider(world):
        result = scan(world, resume_queued=False)
        resumes = 0
        while result.status == "queued" and resumes < 64:
            result = run_source_system_sync(result.id, session_factory=world[1])
            resumes += 1
        assert resumes >= 1
        assert result.status == "succeeded", result.error_code
        world[0].expire_all()
        state = world[0].get_one(StagedDiscovery, result.id)
        assert state.validation["complete"]
        assert state.validation["identity_rows"] == state.validation["locator_rows"]
        assert result.assets_created == len(assets(world))


def test_old_new_withholding_and_asset_results_are_exact(world, monkeypatch):
    # Sequential reference/new scans share a fixed isolated provider; never apply two engines to one public scan.
    from app.unity_catalog.sync.staging_model import StagedChange
    from app.unity_catalog.sync.staging_store import StagingStore
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        item,
        provider,
        scan,
    )

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    old_sql = """WITH bad AS MATERIALIZED (
       SELECT identity_key FROM source_staged_observation WHERE run_id=:run AND epoch=:epoch GROUP BY identity_key HAVING count(*)>1
      ), conflicts AS (
       SELECT DISTINCT 'identity_content' reason,o.locator FROM source_staged_observation o JOIN bad USING(identity_key) WHERE o.run_id=:run AND o.epoch=:epoch
       UNION SELECT 'locator_identity',locator FROM source_staged_observation WHERE run_id=:run AND epoch=:epoch GROUP BY locator HAVING count(DISTINCT identity_key)>1
      ), inserted AS (
       INSERT INTO source_staged_conflict(run_id,epoch,key,reason,locator)
       SELECT :run,:epoch,encode(sha256(convert_to(reason,'UTF8')||decode('00','hex')||convert_to(locator,'UTF8')),'hex'),reason,locator FROM conflicts
       ON CONFLICT ON CONSTRAINT uq_staged_conflict_key DO NOTHING RETURNING locator
      ) SELECT coalesce(sum(octet_length(locator)+512),0) FROM inserted"""

    def previous(store, db, state):
        # Reproduce the retained barrier, including its original phase transition and conflict byte accounting.
        size = db.scalar(text(old_sql), {"run": state.run_id, "epoch": state.epoch})
        if size:
            store._reserve(db, state, int(size), 0, pages=0)
        state.phase = "accepted"

    def classifications(db, run):
        # Compare exact accepted/withheld identities and reasons, not only totals or status labels.
        return set(
            db.execute(
                select(
                    StagedObservation.provider_identity,
                    StagedChange.locator,
                    StagedChange.category,
                    StagedChange.reason,
                )
                .outerjoin(
                    StagedObservation,
                    StagedObservation.id == StagedChange.observation_id,
                )
                .where(StagedChange.run_id == run.id)
            )
        )

    with provider(world) as remote:
        assert scan(world).status == "succeeded"
        before = {
            a.external_id: (
                a.id,
                a.external_qualified_name,
                a.description,
                a.status,
                a.metadata_json,
            )
            for a in assets(world)
        }
        remote["rows"].append(item("ambiguous", "A"))
        with monkeypatch.context() as reference:
            reference.setattr(StagingStore, "_validate_keys", previous)
            old = scan(world)
        expected = classifications(world[0], old)
        new = scan(world)
        assert old.status == new.status == "partially_succeeded"
        assert classifications(world[0], new) == expected
        assert any(category == "withheld" for _, _, category, _ in expected)
        assert {
            a.external_id: (
                a.id,
                a.external_qualified_name,
                a.description,
                a.status,
                a.metadata_json,
            )
            for a in assets(world)
        } == before


def test_process_writer_freeze_race_and_late_write_rejection(world, tmp_path):
    # A real process holds the staging statement's parent SHARE lock; freeze must wait and include its committed result.
    import os
    import subprocess
    import sys
    import time
    from threading import Thread

    db, factory, *_ = world
    state = input_state(world, [("A", "a/table")])
    run_id = state.run_id
    schema = db.scalar(text("SELECT current_schema()"))
    assert schema.startswith("marketplace_fixture_")
    db.rollback()
    marker = tmp_path / "writer-ready"
    code = """
import sys
from pathlib import Path
from sqlalchemy import text
from app.core.database import model_registry
from app.core.database.session import SessionLocal
from app.unity_catalog.sync.staging_store import digest
with SessionLocal() as db,db.begin():
 db.execute(text('UPDATE source_staged_observation SET locator=:name,locator_key=:key WHERE run_id=:run'),{'run':int(sys.argv[1]),'name':'writer/table','key':digest('writer/table')})
 Path(sys.argv[2]).write_text('ready')
 sys.stdin.readline()
"""
    process = subprocess.Popen(
        [sys.executable, "-c", code, str(run_id), str(marker)],
        env={**os.environ, "PGOPTIONS": f"-csearch_path={schema} -ctimezone=UTC"},
        stdin=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    failures = []
    completed = []

    def freezing():
        # A different database session represents coordinator ownership of the same immutable-input boundary.
        try:
            with factory() as session, session.begin():
                validator.freeze(session, session.get_one(StagedDiscovery, run_id))
            completed.append(True)
        except BaseException as error:
            failures.append(error)

    try:
        deadline = time.monotonic() + 10
        while not marker.exists():
            assert time.monotonic() < deadline
            assert process.poll() is None, (
                process.stderr.read().decode() if process.stderr else "writer exited"
            )
            time.sleep(0.01)
        thread = Thread(target=freezing)
        thread.start()
        time.sleep(0.1)
        assert not completed
        assert process.stdin is not None
        process.stdin.write(b"\n")
        process.stdin.flush()
        assert process.wait(timeout=10) == 0
        thread.join(timeout=10)
        assert completed and not failures
        db.expire_all()
        result = finish(db, db.get_one(StagedDiscovery, run_id))
        assert result.complete and result.conflicts == 0
        assert (
            db.scalar(
                select(StagedObservation.locator).where(
                    StagedObservation.run_id == run_id
                )
            )
            == "writer/table"
        )
        # A new stale writer now reaches the frozen-input guard and cannot mutate accepted evidence.
        with pytest.raises(IntegrityError):
            db.execute(
                text("DELETE FROM source_staged_observation WHERE run_id=:run"),
                {"run": run_id},
            )
        db.rollback()
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
