"""Comparison uses one real HTTP discovery and one ordinary PostgreSQL Asset application."""

import pytest
from sqlalchemy import select

from app.unity_catalog.sync.staging_model import StagedChange, StagedDiscovery
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture(autouse=True)
def comparison(monkeypatch):
    # Every fixture explicitly opts into staging verification; the application default remains off.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_BATCH_SIZE", "2")


def changes(world, run):
    # Read durable classifications rather than deriving expected outcomes from run counters alone.
    db = world[0]
    db.expire_all()
    state = db.get_one(StagedDiscovery, run.id)
    assert state.comparison["status"] == "verified", (
        run.status,
        run.error_code,
        state.comparison,
    )
    return list(
        db.scalars(
            select(StagedChange)
            .where(StagedChange.run_id == run.id)
            .order_by(StagedChange.id)
        )
    )


def test_new_unchanged_changed_move_and_recreate(world):
    # Stable provider identities retain Asset IDs while rename and content-change facts can overlap.
    with provider(world) as source:
        first = scan(world)
        assert first.status == "succeeded", first.error_code
        initial = changes(world, first)
        assert len(initial) == first.assets_created and all(
            c.category == "new" for c in initial
        )
        ids = {a.external_id: a.id for a in assets(world)}
        repeated = scan(world)
        assert repeated.status == "succeeded", repeated.error_code
        assert all(c.category == "unchanged" for c in changes(world, repeated))
        assert {a.external_id: a.id for a in assets(world)} == ids
        source["rows"][0]["name"] = "Renamed"
        source["rows"][0]["schema_name"] = "moved"
        source["rows"][0]["columns"][0]["comment"] = "New source description"
        moved = scan(world)
        assert moved.status == "succeeded", moved.error_code
        classified = changes(world, moved)
        assert any(
            c.category == "renamed_moved" and c.facts["application_changed"]
            for c in classified
        )
        assert {a.external_id: a.id for a in assets(world)} == ids
        source["rows"][0]["table_id"] = "replacement"
        recreated = scan(world)
        assert recreated.status == "succeeded", recreated.error_code
        assert any(c.category == "new" for c in changes(world, recreated))
        assert (
            sum(c.category == "potentially_missing" for c in changes(world, recreated))
            == 3
        )


def test_conflicting_claims_withhold_descendants_and_missing_candidates(world):
    # An ambiguous provider ID cannot move existing Assets or certify disappeared descendants.
    with provider(world) as source:
        assert scan(world).status == "succeeded"
        source["rows"].append(item("conflicting", "A"))
        result = scan(world)
        assert result.status == "partially_succeeded", result.error_code
        rows = changes(world, result)
        assert any(c.category == "withheld" for c in rows)
        assert not any(c.category == "potentially_missing" for c in rows)


def test_provider_fingerprints_preserve_stewardship_and_field_availability(world):
    # Provider changes are independent of effective steward text, and omission is not an explicit clear.
    with provider(world) as source:
        first = scan(world)
        db = world[0]
        table = next(a for a in assets(world) if a.name == "first")
        identifier = table.id
        table.description = "Steward description"
        db.commit()
        unchanged = scan(world)
        row = next(
            c for c in changes(world, unchanged) if c.matched_asset_id == identifier
        )
        assert row.facts["provider_changed"] is False
        source["rows"][0]["comment"] = "Provider description"
        described = scan(world)
        row = next(
            c for c in changes(world, described) if c.matched_asset_id == identifier
        )
        assert row.category == "changed" and row.facts["provider_changed"] is True
        assert db.get_one(type(table), identifier).description == "Steward description"
        source["rows"][0]["columns"][0]["nullable"] = None
        nullable = scan(world)
        assert nullable.status == "succeeded"
        column = next(
            a
            for a in assets(world)
            if a.name == "id"
            and a.external_qualified_name.startswith(
                table.external_qualified_name + "/"
            )
        )
        explicit_null = next(
            c.source_fingerprint
            for c in changes(world, nullable)
            if c.matched_asset_id == column.id
        )
        del source["rows"][0]["columns"][0]["nullable"]
        omitted = scan(world)
        row = next(
            c for c in changes(world, omitted) if c.matched_asset_id == column.id
        )
        assert (
            row.source_fingerprint != explicit_null
            and row.facts["provider_changed"] is True
        )
        assert first.assets_created > 0


def test_storage_order_dependencies_and_fingerprint_version_bootstrap(
    world, monkeypatch
):
    # Collected facts can change even where the existing Asset path deliberately has no corresponding editable field.
    with provider(world) as source:
        first = scan(world)
        target = next(a for a in assets(world) if a.name == "first")
        source["rows"][0]["storage_location"] = "file:///synthetic/new-location"
        source["rows"][0]["columns"].reverse()
        changed = scan(world)
        row = next(
            c for c in changes(world, changed) if c.matched_asset_id == target.id
        )
        assert row.category == "changed" and row.facts["provider_changed"] is True
        assert row.facts["application_changed"] is False
        # A newer reader must bootstrap safely without rewriting a completed run's immutable assertions.
        from app.unity_catalog.sync import application as unity_application
        from app.unity_catalog.sync import comparison as unity_comparison
        from app.unity_catalog.sync import staging_store

        for module in (unity_application, unity_comparison, staging_store):
            monkeypatch.setattr(module, "VERSION", 2)
        next_run = scan(world)
        row = next(
            c for c in changes(world, next_run) if c.matched_asset_id == target.id
        )
        assert (
            row.facts["fingerprint_initialized"]
            and row.facts["provider_changed"] is None
        )
        assert row.fingerprint_version == 2
        assert first.status == "succeeded"


def test_comparison_restart_reuses_checkpoint_and_pinned_mode(world, monkeypatch):
    # Losing the process midway through comparison leaves no Asset writes and resumes the committed keyset.
    from app.unity_catalog.sync import comparison as module
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    original = module._record
    attempted = 0

    def crash(*args, **kwargs):
        # Earlier bounded chunks have committed; this chunk must roll back with its cursor.
        nonlocal attempted
        attempted += 1
        if attempted == 5:
            raise CrashedWorker()
        return original(*args, **kwargs)

    monkeypatch.setattr(module, "_record", crash)
    with provider(world) as source:
        with pytest.raises(CrashedWorker):
            scan(world)
        requests = len(source["requests"])
        assert not assets(world)
        monkeypatch.setattr(module, "_record", original)
        monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "off")
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        assert len(source["requests"]) == requests
        assert len(changes(world, result)) == result.assets_created


def test_stale_target_fails_explicitly_without_overwriting_steward(world, monkeypatch):
    # A classification is provisional; a later manual edit vetoes verification under the ordinary write fence.
    from app.assets.model import Asset
    from app.unity_catalog.sync import comparison as module

    with provider(world):
        assert scan(world).status == "succeeded"
        identifier = assets(world)[0].id
        calculate = module.calculate

        def concurrent_edit(store):
            # This independent transaction models an authorized person editing after the comparison snapshot.
            calculate(store)
            with store.factory() as db:
                db.get_one(Asset, identifier).description = "Concurrent steward edit"
                db.commit()

        monkeypatch.setattr(module, "calculate", concurrent_edit)
        result = scan(world)
        assert result.status == "failed" and result.error_code == "ComparisonMismatch"
        db = world[0]
        db.expire_all()
        assert db.get_one(Asset, identifier).description == "Concurrent steward edit"
        state = db.get_one(StagedDiscovery, result.id)
        assert state.comparison["status"] == "failed"


def test_missing_is_provisional_until_existing_application_finalizes(
    world, monkeypatch
):
    # Deriving candidates never performs lifecycle mutation; the existing finalizer owns that decision.
    from app.assets.model import Asset
    from app.unity_catalog.sync import comparison as module

    with provider(world) as source:
        assert scan(world).status == "succeeded"
        source["rows"] = [item("report", "B", "VIEW")]
        calculate = module.calculate

        def inspect(store):
            # Inspect the committed change set before the generator yields its first ordinary Asset batch.
            calculate(store)
            with store.factory() as db:
                pending = list(
                    db.scalars(
                        select(StagedChange).where(
                            StagedChange.run_id == store.context.run_id,
                            StagedChange.category == "potentially_missing",
                        )
                    )
                )
                assert len(pending) == 3
                assert all(
                    db.get_one(Asset, row.matched_asset_id).status == "active"
                    for row in pending
                )

        monkeypatch.setattr(module, "calculate", inspect)
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        assert result.assets_marked_missing == 3
        assert (
            len(
                [
                    c
                    for c in changes(world, result)
                    if c.category == "potentially_missing"
                ]
            )
            == 3
        )


def test_view_dependencies_and_definition_availability_are_source_facts(world):
    # Collected dependencies participate in fingerprints; disabled SQL collection retains only a redaction marker.
    from app.source_systems.model import SourceSystemConnection
    from app.unity_catalog.sync.staging_model import StagedObservation

    db, _, _, system, _ = world
    with provider(world) as source:
        source["rows"][1]["view_definition"] = "SELECT synthetic_first"
        first = scan(world)
        view = next(a for a in assets(world) if a.name == "report")
        original = next(
            c for c in changes(world, first) if c.applied_asset_id == view.id
        )
        source["rows"][1]["view_definition"] = "SELECT synthetic_hidden_change"
        hidden = scan(world)
        row = next(c for c in changes(world, hidden) if c.matched_asset_id == view.id)
        assert row.source_fingerprint == original.source_fingerprint
        source["rows"][1]["view_dependencies"] = {"dependencies": []}
        dependency = scan(world)
        row = next(
            c for c in changes(world, dependency) if c.matched_asset_id == view.id
        )
        assert row.category == "changed" and row.facts["provider_changed"]
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == system.id
            )
        )
        connection.connection_options_json = {
            **connection.connection_options_json,
            "include_view_definitions": True,
        }
        db.commit()
        collected = scan(world)
        row = next(
            c for c in changes(world, collected) if c.matched_asset_id == view.id
        )
        assert row.source_fingerprint != original.source_fingerprint
        payload = db.scalar(
            select(StagedObservation.payload).where(
                StagedObservation.run_id == collected.id,
                StagedObservation.locator == view.external_qualified_name,
            )
        )
        assert (
            payload["metadata_json"]["view_definition"]
            == "SELECT synthetic_hidden_change"
        )


def test_direct_attribute_edit_invalidates_target_snapshot(world, monkeypatch):
    # Child state is relevant even for writers that do not touch the parent Asset timestamp.
    from sqlalchemy import text

    from app.unity_catalog.sync import comparison as module

    with provider(world):
        assert scan(world).status == "succeeded"
        calculate = module.calculate

        def concurrent_value(store):
            # Mutate only one owned fixture value after calculation, using the database's normal timestamp trigger.
            calculate(store)
            with store.factory() as db, db.begin():
                db.connection().execute(
                    text(
                        "UPDATE asset_attribute_value SET value_string='CHANGED' WHERE id=(SELECT min(v.id) FROM asset_attribute_value v JOIN asset a ON a.id=v.asset_id WHERE a.source_system_id=:source AND v.value_string IS NOT NULL)"
                    ),
                    {"source": store.context.source_id},
                )

        monkeypatch.setattr(module, "calculate", concurrent_value)
        result = scan(world)
        assert result.status == "failed" and result.error_code == "ComparisonMismatch"


def test_incomplete_classification_fails_before_any_asset_is_applied(
    world, monkeypatch
):
    # Missing comparison evidence is a failure, never a reason to fall back and claim equivalence.
    from sqlalchemy import delete

    from app.unity_catalog.sync import comparison_units

    summarize = comparison_units.summarize

    def incomplete(store):
        # Corrupt the still-mutable classification before its frozen summary; post-barrier membership edits are rejected by PostgreSQL.
        with store.factory() as db, db.begin():
            first_id = db.scalar(
                select(func.min(StagedChange.id)).where(
                    StagedChange.run_id == store.context.run_id
                )
            )
            db.execute(delete(StagedChange).where(StagedChange.id == first_id))
        return summarize(store)

    from sqlalchemy import func

    monkeypatch.setattr(comparison_units, "summarize", incomplete)
    with provider(world):
        result = scan(world)
        assert result.status == "failed" and result.error_code == "ComparisonMismatch"
        assert not assets(world)
        world[0].expire_all()
        assert (
            world[0].get_one(StagedDiscovery, result.id).comparison["status"]
            == "failed"
        )


def test_modes_keep_exactly_one_application_and_no_extra_remote_discovery(
    world, monkeypatch
):
    # Rollout modes add local comparison work while preserving exactly one ordinary upsert per eligible observation.
    from app.assets import source_sync_service

    original = source_sync_service.upsert_asset_from_source
    calls = []

    def apply(*args, **kwargs):
        # Count real writes without replacing their validation or persistence behavior.
        calls.append(kwargs["external_id"])
        return original(*args, **kwargs)

    monkeypatch.setattr(source_sync_service, "upsert_asset_from_source", apply)
    with provider(world) as source:
        monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "off")
        initial = scan(world)
        assert initial.status == "succeeded" and len(calls) == initial.assets_discovered
        requests = len(source["requests"])
        assert not list(
            world[0].scalars(
                select(StagedChange).where(StagedChange.run_id == initial.id)
            )
        )
        monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "calculate")
        calls.clear()
        result = scan(world)
        assert (
            result.status == "succeeded"
            and result.assets_created == result.assets_updated == 0
        )
        assert (
            len(calls) == result.assets_discovered
            and len(source["requests"]) == 2 * requests
        )
        state = world[0].get_one(StagedDiscovery, result.id)
        assert state.comparison["status"] == "calculated"
        rows = list(
            world[0].scalars(
                select(StagedChange).where(StagedChange.run_id == result.id)
            )
        )
        assert rows and all(
            not row.verified and row.applied_asset_id is not None for row in rows
        )


def test_unsupported_durable_fingerprint_version_does_not_fall_back(world, monkeypatch):
    # A resumed classification contract cannot be reinterpreted under a different fingerprint schema.
    from app.unity_catalog.sync import comparison as module

    calculate = module.calculate

    def old_contract(store):
        # Mutate only fixture-owned durable state to model a version this worker cannot validate.
        with store.transaction() as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            state.comparison = {**state.comparison, "version": 99}
        calculate(store)

    monkeypatch.setattr(module, "calculate", old_contract)
    with provider(world):
        result = scan(world)
        assert result.status == "failed" and result.error_code == "ComparisonMismatch"
        assert not assets(world)


@pytest.mark.parametrize("old_value", ["1.0", "true"])
def test_legacy_json_equality_does_not_create_false_metadata_changes(world, old_value):
    # Older receipts can have numerically equivalent JSON types; the existing importer treats these as unchanged.
    from sqlalchemy import text

    with provider(world) as source:
        source["rows"][0]["columns"][0]["position"] = 1
        assert scan(world).status == "succeeded"
        db = world[0]
        column = next(
            a for a in assets(world) if a.external_qualified_name.endswith("/first/id")
        )
        db.connection().execute(
            text(
                "UPDATE asset SET metadata_json=jsonb_set(metadata_json,'{_source_sync,properties,position}',CAST(:value AS jsonb)) WHERE id=:id"
            ),
            {"value": old_value, "id": column.id},
        )
        db.commit()
        result = scan(world)
        assert result.status == "succeeded" and result.assets_updated == 0
        assert all(c.category == "unchanged" for c in changes(world, result))
