"""Real PostgreSQL identities, published scope, worker execution and atomic SQL receipts."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from app.assets.model import Asset
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystemConnection
from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.sql_warehouse.client import (
    DatabricksSqlClient,
    DatabricksSqlError,
)
from app.unity_catalog.sql_warehouse.model import (
    SqlExtractionCheckpoint,
    SqlExtractionPhase,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import scan
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.unity_catalog.test_runtime_worker import runtime as runtime


def setup_sql(world, monkeypatch):
    # REST imports the real shared hierarchy before SQL is allowed to enrich it.
    baseline = scan(world)
    assert baseline.status in {"succeeded", "partially_succeeded"}
    db, _, _, source, _ = world
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    stored.connection_options_json = {
        **stored.connection_options_json,
        "import_runtime_lineage": False,
        "sql_enrichment_enabled": True,
        "sql_privileges": False,
        "sql_constraints": True,
        "sql_tags": True,
        "sql_table_lineage": True,
        "sql_column_lineage": True,
    }
    db.commit()
    calls = []

    def execute(client, statement, parameters=None, **kwargs):
        # SQL result mapping is controlled; the queue, policies, identities, persistence and receipts remain real.
        calls.append(statement)
        if "current_user()" in statement:
            return [
                {
                    "current_user": "synthetic",
                    "current_catalog": "main",
                    "current_schema": "sales",
                }
            ]
        phase = statement.split(" FROM ")[1].split(" ")[0].split(".")[-1]
        if phase == "tables":
            return [
                {
                    "table_catalog": "main",
                    "table_schema": "sales",
                    "table_name": "first",
                    "comment": "SQL enrichment",
                    "table_type": "MANAGED",
                }
            ]
        if phase == "table_tags":
            return [
                {
                    "catalog_name": "main",
                    "schema_name": "sales",
                    "table_name": "first",
                    "tag_name": "sensitivity",
                    "tag_value": "synthetic",
                }
            ]
        if phase == "table_lineage":
            return [
                {
                    "source_table_catalog": "main",
                    "source_table_schema": "sales",
                    "source_table_name": "first",
                    "target_table_catalog": "main",
                    "target_table_schema": "sales",
                    "target_table_name": "report",
                    "event_time": (
                        datetime.now(UTC) - timedelta(minutes=6)
                    ).isoformat(),
                    "event_id": "event-1",
                }
            ]
        return []

    monkeypatch.setattr(DatabricksSqlClient, "execute", execute)
    return db, source, calls


def run_sql(world):
    # SQL uses the same accepted job and worker entry point as metadata scans.
    db, factory, actor, source, _ = world
    run = enqueue_source_sync(
        source, db, job_kind="sql_enrichment", requested_by_id=actor.id
    )
    db.commit()
    result = run_source_system_sync(run.id, session_factory=factory)
    db.expire_all()
    return result


def test_enrichment_deduplication_and_shared_assets(world, runtime, monkeypatch):
    db, source, calls = setup_sql(world, monkeypatch)
    before = {
        a.id: (a.external_id, a.last_seen_at, a.description)
        for a in db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    }
    first = run_sql(world)
    assert first.status == "succeeded", first.error_message
    assert first.sql_warehouse_result is not None
    assert all(
        phase.status == "succeeded" for phase in first.sql_warehouse_result.phases
    )
    after = list(db.scalars(select(Asset).where(Asset.source_system_id == source.id)))
    assert {a.id: (a.external_id, a.last_seen_at) for a in after} == {
        key: value[:2] for key, value in before.items()
    }
    for asset in after:
        if before[asset.id][2]:
            assert asset.description == before[asset.id][2]
    table = next(a for a in after if a.name == "first")
    assert (
        table.metadata_json["_databricks_sql"]["tables"]["comment"] == "SQL enrichment"
    )
    assert len(after) == len(before)
    assert (
        db.scalar(
            select(func.count())
            .select_from(SqlExtractionCheckpoint)
            .where(SqlExtractionCheckpoint.source_system_id == source.id)
        )
        == 0
    )
    db.rollback()
    second = run_sql(world)
    assert second.status == "succeeded"
    assert db.scalar(
        select(func.count())
        .select_from(Asset)
        .where(Asset.source_system_id == source.id)
    ) == len(before)
    from app.tags.models import TagAssignment

    # Optional SQL enrichment retains one evidence row per observation across replays.
    db.refresh(table)
    assert table.metadata_json["_databricks_sql"]["table_tags"] == [
        {
            "catalog_name": "main",
            "schema_name": "sales",
            "table_name": "first",
            "tag_name": "sensitivity",
            "tag_value": "synthetic",
        }
    ]
    # Direct source Tags are synchronized through metadata scans.
    assert (
        db.scalar(
            select(func.count())
            .select_from(TagAssignment)
            .where(
                TagAssignment.entity_id == table.id,
                TagAssignment.entity_type == "data_asset",
            )
        )
        == 0
    )
    assert calls


def test_failed_phase_preserves_metadata_and_checkpoint(world, runtime, monkeypatch):
    db, source, calls = setup_sql(world, monkeypatch)
    original = DatabricksSqlClient.execute

    def execute(client, statement, *args, **kwargs):
        # A missing optional view must not roll back earlier structural enrichment or advance lineage coverage.
        if "system.information_schema.table_tags" in statement:
            raise DatabricksSqlError("unavailable")
        if "system.access.column_lineage" in statement:
            raise DatabricksSqlError("incomplete_results")
        return original(client, statement, *args, **kwargs)

    monkeypatch.setattr(DatabricksSqlClient, "execute", execute)
    run = run_sql(world)
    assert run.status == "partially_succeeded", run.error_message
    assert run.sql_warehouse_result is not None
    outcomes = {p.phase: p for p in run.sql_warehouse_result.phases}
    assert outcomes["tables"].status == "succeeded"
    assert outcomes["table_tags"].status == "unavailable"
    assert "column_lineage" not in outcomes
    assert (
        db.scalar(
            select(func.count())
            .select_from(SqlExtractionCheckpoint)
            .where(
                SqlExtractionCheckpoint.source_system_id == source.id,
                SqlExtractionCheckpoint.phase == "column_lineage",
            )
        )
        == 0
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(SqlExtractionPhase)
            .where(SqlExtractionPhase.run_id == run.id)
        )
        > 1
    )


def test_failed_context_does_not_attempt_optional_reads(world, runtime, monkeypatch):
    # Failed warehouse authentication is a prerequisite failure, not a partially successful metadata extraction.
    db, source, calls = setup_sql(world, monkeypatch)

    def denied(client, statement, parameters=None, **kwargs):
        calls.append(statement)
        raise DatabricksSqlError("authentication_failed")

    monkeypatch.setattr(DatabricksSqlClient, "execute", denied)
    run = run_sql(world)
    assert run.status == "failed"
    assert len(calls) == 1
    assert run.sql_warehouse_result is not None
    assert run.sql_warehouse_result.phases[0].status == "failed"
    assert all(
        phase.status == "disabled" for phase in run.sql_warehouse_result.phases[1:]
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(SqlExtractionCheckpoint)
            .where(SqlExtractionCheckpoint.source_system_id == source.id)
        )
        == 0
    )
