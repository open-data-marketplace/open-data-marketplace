"""Durable aggregate history covers scans, immediate inventories and picker failures."""

# ruff: noqa: F811

from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorPermissionError,
    ConnectorTimeoutError,
)
from app.connectors.models import DiscoveryBatch, DiscoveryEnumeration
from app.core.database.session import SessionLocal
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_diagnostics import (
    exception_code,
    failure_message,
    safe_code,
)
from app.source_systems.scan_history import (
    add_diagnostic,
    begin_listing,
    ensure_scan_operation,
    finish_listing,
    record_batch_diagnostics,
    recover_listings,
)
from app.source_systems.scan_history_model import ScanDiagnostic, ScanOperation
from app.source_systems.scan_history_service import history
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.users.model import User
from tests.source_systems.test_source_setup_catalogs_mysql import configured, unity  # noqa: F401
from tests.source_systems.test_sync_orchestration_mysql import context as scan_context  # noqa: F401


@pytest.fixture(scope="module", autouse=True)
def history_catalogue(mysql_catalogue):
    # Cross-module fixture data and explicit user IDs cannot leak into this module's operational receipts.
    yield mysql_catalogue


@pytest.mark.parametrize(
    "error,code",
    [
        (ConnectorAuthenticationError(), "authentication_failed"),
        (ConnectorPermissionError(), "permission_denied"),
        (ConnectorTimeoutError(), "request_timeout"),
    ],
)
def test_listing_failure_is_committed_before_http_error(
    configured, monkeypatch, error, code
):  # noqa: F811
    # A provider failure after a successful first page must retain a failed receipt but publish no partial inventory.
    client, context, actor_id = configured
    unity(context)
    calls = []

    def page(_self, path, query, **_kwargs):
        calls.append(path)
        with SessionLocal() as db:
            pending = db.scalar(
                select(ScanOperation).where(
                    ScanOperation.source_system_id == context.source_id
                )
            )
            assert (
                pending and pending.status == "running" and pending.completed_at is None
            )
        if query.get("page_token"):
            error.args = ("private-catalog private-token https://private-source",)
            raise error
        return {
            "catalogs": [{"name": "private-catalog", "id": "private-id"}],
            "next_page_token": "next-private-token",
        }

    monkeypatch.setattr(UnityCatalogRestClient, "_get", page)
    response = client.post(f"/source-systems/{context.source_id}/catalog-discovery")
    assert response.status_code == 502 and len(calls) == 2
    assert response.headers["x-scan-operation-id"]
    assert response.headers["x-scan-correlation-id"]
    assert "private-" not in response.text
    result = client.get(f"/source-systems/{context.source_id}/scan-history").json()
    row = result["items"][0]
    assert result["total"] == 1 and row["status"] == "failed"
    assert row["error_code"] == code and row["requested_by_id"] == actor_id
    assert row["started_at"] and row["completed_at"] and row["execution_seconds"] >= 0
    assert row["inventory_complete"] is False and row["counts"] == {}
    assert row["errors"] == 1 and len(row["diagnostics"]) == 1
    assert row["action"] and row["correlation_id"] and row["configuration_revision"]
    assert "private-" not in str(row)
    with SessionLocal() as db:
        assert not db.scalar(
            select(func.count(SourceSystemSyncRun.id)).where(
                SourceSystemSyncRun.source_system_id == context.source_id
            )
        )


def test_catalog_picker_receipt_does_not_touch_queue(configured, monkeypatch):  # noqa: F811
    # A list used by configuration remains independent of any queued metadata scan.
    client, context, _ = configured
    unity(context)
    queued = context.enqueue()
    monkeypatch.setattr(
        UnityCatalogRestClient,
        "_get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(ConnectorAuthenticationError()),
    )
    response = client.get(
        f"/source-systems/{context.source_id}/marketplace-catalogs/available"
    )
    assert response.status_code == 502
    rows = client.get(
        f"/source-systems/{context.source_id}/scan-history?operation=catalog_listing&status=failed"
    ).json()["items"]
    assert len(rows) == 1 and rows[0]["error_code"] == "authentication_failed"
    with SessionLocal() as db:
        assert db.get_one(SourceSystemSyncRun, queued).status == "queued"


def test_empty_catalog_listing_is_successful_and_linked_once(configured, monkeypatch):  # noqa: F811
    # Empty visibility is a complete listing, not evidence of authentication failure or full metastore access.
    client, context, _ = configured
    unity(context)
    monkeypatch.setattr(
        UnityCatalogRestClient, "_get", lambda *_args, **_kwargs: {"catalogs": []}
    )
    response = client.post(f"/source-systems/{context.source_id}/catalog-discovery")
    assert response.status_code == 200, response.text
    page = client.get(f"/source-systems/{context.source_id}/scan-history").json()
    assert page["total"] == 1
    row = page["items"][0]
    assert row["run_id"] == response.json()["id"] and row["status"] == "succeeded"
    assert (
        row["counts"]["catalogs_discovered"] == 0 and row["inventory_complete"] is True
    )


def test_diagnostics_group_without_names_and_rollback_with_batch(scan_context):  # noqa: F811
    # Thousands of failures occupy one category; a rolled-back checkpoint contributes nothing.
    identifier = scan_context.enqueue()
    with SessionLocal() as db, db.begin():
        run = db.get_one(SourceSystemSyncRun, identifier)
        operation = ensure_scan_operation(db, run)
        for _ in range(3):
            record_batch_diagnostics(
                db,
                run,
                DiscoveryBatch(
                    enumerations=(
                        DiscoveryEnumeration(
                            container_identity="private/catalog/schema",
                            asset_type_codes=("table",),
                            status="forbidden",
                            diagnostic="permission_denied",
                        ),
                    ),
                    warnings=("Container enumeration incomplete",),
                    is_complete=False,
                ),
            )
        add_diagnostic(
            db,
            operation,
            "read_metadata",
            "warning",
            "private-table token=secret",
            2000,
        )
        operation_id = operation.id
    with SessionLocal() as db:
        add_diagnostic(
            db,
            db.get_one(ScanOperation, operation_id),
            "read_metadata",
            "warning",
            "permission_denied",
            99,
        )
        db.rollback()
    with SessionLocal() as db:
        rows = list(
            db.scalars(
                select(ScanDiagnostic).where(
                    ScanDiagnostic.operation_id == operation_id
                )
            )
        )
        assert {(row.code, row.occurrences) for row in rows} == {
            ("permission_denied", 3),
            ("unknown_failure", 2000),
        }
        assert all("private" not in row.code for row in rows)


def test_scan_partial_outcome_carries_specific_guidance(scan_context):  # noqa: F811
    # A generic incomplete outcome retains a precise grouped cause and useful retry guidance.
    batches = [*scan_context.batches()][:-1]
    batches.append(
        DiscoveryBatch(
            enumerations=(
                DiscoveryEnumeration(
                    container_identity="private",
                    asset_type_codes=("table",),
                    status="forbidden",
                    diagnostic="permission_denied",
                ),
            ),
            is_complete=False,
        )
    )
    result = scan_context.run(batches)
    assert (
        result.status == "partially_succeeded"
        and result.error_code == "incomplete_discovery"
    )
    assert (
        "denied access" in result.error_message
        and "administrator" in result.error_message
    )
    with SessionLocal() as db:
        page = history(db, scan_context.source_id, User(id=1, role="admin"))
        row = page.items[0]
        assert (
            row.run_id == result.id
            and row.warnings == 1
            and row.inventory_complete is False
        )
        assert (
            row.message is not None
            and "denied access" in row.message
            and row.counts["assets_discovered"] == 3
        )
        assert row.context["execution_attempts"] == 1


def test_interrupted_listing_recovery_is_fenced(scan_context):  # noqa: F811
    # Restart recovery closes only stale standalone requests; late completion cannot overwrite that outcome.
    with SessionLocal() as db:
        source = db.get_one(SourceSystem, scan_context.source_id)
        operation = begin_listing(db, source, 123, "test")
        identifier = operation.id
        started = operation.started_at
        assert started is not None
        stale = started - timedelta(hours=1)
        operation.started_at = stale
        operation.updated_at = stale
        db.commit()
        generation = source.execution_generation
        assert recover_listings(db, 600) == 1
        with pytest.raises(HTTPException, match="409"):
            finish_listing(db, identifier, count=10)
        assert db.get_one(SourceSystem, source.id).execution_generation == generation
        assert db.get_one(ScanOperation, identifier).error_code == "request_interrupted"


def test_history_filter_export_and_source_authorization(configured, monkeypatch):  # noqa: F811
    # History and export remain source-authorized after retiring run comparison.
    client, context, actor_id = configured
    unity(context)
    monkeypatch.setattr(
        UnityCatalogRestClient, "_get", lambda *_args, **_kwargs: {"catalogs": []}
    )
    for _ in range(2):
        assert (
            client.get(
                f"/source-systems/{context.source_id}/marketplace-catalogs/available"
            ).status_code
            == 200
        )
    base = f"/source-systems/{context.source_id}/scan-history"
    page = client.get(
        base + "?operation=catalog_listing&status=succeeded&limit=1"
    ).json()
    assert page["total"] == 2 and len(page["items"]) == 1
    # Search and export share safe server-side filtering and resolved requester labels.
    assert client.get(base + "?search=catalog%20listing").json()["total"] == 2
    assert client.get(base + "?search=nonexistentrequester").json()["total"] == 0
    assert client.get(base + "?search=" + "x" * 256).status_code == 422
    with SessionLocal() as db:
        actor = db.get(User, actor_id)
        assert actor is not None
        expected_label = (
            " ".join(part for part in (actor.firstname, actor.lastname) if part).strip()
            or actor.username
        )
        username = actor.username
    assert page["items"][0]["requester_label"] == expected_label
    assert client.get(base, params={"search": username}).json()["total"] == 2
    assert client.get(base, params={"search": "%"}).json()["total"] == 0
    ids = [row["id"] for row in client.get(base).json()["items"]]
    assert client.get(base + f"?search=%23{ids[0]}").json()["total"] == 1
    assert (
        client.get(base + "/export?search=nonexistentrequester").headers[
            "x-total-count"
        ]
        == "0"
    )
    assert client.get(f"{base}/{ids[1]}/compare/{ids[0]}").status_code == 404
    assert not any(
        "/compare/" in path
        for path in client.get("/openapi.json").json()["paths"]
        if "/scan-history" in path
    )
    exported = client.get(base + "/export?limit=1")
    assert exported.status_code == 200 and exported.headers["x-total-count"] == "2"
    assert len(exported.text.splitlines()) == 2
    assert (
        client.get(
            base + "?since=2026-01-01T00:00:00Z&until=2025-01-01T00:00:00Z"
        ).status_code
        == 422
    )
    assert client.get(f"{base}/9999999").status_code == 404
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as denied:
            history(db, context.source_id, User(id=999999, role="user"))
        assert denied.value.status_code == 403


def test_unknown_cause_is_honest_and_private():  # noqa: F811
    # Neither codes nor exception strings may smuggle a source name or secret into guidance.
    assert safe_code("private-token") == "unknown_failure"
    assert exception_code(RuntimeError("private-token")) == "unknown_failure"
    assert "No specific cause was recorded" in failure_message("incomplete_discovery")
    assert "private-token" not in failure_message("private-token")


def test_listing_retries_are_retained_as_aggregate_metrics(configured, monkeypatch):
    # Technical users can distinguish a clean listing from one that succeeded after retrying the provider.
    from app.source_systems.telemetry import current_scan

    client, context, _ = configured
    unity(context)

    def page(*_args, **_kwargs):
        # Real transport counter behavior is covered by transport tests; exercise durable receipt delivery here.
        measurement = current_scan.get()
        assert measurement is not None
        measurement.remote("catalogs", 503, 0, 0.1, retry=False)
        measurement.remote("catalogs", 200, 2, 0.1, retry=True)
        return {"catalogs": []}

    monkeypatch.setattr(UnityCatalogRestClient, "_get", page)
    assert (
        client.get(
            f"/source-systems/{context.source_id}/marketplace-catalogs/available?trigger=api"
        ).status_code
        == 200
    )
    row = client.get(
        f"/source-systems/{context.source_id}/scan-history?origin=api"
    ).json()["items"][0]
    assert (
        row["context"]["provider_requests"] == 2
        and row["context"]["provider_retries"] == 1
    )
    assert row["context"]["provider_metrics_complete"] is True
    assert row["origin"] == "api" and row["errors"] == row["warnings"] == 0


def test_long_listing_refreshes_its_receipt_without_persisting_names(
    scan_context, monkeypatch
):
    # A live multi-page request remains distinct from an abandoned request without writing object-level logs.
    from app.connectors.models import DiscoveredAsset
    from app.source_systems import scan_history as journal

    times = iter([0, 20, 30, 50, 60])
    monkeypatch.setattr(journal, "monotonic", lambda: next(times))
    with SessionLocal() as db:
        operation = begin_listing(
            db, db.get_one(SourceSystem, scan_context.source_id), 123, "test"
        )
        identifier = operation.id
        with journal.listing_measurement():
            results = journal.read_listing(
                db,
                identifier,
                iter(
                    [
                        DiscoveredAsset(
                            asset_type_code="catalog",
                            name="private-catalog",
                            external_qualified_name="unity_catalog://private/main",
                        ),
                        DiscoveredAsset(
                            asset_type_code="catalog",
                            name="private-second",
                            external_qualified_name="unity_catalog://private/second",
                        ),
                    ]
                ),
            )
            with SessionLocal() as observer:
                receipt = observer.get_one(ScanOperation, identifier)
                assert (
                    receipt.status == "running"
                    and receipt.context["provider_metrics_complete"] is False
                )
                assert "private-" not in str(receipt.context)
            assert len(results) == 2
            finish_listing(db, identifier, count=len(results))


def test_changed_picker_connection_records_failure_before_returning(
    configured, monkeypatch
):
    # A successful provider response cannot be presented as a successful request after its configuration became stale.
    from app.source_systems.model import SourceSystemConnection

    client, context, _ = configured
    unity(context)

    def page(*_args, **_kwargs):
        # Simulate an administrator editing the connection while the provider request is in flight.
        with SessionLocal() as db, db.begin():
            connection = db.scalar(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == context.source_id
                )
            )
            assert connection is not None
            connection.port += 1
        return {"catalogs": []}

    monkeypatch.setattr(UnityCatalogRestClient, "_get", page)
    assert (
        client.get(
            f"/source-systems/{context.source_id}/marketplace-catalogs/available"
        ).status_code
        == 409
    )
    row = client.get(f"/source-systems/{context.source_id}/scan-history").json()[
        "items"
    ][0]
    assert row["status"] == "failed" and row["error_code"] == "setup_changed"


def test_explicit_final_cause_takes_precedence_over_earlier_recovery_warning(
    scan_context,
):
    # A recoverable worker interruption must not obscure an independently established final domain-mapping conflict.
    def batches(_scope):
        # Reproduce a recovered scan whose metadata completed but whose domain assignment could not be applied.
        for batch in scan_context.batches():
            if batch.is_complete:
                with SessionLocal() as db, db.begin():
                    run = db.scalar(
                        select(SourceSystemSyncRun).where(
                            SourceSystemSyncRun.source_system_id
                            == scan_context.source_id,
                            SourceSystemSyncRun.status == "running",
                        )
                    )
                    assert run is not None
                    run.domain_conflicts = 2
                    add_diagnostic(
                        db,
                        ensure_scan_operation(db, run),
                        "execution",
                        "warning",
                        "stale_worker",
                    )
            yield batch

    result = scan_context.run(callback=batches)
    assert result.error_code == "domain_conflicts" and result.error_message
    assert "Data Domain" in result.error_message
    with SessionLocal() as db:
        row = history(db, scan_context.source_id, User(id=1, role="admin")).items[0]
        assert row.message and "Data Domain" in row.message
