"""Pure scope and historical-window checks protect SQL enrichment persistence."""

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import cast
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.connectors.models import DiscoveryScope
from app.source_systems.model import SourceSystem
from app.source_systems.scan_evaluator import EvaluationPolicy
from app.source_systems.scan_schemas import PolicyInput
from app.source_systems.sync_service import RunContext
from app.unity_catalog.connector.mapping import UnityCatalogSyncPolicy, qualified_name
from app.unity_catalog.lineage import persistence as lineage_persistence
from app.unity_catalog.sql_warehouse import persistence
from app.unity_catalog.sql_warehouse.client import DatabricksSqlError
from app.unity_catalog.sql_warehouse.schemas import SqlPhaseOutcome
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.unity_catalog.test_runtime_worker import runtime as runtime

START = datetime(2026, 11, 29, 10)
END = datetime(2026, 11, 29, 11)


def context(scope: DiscoveryScope | None = None) -> RunContext:
    # A small context exercises the actual canonical parser and evaluator without opening a database.
    requested = scope or DiscoveryScope()
    return cast(
        RunContext,
        SimpleNamespace(
            policy=UnityCatalogSyncPolicy("fixture", requested, {}),
            scope=requested,
            evaluation=EvaluationPolicy(PolicyInput(default_scan_action="include")),
            source_domain_id=None,
            namespace_kinds=("catalog", "schema"),
            source_id=1,
            run_id=7,
            connection_key="fixture-connection",
            lease=MagicMock(),
        ),
    )


def test_schema_selection_uses_exact_namespace_not_catalog_name():
    # A catalog named sales cannot grant a different schema through a substring match.
    source = SourceSystem(
        id=1, code="fixture", name="Fixture", source_type="unity_catalog"
    )
    kind = AssetType(code="table", name="Table")
    asset = Asset(
        name="records",
        asset_type=kind,
        origin="discovered",
        scan_eligible=True,
        status="active",
        external_qualified_name=qualified_name(
            "fixture", "sales", "outside", "records"
        ),
    )
    requested = context(DiscoveryScope(schemas=("sales",)))
    assert not persistence.eligible(asset, source, requested)
    asset.external_qualified_name = qualified_name(
        "fixture", "sales", "sales", "records"
    )
    assert persistence.eligible(asset, source, requested)


def test_escaped_schema_names_use_canonical_decoding():
    # Names containing spaces retain exact scope semantics after URI encoding.
    source = SourceSystem(
        id=1, code="fixture", name="Fixture", source_type="unity_catalog"
    )
    asset = Asset(
        name="records",
        asset_type=AssetType(code="table", name="Table"),
        origin="discovered",
        scan_eligible=True,
        status="active",
        external_qualified_name=qualified_name(
            "fixture", "main", "sales data", "records"
        ),
    )
    assert persistence.eligible(
        asset, source, context(DiscoveryScope(schemas=("sales data",)))
    )
    asset.external_qualified_name = qualified_name(
        "another_source", "main", "sales data", "records"
    )
    assert not persistence.eligible(asset, source, context())


@pytest.mark.parametrize(
    "event_time",
    [None, "", "not-a-timestamp", "2026-11-29T09:59:59Z", "2026-11-29T11:00:00Z"],
)
def test_invalid_historical_rows_are_rejected_before_writes(event_time):
    # A missing, malformed or out-of-window event must not authorize evidence or a checkpoint.
    row = {"event_time": event_time}
    db = MagicMock(spec=Session)
    outcome = SqlPhaseOutcome(phase="table_lineage", status="succeeded")
    with pytest.raises(DatabricksSqlError, match="incomplete_results"):
        lineage_persistence.lineage(
            db,
            context(),
            "table_lineage",
            [row],
            outcome,
            window_start=START,
            window_end=END,
        )
    assert not db.mock_calls


def test_offsets_normalize_to_utc_and_receipt_bounds_are_half_open():
    # Equivalent provider timestamp spellings represent one instant and the upper endpoint stays exclusive.
    assert persistence.event_times(
        [{"event_time": "2026-11-29T12:30:00+02:00"}], START, END
    ) == [datetime(2026, 11, 29, 10, 30)]
    assert persistence.event_times(
        [{"event_time": "2026-11-29T10:00:00Z"}],
        START.replace(tzinfo=UTC),
        END.replace(tzinfo=UTC),
    ) == [START]
    with pytest.raises(DatabricksSqlError):
        persistence.event_times([], END, START)


@pytest.mark.parametrize(
    "row",
    [
        {
            "event_time": "2026-11-29T10:30:00Z",
            "service_name": "other",
            "catalog_name": "main",
        },
        {"event_time": "2026-11-29T10:30:00Z", "service_name": "unityCatalog"},
    ],
)
def test_audit_requires_scoped_unity_catalog_metadata(row):
    # A remote predicate is not a substitute for validating the row's catalog and service at persistence.
    db = MagicMock(spec=Session)
    with pytest.raises(DatabricksSqlError):
        persistence.audit(
            db,
            context(),
            [row],
            SqlPhaseOutcome(phase="audit", status="succeeded"),
            window_start=START,
            window_end=END,
        )
    assert not db.mock_calls


def test_audit_minimizes_sensitive_payload_and_rechecks_catalog(monkeypatch):
    # Even malformed provider responses cannot store another catalog or raw actor/request/response fields.
    monkeypatch.setattr(
        persistence,
        "asset_index",
        lambda *args, **kwargs: {qualified_name("fixture", "main"): MagicMock()},
    )
    db = MagicMock(spec=Session)
    db.get.return_value = None
    row: persistence.Row = {
        "event_time": "2026-11-29T12:30:00+02:00",
        "catalog_name": "main",
        "service_name": "unityCatalog",
        "action_name": "createTable",
        "request_id": "synthetic-request",
        "user_identity": '{"email":"private@example.invalid"}',
        "request_params": "secret-token-and-business-sql",
        "response": "sensitive-provider-body",
    }
    outcome = SqlPhaseOutcome(phase="audit", status="succeeded")
    persistence.audit(db, context(), [row], outcome, window_start=START, window_end=END)
    event = db.add.call_args.args[0]
    assert event.event_time == datetime(2026, 11, 29, 10, 30)
    assert event.context["event_time"] == "2026-11-29T10:30:00"
    assert "actor_fingerprint" in event.context
    assert all(
        private not in str(event.context)
        for private in ("private@example.invalid", "secret-token", "sensitive-provider")
    )
    db.reset_mock()
    outcome = SqlPhaseOutcome(phase="audit", status="succeeded")
    persistence.audit(
        db,
        context(),
        [{**row, "catalog_name": "excluded"}],
        outcome,
        window_start=START,
        window_end=END,
    )
    db.add.assert_not_called()
    assert outcome.unresolved == 1 and outcome.matched == 0


def test_worker_column_lineage_and_audit_are_scoped_and_idempotent(
    world, runtime, monkeypatch
):
    # The existing worker validates actual column relationships and retains only minimized in-scope audit events.
    from datetime import timedelta

    from sqlalchemy import func, select

    from app.source_systems.lineage_model import SourceLineageObservation
    from app.source_systems.model import SourceSystemConnection
    from app.unity_catalog.sql_warehouse.client import DatabricksSqlClient
    from app.unity_catalog.sql_warehouse.model import DatabricksAuditEvent
    from tests.unity_catalog.test_sql_warehouse_worker import run_sql, setup_sql

    db, source, _ = setup_sql(world, monkeypatch)
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    assert stored is not None
    source.import_lineage = False
    stored.connection_options_json = {
        **stored.connection_options_json,
        "sql_audit": True,
    }
    db.commit()
    original = DatabricksSqlClient.execute
    when = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()

    def execute(client, statement, *args, **kwargs):
        # Controlled provider rows exercise the real fence, checkpoint, shared relationship validation and persistence.
        if "system.access.column_lineage" in statement:
            return [
                {
                    "source_table_catalog": "main",
                    "source_table_schema": "sales",
                    "source_table_name": "first",
                    "source_column_name": "id",
                    "target_table_catalog": "main",
                    "target_table_schema": "sales",
                    "target_table_name": "report",
                    "target_column_name": "id",
                    "event_id": "column-event",
                    "event_time": when,
                }
            ]
        if "system.access.audit" in statement:
            row = {
                "event_time": when,
                "service_name": "unityCatalog",
                "catalog_name": "main",
                "request_id": "audit-event",
                "user_identity": "sensitive-actor",
                "request_params": "sensitive-sql",
                "response": "sensitive-response",
            }
            return [row, {**row, "catalog_name": "excluded"}]
        return original(client, statement, *args, **kwargs)

    monkeypatch.setattr(DatabricksSqlClient, "execute", execute)
    first = run_sql(world)
    stored.connection_options_json = {
        **stored.connection_options_json,
        "import_runtime_lineage": True,
    }
    db.commit()
    from tests.unity_catalog.test_standalone_lineage import run_lineage

    lineage_run = run_lineage(world)
    assert lineage_run.status == "succeeded", lineage_run.error_message
    assert first.status == "succeeded", first.error_message
    columns = list(
        db.scalars(
            select(SourceLineageObservation).where(
                SourceLineageObservation.source_system_id == source.id,
                SourceLineageObservation.provider == "databricks_sql_column_lineage",
            )
        )
    )
    assert len(columns) == 1
    upstream = db.get(Asset, columns[0].upstream_asset_id)
    downstream = db.get(Asset, columns[0].downstream_asset_id)
    assert upstream is not None and downstream is not None
    assert upstream.asset_type.code == downstream.asset_type.code == "column"
    audits = list(
        db.scalars(
            select(DatabricksAuditEvent).where(
                DatabricksAuditEvent.source_system_id == source.id
            )
        )
    )
    assert len(audits) == 1
    assert "actor_fingerprint" in audits[0].context
    assert "sensitive-" not in str(audits[0].context)
    db.rollback()
    second = run_sql(world)
    assert run_lineage(world).status == "succeeded"
    assert second.status == "succeeded", second.error_message
    assert (
        db.scalar(
            select(func.count())
            .select_from(SourceLineageObservation)
            .where(
                SourceLineageObservation.source_system_id == source.id,
                SourceLineageObservation.provider == "databricks_sql_column_lineage",
            )
        )
        == 1
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(DatabricksAuditEvent)
            .where(DatabricksAuditEvent.source_system_id == source.id)
        )
        == 1
    )


def test_worker_invalid_window_preserves_checkpoint(world, runtime, monkeypatch):
    # Malformed event rows cannot certify historical coverage while successful structural phases remain available.
    from sqlalchemy import func, select

    from app.source_systems.model import SourceSystemConnection
    from app.unity_catalog.sql_warehouse.client import DatabricksSqlClient
    from app.unity_catalog.sql_warehouse.model import SqlExtractionCheckpoint
    from tests.unity_catalog.test_sql_warehouse_worker import setup_sql
    from tests.unity_catalog.test_standalone_lineage import run_lineage

    db, source, _ = setup_sql(world, monkeypatch)
    stored = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    stored.connection_options_json = {
        **stored.connection_options_json,
        "import_runtime_lineage": True,
    }
    db.commit()
    original = DatabricksSqlClient.execute

    def execute(client, statement, *args, **kwargs):
        # A provider can misbehave despite a correct SQL WHERE clause; validate again before checkpoint commit.
        if "system.access.column_lineage" in statement:
            return [{"event_time": "1900-01-01T00:00:00Z"}]
        return original(client, statement, *args, **kwargs)

    monkeypatch.setattr(DatabricksSqlClient, "execute", execute)
    run = run_lineage(world)
    assert run.status == "partially_succeeded", run.error_message
    assert run.sql_warehouse_result is not None
    outcomes = {phase.phase: phase for phase in run.sql_warehouse_result.phases}
    assert outcomes["table_lineage"].status == "succeeded"
    assert outcomes["column_lineage"].status == "limited"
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


def test_file_page_replay_rejects_changed_provider_payload(monkeypatch):
    # A reused page number cannot silently skip different file entries after a worker restart.
    from app.source_systems import sync_service
    from app.unity_catalog.connector.volumes import entry_asset
    from app.unity_catalog.sql_warehouse import file_persistence
    from app.unity_catalog.sql_warehouse.model import SqlExtractionPhase

    ctx = context()
    volume = qualified_name("fixture", "main", "sales") + "/@volume/files"
    item = entry_asset(
        volume, {"name": "first.txt", "is_directory": False}, relationships=True
    )
    payload_key = persistence.fingerprint(
        [ctx.connection_key, [item.model_dump(mode="json")]]
    )
    receipt = SqlExtractionPhase(
        run_id=ctx.run_id, phase="page", scope_key=payload_key, outcome={"matched": 1}
    )
    db = MagicMock(spec=Session)
    db.info = {}
    db.__enter__.return_value = db
    db.get.return_value = receipt
    monkeypatch.setattr(sync_service, "_running", lambda *args, **kwargs: MagicMock())
    assert file_persistence.apply_page(ctx, lambda: db, [item], volume, 0) == 1
    db.add.assert_not_called()
    changed = entry_asset(
        volume, {"name": "replacement.txt", "is_directory": False}, relationships=True
    )
    with pytest.raises(DatabricksSqlError, match="incomplete_results"):
        file_persistence.apply_page(ctx, lambda: db, [changed], volume, 0)
    db.add.assert_not_called()
