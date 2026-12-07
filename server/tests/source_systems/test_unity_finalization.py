"""Bounded finalization exercises real PostgreSQL, queue and HTTP provider failure boundaries."""

import pytest
from sqlalchemy import select

from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.sync import finalization as finalization
from app.unity_catalog.sync.generation_coverage import finalization_pending
from app.unity_catalog.sync.staging_model import (
    StagedDiscovery,
    StagedFinalizationReceipt,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    extract_lineage,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_comparison import comparison as comparison
from tests.source_systems.test_unity_comparison import (
    test_conflicting_claims_withhold_descendants_and_missing_candidates as test_conflicting_claims_withhold_descendants_and_missing_candidates,
)
from tests.source_systems.test_unity_comparison import (
    test_new_unchanged_changed_move_and_recreate as test_new_unchanged_changed_move_and_recreate,
)
from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover


@pytest.fixture(autouse=True)
def bounded_finalization(monkeypatch):
    # Tiny safe units force interruption boundaries even on the isolated twelve-Asset fixture.
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    monkeypatch.setenv("UNITY_STAGING_FINALIZATION_BATCH_SIZE", "1")


def latest(world):
    # Read fresh committed parent state from the fixture-owned schema.
    db = world[0]
    db.rollback()
    return db.scalar(
        select(SourceSystemSyncRun)
        .where(SourceSystemSyncRun.source_system_id == world[3].id)
        .order_by(SourceSystemSyncRun.id.desc())
        .execution_options(populate_existing=True)
    )


@pytest.mark.parametrize(
    "unit", ["missing_unit", "coverage_unit", "compatibility_unit"]
)
def test_recovery_after_committed_finalization_unit(world, monkeypatch, unit):
    # A crash after commit leaves parent success pending and resumes receipts without repeating effects.
    original = getattr(finalization, unit)
    interrupted = False
    captured = []

    def crash(store):
        nonlocal interrupted
        result = original(store)
        captured.append(store)
        if unit == "missing_unit":
            # Empty checked windows are bookkeeping; this scenario interrupts the first actual lifecycle transition.
            with store.factory() as current:
                if (
                    current.get_one(
                        SourceSystemSyncRun, store.context.run_id
                    ).assets_marked_missing
                    == 0
                ):
                    return result
        if not interrupted:
            interrupted = True
            raise CrashedWorker()
        return result

    with provider(world) as source:
        assert scan(world).status == "succeeded"
        identifiers = {a.external_id: a.id for a in assets(world)}
        source["rows"][0]["table_id"] = "replacement"
        monkeypatch.setattr(finalization, unit, crash)
        with pytest.raises(CrashedWorker):
            scan(world)
        run = latest(world)
        assert run.status == "running" and run.completed_at is None
        assert finalization_pending(world[0], world[3].id)
        state = world[0].get_one(StagedDiscovery, run.id)
        assert not state.finalization["required_complete"]
        if unit == "missing_unit":
            assert run.assets_marked_missing == 1
            assert len([a for a in assets(world) if a.status == "missing"]) == 1
        monkeypatch.setattr(finalization, unit, original)
        resumed = recover(world)
        assert resumed.id == run.id and resumed.status == "succeeded", (
            resumed.error_code
        )
        assert resumed.assets_marked_missing == 3
        from app.source_systems.execution_lease import LeaseLost

        # The former owner's generation is invalid even if its cursor would otherwise be a harmless no-op.
        with pytest.raises(LeaseLost):
            original(captured[0])
        assert all(
            a.id == identifiers[a.external_id]
            for a in assets(world)
            if a.external_id in identifiers
        )
        world[0].expire_all()
        state = world[0].get_one(StagedDiscovery, run.id)
        assert (
            state.finalization["required_complete"]
            and state.finalization["phase"] == "complete"
        )
        assert not finalization_pending(world[0], world[3].id)
        receipts = list(
            world[0].scalars(
                select(StagedFinalizationReceipt).where(
                    StagedFinalizationReceipt.run_id == run.id
                )
            )
        )
        keys = [(r.epoch, r.stage, r.key) for r in receipts]
        assert len(keys) == len(set(keys)) and all(r.done for r in receipts)
        assert (
            sum(
                r.payload.get("transitions", 0)
                for r in receipts
                if r.stage == "missing"
            )
            == 3
        )


def test_terminal_guard_rejects_pending_work(world, monkeypatch):
    # A forged phase label cannot certify unfinished downstream work or expose stale publication evidence.
    from app.connectors.errors import ConnectorDiscoveryError

    original = finalization.prepare_compatibility
    captured = []

    def crash(store):
        captured.append(store)
        raise CrashedWorker()

    with provider(world):
        monkeypatch.setattr(finalization, "prepare_compatibility", crash)
        with pytest.raises(CrashedWorker):
            scan(world)
        store = captured[0]
        with store.transaction() as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            state.finalization = {**state.finalization, "phase": "terminal"}
            with pytest.raises(ConnectorDiscoveryError):
                finalization.require_terminal(db, store.context)
        monkeypatch.setattr(finalization, "prepare_compatibility", original)
        result = recover(world)
        assert result.status == "succeeded", result.error_code


@pytest.mark.parametrize("after_commit", [False, True])
def test_reconciliation_loss_at_actual_commit(world, monkeypatch, after_commit):
    # Failure injection on both sides of COMMIT proves lifecycle effects and receipts share one transaction.
    from sqlalchemy import event
    from sqlalchemy.orm import Session

    original = finalization.receipt
    interrupted = False

    def capture(db, state, stage, key, payload, **kwargs):
        original(db, state, stage, key, payload, **kwargs)
        if stage == "missing" and payload.get("transitions", 0):
            # Preserve the semantic crash point even when earlier matched-only windows now have their own receipts.
            db.info["finalization_missing_test"] = True

    def interrupt(db):
        nonlocal interrupted
        if (
            not interrupted
            and not db.in_nested_transaction()
            and db.info.get("finalization_missing_test")
        ):
            interrupted = True
            raise CrashedWorker()

    with provider(world) as source:
        assert scan(world).status == "succeeded"
        source["rows"][0]["table_id"] = "replacement"
        monkeypatch.setattr(finalization, "receipt", capture)
        name = "after_commit" if after_commit else "before_commit"
        event.listen(Session, name, interrupt)
        try:
            with pytest.raises(CrashedWorker):
                scan(world)
        finally:
            event.remove(Session, name, interrupt)
        run = latest(world)
        assert run.assets_marked_missing == int(after_commit)
        result = recover(world)
        assert result.status == "succeeded" and result.assets_marked_missing == 3


def test_cross_catalog_lineage_receipt_recovery(world, monkeypatch):
    # A standalone lineage retry preserves committed evidence and never replays metadata finalization.
    from datetime import UTC, datetime, timedelta

    from app.core.config import JobSettings
    from app.source_systems import lineage_service
    from app.source_systems.jobs import fail_stale_syncs
    from app.source_systems.lineage_model import SourceLineageObservation

    original = lineage_service._save_outcome
    interrupted = False

    def crash(factory, context, outcome):
        # Lose only the outcome acknowledgement after the positive evidence page committed.
        nonlocal interrupted
        if not interrupted:
            interrupted = True
            raise CrashedWorker()
        return original(factory, context, outcome)

    with provider(world) as source:
        source["rows"][0]["catalog_name"] = "secondary"
        source["rows"][1]["view_dependencies"] = {
            "dependencies": [{"table": {"table_full_name": "secondary.sales.first"}}]
        }
        metadata = scan(world)
        assert metadata.status == "succeeded" and metadata.lineage_result is None
        monkeypatch.setattr(lineage_service, "_save_outcome", crash)
        with pytest.raises(CrashedWorker):
            extract_lineage(world)
        failed = latest(world)
        assert failed.job_kind == "lineage" and failed.id != metadata.id
        before = list(world[0].scalars(select(SourceLineageObservation.id)))
        assert before
        db, factory, _, _, _ = world
        db.rollback()
        with factory() as current, current.begin():
            current.get_one(SourceSystemSyncRun, failed.id).lease_expires_at = (
                datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=120)
            )
        assert (
            fail_stale_syncs(JobSettings(stale_run_seconds=60), session_factory=factory)
            == 1
        )
        monkeypatch.setattr(lineage_service, "_save_outcome", original)
        result = extract_lineage(world)
        assert result.id != failed.id and result.status == "succeeded"
        assert result.lineage_result and result.lineage_result.complete
        assert list(db.scalars(select(SourceLineageObservation.id))) == before
        assert db.get_one(SourceSystemSyncRun, metadata.id).status == "succeeded"


def test_publication_rejects_old_completeness_during_partial_generation(
    world, monkeypatch
):
    # Deliberately retained old flags cannot certify metadata from a generation whose required work is unfinished.
    from fastapi import HTTPException

    from app.data_products.publication_schemas import OutputElement
    from app.data_products.publication_service import complete_schema_outputs
    from app.source_systems.scan_model import DiscoveredContainer

    original = finalization.prepare_metadata

    def crash(store, roots, complete, warning):
        # Readiness now precedes initialization in the real workflow; retain that prerequisite before injecting loss.
        from app.unity_catalog.sync.readiness import ensure

        ensure(store, "applied")
        finalization.initialize(store, complete, warning)
        raise CrashedWorker()

    with provider(world):
        prior = scan(world)
        assert prior.status == "succeeded"
        monkeypatch.setattr(finalization, "prepare_metadata", crash)
        with pytest.raises(CrashedWorker):
            scan(world)
        db = world[0]
        db.rollback()
        table = next(a for a in assets(world) if a.name == "first")
        row = db.scalar(
            select(DiscoveredContainer).where(
                DiscoveredContainer.imported_asset_id == table.id
            )
        )
        assert row is not None
        row.discovery_run_id = prior.id
        row.enumeration_complete = True
        db.commit()
        with pytest.raises(HTTPException) as rejected:
            complete_schema_outputs(
                db,
                {
                    "table": (
                        OutputElement(
                            logical_name="table",
                            kind="table",
                            qualified_name=table.external_qualified_name,
                        ),
                        table,
                    )
                },
            )
        assert "SCHEMA_POPULATION_INCOMPLETE" in str(rejected.value.detail)
        db.rollback()
        monkeypatch.setattr(finalization, "prepare_metadata", original)
        result = recover(world)
        assert result.status == "succeeded", result.error_code


def test_finalization_telemetry_separates_sql_and_write_costs(world, caplog, tmp_path):
    # An unchanged bounded fixture still writes observations/checkpoints; report those costs honestly by phase.
    import json
    import logging
    import os
    from pathlib import Path

    caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
    with provider(world):
        assert scan(world).status == "succeeded"
        result = scan(world)
        assert (
            result.status == "succeeded"
            and result.assets_created == result.assets_updated == 0
        )
        metrics = next(
            record.scan_telemetry
            for record in reversed(caplog.records)
            if hasattr(record, "scan_telemetry")
            and record.scan_telemetry["run_id"] == result.id
        )
        for name in (
            "coverage",
            "reconciliation",
            "compatibility",
            "ownership_lock",
            "finalization",
        ):
            assert metrics["phases"][name]["queries"] > 0
        # Metadata finalization deliberately skips independently queued Unity lineage.
        assert "lineage" not in metrics["phases"] and result.lineage_result is None
        extracted = extract_lineage(world)
        lineage_metrics = next(
            record.scan_telemetry
            for record in reversed(caplog.records)
            if hasattr(record, "scan_telemetry")
            and record.scan_telemetry["run_id"] == extracted.id
        )
        assert lineage_metrics["phases"]["lineage"]["queries"] > 0
        assert metrics["phases"]["coverage"]["write_rows"] > 0
        assert metrics["phases"]["finalization"]["write_statements"] > 0
        destination = Path(
            os.getenv(
                "UNITY_FINALIZATION_EVIDENCE_OUTPUT",
                str(tmp_path / "finalization.json"),
            )
        )
        destination.write_text(json.dumps(metrics, indent=2) + "\n")


def test_durable_compatibility_receipt_resumes_without_duplicate_assessment(
    world, monkeypatch
):
    # Two immutable fixture releases exercise relevant selection and a lost acknowledgement after assessment commit.
    from app.data_products.compatibility_model import ProductCompatibilityAssessment
    from app.data_products.model import DataProduct, DataProductRelease

    with provider(world):
        assert scan(world).status == "succeeded"
        db, _, admin, source, domains = world
        table = next(a for a in assets(world) if a.name == "first")
        releases = []
        for selected_source in (source.id, source.id + 100000):
            product = DataProduct(
                name=f"Finalization {selected_source}",
                definition="Isolated release fixture",
                type="source-system aligned",
                update_frequency="daily",
                data_product_owner_id=admin.id,
                domain_id=domains[0].id,
                certification_status=False,
            )
            db.add(product)
            db.flush()
            baseline = {
                "snapshot_version": 2,
                "elements": {
                    "out/table": {
                        "asset_id": table.id,
                        "kind": "table",
                        "qualified_name": table.external_qualified_name,
                        "attributes": {},
                        "metadata": {},
                    }
                },
                "asset_identities": {
                    "out/table": {"source_system_id": selected_source}
                },
                "column_populations": {},
                "relationships": [],
                "inputs": {},
            }
            release = DataProductRelease(
                data_product_id=product.id,
                family_id=product.family_id,
                environment=product.environment,
                version="1.0.0",
                declaration_source="generated_ui",
                declaration={"apiVersion": "v1.1.0", "kind": "DataProduct"},
                declaration_sha256="0" * 64,
                schema_snapshot=baseline,
                schema_snapshot_sha256="0" * 64,
                schema_sha256="b7eae1af15b3c6b18e5dffaa2119212acb38ec73286933c76d16c8712e0d90d1",
                standard_version="fixture",
                profile_version="marketplace-publishing-v1",
                policy_version="fixture",
                resolved_references={
                    "owner": {"id": admin.id},
                    "outputs": {"out": {"id": table.id}},
                },
                validation_report={"valid": True},
                actor_snapshot={},
                channel="steward_ui",
                actor_user_id=admin.id,
            )
            db.add(release)
            db.flush()
            product.current_published_version = release.version
            product.status = "published"
            releases.append(release.id)
        db.commit()
        original = finalization.compatibility_unit
        interrupted = False

        def crash(store):
            nonlocal interrupted
            result = original(store)
            if result and not interrupted:
                interrupted = True
                raise CrashedWorker()
            return result

        monkeypatch.setattr(finalization, "compatibility_unit", crash)
        with pytest.raises(CrashedWorker):
            scan(world)
        run = latest(world)
        assessments = list(
            db.scalars(
                select(ProductCompatibilityAssessment).where(
                    ProductCompatibilityAssessment.scan_run_id == run.id
                )
            )
        )
        assert [a.release_id for a in assessments] == releases[:1]
        assessment_id = assessments[0].id
        monkeypatch.setattr(finalization, "compatibility_unit", original)
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        db.expire_all()
        assert list(
            db.scalars(
                select(ProductCompatibilityAssessment.id).where(
                    ProductCompatibilityAssessment.scan_run_id == run.id
                )
            )
        ) == [assessment_id]
        assert all(
            db.get_one(DataProductRelease, identifier).schema_snapshot[
                "snapshot_version"
            ]
            == 2
            for identifier in releases
        )


def test_withheld_columns_cannot_certify_population(world):
    # Complete remote enumeration is insufficient when two descendants claim the same native identity.
    from app.source_systems.scan_model import DiscoveredContainer

    with provider(world) as source:
        assert scan(world).status == "succeeded"
        table_id = next(a.id for a in assets(world) if a.name == "first")
        source["rows"][0]["columns"][1]["column_id"] = "C"
        result = scan(world)
        assert result.status == "partially_succeeded", result.error_code
        assert result.assets_marked_missing == 0
        world[0].expire_all()
        inventory = world[0].scalar(
            select(DiscoveredContainer).where(
                DiscoveredContainer.imported_asset_id == table_id
            )
        )
        assert inventory is not None and not inventory.enumeration_complete
