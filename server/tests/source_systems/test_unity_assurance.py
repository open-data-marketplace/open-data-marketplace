"""Assurance corrections use owned PostgreSQL schemas and genuine HTTP adapter responses."""

import json
import logging
import os
from copy import deepcopy
from typing import cast

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from app.connectors.models import complete_column_population
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.worker_activity import summarize
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.sync.enumeration_evidence import for_locators
from app.unity_catalog.sync.staging_model import (
    StagedFinalizationReceipt,
    StagedPopulation,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_discovery_quanta import (
    release_fixture_work as release_fixture_work,
)


@pytest.fixture(autouse=True)
def staged(monkeypatch):
    # Local grouping is opt-in and pinned when each isolated scan is submitted.
    for key, value in {
        "SYNC_UNITY_DISCOVERY_MODE": "staged",
        "UNITY_STAGING_COMPARISON_MODE": "verify",
        "UNITY_STAGING_APPLICATION_MODE": "bulk",
        "UNITY_STAGING_ENUMERATION_REPLAY_COUNT": "100",
    }.items():
        monkeypatch.setenv(key, value)


def test_staged_table_details_certify_each_object_not_its_schema(world, monkeypatch):
    # Use the disposable HTTP provider without attesting authority over its namespace listings.
    with provider(world):
        monkeypatch.delenv("UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT")
        monkeypatch.setattr(UnityCatalogRestClient, "verifies_table_columns", True)
        run = scan(world)

    db, _, _, source, _ = world
    assert run.status == "succeeded", run.error_code
    assert run.inventory_complete is False
    tables = list(
        db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == source.id,
                DiscoveredContainer.kind.in_(("table", "view")),
            )
        )
    )
    assert {row.name for row in tables} == {"first", "report"}
    evidence = for_locators(
        db,
        db.get_one(SourceSystemSyncRun, run.id),
        [row.qualified_name for row in tables],
    )
    for row in tables:
        assert row.enumeration_complete
        assert complete_column_population(row.qualified_name, evidence)
    schema = tables[0].qualified_name.rsplit("/", 1)[0]
    assert not any(item.covers(schema + "/unseen", "table") for item in evidence)


@pytest.mark.parametrize("mode", ["legacy", "staged"])
def test_unverified_listing_preserves_publishable_columns_until_verified_absence(
    world, monkeypatch, mode
):
    from fastapi import HTTPException

    from app.data_products.publication_service import (
        OutputElement,
        complete_schema_outputs,
    )

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    db = world[0]
    with provider(world) as remote:
        authoritative_port = os.environ["UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT"]
        monkeypatch.delenv("UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT")
        monkeypatch.setattr(UnityCatalogRestClient, "verifies_table_columns", True)
        first = scan(world)
        assert first.status == "succeeded", first.error_code
        table = next(a for a in assets(world) if a.name == "first")
        inventory = db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.imported_asset_id == table.id
            )
        ).one()
        assert inventory.enumeration_complete

        # The same omission is inconclusive until the scan can certify the schema listing.
        remote["rows"] = [remote["rows"][1]]
        hidden = scan(world)
        assert hidden.status == "succeeded", hidden.error_code
        assert table.status == "active"
        assert inventory.discovery_run_id == first.id
        assert inventory.enumeration_complete
        assert table.external_qualified_name is not None
        output = OutputElement(
            logical_name="first",
            kind="table",
            qualified_name=table.external_qualified_name,
        )
        resolved, _, _ = complete_schema_outputs(db, {"output/first": (output, table)})
        assert {mapping.logical_name for mapping, _ in resolved.values()} == {
            "first",
            "id",
            "label",
        }
        db.rollback()

        monkeypatch.setenv(
            "UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT", authoritative_port
        )
        verified = scan(world)
        assert verified.status == "succeeded", verified.error_code
        assert table.status == "missing"
        assert not inventory.enumeration_complete
        with pytest.raises(HTTPException) as error:
            complete_schema_outputs(db, {"output/first": (output, table)})
        assert "SCHEMA_POPULATION_INCOMPLETE" in str(error.value.detail)
        db.rollback()


def test_databricks_removal_breaks_product_but_permission_loss_preserves_assets(
    world, monkeypatch
):
    from app.data_products.model import DataProduct
    from tests.data_products.test_release_schema_snapshot_mysql import (
        ScanWorld,
        publish_scanned,
    )

    db, _, admin, _, domains = world
    with provider(world) as remote:
        monkeypatch.delenv("UNITY_CATALOG_HTTP_AUTHORITATIVE_OSS_PORT")
        monkeypatch.setattr(UnityCatalogRestClient, "verifies_table_columns", True)
        assert scan(world).status == "succeeded"
        table = next(a for a in assets(world) if a.name == "first")
        column = next(
            a
            for a in assets(world)
            if a.external_qualified_name == table.external_qualified_name + "/label"
        )
        product = DataProduct(
            name="Databricks permission loss Product",
            definition="Depends on the verified table columns",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domains[1].id,
            data_product_owner_id=admin.id,
            certification_status=False,
            ownership_acknowledged=True,
        )
        db.add(product)
        db.commit()
        publish_scanned(ScanWorld(db, admin, [product]), table)
        db.commit()

        # A visible table with unreadable detail must not apply the apparent list changes.
        original = deepcopy(remote["rows"][0])
        remote["rows"][0]["columns"] = [
            {"name": "id", "column_id": "C", "type_name": "STRING"}
        ]

        def deny_detail(handler):
            if handler.path.startswith(
                "/api/2.1/unity-catalog/tables/main.sales.first?"
            ):
                handler.send_error(403)
                return True
            return False

        cast(dict[str, object], remote)["respond"] = deny_detail
        denied = scan(world)
        assert denied.status in {"succeeded", "partially_succeeded"}, denied.error_code
        assert denied.assets_marked_missing == 0
        assert table.status == column.status == "active"
        assert product.compatibility_status != "broken"

        # A filtered listing can also omit the whole table without proving removal.
        report = remote["rows"][1]
        remote.pop("respond")
        remote["rows"] = [report]
        hidden = scan(world)
        assert hidden.status == "succeeded", hidden.error_code
        assert hidden.assets_marked_missing == 0
        assert table.status == column.status == "active"
        assert product.compatibility_status != "broken"

        # The same apparent removal now comes from the exact readable table, not a listing.
        original["columns"].pop()
        remote["rows"] = [original, report]
        removed = scan(world)
        assert removed.status == "succeeded", removed.error_code
        assert table.status == "active"
        assert column.status == "missing"
        assert product.compatibility_status == "broken"


@pytest.mark.parametrize("after_commit", [False, True])
def test_group_receipts_survive_uncertain_commit(world, monkeypatch, after_commit):
    # Loss on either side of a grouped COMMIT must retain exactly one receipt per accepted population.
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    crashed = False

    def remember(session):
        # Capture the unit before telemetry's after-commit hook consumes its diagnostic marker.
        if session.info.get("unity_application_batch", {}).get("kind") == "enumeration":
            session.info["assurance_enumeration"] = True

    def interrupt(session):
        # The committed-unit marker distinguishes enumeration work from object-bearing transactions.
        nonlocal crashed
        unit = session.info.get("unity_application_batch", {})
        if (
            not crashed
            and not session.in_nested_transaction()
            and (
                unit.get("kind") == "enumeration"
                or session.info.get("assurance_enumeration")
            )
        ):
            crashed = True
            raise CrashedWorker()

    with provider(world):
        name = "after_commit" if after_commit else "before_commit"
        event.listen(Session, "before_commit", remember)
        event.listen(Session, name, interrupt)
        try:
            with pytest.raises(CrashedWorker):
                scan(world)
        finally:
            event.remove(Session, name, interrupt)
            event.remove(Session, "before_commit", remember)
        assert crashed
        ids = {a.external_id: a.id for a in assets(world)}
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        assert result.assets_created == result.assets_discovered == len(assets(world))
        assert ids.items() <= {a.external_id: a.id for a in assets(world)}.items()
        db = world[0]
        populations = set(
            db.scalars(
                select(StagedPopulation.id).where(StagedPopulation.run_id == result.id)
            )
        )
        receipts = db.scalars(
            select(StagedFinalizationReceipt).where(
                StagedFinalizationReceipt.run_id == result.id,
                StagedFinalizationReceipt.stage == "application_enumeration",
            )
        ).all()
        assert {r.payload["population_id"] for r in receipts} == populations
        assert len(receipts) == len(populations)


def test_group_control_exact_equivalence_and_no_creation_savepoints(
    world, monkeypatch, caplog
):
    # An unchanged grouped replay preserves the full inventory while reducing receipt-only transactions.
    from app.audit.model import AuditRecord
    from tests.source_systems.test_unity_application_tuning import batch_metrics
    from tests.source_systems.test_unity_scan_benchmark_mysql import inventory

    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    caplog.set_level(logging.INFO, logger="app.source_systems.worker_activity")
    # Optional statistics refresh has a deliberate SAVEPOINT; only application/creation work promises none.
    application_savepoints = []
    original_nested = Session.begin_nested

    def begin_nested(session):
        # Inspect the actual Session boundary rather than subtracting an assumed statistics count from telemetry.
        if session.info.get("unity_application_batch"):
            application_savepoints.append(
                session.info["unity_application_batch"]["kind"]
            )
        return original_nested(session)

    monkeypatch.setattr(Session, "begin_nested", begin_nested)
    with provider(world) as remote:
        remote["rows"] += [item(f"extra{i}", f"extra-id{i}") for i in range(12)]
        monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_COUNT", "1")
        initial = scan(world)
        assert initial.status == "succeeded", initial.error_code
        telemetry = [
            r.scan_telemetry
            for r in caplog.records
            if getattr(r, "scan_telemetry", {}).get("run_id") == initial.id
        ]
        assert telemetry and not application_savepoints
        expected = inventory(world)
        audit = world[0].scalar(select(func.count()).select_from(AuditRecord))
        monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_COUNT", "100")
        repeated = scan(world)
        assert repeated.status == "succeeded", repeated.error_code
        assert inventory(world) == expected
        assert (
            batch_metrics(caplog, repeated.id)["enumeration"]["transactions"]
            < batch_metrics(caplog, initial.id)["enumeration"]["transactions"]
        )
        assert world[0].scalar(select(func.count()).select_from(AuditRecord)) == audit
        rows = [
            r.scan_worker_activity
            for r in caplog.records
            if getattr(r, "scan_worker_activity", {}).get("run_id") == repeated.id
        ]
        report = summarize(rows + deepcopy(rows))
        assert report["available"] and report["incomplete_traces"] == 0
        assert report["exclusive_worker_seconds"]["http"] > 0
        assert report["exclusive_worker_seconds"]["application"] > 0


def test_actual_published_baseline_breaks_and_recovers(world):
    # Publication creates a genuine immutable baseline; HTTP-adapter mutation coverage is not claimed as OSS-provider coverage.
    from app.data_products.model import DataProduct, DataProductRelease
    from tests.data_products.test_release_schema_snapshot_mysql import (
        ScanWorld,
        publish_scanned,
    )

    db, _, admin, _, domains = world
    with provider(world) as remote:
        remote["rows"][0]["columns"][0].update(
            nullable=False, position=0, type_text="bigint", comment="Original"
        )
        # Every promised field has explicit fresh availability; omission must not be mistaken for recovery.
        remote["rows"][0]["columns"][1].update(
            nullable=True, position=1, type_text="string"
        )
        original = deepcopy(remote["rows"][0])
        assert scan(world).status == "succeeded"
        table = next(a for a in assets(world) if a.name == "first")
        product = DataProduct(
            name="Assurance published Product",
            definition="Owned mutation scenario",
            type="subject-oriented",
            update_frequency="daily",
            domain_id=domains[1].id,
            data_product_owner_id=admin.id,
            certification_status=False,
            ownership_acknowledged=True,
        )
        db.add(product)
        db.commit()
        release = publish_scanned(ScanWorld(db, admin, [product]), table)
        db.commit()
        release = db.get_one(DataProductRelease, release.id)
        baseline = deepcopy(release.schema_snapshot)
        hashes = (release.schema_snapshot_sha256, release.declaration_sha256)
        table.description = "Steward annotation"
        db.commit()
        remote["rows"][0]["columns"][0].update(
            type_name="STRING",
            type_text="string",
            nullable=True,
            comment="Changed provider",
        )
        changed = scan(world)
        assert changed.status == "succeeded", changed.error_code
        db.expire_all()
        db.refresh(product)
        assert product.compatibility_status == "broken"
        assert db.get_one(DataProductRelease, release.id).schema_snapshot == baseline

        # Permission loss is not fresh recovery evidence, even if the remaining catalogs enumerate successfully.
        def deny(handler):
            if (
                "/tables?" in handler.path
                and "catalog_name=main" in handler.path
                and "schema_name=sales" in handler.path
            ):
                handler.send_error(403)
                return True
            return False

        cast(dict[str, object], remote)["respond"] = deny
        partial = scan(world)
        assert partial.status == "partially_succeeded"
        db.refresh(product)
        assert product.compatibility_status == "broken"
        remote.pop("respond")
        remote["rows"][0]["columns"][0].update(
            type_name="LONG", type_text="bigint", nullable=False, comment="Original"
        )
        recovered = scan(world)
        assert recovered.status == "succeeded", recovered.error_code
        db.refresh(product)
        from app.data_products.compatibility_model import ProductCompatibilityAssessment

        assessments = db.scalars(
            select(ProductCompatibilityAssessment).where(
                ProductCompatibilityAssessment.release_id == release.id
            )
        ).all()
        assert product.compatibility_status == "compatible", json.dumps(
            [(a.status, a.findings, a.warnings) for a in assessments]
        )
        assert product.status == "published"
        assert table.description == "Steward annotation"
        db.refresh(release)
        assert release.schema_snapshot == baseline
        assert (release.schema_snapshot_sha256, release.declaration_sha256) == hashes

        # The same native identity reappears as the same Asset, retaining steward annotation and immutable baseline.
        original_id = table.id
        remote["rows"] = remote["rows"][1:]
        assert scan(world).status == "succeeded"
        db.refresh(table)
        assert table.status == "missing"
        remote["rows"].insert(0, original)
        assert scan(world).status == "succeeded"
        db.refresh(table)
        assert table.id == original_id and table.status == "active"
        assert table.description == "Steward annotation"
        # Replacement registration has a different provider ID and must never inherit the original governance identity.
        remote["rows"][0]["table_id"] = "replacement-A"
        assert scan(world).status == "succeeded"
        db.refresh(table)
        assert table.status == "missing"
        replacement = next(
            a for a in assets(world) if a.name == "first" and a.status == "active"
        )
        assert replacement.id != original_id
        assert replacement.description != "Steward annotation"
        db.refresh(release)
        assert release.schema_snapshot == baseline


@pytest.mark.parametrize("limit", ["count", "bytes", "time"])
def test_replay_prefix_respects_independent_limits(world, monkeypatch, limit):
    # Every limit is checked between accepted populations, and no incomplete table gets a completion receipt early.
    from app.source_systems import sync_service
    from app.unity_catalog.sync import staging_store

    units = []
    apply = sync_service._batch

    def record(context, batch, *args, **kwargs):
        # Record bounded population counts rather than Asset payloads.
        if batch.enumerations:
            units.append(len(batch.enumerations))
        return apply(context, batch, *args, **kwargs)

    monkeypatch.setattr(sync_service, "_batch", record)
    with provider(world) as remote:
        if limit == "count":
            monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_COUNT", "1")
        elif limit == "bytes":
            monkeypatch.setenv("UNITY_STAGING_ENUMERATION_REPLAY_BYTES", "1024")
            catalog = "long_" + "x" * 230
            remote["catalogs"] = [catalog]
            remote["rows"] = [item(catalog=catalog)]

            def schemas(handler):
                # Ten sibling populations exceed the byte budget even though the row limit allows all ten.
                if "/schemas?" not in handler.path:
                    return False
                payload = {
                    "schemas": [
                        {"name": name, "id": name}
                        for name in ["sales", "moved", *[f"extra{i}" for i in range(8)]]
                    ]
                }
                handler.send_response(200)
                handler.end_headers()
                handler.wfile.write(json.dumps(payload).encode())
                return True

            cast(dict[str, object], remote)["respond"] = schemas
        else:
            # Controlled local budget expiry leaves real PostgreSQL commits and fences intact.
            tick = 0.0

            def elapsed():
                nonlocal tick
                tick += 0.3
                return tick

            monkeypatch.setattr(staging_store, "perf_counter", elapsed)
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        assert units
        if limit == "bytes":
            assert max(units) <= 2 and len(units) >= 7
        else:
            assert max(units) == 1


def test_locked_source_does_not_hide_another_runnable_source(world, monkeypatch):
    # A separate PostgreSQL process holds the oldest source; dispatch must choose eligible work from the next source.
    import multiprocessing

    from app.core.config import JobSettings
    from app.source_systems.model import SourceSystem, SourceSystemConnection
    from app.unity_catalog.sync.concurrency import claim
    from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure
    from tests.source_systems.test_unity_coordination import hold_source
    from tests.source_systems.test_unity_discovery_quanta import children_ready

    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    db, factory, admin, first, domains = world
    with provider(world):
        first_run = children_ready(world)
        original = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == first.id
            )
        )
        second = SourceSystem(
            code=first.code + "_next",
            name="Runnable isolated source",
            source_type="unity_catalog",
            data_domain_id=first.data_domain_id,
        )
        db.add(second)
        db.flush()
        db.add(
            SourceSystemConnection(
                source_system_id=second.id,
                connector_type="unity_catalog",
                host=original.host,
                port=original.port,
                username="reader",
                is_enabled=True,
                connection_options_json={"protocol": "http", "authentication": "none"},
            )
        )
        db.commit()
        other_world = (db, factory, admin, second, domains)
        configure(other_world)
        second_run = children_ready(other_world)
        assert first_run != second_run
        db.rollback()
        ctx = multiprocessing.get_context("spawn")
        ready, release = ctx.Event(), ctx.Event()
        url = factory.kw["bind"].url.render_as_string(hide_password=False)
        process = ctx.Process(target=hold_source, args=(url, first.id, ready, release))
        process.start()
        try:
            assert ready.wait(10)
            lease = claim(
                factory,
                JobSettings(unity_discovery_mode="staged", stale_run_seconds=60),
                lambda: False,
            )
            assert lease is not None and lease.run_id == second_run
        finally:
            release.set()
            process.join(10)
            if process.is_alive():
                process.kill()
                process.join()
        assert process.exitcode == 0


def test_creation_cost_bound_does_not_reduce_unchanged_batch_ceiling(
    world, monkeypatch, caplog
):
    # Expensive initial columns use smaller atomic receipts; a subsequent unchanged scan retains the configured 500-row ceiling.
    from tests.source_systems.test_unity_application_tuning import batch_metrics

    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "500")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_CREATION_COST", "512")
    with provider(world) as remote:
        remote["rows"][0]["columns"] = [
            dict(
                name=f"field{i}",
                type_name="LONG",
                type_text="bigint",
                nullable=False,
                position=i,
            )
            for i in range(520)
        ]
        initial = scan(world)
        assert initial.status == "succeeded", initial.error_code
        assert batch_metrics(caplog, initial.id)["metadata"]["max_rows"] <= 64
        identifiers = {a.external_id: a.id for a in assets(world)}
        repeated = scan(world)
        assert repeated.status == "succeeded", repeated.error_code
        assert batch_metrics(caplog, repeated.id)["metadata"]["max_rows"] == 500
        assert {a.external_id: a.id for a in assets(world)} == identifiers


def test_ready_small_connector_gets_admission_after_catalog_progress(
    world, monkeypatch
):
    # Ordinary FIFO jobs must be considered at a quantum boundary instead of waiting for every old catalog descriptor.
    from app.core.config import JobSettings
    from app.source_systems.jobs import enqueue_source_sync
    from app.source_systems.model import (
        SourceSystem,
        SourceSystemConnection,
        SourceSystemSyncRun,
    )
    from app.source_systems.progress import record_activity
    from app.unity_catalog.sync.concurrency import claim
    from tests.source_systems.test_unity_discovery_quanta import children_ready

    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    db, factory, _, first, _ = world
    with provider(world):
        run_id = children_ready(world)
        small = SourceSystem(
            code=first.code + "_small",
            name="Small connector admission",
            source_type="mysql",
            data_domain_id=first.data_domain_id,
        )
        db.add(small)
        db.flush()
        db.add(
            SourceSystemConnection(
                source_system_id=small.id,
                connector_type="mysql",
                host="localhost",
                port=3306,
                username="reader",
                is_enabled=True,
            )
        )
        db.commit()
        ordinary = enqueue_source_sync(small, db)
        # Queue selection's actual mode evidence distinguishes a smaller connector from a staged coordinator.
        ordinary.performance_settings = {
            **(ordinary.performance_settings or {}),
            "mode": "legacy",
        }
        db.commit()
        parent = db.get_one(SourceSystemSyncRun, run_id)
        record_activity(parent, "reading", "A catalog quantum completed", force=True)
        db.commit()
        assert (
            claim(factory, JobSettings(unity_discovery_mode="staged"), lambda: False)
            is None
        )


@pytest.mark.parametrize("enabled", [False, True])
def test_busy_source_retry_hint_never_grants_ownership(world, monkeypatch, enabled):
    # An eligible but locked source can suggest a bounded retry; only a later successful database-fenced claim can write.
    import multiprocessing

    from app.core.config import JobSettings
    from app.source_systems.execution_lease import LeaseLost, fenced_run
    from app.source_systems.progress import cancel_scan
    from app.unity_catalog.sync.concurrency import claim, dispatch_delay
    from tests.source_systems.test_unity_coordination import hold_source
    from tests.source_systems.test_unity_discovery_quanta import children_ready

    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    if enabled:
        monkeypatch.setenv("UNITY_STAGING_DISCOVERY_CONTENTION_RETRY_SECONDS", "0.1")
    else:
        monkeypatch.delenv(
            "UNITY_STAGING_DISCOVERY_CONTENTION_RETRY_SECONDS", raising=False
        )
    db, factory, admin, source, _ = world
    with provider(world):
        run_id = children_ready(world)
        db.rollback()
        context = multiprocessing.get_context("spawn")
        ready, release = context.Event(), context.Event()
        url = factory.kw["bind"].url.render_as_string(hide_password=False)
        process = context.Process(
            target=hold_source, args=(url, source.id, ready, release)
        )
        process.start()
        try:
            assert ready.wait(10)
            assert (
                claim(
                    factory, JobSettings(unity_discovery_mode="staged"), lambda: False
                )
                is None
            )
            assert dispatch_delay.get() == (0.1 if enabled else None)
        finally:
            release.set()
            process.join(10)
            if process.is_alive():
                process.kill()
                process.join()
        assert process.exitcode == 0
        lease = claim(
            factory, JobSettings(unity_discovery_mode="staged"), lambda: False
        )
        assert lease is not None and dispatch_delay.get() is None
        with factory() as transaction, transaction.begin():
            fenced_run(transaction, lease)
        cancel_scan(source.id, run_id, db, admin)
        with factory() as transaction, transaction.begin(), pytest.raises(LeaseLost):
            fenced_run(transaction, lease)
