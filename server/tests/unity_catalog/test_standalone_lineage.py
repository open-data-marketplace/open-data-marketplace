"""Independent lineage jobs preserve common Assets and isolate structural scans."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.assets.model import Asset
from app.connectors.errors import ConnectorRateLimitError
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.lineage_model import SourceLineageObservation
from app.source_systems.model import SourceSystemConnection
from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.sql_warehouse.client import (
    DatabricksSqlClient,
    DatabricksSqlError,
)
from app.unity_catalog.sql_warehouse.model import SqlExtractionCheckpoint
from tests.connectors.unity_catalog.test_unity_identity_mysql import item, scan
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.unity_catalog.test_runtime_worker import runtime as runtime


def run_lineage(world):
    # Use the real queue and worker without invoking structural discovery.
    db, factory, actor, source, _ = world
    run = enqueue_source_sync(source, db, job_kind="lineage", requested_by_id=actor.id)
    db.commit()
    result = run_source_system_sync(run.id, session_factory=factory)
    db.expire_all()
    return result


def setup_lineage(world):
    # Existing identities are eligible across independent runs without refreshing observation timestamps.
    scan(world)
    db, _, _, source, _ = world
    source.import_lineage = False
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    stored.connection_options_json = {
        **stored.connection_options_json,
        "sql_enrichment_enabled": False,
    }
    db.commit()
    return db, source, stored


def test_sql_lineage_independent_of_enrichment_and_replay(world, runtime, monkeypatch):
    db, source, _ = setup_lineage(world)
    before = {
        a.id: (a.external_id, a.last_seen_at)
        for a in db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    }
    statements = []
    event_time = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()

    def execute(client, statement, parameters=None, **kwargs):
        # Only provider responses are controlled; policies, writes and checkpoints use real PostgreSQL.
        statements.append(statement)
        if "current_user()" in statement:
            return [
                {
                    "current_user": "fixture",
                    "current_catalog": "main",
                    "current_schema": "sales",
                }
            ]
        row = {
            "source_table_catalog": "main",
            "source_table_schema": "sales",
            "source_table_name": "first",
            "target_table_catalog": "main",
            "target_table_schema": "sales",
            "target_table_name": "report",
            "event_time": event_time,
            "event_id": "fixture-event",
        }
        if "column_lineage" in statement:
            row.update(source_column_name="id", target_column_name="id")
        return [row]

    monkeypatch.setattr(DatabricksSqlClient, "execute", execute)
    first = run_lineage(world)
    assert first.status == "succeeded", first.error_message
    assert first.sql_warehouse_result is not None
    assert {p.phase for p in first.sql_warehouse_result.phases} == {
        "context",
        "table_lineage",
        "column_lineage",
    }
    assert not any("information_schema" in statement for statement in statements)
    evidence = list(
        db.scalars(
            select(SourceLineageObservation).where(
                SourceLineageObservation.source_system_id == source.id
            )
        )
    )
    assert {e.provider for e in evidence} == {
        "databricks_sql_table_lineage",
        "databricks_sql_column_lineage",
    }
    identities = {e.id for e in evidence}
    db.rollback()
    assert run_lineage(world).status == "succeeded"
    assert (
        set(
            db.scalars(
                select(SourceLineageObservation.id).where(
                    SourceLineageObservation.source_system_id == source.id
                )
            )
        )
        == identities
    )
    assert {
        a.id: (a.external_id, a.last_seen_at)
        for a in db.scalars(select(Asset).where(Asset.source_system_id == source.id))
    } == before
    assert (
        db.scalar(
            select(func.count())
            .select_from(SqlExtractionCheckpoint)
            .where(SqlExtractionCheckpoint.source_system_id == source.id)
        )
        == 2
    )


def test_rest_lineage_standalone_without_sql(world, runtime, monkeypatch):
    db, source, stored = setup_lineage(world)
    source.import_lineage = True
    stored.connection_options_json = {"authentication": "bearer", "protocol": "https"}
    db.commit()
    calls = []

    def get_table(client, name):
        # Re-read provider identities before trusting dependencies between retained Assets.
        calls.append(name)
        return (
            item()
            if name.endswith("first")
            else item("report", "B", "VIEW", dependencies=("main.sales.first",))
        )

    monkeypatch.setattr(UnityCatalogRestClient, "get_table", get_table)
    result = run_lineage(world)
    assert result.status == "succeeded", result.error_message
    assert result.lineage_result is not None and result.lineage_result.complete
    assert result.sql_warehouse_result is None
    assert calls
    assert (
        db.scalar(
            select(func.count())
            .select_from(SourceLineageObservation)
            .where(SourceLineageObservation.source_system_id == source.id)
        )
        == 1
    )


@pytest.mark.parametrize("endpoint_exists", [True, False])
def test_rest_lineage_reports_saved_work_after_provider_error(
    world, runtime, monkeypatch, endpoint_exists
):
    db, source, stored = setup_lineage(world)
    source.import_lineage = True
    stored.connection_options_json = {"authentication": "bearer", "protocol": "https"}
    db.commit()

    def get_table(client, name):
        # A later detail read hits the quota after the provider reports a dependency.
        if name.endswith("first"):
            endpoint = "report" if endpoint_exists else "missing"
            return item(dependencies=(f"main.sales.{endpoint}",))
        raise ConnectorRateLimitError()

    monkeypatch.setattr(UnityCatalogRestClient, "get_table", get_table)
    result = run_lineage(world)
    assert result.status == ("partially_succeeded" if endpoint_exists else "failed")
    outcome = result.lineage_result
    assert outcome is not None
    assert outcome.status == "unavailable" and not outcome.complete
    assert outcome.diagnostics == ["provider_rate_limited"]
    assert outcome.relationships_created == int(endpoint_exists)
    assert outcome.unresolved_endpoints == int(not endpoint_exists)
    if endpoint_exists:
        # A retry that refreshes evidence still saves work, without creating a duplicate.
        replay = run_lineage(world)
        assert replay.status == "partially_succeeded"
        assert replay.lineage_result is not None
        assert replay.lineage_result.relationships_created == 0
        assert replay.lineage_result.relationships_refreshed == 1


def test_failed_lineage_does_not_advance_checkpoint(world, runtime, monkeypatch):
    db, source, _ = setup_lineage(world)

    def execute(client, statement, parameters=None, **kwargs):
        # Permission failure preserves the retained window and existing Assets for a later retry.
        if "current_user()" in statement:
            return [
                {
                    "current_user": "fixture",
                    "current_catalog": "main",
                    "current_schema": "sales",
                }
            ]
        raise DatabricksSqlError("permission_denied")

    monkeypatch.setattr(DatabricksSqlClient, "execute", execute)
    result = run_lineage(world)
    assert result.status == "partially_succeeded"
    assert result.sql_warehouse_result is not None
    assert [p.status for p in result.sql_warehouse_result.phases[1:]] == [
        "permission_denied",
        "permission_denied",
    ]
    assert not db.scalar(
        select(func.count())
        .select_from(SqlExtractionCheckpoint)
        .where(SqlExtractionCheckpoint.source_system_id == source.id)
    )
