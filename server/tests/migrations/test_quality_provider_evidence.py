"""Provider-neutral evidence migrations preserve existing quality and run history."""

import json
from datetime import datetime

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.source_systems.model import SourceSystem, SourceSystemSyncRun


def test_external_identities_metrics_and_run_reference_constraints(migration_catalogue):
    engine, config = migration_catalogue
    with Session(engine, expire_on_commit=False) as db:
        source = SourceSystem(code="producer", name="Producer", source_type="mysql")
        asset_type_id = db.scalar(text("SELECT id FROM asset_type WHERE code='table'"))
        assert isinstance(asset_type_id, int)
        asset = Asset(asset_type_id=asset_type_id, name="Orders")
        db.add_all([source, asset])
        db.flush()
        source_id, asset_id = source.id, asset.id
        check = DataQualityCheck(asset_id=asset_id, name="Count", provider="team")
        execution = DataQualityExecution(
            provider="team",
            execution_status="completed",
            execution_kind="observation",
            external_url="https://quality.example/runs/1",
            provider_metadata_json={"grouping": "latest-observations"},
            started_at=datetime(2026, 11, 1, 8),
            completed_at=datetime(2026, 11, 1, 8, 1),
        )
        run = SourceSystemSyncRun(
            source_system_id=source_id,
            trigger_type="api",
            job_kind="quality_import",
            status="succeeded",
            external_batch_id="Batch",
            quality_metrics_json={"results_created": 0, "results_received": 1},
            inventory_complete=False,
            diagnostics_json=[{"code": "not_evaluated"}],
        )
        db.add_all([check, execution, run])
        db.flush()
        result = DataQualityResult(
            check_id=check.id,
            execution_id=execution.id,
            outcome="pass",
            record_status="current",
            executed_at=datetime(2026, 11, 1, 8, 1),
            external_result_id="Result",
            ingestion_run_id=run.id,
            provider_outcome="OK",
            data_timestamp=datetime(2026, 11, 1, 6),
            measured_unit="rows",
            definition_snapshot="count > 0",
            scope_snapshot_json={"column": "order_id"},
            mapping_snapshot_json={
                "asset_id": asset_id,
                "dataset_id": "external-orders",
            },
            provider_metadata_json={"schema_version": 1},
        )
        db.add(result)
        db.commit()
        run_id, check_id, result_id = run.id, check.id, result.id
    with Session(engine) as db:
        result = db.get_one(DataQualityResult, result_id)
        assert (
            result.external_result_id == "Result" and result.ingestion_run_id == run_id
        )
        assert result.definition_snapshot == "count > 0"
        assert result.mapping_snapshot_json == {
            "asset_id": asset_id,
            "dataset_id": "external-orders",
        }
        saved_execution = db.get_one(DataQualityExecution, execution.id)
        assert saved_execution.execution_kind == "observation"
        assert saved_execution.provider_metadata_json == {
            "grouping": "latest-observations"
        }
        assert saved_execution.external_url == "https://quality.example/runs/1"
        assert result.data_timestamp == datetime(2026, 11, 1, 6)
        saved_run = db.get_one(SourceSystemSyncRun, run_id)
        assert saved_run.quality_metrics_json is not None
        assert saved_run.quality_metrics_json == {
            "results_created": 0,
            "results_received": 1,
        }
        assert "checks_seen" not in saved_run.quality_metrics_json

    with engine.begin() as db:
        # Identity is exact-case and per Check, independent of execution and nullable local IDs.
        def add_result(external_id: str | None) -> None:
            execution_id = db.scalar(
                text(
                    "INSERT INTO data_quality_execution (provider,execution_status,started_at) "
                    "VALUES ('team','completed','2026-11-01') RETURNING id"
                )
            )
            db.execute(
                text(
                    "INSERT INTO data_quality_result (check_id,execution_id,outcome,record_status,executed_at,external_result_id) "
                    "VALUES (:check,:execution,'pass','archived','2026-11-01',:external)"
                ),
                {"check": check_id, "execution": execution_id, "external": external_id},
            )

        with pytest.raises(IntegrityError), db.begin_nested():
            add_result("Result")
        add_result("result")
        add_result(None)
        add_result(None)
        other_check_id = db.scalar(
            text(
                "INSERT INTO data_quality_check (asset_id,name,provider) "
                "VALUES (:asset,'Other count','team') RETURNING id"
            ),
            {"asset": asset_id},
        )
        db.execute(
            text(
                "INSERT INTO data_quality_result (check_id,execution_id,outcome,record_status,executed_at,external_result_id) "
                "VALUES (:check,:execution,'pass','current','2026-11-01','Result')"
            ),
            {"check": other_check_id, "execution": execution.id},
        )
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(
                text("UPDATE data_quality_result SET ingestion_run_id=-1 WHERE id=:id"),
                {"id": result_id},
            )
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(
                text("UPDATE data_quality_execution SET execution_kind='invented'")
            )
        for metrics in (
            [],
            {"unknown": 1},
            {"results_created": -1},
            {"results_created": True},
            {"results_created": "1"},
            {"results_created": 1.5},
            {"results_created": None},
        ):
            with pytest.raises(IntegrityError), db.begin_nested():
                db.execute(
                    text(
                        "UPDATE source_system_sync_run SET quality_metrics_json=CAST(:metrics AS jsonb) WHERE id=:id"
                    ),
                    {"metrics": json.dumps(metrics), "id": run_id},
                )
        with pytest.raises(IntegrityError), db.begin_nested():
            db.execute(
                text(
                    "INSERT INTO source_system_sync_run (source_system_id,trigger_type,job_kind,external_batch_id) "
                    "VALUES (:source,'api','quality_import','Batch')"
                ),
                {"source": source_id},
            )
        db.execute(
            text(
                "INSERT INTO source_system_sync_run (source_system_id,trigger_type,job_kind,external_batch_id) "
                "VALUES (:source,'api','quality_import','batch')"
            ),
            {"source": source_id},
        )
        db.execute(
            text(
                "INSERT INTO source_system_sync_run (source_system_id,trigger_type,job_kind,external_batch_id) "
                "VALUES (:source,'api','quality_submission','Batch')"
            ),
            {"source": source_id},
        )
        for metrics in ({}, None):
            db.execute(
                text(
                    "UPDATE source_system_sync_run SET quality_metrics_json=CAST(:metrics AS jsonb) WHERE id=:id"
                ),
                {
                    "metrics": json.dumps(metrics) if metrics is not None else None,
                    "id": run_id,
                },
            )
        # Deleting collection history clears only the optional FK; the evidence snapshot survives.
        db.execute(
            text("DELETE FROM source_system_sync_run WHERE id=:id"), {"id": run_id}
        )
        row = db.execute(
            text(
                "SELECT ingestion_run_id,mapping_snapshot_json FROM data_quality_result WHERE id=:id"
            ),
            {"id": result_id},
        ).one()
        assert (
            row.ingestion_run_id is None
            and row.mapping_snapshot_json["asset_id"] == asset_id
        )
    command.check(config)
