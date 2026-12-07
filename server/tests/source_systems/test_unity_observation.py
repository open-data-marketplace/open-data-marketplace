"""Accepted unchanged observations preserve semantics with real PostgreSQL receipts."""

import logging

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.assets.model import Asset
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture(autouse=True)
def staged(monkeypatch):
    # Each case owns a migrated PostgreSQL schema and uses the existing one-writer staged engine.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")


def metrics(caplog):
    # Aggregate operational telemetry is independent of source metadata and never includes SQL parameters.
    return next(
        r.scan_telemetry
        for r in reversed(caplog.records)
        if hasattr(r, "scan_telemetry")
    )


def test_unchanged_presence_and_mapping_share_writes_without_semantic_clocks(
    world, caplog, monkeypatch
):
    # Fresh mapping evaluation still occurs, but unchanged Assets are scalar snapshots rather than ORM-loaded targets.
    from sqlalchemy import func

    from app.assets import history_service
    from app.assets.history_model import AssetHistory
    from app.audit.model import AuditRecord

    db = world[0]
    with provider(world):
        assert scan(world).status == "succeeded"
        before = {
            a.id: (a.updated_at, a.metadata_updated_at, a.assignment_resolved_at)
            for a in assets(world)
        }
        audit_count = db.scalar(select(func.count()).select_from(AuditRecord))
        db.rollback()
        loaded = []
        history_sql = []

        def historical_snapshot_forbidden(*_args, **_kwargs):
            raise AssertionError("Unchanged application serialized historical state")

        def history_statement(_connection, _cursor, statement, *_args):
            if "asset_history" in statement.lower():
                history_sql.append(statement)

        def attached(session, instance):
            # Count only trusted application transactions, excluding later independent verification reads.
            if isinstance(instance, Asset) and "unity_comparison_batch" in session.info:
                loaded.append(instance.id)

        caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
        event.listen(Session, "loaded_as_persistent", attached)
        event.listen(world[1].kw["bind"], "before_cursor_execute", history_statement)
        monkeypatch.setattr(
            history_service, "build_snapshot", historical_snapshot_forbidden
        )
        try:
            result = scan(world)
        finally:
            event.remove(Session, "loaded_as_persistent", attached)
            event.remove(
                world[1].kw["bind"], "before_cursor_execute", history_statement
            )
        assert result.status == "succeeded", result.error_code
        assert result.assets_unchanged == len(before)
        assert (
            result.assets_created
            == result.assets_updated
            == result.assets_marked_missing
            == 0
        )
        assert loaded == []
        assert history_sql == []
        assert db.scalar(select(func.count()).select_from(AssetHistory)) == 0
        report = metrics(caplog)
        assert report["assets"]["mapping_evaluated"] == len(before)
        assert report["assets"]["mapping_reused"] == 0
        assert report["assets"]["metadata_snapshots"] == len(before)
        assert (
            report["database"].get("assignment_resolved_at_individual_executions", 0)
            == 0
        )
        assert report["database"]["assignment_resolved_at_batch_rows"] == len(before)
        assert report["database"]["last_seen_at_batch_rows"] == len(before)
        for asset in assets(world):
            assert (asset.updated_at, asset.metadata_updated_at) == before[asset.id][:2]
            assert asset.assignment_resolved_at > before[asset.id][2]
            assert asset.last_seen_at == result.started_at
        assert db.scalar(select(func.count()).select_from(AuditRecord)) == audit_count


def test_fifty_unchanged_assets_match_history_disabled_application_sql(
    world, monkeypatch
):
    import json
    from collections import Counter
    from pathlib import Path
    from threading import get_ident

    from app.assets import history_service, source_sync_service
    from app.source_systems import sync_service

    original = sync_service._batch
    label = "enabled"
    applying = False
    owner = get_ident()
    operations = {"enabled": Counter(), "disabled": Counter()}

    def batch(*args, **kwargs):
        nonlocal applying
        applying = True
        try:
            return original(*args, **kwargs)
        finally:
            applying = False

    def statement(_connection, _cursor, sql, *_args):
        if applying and get_ident() == owner:
            operations[label][sql.lstrip().split(None, 1)[0].upper()] += 1

    def no_snapshot(*_args, **_kwargs):
        raise AssertionError("An unchanged observation serialized historical state")

    with provider(world) as upstream:
        upstream["rows"][0]["columns"] = [
            dict(name=f"c{number}", column_id=str(number), type_name="STRING")
            for number in range(40)
        ]
        assert scan(world).status == "succeeded"
        assert len(assets(world)) == 50
        monkeypatch.setattr(sync_service, "_batch", batch)
        monkeypatch.setattr(history_service, "build_snapshot", no_snapshot)
        event.listen(world[1].kw["bind"], "before_cursor_execute", statement)
        try:
            assert scan(world).status == "succeeded"
            label = "disabled"
            # This counterfactual exists only in the isolated test, never as a runtime opt-out.
            with monkeypatch.context() as disabled:
                disabled.setattr(
                    history_service, "stage_existing_many", lambda *_a, **_k: None
                )
                disabled.setattr(
                    source_sync_service, "stage_existing", lambda *_a, **_k: None
                )
                disabled.setattr(
                    history_service, "finalize_history_unit", lambda *_a, **_k: None
                )
                assert scan(world).status == "succeeded"
        finally:
            event.remove(world[1].kw["bind"], "before_cursor_execute", statement)
    assert operations["enabled"] and operations["enabled"] == operations["disabled"]
    output = (
        Path(__file__).resolve().parents[3]
        / "test-results"
        / "asset-history-phase2"
        / "unchanged-counterfactual.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(operations, indent=2) + "\n")


@pytest.mark.parametrize(
    "change", ["source_default", "policy", "explicit", "parent", "locator"]
)
def test_mapping_inputs_are_reevaluated_even_with_matching_provider_hash(
    world, caplog, change
):
    # The evaluator is never cached by metadata or by an unchanged effective domain.
    from app.source_systems.scan_schemas import (
        DomainRuleInput,
        PolicyInput,
        ScopeRuleInput,
    )
    from tests.source_systems.test_scan_policy_mysql import apply, draft

    db, _, _, source, domains = world
    with provider(world) as remote:
        assert scan(world).status == "succeeded"
        current = assets(world)
        table = next(a for a in current if a.name == "first")
        catalog = next(a for a in current if a.name == "main")
        schema = next(
            a
            for a in current
            if a.name == "sales" and "/main/" in a.external_qualified_name
        )
        target = table
        expected = domains[1].id
        if change == "source_default":
            source.data_domain_id = domains[1].id
            target = catalog
        elif change == "policy":
            # The published catalog mapping must override the source default on the unchanged table.
            apply(
                world,
                draft(
                    world,
                    PolicyInput(
                        catalog_review_enabled=True,
                        default_scan_action="exclude",
                        scope_rules=[
                            ScopeRuleInput(
                                name="New rule",
                                kind="catalog",
                                pattern="main",
                                action="include",
                            )
                        ],
                        domain_rules=[
                            DomainRuleInput(
                                name="New rule",
                                kind="catalog",
                                pattern="main",
                                action="domain",
                                domain_id=domains[0].id,
                            )
                        ],
                    ),
                ),
            )
            expected = domains[0].id
        elif change == "explicit":
            table.data_domain_id = domains[0].id
            expected = domains[0].id
        elif change == "parent":
            # Namespace inheritance follows policy rules, not a parent's explicit steward override.
            schema.data_domain_id = domains[0].id
        else:
            remote["rows"][0]["schema_name"] = "moved"
            # Moving within the same published catalog keeps its mapped Data Domain.
            expected = domains[1].id
        db.commit()
        caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        db.expire_all()
        assert db.get_one(Asset, target.id).effective_data_domain_id == expected
        assert (
            metrics(caplog)["assets"]["mapping_evaluated"] == result.assets_discovered
        )
        assert metrics(caplog)["assets"]["mapping_reused"] == 0
        assert (
            next(a.id for a in assets(world) if a.external_id == table.external_id)
            == table.id
        )


def test_unknown_comparison_evidence_uses_domain_path_but_batches_mapping(
    world, monkeypatch, caplog
):
    # Missing child-version evidence cannot certify metadata reuse; it does not justify per-Asset evaluation timestamp writes.
    from app.unity_catalog.sync import comparison as unity_comparison

    original = unity_comparison._insert

    def incomplete(db, records):
        # Legacy evidence must be constructed before the membership freeze; post-freeze mutation correctly fails its guard.
        for row in records:
            row["target_state"].pop("attribute_versions", None)
        original(db, records)

    with provider(world):
        assert scan(world).status == "succeeded"
        monkeypatch.setattr(unity_comparison, "_insert", incomplete)
        caplog.set_level(logging.INFO, logger="app.source_systems.telemetry")
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        report = metrics(caplog)
        assert report["assets"].get("metadata_snapshots", 0) == 0
        assert report["assets"]["metadata_domain_path"] == result.assets_discovered
        assert (
            report["database"].get("assignment_resolved_at_individual_executions", 0)
            == 0
        )


@pytest.mark.parametrize("after_commit", [False, True])
def test_unchanged_receipt_recovery_is_atomic(world, monkeypatch, after_commit):
    # Crash injection around an actual PostgreSQL COMMIT exercises the coalesced writes and counters together.
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    crashed = False

    def interrupt(session):
        # Injection happens after the coalesced SQL and atomic receipt have been prepared, around the real commit.
        nonlocal crashed
        if (
            not crashed
            and not session.in_nested_transaction()
            and session.info.get("unity_application") is not None
        ):
            crashed = True
            raise CrashedWorker()

    with provider(world):
        assert scan(world).status == "succeeded"
        expected = {a.external_id: a.id for a in assets(world)}
        event_name = "after_commit" if after_commit else "before_commit"
        event.listen(Session, event_name, interrupt)
        try:
            with pytest.raises(CrashedWorker):
                scan(world)
        finally:
            event.remove(Session, event_name, interrupt)
        assert crashed
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        assert result.assets_discovered == result.assets_unchanged == len(expected)
        assert (
            result.assets_created
            == result.assets_updated
            == result.assets_marked_missing
            == 0
        )
        assert {a.external_id: a.id for a in assets(world)} == expected


def test_reappearance_with_equal_fingerprint_restores_prior_lifecycle(world):
    # An unchanged provider document cannot bypass the scanner-owned missing receipt or a person's prior lifecycle.
    db = world[0]
    with provider(world) as remote:
        # Stable native IDs make every reappearing descendant provably continuous; name-only generations are deliberately separate.
        remote["rows"][0]["columns"][1]["column_id"] = "stable-label"
        assert scan(world).status == "succeeded"
        table = next(a for a in assets(world) if a.name == "first")
        identifier = table.id
        table.status = "deprecated"
        db.commit()
        original = remote["rows"].pop(0)
        assert scan(world).status == "succeeded"
        db.expire_all()
        assert db.get_one(Asset, identifier).status == "missing"
        remote["rows"].insert(0, original)
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        db.expire_all()
        restored = db.get_one(Asset, identifier)
        assert restored.status == "deprecated"
        assert restored.last_seen_at == result.started_at
        assert "_lifecycle_before_missing" not in restored.metadata_json
        assert result.assets_created == 0


def test_direct_child_edit_and_steward_assignment_after_classification(
    world, monkeypatch
):
    # Attribute rows have their own versions; concurrent explicit stewardship is merged from current locked target state.
    from sqlalchemy import text

    from app.unity_catalog.sync import comparison as unity_comparison

    original = unity_comparison.calculate
    db = world[0]
    with provider(world):
        assert scan(world).status == "succeeded"
        identifier = next(a.id for a in assets(world) if a.name == "first")

        def edit(store):
            # Independent committed writes occur after durable calculation and before the target locks are taken.
            original(store)
            with store.factory() as other, other.begin():
                asset = other.get_one(Asset, identifier)
                asset.data_domain_id = world[4][0].id
                asset.description = "Steward during discovery"
                other.connection().execute(
                    text(
                        "UPDATE asset_attribute_value SET value_string='CHANGED' WHERE id=(SELECT min(v.id) FROM asset_attribute_value v JOIN asset a ON a.id=v.asset_id WHERE a.source_system_id=:source AND v.value_string IS NOT NULL)"
                    ),
                    {"source": store.context.source_id},
                )

        monkeypatch.setattr(unity_comparison, "calculate", edit)
        result = scan(world)
        assert result.status == "succeeded", result.error_code
        db.expire_all()
        asset = db.get_one(Asset, identifier)
        assert asset.effective_data_domain_id == world[4][0].id
        assert asset.assignment_mode == "explicit"
        assert asset.description == "Steward during discovery"
        assert (
            asset.metadata_json["_source_sync"]["field_ownership"]["description"]
            == "steward"
        )


def test_operational_timestamp_exemption_does_not_escape_to_semantic_writes(world):
    # The PostgreSQL timestamp trigger must still protect later raw semantic writes on a reused connection.
    from sqlalchemy import text

    db = world[0]
    with provider(world):
        assert scan(world).status == "succeeded"
        assert scan(world).status == "succeeded"
        asset = next(a for a in assets(world) if a.name == "first")
        previous = asset.updated_at
        db.connection().execute(
            text("UPDATE asset SET description='Later semantic edit' WHERE id=:id"),
            {"id": asset.id},
        )
        db.commit()
        db.refresh(asset)
        assert asset.updated_at > previous


def test_inactive_asset_type_still_vetoes_unchanged_metadata(world, monkeypatch):
    # Reused content cannot bypass the ordinary metamodel availability validator.
    from app.assets.model import AssetType
    from app.unity_catalog.sync import comparison as unity_comparison

    original = unity_comparison.calculate

    def deactivate(store):
        # Change only the fixture's definition after the comparison has accepted equal provider content.
        original(store)
        with store.factory() as db, db.begin():
            db.scalars(
                select(AssetType).where(AssetType.code == "table")
            ).one().is_active = False

    with provider(world):
        assert scan(world).status == "succeeded"
        monkeypatch.setattr(unity_comparison, "calculate", deactivate)
        result = scan(world)
        assert (
            result.status == "failed"
            and result.error_code == "metamodel_validation_failed"
        )
        assert result.assets_marked_missing == 0
