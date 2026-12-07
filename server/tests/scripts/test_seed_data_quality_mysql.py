"""Verify the Data Quality demo seed against isolated PostgreSQL constraints."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.core.database.session import engine
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.source_systems.model import SourceSystem
from scripts import seed_data_quality

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


def test_seed_builds_historical_quality_for_both_sources_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = Session(engine)
    try:
        identity = uuid4().hex
        unity_code = f"dq_demo_{identity}_unity"
        configured_code = f"dq_demo_{identity}_configured"
        monkeypatch.setattr(seed_data_quality, "UNITY_SOURCE_CODE", unity_code)

        sources = [
            SourceSystem(
                code=unity_code,
                name=f"Data Quality demo Unity {identity}",
                source_type="mysql",
            ),
            SourceSystem(
                code=configured_code,
                name=f"Data Quality demo configured {identity}",
                source_type="mysql",
            ),
        ]
        asset_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        if asset_type is None:
            asset_type = AssetType(code="table", name="Table")
            db.add(asset_type)
            db.flush()
        db.add_all(sources)
        db.flush()

        assets = [
            Asset(
                asset_type_id=asset_type.id,
                source_system_id=source.id,
                external_id=uuid4().hex,
                external_qualified_name=f"{source.code}/reference/calendar",
                name="Reference calendar",
                origin="discovered",
            )
            for source in sources
        ]
        db.add_all(assets)
        db.flush()

        reference_time = datetime.now(UTC).replace(tzinfo=None)
        first = seed_data_quality.seed_data_quality(
            db,
            configured_code,
            reference_time=reference_time,
        )
        db.flush()
        counts_after_first = tuple(
            db.scalar(select(func.count(model.id))) or 0
            for model in (
                DataQualityCheck,
                DataQualityExecution,
                DataQualityResult,
                DataQualityAssessment,
            )
        )

        second = seed_data_quality.seed_data_quality(
            db,
            configured_code,
            reference_time=reference_time,
        )
        db.flush()
        counts_after_second = tuple(
            db.scalar(select(func.count(model.id))) or 0
            for model in (
                DataQualityCheck,
                DataQualityExecution,
                DataQualityResult,
                DataQualityAssessment,
            )
        )

        assert first.selected_assets == 2
        assert first.created_checks == 2
        assert first.created_executions > 0
        assert first.created_results > 0
        assert first.created_assessments > 0
        assert second.created_checks == 0
        assert second.created_executions == 0
        assert second.created_results == 0
        assert second.created_assessments == 0
        assert counts_after_first == counts_after_second

        current_results = list(
            db.scalars(
                select(DataQualityResult).where(
                    DataQualityResult.check_id.in_(
                        select(DataQualityCheck.id).where(
                            DataQualityCheck.asset_id.in_(
                                [asset.id for asset in assets]
                            )
                        )
                    ),
                    DataQualityResult.record_status == "current",
                )
            )
        )
        archived_results = db.scalar(
            select(func.count(DataQualityResult.id)).where(
                DataQualityResult.check_id.in_(
                    select(DataQualityCheck.id).where(
                        DataQualityCheck.asset_id.in_([asset.id for asset in assets])
                    )
                ),
                DataQualityResult.record_status == "archived",
            )
        )
        current_assessments = list(
            db.scalars(
                select(DataQualityAssessment).where(
                    DataQualityAssessment.asset_id.in_([asset.id for asset in assets]),
                    DataQualityAssessment.record_status == "current",
                )
            )
        )
        archived_assessments = db.scalar(
            select(func.count(DataQualityAssessment.id)).where(
                DataQualityAssessment.asset_id.in_([asset.id for asset in assets]),
                DataQualityAssessment.record_status == "archived",
            )
        )

        assert len(current_results) == 2
        assert archived_results and archived_results > 0
        assert len(current_assessments) == 2
        assert archived_assessments and archived_assessments > 0
        assert {asset.source_system_id for asset in assets} == {
            result.check.asset.source_system_id for result in current_results
        }
        assert all(
            assessment.rag_status == "green" for assessment in current_assessments
        )
        assert all(assessment.coverage == 100 for assessment in current_assessments)
    finally:
        db.rollback()
        db.close()
