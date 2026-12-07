"""Verify Data Quality history and integrity constraints on PostgreSQL."""

from collections.abc import Generator
from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.core.database.session import engine
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)

TIMESTAMP = datetime(2026, 1, 1, 12, 0)


@pytest.fixture
def data_asset() -> Generator[tuple[Session, Asset], None, None]:
    # Each test owns a rollback-isolated Asset so database constraints are exercised directly.
    db = Session(engine)
    try:
        identity = uuid4().hex
        asset_type = AssetType(code=f"dq_{identity}", name=f"DQ type {identity}")
        db.add(asset_type)
        db.flush()
        asset = Asset(
            asset_type_id=asset_type.id,
            name=f"DQ asset {identity}",
        )
        db.add(asset)
        db.flush()
        yield db, asset
    finally:
        db.rollback()
        db.close()


def check_for(asset: Asset, **fields: object) -> DataQualityCheck:
    values: dict[str, object] = {"name": "Completeness", "asset_id": asset.id}
    values.update(fields)
    return DataQualityCheck(**values)


def execution_for(**fields: object) -> DataQualityExecution:
    return DataQualityExecution(
        execution_status="completed",
        started_at=TIMESTAMP,
        **fields,
    )


def result_for(
    check: DataQualityCheck,
    execution: DataQualityExecution,
    **fields: object,
) -> DataQualityResult:
    values: dict[str, object] = {
        "check_id": check.id,
        "execution_id": execution.id,
        "outcome": "pass",
        "record_status": "current",
        "executed_at": TIMESTAMP,
    }
    values.update(fields)
    return DataQualityResult(**values)


def rejects(db: Session, record: object) -> None:
    # A savepoint lets each expected database rejection leave the surrounding test usable.
    with pytest.raises(DBAPIError) as error:
        with db.begin_nested():
            db.add(record)
            db.flush()
    assert getattr(error.value.orig, "sqlstate", None) in {"23505", "23503", "23514"}


def rejects_delete(db: Session, record: object) -> None:
    # Historical rows remain protected even when a caller deletes their parent directly.
    with pytest.raises(DBAPIError) as error:
        with db.begin_nested():
            db.delete(record)
            db.flush()
    # PostgreSQL reports a RESTRICT delete separately from an ordinary missing-parent violation.
    assert getattr(error.value.orig, "sqlstate", None) in {
        "23001",
        "23505",
        "23503",
        "23514",
    }


def test_asset_check_execution_result_assessment_relationships_and_multiple_assets(
    data_asset: tuple[Session, Asset],
) -> None:
    db, asset = data_asset
    other_asset = Asset(asset_type_id=asset.asset_type_id, name="Second quality asset")
    db.add(other_asset)
    db.flush()
    first_check = check_for(asset)
    second_check = check_for(other_asset, name="Validity")
    run = execution_for()
    db.add_all([first_check, second_check, run])
    db.flush()
    first_result = result_for(first_check, run)
    second_result = result_for(second_check, run)
    assessment = DataQualityAssessment(
        asset_id=asset.id,
        score=Decimal("98.50"),
        coverage=Decimal("100.00"),
        rag_status="green",
        record_status="current",
        policy_version="1",
        assessed_at=TIMESTAMP,
    )
    db.add_all([first_result, second_result, assessment])
    db.flush()

    assert first_check.asset is asset
    assert first_result.check is first_check
    assert first_result.execution is run
    assert set(run.results) == {first_result, second_result}
    assert asset.data_quality_checks == [first_check]
    assert asset.data_quality_assessments == [assessment]
    assert assessment.asset is asset


def test_external_check_and_execution_identity_allows_missing_ids_but_is_idempotent(
    data_asset: tuple[Session, Asset],
) -> None:
    db, asset = data_asset
    other_asset = Asset(asset_type_id=asset.asset_type_id, name="Other identity asset")
    db.add(other_asset)
    db.flush()
    db.add_all(
        [
            check_for(asset, external_check_id=None),
            check_for(asset, external_check_id=None),
            check_for(
                asset,
                external_instance=None,
                external_check_id="check-1",
            ),
            check_for(other_asset, external_check_id="check-1"),
        ]
    )
    db.flush()
    rejects(
        db,
        check_for(asset, external_instance="", external_check_id="check-1"),
    )

    db.add_all(
        [
            execution_for(external_execution_id=None),
            execution_for(external_execution_id=None),
            execution_for(external_instance=None, external_execution_id="run-1"),
        ]
    )
    db.flush()
    rejects(db, execution_for(external_instance="", external_execution_id="run-1"))


def test_check_weights_must_be_positive_and_external_identity_is_unique(
    data_asset: tuple[Session, Asset],
) -> None:
    db, asset = data_asset
    db.add(
        check_for(
            asset,
            external_instance="prod",
            external_check_id="check-1",
            weight=Decimal("1.00"),
        )
    )
    db.flush()

    rejects(
        db,
        check_for(
            asset,
            external_instance="prod",
            external_check_id="check-1",
        ),
    )
    rejects(db, check_for(asset, weight=Decimal("0.00")))
    rejects(db, check_for(asset, weight=Decimal("-1.00")))


def test_result_history_and_single_current_result_are_database_enforced(
    data_asset: tuple[Session, Asset],
) -> None:
    db, asset = data_asset
    check = check_for(asset)
    first_run = execution_for()
    second_run = execution_for()
    third_run = execution_for()
    fourth_run = execution_for()
    db.add_all([check, first_run, second_run, third_run, fourth_run])
    db.flush()
    current = result_for(check, first_run)
    archived = result_for(check, second_run, record_status="archived", outcome="warn")
    later_archived = result_for(
        check, third_run, record_status="archived", outcome="fail"
    )
    db.add_all([current, archived, later_archived])
    db.flush()

    rejects(db, result_for(check, fourth_run))
    rejects(db, result_for(check, first_run, record_status="archived"))
    assert current in check.results
    assert archived in check.results and later_archived in check.results
    assert len(check.results) == 3
    rejects_delete(db, check)
    rejects_delete(db, first_run)


def test_assessment_ranges_counts_and_single_current_assessment_are_enforced(
    data_asset: tuple[Session, Asset],
) -> None:
    db, asset = data_asset
    current = DataQualityAssessment(
        asset_id=asset.id,
        score=None,
        coverage=Decimal("0"),
        rag_status="unknown",
        record_status="current",
        policy_version="1",
        assessed_at=TIMESTAMP,
    )
    archived = DataQualityAssessment(
        asset_id=asset.id,
        score=Decimal("100"),
        coverage=Decimal("100"),
        rag_status="green",
        record_status="archived",
        policy_version="1",
        assessed_at=TIMESTAMP,
    )
    db.add_all([current, archived])
    db.flush()

    def assessment(**fields: object) -> DataQualityAssessment:
        values: dict[str, object] = {
            "asset_id": asset.id,
            "score": Decimal("50"),
            "coverage": Decimal("50"),
            "rag_status": "amber",
            "record_status": "archived",
            "policy_version": "1",
            "assessed_at": TIMESTAMP,
        }
        values.update(fields)
        return DataQualityAssessment(**values)

    second_archived = assessment()
    db.add(second_archived)
    db.flush()
    rejects(db, assessment(record_status="current"))
    rejects(db, assessment(score=Decimal("100.01")))
    rejects(db, assessment(score=Decimal("-0.01")))
    rejects(db, assessment(coverage=Decimal("100.01")))
    rejects(db, assessment(coverage=Decimal("-0.01")))
    rejects(db, assessment(missing_checks=-1))
    assert current.score is None
    assert current in asset.data_quality_assessments
    assert archived in asset.data_quality_assessments
    assert second_archived in asset.data_quality_assessments
    assert len(asset.data_quality_assessments) == 3


def test_asset_deletion_is_restricted_by_quality_history(
    data_asset: tuple[Session, Asset],
) -> None:
    db, asset = data_asset
    check = check_for(asset)
    assessment = DataQualityAssessment(
        asset_id=asset.id,
        coverage=Decimal("0"),
        rag_status="unknown",
        record_status="archived",
        policy_version="1",
        assessed_at=TIMESTAMP,
    )
    db.add_all([check, assessment])
    db.flush()
    rejects_delete(db, asset)
