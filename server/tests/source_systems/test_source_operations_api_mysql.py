"""Secured source operations against an isolated PostgreSQL catalogue."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select
from sqlalchemy.exc import OperationalError

from app.assets.model import Asset, AssetRelationship, AssetType
from app.assets.service import _utcnow
from app.connectors.errors import ConnectorAuthenticationError
from app.connectors.models import ConnectionTestResult
from app.connectors.mysql.mapping import MySQLSyncPolicy
from app.core.credentials import decrypt_password
from app.core.database.session import SessionLocal, engine
from app.core.dependencies import get_current_user
from app.main import app
from app.source_systems import jobs, operations_service
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.users.model import User
from tests.asset_history_fixtures import delete_test_assets

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)
PASSWORD = "synthetic-api-password"
CONFIGURATION = {
    "connector_type": "mysql",
    "host": "metadata.example",
    "port": 3306,
    "username": "metadata_reader",
    "password": PASSWORD,
    "is_enabled": True,
}
client = TestClient(app)


@pytest.fixture(scope="module")
def operations_actor_id() -> int:
    # Committed scan receipts use a real account without claiming a sequence-owned ID.
    with SessionLocal() as db, db.begin():
        account = User(
            username=f"operations-{uuid4().hex}",
            email="",
            password="unused",
            role="admin",
        )
        db.add(account)
        db.flush()
        return account.id


@pytest.fixture
def context(operations_actor_id: int) -> Generator[tuple[int, list[User]], None, None]:
    actor = [User(id=operations_actor_id, role="admin")]
    app.dependency_overrides[get_current_user] = lambda: actor[0]
    with SessionLocal() as db, db.begin():
        code = f"api_{uuid4().hex[:12]}"
        source = SourceSystem(code=code, name=code, source_type="mysql")
        db.add(source)
        db.flush()
        source_id = source.id
    try:
        yield source_id, actor
    finally:
        app.dependency_overrides.clear()
        with SessionLocal() as db, db.begin():
            # Release this fixture’s active scan snapshot before removing the Source and owned policies.
            source = db.get_one(SourceSystem, source_id)
            source.active_scan_policy_id = None
            db.flush()
            ids = select(Asset.id).where(Asset.source_system_id == source_id)
            db.execute(
                delete(AssetRelationship).where(
                    AssetRelationship.source_asset_id.in_(ids)
                    | AssetRelationship.target_asset_id.in_(ids)
                )
            )
            connection = db.connection()
            delete_test_assets(connection, list(connection.scalars(ids)))
            for model in (
                SourceSystemSyncRun,
                SourceSystemSyncSchedule,
                SourceSystemConnection,
            ):
                db.execute(delete(model).where(model.source_system_id == source_id))
            db.execute(delete(SourceSystem).where(SourceSystem.id == source_id))


def configure(source_id: int):
    response = client.put(f"/source-systems/{source_id}/connection", json=CONFIGURATION)
    assert response.status_code == 200, response.text
    return response


@pytest.mark.parametrize("role", ["guest", "steward", "admin"])
def test_draft_connection_is_admin_only_and_does_not_persist(
    context, role, monkeypatch
) -> None:
    _, actor = context
    actor[0] = User(id=actor[0].id, role=role)
    registry = MagicMock()
    registry.create.return_value.test_connection.return_value = ConnectionTestResult(
        success=True,
        checked_at=_utcnow(),
        server_version="8.0.46",
        sanitized_message=PASSWORD,
    )
    monkeypatch.setattr(operations_service, "create_default_registry", lambda: registry)
    with SessionLocal() as db:
        before = db.scalar(select(func.count()).select_from(SourceSystemConnection))
    result = client.post("/source-systems/connection/test", json=CONFIGURATION)
    assert result.status_code == (200 if role == "admin" else 403)
    assert PASSWORD not in result.text
    with SessionLocal() as db:
        assert (
            db.scalar(select(func.count()).select_from(SourceSystemConnection))
            == before
        )
    if role != "admin":
        registry.create.assert_not_called()


def test_real_draft_connection_and_validation_redact_input(context) -> None:
    # Exercise the actual PostgreSQL test endpoint; synthetic MySQL cases retain connector coverage.
    url = engine.url
    response = client.post(
        "/source-systems/connection/test",
        json={
            "connector_type": "postgresql",
            "host": url.host,
            "port": url.port or 5432,
            "username": url.username,
            "password": url.password,
            "database_name": url.database,
            "ssl_mode": "disable",
        },
    )
    assert response.status_code == 200
    assert response.json()["success"]
    assert not {"password", "encrypted_password"} & response.json().keys()
    invalid = client.post(
        "/source-systems/connection/test", json={**CONFIGURATION, "port": 0}
    )
    assert invalid.status_code == 422
    assert PASSWORD not in invalid.text
    missing = client.post(
        "/source-systems/connection/test",
        json={key: value for key, value in CONFIGURATION.items() if key != "password"},
    )
    assert missing.status_code == 422
    app.dependency_overrides.clear()
    assert (
        client.post("/source-systems/connection/test", json=CONFIGURATION).status_code
        == 401
    )


ENDPOINTS = [
    ("get", "/connection", None),
    ("put", "/connection", CONFIGURATION),
    ("patch", "/connection", {"host": "changed.example"}),
    ("delete", "/connection", None),
    ("put", "/connection/password", {"password": PASSWORD}),
    ("post", "/connection/test", None),
    ("post", "/sync", None),
    ("get", "/sync-runs", None),
    ("get", "/sync-runs/1", None),
    ("get", "/schedule", None),
    ("put", "/schedule", {"is_enabled": True, "interval_minutes": 60}),
    ("delete", "/schedule", None),
]


@pytest.mark.parametrize(("method", "suffix", "body"), ENDPOINTS)
@pytest.mark.parametrize("role", ["steward", "user"])
def test_operations_require_administrator(context, role, method, suffix, body) -> None:
    source_id, actor = context
    actor[0] = User(id=actor[0].id, role=role)
    response = client.request(method, f"/source-systems/{source_id}{suffix}", json=body)
    assert response.status_code == 403
    assert PASSWORD not in response.text


@pytest.mark.parametrize(("method", "suffix", "body"), ENDPOINTS)
def test_operations_require_authentication(context, method, suffix, body) -> None:
    source_id, _ = context
    app.dependency_overrides.clear()
    response = client.request(method, f"/source-systems/{source_id}{suffix}", json=body)
    assert response.status_code == 401


def test_connection_round_trip_redaction_preservation_rotation_and_disable(
    context,
) -> None:
    source_id, _ = context
    response = configure(source_id)
    assert response.json()["credentials_configured"]
    assert (
        "password" not in response.json()
        and "encrypted_password" not in response.json()
    )
    with SessionLocal() as db:
        original = (
            db.scalars(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == source_id
                )
            )
            .one()
            .encrypted_password
        )
        assert original is not None
        assert (
            original != PASSWORD
            and decrypt_password(original).get_secret_value() == PASSWORD
        )
    put = client.put(
        f"/source-systems/{source_id}/connection",
        json={key: value for key, value in CONFIGURATION.items() if key != "password"},
    )
    assert put.status_code == 200 and put.json()["credential_version"] == 1
    # A host change cannot reuse a stored credential. DNS case changes preserve the identity.
    connection_path = f"/source-systems/{source_id}/connection"
    denied = client.patch(connection_path, json={"host": "new.example"})
    assert denied.status_code == 422
    assert "requires a new credential" in denied.json()["detail"]
    patch = client.patch(connection_path, json={"host": "METADATA.example"})
    assert patch.status_code == 200 and patch.json()["credential_version"] == 1
    with SessionLocal() as db:
        assert (
            db.scalars(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == source_id
                )
            )
            .one()
            .encrypted_password
            == original
        )
    rotated = client.put(
        f"/source-systems/{source_id}/connection/password",
        json={
            "password": "synthetic-rotated-password",
        },
    )
    assert rotated.status_code == 200 and rotated.json()["credential_version"] == 2
    read = client.get(f"/source-systems/{source_id}/connection")
    assert read.status_code == 200
    assert PASSWORD not in read.text and original not in read.text
    assert (
        client.delete(f"/source-systems/{source_id}/connection").json()["is_enabled"]
        is False
    )


@pytest.mark.parametrize(
    "body",
    [
        {"password": " "},
        {"password": None},
        {"password": PASSWORD, "connection_options_json": {"password": PASSWORD}},
        {"password": PASSWORD, "connection_options_json": {"init_command": PASSWORD}},
        {"password": PASSWORD, "port": -1},
    ],
)
def test_invalid_connection_payloads_are_redacted(context, body) -> None:
    source_id, _ = context
    response = client.put(
        f"/source-systems/{source_id}/connection", json={**CONFIGURATION, **body}
    )
    assert response.status_code == 422
    assert PASSWORD not in response.text
    assert all(error.get("input") is None for error in response.json()["detail"])
    assert (
        client.patch(
            f"/source-systems/{source_id}/connection", json={"password": PASSWORD}
        ).status_code
        == 422
    )


def test_health_tests_only_connect_and_persist_safe_status(
    context, monkeypatch
) -> None:
    source_id, _ = context
    configure(source_id)
    connector = MagicMock()
    connector.test_connection.return_value = ConnectionTestResult(
        success=True,
        checked_at=_utcnow(),
        server_version="8.0.46",
        latency_ms=5.0,
        sanitized_message=PASSWORD,
    )
    registry = MagicMock()
    registry.create.return_value = connector
    monkeypatch.setattr(operations_service, "create_default_registry", lambda: registry)
    response = client.post(f"/source-systems/{source_id}/connection/test")
    assert response.status_code == 200 and response.json()["success"]
    assert response.json()["server_version"] == "8.0.46"
    assert PASSWORD not in response.text
    connector.discover.assert_not_called()
    assert registry.create.call_args.kwargs["password"].get_secret_value() == PASSWORD
    detail = client.get(f"/source-systems/{source_id}").json()
    assert (
        detail["connection_health"] == "succeeded" and detail["last_connection_test_at"]
    )
    assert detail["latest_sync_run"] is None
    with SessionLocal() as db:
        connection = db.scalars(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == source_id
            )
        ).one()
        assert connection.last_connection_test_status == "succeeded"
        assert connection.last_connection_test_message is not None
        assert PASSWORD not in connection.last_connection_test_message


@pytest.mark.parametrize(
    "error", [ConnectorAuthenticationError(), RuntimeError(PASSWORD)]
)
def test_health_failure_is_sanitized(context, monkeypatch, caplog, error) -> None:
    source_id, _ = context
    configure(source_id)
    registry = MagicMock()
    registry.create.return_value.test_connection.side_effect = error
    monkeypatch.setattr(operations_service, "create_default_registry", lambda: registry)
    response = client.post(f"/source-systems/{source_id}/connection/test")
    assert response.status_code == 200 and not response.json()["success"]
    assert PASSWORD not in response.text + caplog.text
    assert (
        client.get(f"/source-systems/{source_id}").json()["connection_health"]
        == "failed"
    )


def test_health_does_not_overwrite_settings_changed_during_test(
    context, monkeypatch
) -> None:
    source_id, _ = context
    configure(source_id)
    registry = MagicMock()

    def test():
        # Simulate another administrator replacing the endpoint and credential during the health request.
        response = client.put(
            f"/source-systems/{source_id}/connection",
            json={
                **CONFIGURATION,
                "host": "changed.example",
                "password": "synthetic-changed-host-password",
            },
        )
        assert response.status_code == 200
        return ConnectionTestResult(success=True, checked_at=_utcnow())

    registry.create.return_value.test_connection.side_effect = test
    monkeypatch.setattr(operations_service, "create_default_registry", lambda: registry)
    response = client.post(f"/source-systems/{source_id}/connection/test")
    assert response.status_code == 409
    assert (
        client.get(f"/source-systems/{source_id}").json()["last_connection_test_at"]
        is None
    )


def test_manual_sync_is_durable_accepted_and_not_executed_in_request(
    context, monkeypatch
) -> None:
    source_id, _ = context
    configure(source_id)
    execution = MagicMock()
    monkeypatch.setattr(jobs, "run_source_system_sync", execution)
    response = client.post(f"/source-systems/{source_id}/sync")
    assert response.status_code == 202
    result = response.json()
    assert result["status"] == "queued" and result["trigger_type"] == "manual"
    assert result["started_at"] is None and result["assets_discovered"] == 0
    execution.assert_not_called()
    assert client.post(f"/source-systems/{source_id}/sync").status_code == 202
    with SessionLocal() as db, db.begin():
        run = db.get(SourceSystemSyncRun, result["id"])
        assert run is not None
        run.status = "running"
    assert client.post(f"/source-systems/{source_id}/sync").status_code == 202
    assert (
        client.get(f"/source-systems/{source_id}/sync-runs/{result['id']}").status_code
        == 200
    )


@pytest.mark.parametrize(
    "state", ["inactive", "disabled", "no_credentials", "invalid", "missing"]
)
def test_enqueue_rejects_unready_sources(context, state) -> None:
    source_id, _ = context
    if state != "missing":
        configure(source_id)
    with SessionLocal() as db, db.begin():
        if state == "inactive":
            source = db.get(SourceSystem, source_id)
            assert source is not None
            source.is_active = False
        elif state != "missing":
            connection = db.scalars(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == source_id
                )
            ).one()
            if state == "disabled":
                connection.is_enabled = False
            elif state == "no_credentials":
                connection.encrypted_password = None
            else:
                connection.host = ""
    response = client.post(f"/source-systems/{source_id}/sync")
    assert response.status_code == (404 if state == "missing" else 409)
    assert client.get(f"/source-systems/{source_id}/sync-runs").json()["total"] == 0


def test_concurrent_enqueue_accepts_distinct_requests(context) -> None:
    source_id, actor = context
    configure(source_id)
    barrier = Barrier(2)

    def enqueue(_):
        barrier.wait(timeout=5)
        with SessionLocal() as db:
            try:
                operations_service.request_manual_sync(source_id, db, actor[0])
                return 202
            except Exception as error:
                from fastapi import HTTPException

                if isinstance(error, HTTPException):
                    return error.status_code
                raise

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(enqueue, range(2))) == [202, 202]


def test_history_pagination_filter_and_source_ownership(context) -> None:
    source_id, _ = context
    with SessionLocal() as db, db.begin():
        runs = [
            SourceSystemSyncRun(
                source_system_id=source_id, trigger_type="manual", status=status
            )
            for status in ("succeeded", "failed", "succeeded")
        ]
        db.add_all(runs)
        db.flush()
        ids = [run.id for run in runs]
    response = client.get(f"/source-systems/{source_id}/sync-runs?offset=1&limit=1")
    assert response.status_code == 200 and response.json()["total"] == 3
    assert [item["id"] for item in response.json()["items"]] == [ids[1]]
    filtered = client.get(
        f"/source-systems/{source_id}/sync-runs?status=succeeded"
    ).json()
    assert filtered["total"] == 2
    assert [item["id"] for item in filtered["items"]] == [ids[2], ids[0]]
    assert (
        client.get(f"/source-systems/{source_id}/sync-runs?status=invalid").status_code
        == 422
    )
    assert (
        client.get(f"/source-systems/{source_id}/sync-runs?limit=101").status_code
        == 422
    )
    assert client.get(f"/source-systems/{source_id}/sync-runs/-1").status_code == 404
    with SessionLocal() as db, db.begin():
        code = f"other_{uuid4().hex[:12]}"
        source = SourceSystem(code=code, name=code, source_type="mysql")
        db.add(source)
        db.flush()
        other_id = source.id
    try:
        assert (
            client.get(f"/source-systems/{other_id}/sync-runs/{ids[0]}").status_code
            == 404
        )
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(delete(SourceSystem).where(SourceSystem.id == other_id))


def test_schedule_round_trip_and_disable(context) -> None:
    source_id, _ = context
    url = f"/source-systems/{source_id}/schedule"
    assert client.get(url).status_code == 404
    for payload in [
        {"is_enabled": True},
        {"is_enabled": True, "interval_minutes": 30, "cron_expression": "0 * * * *"},
        {"is_enabled": True, "interval_minutes": 0},
        {"is_enabled": True, "interval_minutes": 30, "timezone": "Not/AZone"},
    ]:
        assert client.put(url, json=payload).status_code == 422
    first = client.put(url, json={"is_enabled": True, "interval_minutes": 60})
    assert first.status_code == 200
    assert first.json()["next_run_at"] is not None
    cron = client.put(url, json={"is_enabled": True, "cron_expression": "0 * * * *"})
    assert cron.status_code == 200 and cron.json()["id"] == first.json()["id"]
    assert cron.json()["interval_minutes"] is None
    assert client.get(url).json()["is_enabled"]
    disabled = client.delete(url)
    assert disabled.status_code == 200 and not disabled.json()["is_enabled"]
    assert disabled.json()["cron_expression"] == "0 * * * *"


def test_detail_aggregates_do_not_bloat_lists(context) -> None:
    source_id, actor = context
    configure(source_id)
    stamp = _utcnow() - timedelta(hours=1)
    with SessionLocal() as db, db.begin():
        types = {row.code: row.id for row in db.scalars(select(AssetType))}
        parent = Asset(
            source_system_id=source_id, asset_type_id=types["table"], name="t"
        )
        child = Asset(
            source_system_id=source_id, asset_type_id=types["column"], name="id"
        )
        db.add_all([parent, child])
        db.flush()
        from app.assets.model import AssetRelationshipType

        contains = db.scalar(
            select(AssetRelationshipType.id).where(
                AssetRelationshipType.code == "contains"
            )
        )
        db.add(
            AssetRelationship(
                relationship_type_id=contains,
                source_asset_id=parent.id,
                target_asset_id=child.id,
            )
        )
        db.add(
            SourceSystemSyncRun(
                source_system_id=source_id,
                trigger_type="manual",
                status="succeeded",
                completed_at=stamp,
            )
        )
    actor[0] = User(id=actor[0].id, role="user")
    detail = client.get(f"/source-systems/{source_id}")
    assert detail.status_code == 200
    data = detail.json()
    # Catalogue readers see the inventory and completed scan without operational connection evidence.
    assert {
        "connection_configured",
        "credentials_configured",
        "connection_health",
        "last_connection_test_at",
        "active_sync_run",
        "next_scheduled_sync_at",
    }.isdisjoint(data)
    assert data["asset_count"] == 2 and data["asset_counts"] == {
        "catalog": 0,
        "database": 0,
        "schema": 0,
        "table": 1,
        "view": 0,
        "column": 1,
        "collection": 0,
        "field": 0,
        "volume": 0,
        "directory": 0,
        "file": 0,
    }
    assert data["relationship_count"] == 1 and data["sync_status"] == "succeeded"
    assert data["last_successful_sync_at"] and data["latest_sync_run"]
    # Public connector help can mention hosts; configured endpoint values and credentials remain private.
    assert (
        not {
            "host",
            "username",
            "password",
            "encrypted_password",
            "database_name",
        }
        & data.keys()
    )
    assert CONFIGURATION["host"] not in detail.text and PASSWORD not in detail.text
    listing = client.get("/source-systems").json()
    assert all(
        "asset_counts" not in item and "latest_sync_run" not in item
        for item in listing["items"]
    )
    # The same inventory still includes connection status for an authorized operator.
    actor[0] = User(id=actor[0].id, role="admin")
    operator_detail = client.get(f"/source-systems/{source_id}")
    assert operator_detail.status_code == 200
    operator_data = operator_detail.json()
    assert (
        operator_data["connection_configured"]
        and operator_data["credentials_configured"]
    )
    assert operator_data["connection_health"] == "untested"
    assert operator_data["asset_counts"] == data["asset_counts"]
    assert operator_data["relationship_count"] == data["relationship_count"]
    assert (
        CONFIGURATION["host"] not in operator_detail.text
        and PASSWORD not in operator_detail.text
    )


def test_worker_consumes_persisted_queued_run(context, monkeypatch) -> None:
    source_id, _ = context
    configure(source_id)
    run_id = client.post(f"/source-systems/{source_id}/sync").json()["id"]
    execute = MagicMock()
    monkeypatch.setattr(jobs, "run_source_system_sync", execute)
    assert jobs.process_next_sync()
    execute.assert_called_once_with(run_id)


def test_openapi_exposes_write_only_secrets_and_scan_cancellation() -> None:
    # Managers can cancel durable scans without exposing stored credentials in read contracts.
    document = app.openapi()
    schemas = document["components"]["schemas"]
    for name in ("SourceSystemConnectionCreate", "SourceSystemPasswordReplace"):
        assert schemas[name]["properties"]["password"]["writeOnly"]
    for name in (
        "SourceSystemConnectionRead",
        "SourceSystemDetailRead",
        "SourceSystemSyncRunRead",
    ):
        assert "password" not in schemas[name]["properties"]
        assert "encrypted_password" not in schemas[name]["properties"]
    cancellation = document["paths"][
        "/source-systems/{system_id}/sync-runs/{run_id}/cancel"
    ]["post"]
    assert cancellation["responses"]["200"]["content"]["application/json"][
        "schema"
    ] == {"$ref": "#/components/schemas/ScanProgressRead"}


def test_detail_uses_bounded_grouped_queries_and_empty_health_defaults(context) -> None:
    source_id, _ = context
    statements = []

    def record(
        connection, cursor, statement, parameters, execution_context, executemany
    ):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.get(f"/source-systems/{source_id}")
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200
    # Allow one experience lookup alongside the existing eight-read detail budget.
    # The optional count also uses a SAVEPOINT and release to isolate a count failure.
    assert sum("FROM application_feature_scope" in sql for sql in statements) == 1
    assert len([sql for sql in statements if sql.startswith("SELECT")]) <= 9
    assert len(statements) <= 11
    assert any("GROUP BY" in statement for statement in statements)
    data = response.json()
    assert not data["connection_configured"] and not data["credentials_configured"]
    assert data["connection_health"] == "not_configured"
    assert data["sync_status"] is None and data["latest_sync_run"] is None


def test_health_invalid_encryption_configuration_is_safe(context, monkeypatch) -> None:
    source_id, _ = context
    configure(source_id)
    monkeypatch.setenv("ENCRYPTION_KEY", "invalid")
    response = client.post(f"/source-systems/{source_id}/connection/test")
    assert response.status_code == 503
    assert PASSWORD not in response.text


def test_enqueue_failure_rolls_back_and_returns_sanitized_error(
    context, monkeypatch, caplog
) -> None:
    caplog.set_level("INFO", logger="app.source_systems.scan_logging")
    source_id, _ = context
    configure(source_id)

    def fail(source, db, *, requested_scope=None, **_request_context):
        # Even a failed enqueue using the scoped contract must roll back its provisional run.
        db.add(SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual"))
        db.flush()
        raise OperationalError("synthetic SQL", {}, RuntimeError(PASSWORD))

    monkeypatch.setattr(operations_service, "enqueue_source_sync", fail)
    response = client.post(f"/source-systems/{source_id}/sync")
    assert response.status_code == 503 and PASSWORD not in response.text
    assert not any(row.msg == "scan.queued" for row in caplog.records)
    assert client.get(f"/source-systems/{source_id}/sync-runs").json()["total"] == 0


def test_worker_skips_sources_with_running_jobs_and_handles_claim_race(
    context, monkeypatch
) -> None:
    from fastapi import HTTPException

    source_id, _ = context
    with SessionLocal() as db, db.begin():
        queued = SourceSystemSyncRun(source_system_id=source_id, trigger_type="manual")
        running = SourceSystemSyncRun(
            source_system_id=source_id, trigger_type="manual", status="running"
        )
        db.add_all([queued, running])
        db.flush()
        running_id = running.id
    execute = MagicMock()
    monkeypatch.setattr(jobs, "run_source_system_sync", execute)
    assert not jobs.process_next_sync()
    execute.assert_not_called()
    with SessionLocal() as db, db.begin():
        run = db.get(SourceSystemSyncRun, running_id)
        assert run is not None
        run.status = "failed"
    execute.side_effect = HTTPException(status_code=409)
    assert not jobs.process_next_sync()
    execute.assert_called_once()


def test_worker_executes_accepted_run_outside_the_request(context, monkeypatch) -> None:
    from app.connectors.models import DiscoveryBatch

    source_id, _ = context
    configure(source_id)
    accepted = client.post(f"/source-systems/{source_id}/sync")
    assert accepted.status_code == 202 and accepted.json()["status"] == "queued"
    registry = MagicMock()
    registry.registered_types.return_value = ("mysql",)
    registry.create_sync_policy.side_effect = lambda _, **kwargs: MySQLSyncPolicy(
        **kwargs
    )
    registry.create.return_value.discover.return_value = iter(
        [DiscoveryBatch(is_complete=True)]
    )
    monkeypatch.setattr(
        "app.source_systems.sync_service.create_default_registry", lambda: registry
    )
    assert jobs.process_next_sync()
    result = client.get(
        f"/source-systems/{source_id}/sync-runs/{accepted.json()['id']}"
    )
    assert result.status_code == 200 and result.json()["status"] == "succeeded"
    assert result.json()["started_at"] and result.json()["completed_at"]
    assert client.post(f"/source-systems/{source_id}/sync").status_code == 202


def test_worker_cli_once_does_not_spawn_an_api_or_loop(monkeypatch) -> None:
    from scripts import sync_worker

    process = MagicMock(return_value=False)
    monkeypatch.setattr(sync_worker, "process_next_sync", process)
    monkeypatch.setattr("sys.argv", ["sync_worker", "--once"])
    sync_worker.main()
    assert process.call_count == 1
    assert process.call_args.kwargs["settings"].worker_poll_seconds > 0
    assert callable(process.call_args.kwargs["should_stop"])


def test_manual_source_rejects_scan_and_schedule_requests(context) -> None:
    source_id, _ = context
    url = f"/source-systems/{source_id}"
    # An unconfigured source can be marked Manual through the normal source API.
    response = client.patch(url, json={"source_type": "manual"})
    assert response.status_code == 200
    assert response.json()["source_type"] == "manual"

    capabilities = client.get(
        "/authorization/capabilities",
        params={"resource_type": "source_system", "resource_id": source_id},
    )
    assert capabilities.status_code == 200
    assert capabilities.json()["edit"] and not capabilities.json()["scan"]
    assert client.put(f"{url}/connection", json=CONFIGURATION).status_code == 422
    assert client.get(f"{url}/connection").status_code == 404

    for suffix in ("/sync", "/sync?trigger=api", "/discovery-jobs"):
        response = client.post(f"{url}{suffix}")
        assert response.status_code == 422
        assert (
            "Manual source systems do not support scanning" in response.json()["detail"]
        )

    response = client.put(
        f"{url}/schedule", json={"is_enabled": True, "interval_minutes": 60}
    )
    assert response.status_code == 422
    assert "Manual source systems" in response.json()["detail"]
    assert client.get(f"{url}/schedule").status_code == 404

    # Unsupported requests never create operational history or durable work.
    assert client.get(f"{url}/sync-runs").json()["items"] == []


@pytest.mark.parametrize(
    ("stored", "lookup"),
    [
        ("metadata.example", "METADATA.EXAMPLE."),
        ("192.0.2.10", "192.0.2.10"),
        ("2001:db8::1", "[2001:0DB8:0:0:0:0:0:1]"),
    ],
)
def test_registration_host_check_is_advisory_and_authorized(context, stored, lookup):
    # Registration reports equivalent addresses without revealing the matching Source system.
    source_id, actor = context
    response = client.put(
        f"/source-systems/{source_id}/connection",
        json={**CONFIGURATION, "host": stored},
    )
    assert response.status_code == 200
    path = "/source-systems/host-check"
    result = client.post(path, json={"host": lookup})
    assert result.status_code == 200
    assert result.json() == {"already_registered": True}
    assert result.headers["Cache-Control"] == "no-store"
    assert client.post(path, json={"host": "unknown.example"}).json() == {
        "already_registered": False
    }
    assert (
        client.post(path, json={"host": "https://metadata.example"}).status_code == 422
    )
    actor[0] = User(id=actor[0].id, role="guest")
    assert client.post(path, json={"host": lookup}).status_code == 403
