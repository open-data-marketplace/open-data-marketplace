"""Data Quality projections must use current evidence despite older request identity-map state."""

import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.core.database.session import engine
from app.data_quality import service
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import (
    DataQualityCheckCreate,
    DataQualityCheckUpdate,
    DataQualityExecutionCreate,
    DataQualityExecutionUpdate,
    DataQualityResultInput,
)
from app.data_quality.scoring import (
    load_asset_quality,
    recalculate_asset_assessment,
    recalculate_asset_assessments,
)
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_quality_concurrency_test")
    or os.environ.get("RUN_DATA_QUALITY_CONCURRENCY_TEST") != "1",
    reason="requires dedicated _quality_concurrency_test and RUN_DATA_QUALITY_CONCURRENCY_TEST=1",
)


@dataclass(frozen=True)
class QualityCatalogue:
    """Retain only committed identities; every competing operation owns its own Session."""

    actor_id: int
    asset_ids: tuple[int, int]
    check_ids: tuple[int, ...]
    execution_ids: tuple[int, int]
    now: datetime


@pytest.fixture
def quality_catalogue():
    # Manual Assets without a Source are valid quality subjects and do not invent automated Issue ownership.
    # Retain immutable race evidence until the disposable CI database is destroyed by its service owner.
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    with Session(engine, expire_on_commit=False, autoflush=False) as db:
        actor = User(
            username="quality-race-" + uuid4().hex,
            email="",
            password="unused",
            role="admin",
        )
        kind = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert kind is not None
        assets = [
            Asset(name="quality-" + uuid4().hex, asset_type_id=kind.id, origin="manual")
            for _ in range(2)
        ]
        db.add_all([actor, *assets])
        db.flush()
        checks, executions = [], []
        for asset in assets:
            execution = DataQualityExecution(
                execution_status="completed", started_at=now, completed_at=now
            )
            db.add(execution)
            db.flush()
            executions.append(execution)
            for outcome in ("pass", "warn"):
                check = DataQualityCheck(
                    asset_id=asset.id,
                    name=uuid4().hex,
                    status="active",
                    weight=Decimal("1"),
                    severity="medium",
                )
                db.add(check)
                db.flush()
                checks.append(check)
                db.add(
                    DataQualityResult(
                        check_id=check.id,
                        execution_id=execution.id,
                        outcome=outcome,
                        record_status="current",
                        executed_at=now,
                    )
                )
        db.flush()
        recalculate_asset_assessments(
            db, [asset.id for asset in assets], commit=False, now=now
        )
        db.commit()
        yield QualityCatalogue(
            actor.id,
            (assets[0].id, assets[1].id),
            tuple(check.id for check in checks),
            (executions[0].id, executions[1].id),
            now,
        )


def assert_current_matches_fresh(asset_ids, now):
    # Compare business results and the exact evidence fingerprint, not just successful HTTP/SQL completion.
    with Session(engine) as db:
        for identifier in asset_ids:
            fresh = load_asset_quality(db, identifier, now)
            current = db.scalars(
                select(DataQualityAssessment).where(
                    DataQualityAssessment.asset_id == identifier,
                    DataQualityAssessment.record_status == "current",
                )
            ).one()
            for field in (
                "evidence_hash",
                "score",
                "coverage",
                "rag_status",
                "total_checks",
                "passed_checks",
                "warned_checks",
                "failed_checks",
                "error_checks",
                "missing_checks",
            ):
                assert getattr(current, field) == getattr(fresh, field), (
                    identifier,
                    field,
                )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(DataQualityAssessment)
                    .where(
                        DataQualityAssessment.asset_id == identifier,
                        DataQualityAssessment.record_status == "current",
                    )
                )
                == 1
            )


def execution_request(ids, outcome, at):
    # Distinct external identities are different ingestion intents, not accidental idempotent retries.
    return DataQualityExecutionCreate(
        provider="ci-race",
        external_execution_id=uuid4().hex,
        execution_status="completed",
        started_at=at,
        completed_at=at,
        results=[
            DataQualityResultInput(check_id=identifier, outcome=outcome, executed_at=at)
            for identifier in ids
        ],
    )


@pytest.mark.parametrize("change", ["new_check", "weight", "execution_status"])
def test_stale_snapshot_cannot_replace_fresh_assessment(quality_catalogue, change):
    # Match the application's PostgreSQL isolation while retaining ORM observations older than a committed writer.
    world = quality_catalogue
    with Session(engine, expire_on_commit=False, autoflush=False) as stale:
        assert stale.connection().get_isolation_level() == "READ COMMITTED"
        old_checks = list(
            stale.scalars(
                select(DataQualityCheck).where(
                    DataQualityCheck.asset_id == world.asset_ids[0]
                )
            )
        )
        old_execution = stale.get(DataQualityExecution, world.execution_ids[0])
        old_assessment = stale.scalar(
            select(DataQualityAssessment).where(
                DataQualityAssessment.asset_id == world.asset_ids[0],
                DataQualityAssessment.record_status == "current",
            )
        )
        assert old_checks and old_execution is not None and old_assessment is not None
        assert load_asset_quality(
            stale, world.asset_ids[0], world.now
        ).score == Decimal("75")
        with Session(engine, expire_on_commit=False, autoflush=False) as writer:
            actor = writer.get(User, world.actor_id)
            assert actor is not None
            if change == "new_check":
                check = service.create_check(
                    writer,
                    actor,
                    DataQualityCheckCreate(
                        asset_id=world.asset_ids[0], name=uuid4().hex
                    ),
                )
                service.create_execution(
                    writer, actor, execution_request([check.id], "fail", world.now)
                )
            elif change == "weight":
                service.update_check(
                    writer,
                    actor,
                    world.check_ids[0],
                    DataQualityCheckUpdate(weight=Decimal("3")),
                )
            else:
                service.update_execution(
                    writer,
                    actor,
                    world.execution_ids[0],
                    DataQualityExecutionUpdate(execution_status="failed"),
                )
        # The old read view remains old; persisting a refreshed assessment must explicitly bypass it.
        assert old_assessment.score == Decimal("75")
        recalculate_asset_assessment(stale, world.asset_ids[0], now=world.now)
    assert_current_matches_fresh([world.asset_ids[0]], world.now)


def test_simultaneous_different_checks_on_one_asset(quality_catalogue):
    # Both requests authenticate/read old evidence before either writer can commit its new check outcome.
    world = quality_catalogue
    barrier = Barrier(2)

    def ingest(index):
        with Session(engine, expire_on_commit=False, autoflush=False) as db:
            assert db.connection().get_isolation_level() == "READ COMMITTED"
            actor = db.get(User, world.actor_id)
            assert actor is not None
            assert load_asset_quality(
                db, world.asset_ids[0], world.now
            ).score == Decimal("75")
            barrier.wait(timeout=15)
            return service.create_execution(
                db,
                actor,
                execution_request(
                    [world.check_ids[index]],
                    "fail" if index == 0 else "pass",
                    world.now + timedelta(seconds=1),
                ),
            ).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(ingest, index) for index in range(2)]
        identities = [future.result(timeout=30) for future in futures]
    assert len(set(identities)) == 2
    assert_current_matches_fresh([world.asset_ids[0]], world.now)
    with Session(engine) as db:
        assert load_asset_quality(db, world.asset_ids[0], world.now).score == Decimal(
            "50"
        )


def test_overlapping_multi_asset_ingestion_uses_one_lock_order(quality_catalogue):
    # Opposite request ordering must neither deadlock nor let an older execution displace newer evidence.
    world = quality_catalogue
    barrier = Barrier(2)

    def ingest(index):
        with Session(engine, expire_on_commit=False, autoflush=False) as db:
            assert db.connection().get_isolation_level() == "READ COMMITTED"
            actor = db.get(User, world.actor_id)
            assert actor is not None
            for identifier in world.asset_ids:
                assert load_asset_quality(db, identifier, world.now).score == Decimal(
                    "75"
                )
            checks = [world.check_ids[0], world.check_ids[2]]
            if index:
                checks.reverse()
            barrier.wait(timeout=15)
            return service.create_execution(
                db,
                actor,
                execution_request(
                    checks,
                    "fail" if index else "pass",
                    world.now + timedelta(seconds=index + 1),
                ),
            ).id

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(ingest, index) for index in range(2)]
        identities = [future.result(timeout=30) for future in futures]
    assert len(set(identities)) == 2
    assert_current_matches_fresh(world.asset_ids, world.now)
    with Session(engine) as db:
        for identifier in world.asset_ids:
            assert load_asset_quality(db, identifier, world.now).score == Decimal("25")
