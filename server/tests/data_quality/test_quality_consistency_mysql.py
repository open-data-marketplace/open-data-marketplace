"""Reopened-session evidence checks using the production session configuration."""

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from threading import Barrier
from time import perf_counter
from uuid import uuid4

import pytest
from fastapi import HTTPException
from psycopg.errors import SerializationFailure
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from app.assets.model import Asset, AssetType
from app.audit.context import AuditContext, bind_audit_context
from app.audit.model import AuditRecord
from app.core.database.session import SessionLocal, engine
from app.data_quality import reconciliation, service
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResultOutcome,
)
from app.data_quality.schemas import (
    DataQualityCheckUpdate,
    DataQualityExecutionCreate,
    DataQualityResultInput,
)
from app.data_quality.scoring import load_asset_quality, recalculate_asset_assessment
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)

FIELDS = (
    "total_checks",
    "passed_checks",
    "warned_checks",
    "failed_checks",
    "error_checks",
    "missing_checks",
    "score",
    "coverage",
    "rag_status",
    "evidence_hash",
)


@dataclass(frozen=True)
class Catalogue:
    actor_id: int
    asset_id: int
    check_id: int
    now: datetime


@pytest.fixture
def catalogue() -> Catalogue:
    # Keep committed immutable evidence on the disposable test schema; never reset shared data.
    with SessionLocal() as db:
        assert not db.autoflush
        token = uuid4().hex
        actor = User(username=token, password="unused", role="admin", email="")
        kind = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert kind is not None
        asset = Asset(name=token, asset_type_id=kind.id, origin="manual")
        db.add_all([actor, asset])
        db.flush()
        check = DataQualityCheck(
            asset_id=asset.id, name=token, status="active", severity="critical"
        )
        db.add(check)
        db.flush()
        recalculate_asset_assessment(db, asset.id, commit=False)
        db.commit()
        return Catalogue(
            actor.id, asset.id, check.id, datetime.now(UTC).replace(microsecond=0)
        )


def ingest(world: Catalogue, outcome: DataQualityResultOutcome = "fail") -> int:
    with SessionLocal() as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        return service.create_execution(
            db,
            actor,
            DataQualityExecutionCreate(
                started_at=world.now,
                completed_at=world.now,
                execution_status="completed",
                results=[
                    DataQualityResultInput(
                        check_id=world.check_id, outcome=outcome, executed_at=world.now
                    )
                ],
            ),
        ).id


def assert_assessment(world: Catalogue, count: int | None = None) -> None:
    with SessionLocal() as db:
        fresh = load_asset_quality(db, world.asset_id, world.now)
        saved = db.scalars(
            select(DataQualityAssessment).where(
                DataQualityAssessment.asset_id == world.asset_id,
                DataQualityAssessment.record_status == "current",
            )
        ).one()
        assert {field: getattr(saved, field) for field in FIELDS} == {
            field: getattr(fresh, field) for field in FIELDS
        }
        if count is not None:
            assert saved.total_checks == count
            if count == 0:
                assert saved.score is None and saved.rag_status == "unknown"


def test_reconciliation_cli_starts_without_application_imports(
    catalogue: Catalogue,
) -> None:
    # Operators run a fresh process, without the model imports supplied by pytest.
    for flags in ([], ["--apply"]):
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.reconcile_quality_assessments",
                "--asset-id",
                str(catalogue.asset_id),
                *flags,
            ],
            cwd=Path(__file__).resolve().parents[2],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        report = json.loads(completed.stdout)
        assert report == {
            "mode": "apply" if flags else "dry-run",
            "checked": 1,
            "next_after_id": catalogue.asset_id,
            "differences": [],
        }


@pytest.mark.parametrize(
    "mutation", ["inactive", "activate", "deprecated", "delete_history", "delete_empty"]
)
def test_membership_mutations(catalogue: Catalogue, mutation: str) -> None:
    world = catalogue
    if mutation != "delete_empty":
        ingest(world)
    with SessionLocal() as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        if mutation == "activate":
            service.update_check(
                db, actor, world.check_id, DataQualityCheckUpdate(status="inactive")
            )
        old = [
            (row.id, {field: getattr(row, field) for field in FIELDS})
            for row in db.scalars(
                select(DataQualityAssessment).where(
                    DataQualityAssessment.asset_id == world.asset_id
                )
            )
        ]
        if mutation.startswith("delete"):
            service.delete_check(db, actor, world.check_id)
        else:
            service.update_check(
                db,
                actor,
                world.check_id,
                DataQualityCheckUpdate(
                    status="active"
                    if mutation == "activate"
                    else "inactive"
                    if mutation == "inactive"
                    else "deprecated"
                ),
            )
    assert_assessment(world, 1 if mutation == "activate" else 0)
    with SessionLocal() as db:
        check = db.get(DataQualityCheck, world.check_id)
        if mutation == "delete_empty":
            assert check is None
        elif mutation == "delete_history":
            assert check is not None and check.status == "deprecated"
        for identity, payload in old:
            row = db.get(DataQualityAssessment, identity)
            assert row is not None
            assert {field: getattr(row, field) for field in FIELDS} == payload


def test_stale_snapshot(catalogue: Catalogue) -> None:
    world = catalogue
    with SessionLocal() as stale:
        stale.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        old_check = stale.get(DataQualityCheck, world.check_id)
        assert old_check is not None
        assert load_asset_quality(stale, world.asset_id).missing_checks == 1
        execution_id = ingest(world)
        # PostgreSQL rejects a stale snapshot's write instead of replacing newer committed evidence.
        with pytest.raises(OperationalError) as conflict:
            recalculate_asset_assessment(stale, world.asset_id)
        assert isinstance(conflict.value.orig, SerializationFailure)
        # Restart the entire transaction so recalculation can safely see the new execution.
        stale.rollback()
        recalculate_asset_assessment(stale, world.asset_id)
    assert_assessment(world, 1)
    with SessionLocal() as db:
        assert db.get(DataQualityExecution, execution_id) is not None
        assert load_asset_quality(db, world.asset_id).score == Decimal("0")


def test_stale_history_deletion_deprecates(catalogue: Catalogue) -> None:
    world = catalogue
    with SessionLocal() as stale:
        actor = stale.get(User, world.actor_id)
        assert actor is not None
        assert load_asset_quality(stale, world.asset_id).missing_checks == 1
        ingest(world)
        result = service.delete_check(stale, actor, world.check_id)
        assert result is not None and result.status == "deprecated"
    assert_assessment(world, 0)


@pytest.mark.parametrize("failure", ["exception", "constraint"])
def test_mutation_rollback(
    catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    world = catalogue
    ingest(world)
    original = service.recalculate_asset_assessment

    def reject_after_flush(*args, **kwargs):
        original(*args, **kwargs)
        if failure == "exception":
            raise HTTPException(409, "Injected failure after evidence flush")
        args[0].add(
            DataQualityCheck(asset_id=2**31 - 1, name="Invalid post-flush reference")
        )

    monkeypatch.setattr(service, "recalculate_asset_assessment", reject_after_flush)
    with SessionLocal() as db:
        actor = db.get(User, world.actor_id)
        assert actor is not None
        with pytest.raises(HTTPException):
            service.update_check(
                db, actor, world.check_id, DataQualityCheckUpdate(status="inactive")
            )
        db.rollback()
    assert_assessment(world, 1)


def test_overlapping_recalculations(catalogue: Catalogue, record_property) -> None:
    world = catalogue
    with SessionLocal() as db:
        original_asset = db.get(Asset, world.asset_id)
        assert original_asset is not None
        other = Asset(
            name=uuid4().hex,
            asset_type_id=original_asset.asset_type_id,
            origin="manual",
        )
        db.add(other)
        db.commit()
        identifiers = [world.asset_id, other.id]
    from app.data_quality.scoring import recalculate_asset_assessments

    queries = []

    def capture(_conn, _cursor, statement, _params, _context, _many):
        queries.append(statement)

    with SessionLocal() as db:
        event.listen(engine, "before_cursor_execute", capture)
        started = perf_counter()
        try:
            recalculate_asset_assessments(db, identifiers)
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        record_property("multi_asset_query_count", len(queries))
        record_property("multi_asset_ms", round((perf_counter() - started) * 1000, 3))
    with SessionLocal() as db:
        queries.clear()
        event.listen(engine, "before_cursor_execute", capture)
        started = perf_counter()
        try:
            recalculate_asset_assessment(db, world.asset_id)
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        record_property("single_asset_query_count", len(queries))
        record_property("single_asset_ms", round((perf_counter() - started) * 1000, 3))
    barrier = Barrier(2)

    def calculate(ids):
        with SessionLocal() as db:
            load_asset_quality(db, world.asset_id)
            barrier.wait(timeout=15)
            recalculate_asset_assessments(db, ids)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(calculate, identifiers),
            pool.submit(calculate, identifiers[::-1]),
        ]
        for future in futures:
            future.result(timeout=30)
    assert_assessment(world, 1)


@pytest.mark.parametrize(
    "operation", ["inactive", "activate", "delete", "deprecate_recalculation"]
)
def test_mutation_racing_ingestion(catalogue: Catalogue, operation: str) -> None:
    world = catalogue
    ingest(world)
    if operation == "activate":
        with SessionLocal() as db:
            actor = db.get(User, world.actor_id)
            assert actor is not None
            service.update_check(
                db, actor, world.check_id, DataQualityCheckUpdate(status="inactive")
            )
    ready = Barrier(2)

    def mutate():
        with SessionLocal() as db:
            actor = db.get(User, world.actor_id)
            assert actor is not None
            load_asset_quality(db, world.asset_id)
            ready.wait(timeout=15)
            if operation in {"delete", "deprecate_recalculation"}:
                service.delete_check(db, actor, world.check_id)
            else:
                service.update_check(
                    db,
                    actor,
                    world.check_id,
                    DataQualityCheckUpdate(
                        status="active" if operation == "activate" else "inactive"
                    ),
                )

    def observe():
        ready.wait(timeout=15)
        if operation == "deprecate_recalculation":
            with SessionLocal() as db:
                recalculate_asset_assessment(db, world.asset_id)
            return
        ingest(
            Catalogue(
                world.actor_id,
                world.asset_id,
                world.check_id,
                world.now + timedelta(seconds=1),
            ),
            "pass",
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(mutate), pool.submit(observe)]
        for future in futures:
            future.result(timeout=30)
    assert_assessment(world, 1 if operation == "activate" else 0)


def test_reconciliation(catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch) -> None:
    world = catalogue
    with SessionLocal() as db:
        # Reproduce an already-corrupted current projection, not a historical correction.
        current = db.scalars(
            select(DataQualityAssessment).where(
                DataQualityAssessment.asset_id == world.asset_id,
                DataQualityAssessment.record_status == "current",
            )
        ).one()
        current.total_checks = 42
        db.commit()
        corrupt_id = current.id
    with SessionLocal() as db:
        bind_audit_context(
            db, AuditContext.for_system("internal-maintenance", source="system")
        )
        dry = reconciliation.reconcile_assessments(db, [world.asset_id])
        old, new = dry[0]["old"], dry[0]["new"]
        assert isinstance(old, dict) and isinstance(new, dict)
        assert old["total_checks"] == 42
        assert new["total_checks"] == 1
        assert "assessment_id" not in dry[0]
        db.rollback()
    with SessionLocal() as db:
        bind_audit_context(
            db, AuditContext.for_system("internal-maintenance", source="system")
        )
        original = reconciliation.write_audit_event

        def fail_audit(*_args, **_kwargs):
            raise RuntimeError("Injected audit failure")

        monkeypatch.setattr(reconciliation, "write_audit_event", fail_audit)
        with pytest.raises(RuntimeError, match="Injected audit failure"):
            reconciliation.reconcile_assessments(db, [world.asset_id], apply=True)
        db.rollback()
        monkeypatch.setattr(reconciliation, "write_audit_event", original)
    with SessionLocal() as db:
        corrupt = db.get(DataQualityAssessment, corrupt_id)
        assert corrupt is not None and corrupt.record_status == "current"
        bind_audit_context(
            db, AuditContext.for_system("internal-maintenance", source="system")
        )
        applied = reconciliation.reconcile_assessments(db, [world.asset_id], apply=True)
        db.commit()
        replacement_id = applied[0]["assessment_id"]
    with SessionLocal() as db:
        assert (
            reconciliation.reconcile_assessments(db, [world.asset_id], apply=True) == []
        )
        historical = db.get(DataQualityAssessment, corrupt_id)
        assert historical is not None
        assert historical.record_status == "archived" and historical.total_checks == 42
        assert (
            db.scalar(
                select(AuditRecord.id).where(
                    AuditRecord.object_type == "data_quality_assessment",
                    AuditRecord.object_id == str(replacement_id),
                )
            )
            is not None
        )
    assert_assessment(world, 1)
