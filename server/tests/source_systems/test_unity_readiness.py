"""Readiness proves exact accepted membership and remains invalidatable until terminal commit."""

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError

from app.assets.model import Asset
from app.unity_catalog.sync import finalization as unity_finalization
from app.unity_catalog.sync import readiness as unity_readiness
from app.unity_catalog.sync.staging_model import (
    StagedChange,
    StagedDiscovery,
    StagedFinalizationReceipt,
    StagedObservation,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover
from tests.source_systems.test_unity_finalization import latest


@pytest.fixture(autouse=True)
def bounded(monkeypatch):
    # Tiny units force prefix boundaries on real PostgreSQL/HTTP fixtures without changing connector defaults.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_BATCH_SIZE", "2")


@pytest.mark.parametrize("position", [0, 1, -1])
@pytest.mark.parametrize("field", ["applied_asset_id", "verified"])
def test_outstanding_claim_blocks_readiness(world, monkeypatch, position, field):
    # Outstanding work at every part of the immutable input must fail rather than disappear behind an empty-set LIMIT.
    original = unity_readiness.ensure
    changed = False

    def incomplete(store, kind):
        nonlocal changed
        if kind == "applied" and not changed:
            with store.factory() as db, db.begin():
                records = db.scalars(
                    select(StagedChange)
                    .join(
                        StagedObservation,
                        StagedObservation.id == StagedChange.observation_id,
                    )
                    .where(
                        StagedChange.run_id == store.context.run_id,
                        StagedChange.category != "withheld",
                    )
                    .order_by(StagedObservation.identity_key)
                ).all()
                row = records[
                    0 if position == 0 else len(records) // 2 if position == 1 else -1
                ]
                setattr(row, field, None if field == "applied_asset_id" else False)
            changed = True
        original(store, kind)

    monkeypatch.setattr(unity_readiness, "ensure", incomplete)
    with provider(world):
        result = scan(world)
    assert (
        changed
        and result.status == "failed"
        and result.error_code == "ComparisonMismatch"
    )
    assert (
        assets(world) and not world[0].get_one(StagedDiscovery, result.id).finalization
    )


@pytest.mark.parametrize("point", ["before_commit", "after_commit"])
def test_readiness_crash_rechecks_with_new_owner_without_effect_replay(
    world, monkeypatch, point
):
    # A committed prefix survives unknown acknowledgement; a new owner rechecks mutable facts with fresh qualified receipts.
    original_step = unity_readiness.step
    original_ensure = unity_readiness.ensure
    crashed = False

    def step(*args, **kwargs):
        nonlocal crashed
        unit = original_step(*args, **kwargs)
        if point == "before_commit" and not crashed:
            crashed = True
            raise CrashedWorker()
        return unit

    def ensure(store, kind):
        nonlocal crashed
        if point == "after_commit" and kind == "applied" and not crashed:
            with store.transaction() as (db, run):
                state = db.get_one(StagedDiscovery, run.id, with_for_update=True)
                original_step(db, state, run, kind, 2)
            crashed = True
            raise CrashedWorker()
        original_ensure(store, kind)

    monkeypatch.setattr(unity_readiness, "step", step)
    monkeypatch.setattr(unity_readiness, "ensure", ensure)
    with provider(world):
        with pytest.raises(CrashedWorker):
            scan(world)
        old = latest(world)
        stable = {a.external_id: a.id for a in assets(world)}
        observed = old.assets_discovered
        monkeypatch.setattr(unity_readiness, "step", original_step)
        monkeypatch.setattr(unity_readiness, "ensure", original_ensure)
        result = recover(world)
    assert result.status == "succeeded", result.error_code
    assert result.assets_discovered == observed
    assert stable == {a.external_id: a.id for a in assets(world)}


def test_membership_is_frozen_and_equal_counts_cannot_replace_a_claim(
    world, monkeypatch
):
    # Replacement with the same number of rows is rejected at the database boundary, before any proof can trust it.
    original = unity_readiness.ensure
    rejected = []

    def mutate(store, kind):
        if kind == "applied" and not rejected:
            with store.factory() as db:
                key = db.scalar(
                    select(StagedChange.key)
                    .where(StagedChange.run_id == store.context.run_id)
                    .limit(1)
                )
                with pytest.raises(IntegrityError):
                    with db.begin_nested():
                        db.execute(
                            update(StagedChange)
                            .where(
                                StagedChange.run_id == store.context.run_id,
                                StagedChange.key == key,
                            )
                            .values(key="o:999999999")
                        )
                assert db.scalar(text("SELECT 1")) == 1
                rejected.append(True)
        original(store, kind)

    monkeypatch.setattr(unity_readiness, "ensure", mutate)
    with provider(world):
        result = scan(world)
    assert rejected and result.status == "succeeded", result.error_code


@pytest.mark.parametrize(
    "edit",
    [
        "description",
        "missing_status",
        "missing_eligibility",
        "positive_identity",
        "case_identity",
        "receipt",
    ],
)
def test_late_target_changes_and_receipt_corruption_cannot_reuse_evidence(
    world, monkeypatch, edit
):
    # Only mutable facts required by the original readiness contract invalidate guards; descriptive stewardship survives.
    original = unity_finalization.prepare_compatibility
    edited = []

    def after(store):
        original(store)
        with store.factory() as db, db.begin():
            if edit == "receipt":
                row = db.scalar(
                    select(StagedFinalizationReceipt)
                    .where(
                        StagedFinalizationReceipt.run_id == store.context.run_id,
                        StagedFinalizationReceipt.stage
                        == "comparison_applied_verification",
                    )
                    .order_by(StagedFinalizationReceipt.id.desc())
                )
                row.payload = {**row.payload, "checkpoint_digest": "corrupt"}
            else:
                query = select(Asset.id).where(
                    Asset.source_system_id == store.context.source_id
                )
                if edit in {"missing_status", "missing_eligibility"}:
                    query = query.where(Asset.status == "missing")
                identifier = db.scalar(query.limit(1))
                assert identifier is not None
                values = (
                    {"description": "Steward retained"}
                    if edit == "description"
                    else {"status": "active"}
                    if edit == "missing_status"
                    else {"scan_eligible": False}
                    if edit == "missing_eligibility"
                    else {
                        "external_id": db.scalar(
                            select(Asset.external_id).where(Asset.id == identifier)
                        ).upper()
                    }
                    if edit == "case_identity"
                    else {"external_id": "unexpected-native-identity"}
                )
                db.connection().execute(
                    update(Asset.__table__)
                    .where(Asset.id == identifier)
                    .values(**values)
                )
                edited.append(identifier)

    monkeypatch.setattr(unity_finalization, "prepare_compatibility", after)
    with provider(world) as remote:
        if edit in {"missing_status", "missing_eligibility"}:
            # Import the original targets before removing provider evidence; no target IDs are manufactured to pass.
            monkeypatch.setattr(unity_finalization, "prepare_compatibility", original)
            assert scan(world).status == "succeeded"
            remote["rows"].pop(0)
            monkeypatch.setattr(unity_finalization, "prepare_compatibility", after)
        result = scan(world)
    if edit == "description":
        assert result.status == "succeeded", result.error_code
        assert world[0].get_one(Asset, edited[0]).description == "Steward retained"
    else:
        assert result.status == "failed" and result.error_code == "ComparisonMismatch"
        assert (
            world[0]
            .get_one(StagedDiscovery, result.id)
            .finalization.get("required_complete")
            is not True
        )


@pytest.mark.parametrize("withheld", [False, True])
def test_finalization_reuses_exact_withheld_count_without_pending_set_probe(
    world, monkeypatch, withheld
):
    # Coverage flags come from the durable exact proof, including the empty case, without another whole-input search.
    from sqlalchemy import event

    original = unity_finalization.initialize
    checked = []

    def initialize(store, *args):
        statements = []
        with store.factory() as db:
            bound = db.get_bind()

        def observed(_connection, _cursor, statement, _parameters, _context, _many):
            # Inspect client-issued statements only; transactional database protections remain enabled.
            statements.append(statement)

        event.listen(bound, "before_cursor_execute", observed)
        try:
            original(store, *args)
        finally:
            event.remove(bound, "before_cursor_execute", observed)
        assert not any("source_staged_change" in statement for statement in statements)
        checked.append(True)

    monkeypatch.setattr(unity_finalization, "initialize", initialize)
    with provider(world) as remote:
        if withheld:
            from tests.connectors.unity_catalog.test_unity_identity_mysql import item

            remote["rows"].append(item("conflicting", "A"))
        result = scan(world)
    assert checked and result.status == (
        "partially_succeeded" if withheld else "succeeded"
    ), result.error_code
    state = world[0].get_one(StagedDiscovery, result.id)
    assert state.finalization["has_withheld"] is withheld
