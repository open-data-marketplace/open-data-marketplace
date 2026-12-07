"""Staged application equivalence uses disposable HTTP and PostgreSQL fixtures."""

import pytest

from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_comparison import (
    comparison as comparison,
)
from tests.source_systems.test_unity_comparison import (
    test_comparison_restart_reuses_checkpoint_and_pinned_mode as test_comparison_restart_reuses_checkpoint_and_pinned_mode,
)
from tests.source_systems.test_unity_comparison import (
    test_conflicting_claims_withhold_descendants_and_missing_candidates as test_conflicting_claims_withhold_descendants_and_missing_candidates,
)
from tests.source_systems.test_unity_comparison import (
    test_incomplete_classification_fails_before_any_asset_is_applied as test_incomplete_classification_fails_before_any_asset_is_applied,
)
from tests.source_systems.test_unity_comparison import (
    test_new_unchanged_changed_move_and_recreate as test_new_unchanged_changed_move_and_recreate,
)
from tests.source_systems.test_unity_comparison import (
    test_provider_fingerprints_preserve_stewardship_and_field_availability as test_provider_fingerprints_preserve_stewardship_and_field_availability,
)
from tests.source_systems.test_unity_comparison import (
    test_storage_order_dependencies_and_fingerprint_version_bootstrap as test_storage_order_dependencies_and_fingerprint_version_bootstrap,
)
from tests.source_systems.test_unity_comparison import (
    test_view_dependencies_and_definition_availability_are_source_facts as test_view_dependencies_and_definition_availability_are_source_facts,
)


@pytest.fixture(autouse=True)
def bulk_application(monkeypatch):
    # One selected mutating path consumes the accepted comparison; no shared provider data is used.
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")


def test_steward_edit_after_classification_is_rebased_under_lock(world, monkeypatch):
    # An independent steward transaction after comparison survives the new application rather than causing a stale replay.
    from app.assets.model import Asset
    from app.unity_catalog.sync import comparison as unity_comparison
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        provider,
        scan,
    )

    with provider(world):
        assert scan(world).status == "succeeded"
        identifier = next(a.id for a in assets(world) if a.name == "first")
        calculate = unity_comparison.calculate

        def edit(store):
            # Edit through the ordinary ORM listener so the field-ownership intent is retained too.
            calculate(store)
            with store.factory() as db, db.begin():
                db.get_one(Asset, identifier).description = "Concurrent steward text"

        monkeypatch.setattr(unity_comparison, "calculate", edit)
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        db = world[0]
        db.expire_all()
        asset = db.get_one(Asset, identifier)
        assert asset.description == "Concurrent steward text"
        assert (
            asset.metadata_json["_source_sync"]["field_ownership"]["description"]
            == "steward"
        )


@pytest.mark.parametrize("after_commit", [False, True])
def test_application_receipt_resolves_lost_acknowledgement(
    world, monkeypatch, after_commit
):
    # Exercise actual COMMIT boundaries with bulk application, retaining exactly-once counters and IDs.
    from tests.source_systems.test_unity_durable_staging import (
        test_process_loss_at_actual_transaction_commit,
    )

    test_process_loss_at_actual_transaction_commit(
        world, monkeypatch, "application", after_commit
    )


def test_half_applied_wide_table_never_certifies_column_completeness(
    world, monkeypatch
):
    # A table spanning several application receipts cannot advertise complete columns after its first committed portion.
    from sqlalchemy import select

    from app.source_systems import sync_service
    from app.source_systems.scan_model import DiscoveredContainer
    from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    # Keep this historical partial-population control independent of local operator tuning.
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "100")
    original = sync_service._batch
    committed = False

    def interrupt(context, batch, *args, **kwargs):
        # Stop only after the first committed partial column population, before replay can deliver its remainder.
        nonlocal committed
        if committed:
            raise CrashedWorker()
        result = original(context, batch, *args, **kwargs)
        if any(a.asset_type_code == "column" for a in batch.assets):
            committed = True
        return result

    with provider(world) as source:
        source["rows"][0]["columns"] = [
            dict(name=f"c{i}", type_name="STRING", position=i) for i in range(250)
        ]
        monkeypatch.setattr(sync_service, "_batch", interrupt)
        with pytest.raises(CrashedWorker):
            scan(world)
        db = world[0]
        db.expire_all()
        table = db.scalar(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == world[3].id,
                DiscoveredContainer.name == "first",
                DiscoveredContainer.kind == "table",
            )
        )
        assert table is not None and not table.enumeration_complete
        monkeypatch.setattr(sync_service, "_batch", original)
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        db.expire_all()
        assert db.get_one(DiscoveredContainer, table.id).enumeration_complete


def test_bounded_query_and_write_counts_equal_legacy_state(world, monkeypatch, caplog):
    # Compare the two single-application modes on the same bounded inventory without touching the retained benchmark.
    import json
    import logging
    import os
    from collections import Counter
    from pathlib import Path
    from threading import get_ident

    from sqlalchemy import event, select

    from app.assets.model import Asset, AssetAttributeValue, AssetRelationship
    from app.source_systems import sync_service
    from app.source_systems.scan_model import DiscoveredContainer
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        provider,
        scan,
    )

    db, factory, _, source, _ = world
    engine = factory.kw["bind"]
    original = sync_service._batch
    application = False
    operations = {"total": Counter(), "application": Counter()}
    owner = get_ident()

    def sql(_connection, _cursor, statement, _parameters, _context, _many):
        # Count SQL executions, including staging overhead; ignore unrelated heartbeat threads.
        if get_ident() != owner:
            return
        operation = statement.lstrip().split(None, 1)[0].upper()
        operations["total"][operation] += 1
        if application:
            operations["application"][operation] += 1

    def written(_connection, cursor, statement, _parameters, _context, _many):
        # Executemany can reduce executions without reducing affected rows; retain both measures explicitly.
        if get_ident() != owner:
            return
        operation = statement.lstrip().split(None, 1)[0].upper()
        if operation in {"INSERT", "UPDATE", "DELETE"}:
            metric = operation + (
                "_rows" if cursor.rowcount >= 0 else "_unknown_rowcount_calls"
            )
            count = cursor.rowcount if cursor.rowcount >= 0 else 1
            operations["total"][metric] += count
            if application:
                operations["application"][metric] += count

    def batch(*args, **kwargs):
        # The existing transaction boundary separates application work from discovery, classification and finalization.
        nonlocal application
        application = True
        try:
            return original(*args, **kwargs)
        finally:
            application = False

    def snapshot():
        # Compare persisted business/governance state and exact IDs while excluding operational observation times.
        db.expire_all()
        identifiers = [a.id for a in assets(world)]
        result = {}
        for model, predicate in (
            (Asset, Asset.id.in_(identifiers)),
            (AssetAttributeValue, AssetAttributeValue.asset_id.in_(identifiers)),
            (AssetRelationship, AssetRelationship.target_asset_id.in_(identifiers)),
            (DiscoveredContainer, DiscoveredContainer.source_system_id == source.id),
        ):
            excluded = {
                "created_at",
                "updated_at",
                "last_seen_at",
                "assignment_resolved_at",
                "discovery_run_id",
            }
            result[model.__tablename__] = [
                {
                    c.name: getattr(row, c.name)
                    for c in model.__table__.columns
                    if c.name not in excluded
                }
                for row in db.scalars(select(model).where(predicate).order_by(model.id))
            ]
        return result

    with provider(world) as remote:
        remote["rows"][0]["columns"] = [
            dict(name=f"c{i}", type_name="STRING", position=i) for i in range(40)
        ]
        assert scan(world).status == "succeeded"
        expected = snapshot()
        expected_count = len(expected["asset"])
        monkeypatch.setattr(sync_service, "_batch", batch)
        caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
        evidence = {}
        event.listen(engine, "before_cursor_execute", sql)
        event.listen(engine, "after_cursor_execute", written)
        try:
            for mode in ("legacy", "bulk"):
                monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", mode)
                operations = {"total": Counter(), "application": Counter()}
                result = scan(world)
                assert result.status == "succeeded", result.error_code
                assert (
                    result.assets_created
                    == result.assets_updated
                    == result.assets_marked_missing
                    == 0
                )
                assert result.assets_unchanged == expected_count
                # Snapshot reads are deliberately outside the SQL measurement window.
                telemetry = next(
                    r.scan_telemetry
                    for r in reversed(caplog.records)
                    if hasattr(r, "scan_telemetry")
                )
                evidence[mode] = {
                    **{key: dict(value) for key, value in operations.items()},
                    "telemetry": telemetry,
                }
                assert snapshot() == expected
        finally:
            event.remove(engine, "before_cursor_execute", sql)
        assert (
            evidence["bulk"]["application"]["SELECT"]
            < evidence["legacy"]["application"]["SELECT"]
        )
        assert (
            evidence["bulk"]["application"]["UPDATE"]
            < evidence["legacy"]["application"]["UPDATE"]
        )
        # Coalesced observation/evaluation writes touch an unchanged Asset once instead of twice.
        assert (
            evidence["bulk"]["application"]["UPDATE_rows"]
            < evidence["legacy"]["application"]["UPDATE_rows"]
        )
        output = os.environ.get("UNITY_APPLICATION_EVIDENCE_OUTPUT")
        if output:
            Path(output).write_text(json.dumps(evidence, indent=2, default=str) + "\n")


def test_application_match_plan_and_wide_batch_bound(world, monkeypatch):
    # Inspect the actual set-based rematch while wide columns are split into bounded application receipts.
    import json
    import os
    from pathlib import Path

    from sqlalchemy import text

    from app.unity_catalog.sync.application import APPLICATION_MATCH, UnityApplication
    from app.unity_catalog.sync.staging_model import StagedDiscovery
    from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan

    # This plan oracle intentionally measures 100-row receipts, even when the local application uses a larger budget.
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_BATCH_SIZE", "100")
    original = UnityApplication.__init__
    plans = []

    def inspect(application, db, context, batch):
        # EXPLAIN ANALYZE runs only this inspected side-effect-free SELECT on the disposable schema.
        original(application, db, context, batch)
        records = list(application.records.values())
        plan = db.scalar(
            text("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + APPLICATION_MATCH),
            {
                "run": context.run_id,
                "epoch": db.get_one(StagedDiscovery, context.run_id).epoch,
                "source": context.source_id,
                "observations": [r.observation_id for r in records],
                "limit": len(records),
                "kinds": sorted({i.asset_type_code for i in batch.assets}),
            },
        )
        assert len(records) <= context.batch_size
        assert plan[0]["Plan"]["Actual Rows"] == len(records)
        plans.append({"batch_size": len(records), "plan": plan})

    with provider(world) as source:
        source["rows"][0]["columns"] = [
            dict(name=f"c{i}", type_name="STRING", position=i) for i in range(250)
        ]
        assert scan(world).status == "succeeded"
        monkeypatch.setattr(UnityApplication, "__init__", inspect)
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        assert len(plans) >= 3 and max(p["batch_size"] for p in plans) <= 100
        output = os.environ.get("UNITY_APPLICATION_PLAN_OUTPUT")
        if output:
            Path(output).write_text(json.dumps(plans, indent=2) + "\n")


def test_bulk_path_never_calls_per_object_identity_matcher(world, monkeypatch):
    # Initial and repeated application consume the SQL change-set matches rather than invoking the legacy matcher per row.
    from app.unity_catalog.connector import identity
    from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan

    def forbidden(*_args, **_kwargs):
        # A silent fallback would restore the repeated matching cost and invalidate controlled comparison.
        raise AssertionError("Legacy per-object matcher was invoked")

    monkeypatch.setattr(identity, "match", forbidden)
    with provider(world):
        initial = scan(world)
        assert initial.status == "succeeded", initial.error_code
        repeated = scan(world)
        assert repeated.status == "succeeded", repeated.error_code
        assert repeated.assets_unchanged == initial.assets_created


@pytest.mark.parametrize("mode", ["explicit", "enterprise_shared", "unassigned"])
def test_unchanged_scan_repairs_containment_and_respects_assignment_overrides(
    world, mode
):
    # Equal provider fingerprints do not authorize skipping relationship repair or a person's Data Domain choice.
    from sqlalchemy import select

    from app.assets.model import AssetRelationship
    from tests.connectors.unity_catalog.test_unity_identity_mysql import (
        assets,
        provider,
        scan,
    )

    db = world[0]
    with provider(world):
        assert scan(world).status == "succeeded"
        table = next(a for a in assets(world) if a.name == "first")
        if mode == "explicit":
            table.data_domain_id = world[4][1].id
        else:
            table.assignment_mode = mode
        edge = db.scalars(
            select(AssetRelationship).where(
                AssetRelationship.target_asset_id == table.id
            )
        ).one()
        parent_id = edge.source_asset_id
        db.delete(edge)
        db.commit()
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        assert result.assets_created == result.assets_updated == 0
        assert result.relationships_created == 1
        db.expire_all()
        assert table.effective_data_domain_id == (
            world[4][1].id if mode == "explicit" else None
        )
        assert table.assignment_mode == mode
        assert table.resolved_domain_kind == ("domain" if mode == "explicit" else mode)
        repaired = db.scalars(
            select(AssetRelationship).where(
                AssetRelationship.target_asset_id == table.id
            )
        ).one()
        assert repaired.source_asset_id == parent_id


def test_recovery_pins_bulk_application_contract(world, monkeypatch):
    # Rollout changes after a lost acknowledgement must not switch the application semantics of an accepted run.
    from app.source_systems import sync_service
    from app.unity_catalog.sync.staging_model import StagedDiscovery
    from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    original = sync_service._batch
    crashed = False

    def interrupt(*args, **kwargs):
        # Lose the first acknowledgement after commit so its checkpoint must resolve without reapplying effects.
        nonlocal crashed
        result = original(*args, **kwargs)
        if not crashed:
            crashed = True
            raise CrashedWorker()
        return result

    with provider(world):
        monkeypatch.setattr(sync_service, "_batch", interrupt)
        with pytest.raises(CrashedWorker):
            scan(world)
        monkeypatch.setattr(sync_service, "_batch", original)
        monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "legacy")
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        db = world[0]
        db.expire_all()
        assert (
            db.get_one(StagedDiscovery, result.id).comparison["application_mode"]
            == "bulk"
        )


def test_excluded_catalog_does_not_exercise_identity_adoption(world):
    # Inventory-only excluded catalogs must not attempt to adopt a colliding manual Asset.
    from sqlalchemy import select

    from app.assets.model import Asset, AssetType
    from app.source_systems.scan_schemas import PolicyInput, ScopeRuleInput
    from app.unity_catalog.connector.mapping import provider_identity, qualified_name
    from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
    from tests.source_systems.test_scan_policy_mysql import apply, draft

    db = world[0]
    with provider(world):
        apply(
            world,
            draft(
                world,
                PolicyInput(
                    scope_rules=[
                        ScopeRuleInput(
                            name="Hold main",
                            kind="catalog",
                            pattern="main",
                            action="exclude",
                        )
                    ]
                ),
            ),
        )
        asset_type = db.scalars(
            select(AssetType).where(AssetType.code == "catalog")
        ).one()
        manual = Asset(
            asset_type_id=asset_type.id,
            source_system_id=world[3].id,
            name="main",
            origin="manual",
            external_id=provider_identity("catalog", "main-catalog"),
            external_qualified_name=qualified_name(world[3].code, "main"),
        )
        db.add(manual)
        db.commit()
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        db.refresh(manual)
        assert manual.origin == "manual" and manual.last_seen_at is None
