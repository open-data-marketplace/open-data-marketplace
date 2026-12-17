"""Exact bounded replay budgeting on owned PostgreSQL and HTTP fixtures."""

from collections import Counter
from datetime import UTC, datetime, timedelta
from time import perf_counter

import pytest
from sqlalchemy import delete, event, insert, select, text
from sqlalchemy.exc import IntegrityError

from app.unity_catalog.connector.fingerprints import VERSION
from app.unity_catalog.sync import staging_store
from app.unity_catalog.sync.comparison import ComparisonMismatch
from app.unity_catalog.sync.comparison_units import Summary, input_id, save
from app.unity_catalog.sync.staging_model import (
    StagedChange,
    StagedFinalizationReceipt,
    StagedObservation,
)
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.external_applications.test_application_catalog_scans_mysql import (
    scan_world as scan_world,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_claim_points import nodes, populate
from tests.source_systems.test_unity_identity_validation import input_state


def classified(world, count=7, fault=None):
    # Only fixture-owned claims/receipts are constructed; complete scanner behavior
    # is exercised separately below through the ordinary queue and real HTTP client.
    db = world[0]
    state = input_state(
        world,
        [
            (f"provider-{i}", f"unity_catalog://mixed/c{i % 3}/s/t{i}")
            for i in range(count)
        ],
    )
    observed = db.scalars(
        select(StagedObservation)
        .where(StagedObservation.run_id == state.run_id)
        .order_by(StagedObservation.id)
    ).all()
    kinds = ["new", "unchanged", "changed", "renamed_moved", "withheld"]
    records = [
        {
            "run_id": state.run_id,
            "epoch": state.epoch,
            "key": "o:" + str(row.id),
            "observation_id": row.id,
            "locator": row.locator,
            "category": kinds[i % len(kinds)],
            "reason": "fixture",
            "fingerprint_version": VERSION,
            "facts": {"selected_scope_held": False},
            "target_state": {},
        }
        for i, row in enumerate(observed)
    ]
    # Malformed-link controls are built before the real frozen-membership trigger
    # takes effect; no test disables that database protection.
    if fault == "absent":
        records.pop(0)
    elif fault == "duplicate":
        records.append(
            {**records[0], "key": "contradictory-link", "category": "unchanged"}
        )
    elif fault == "key":
        records[0]["key"] = "not-canonical"
    elif fault == "run":
        records[0]["run_id"] = input_state(world, []).run_id
    elif fault == "epoch":
        records[0]["epoch"] += 1
    elif fault in {"category", "missing"}:
        records[0]["category"] = (
            "unknown" if fault == "category" else "potentially_missing"
        )
    elif fault == "fingerprint":
        records[0]["fingerprint_version"] += 1
    db.execute(insert(StagedChange), records)
    state.phase = "accepted"
    state.validation = {"input_id": "fixture-input", "complete": True}
    state.comparison = {"mode": "verify", "status": "calculated", "version": VERSION}
    summary = Summary(
        input_id=input_id(state),
        epoch=state.epoch,
        done=True,
        pass_name="complete",
        observations=count,
        changes=count,
        counts=dict(Counter(row["category"] for row in records)),
    )
    save(db, state, "completion", summary)
    db.commit()
    return state, [row.id for row in observed]


def test_sparse_ordered_points_equal_previous_complete_categories(world):
    # Selected observations can cross namespaces and arrive in a sparse order;
    # missing-candidate rows belong to a different key space and are not selected.
    db = world[0]
    state, ids = classified(world)
    selected = [ids[-1], ids[0], ids[3], ids[4]]
    expected = dict(
        db.execute(
            select(StagedChange.observation_id, StagedChange.category).where(
                StagedChange.run_id == state.run_id,
                StagedChange.epoch == state.epoch,
                StagedChange.observation_id.in_(selected),
            )
        ).all()
    )
    result = staging_store._replay_categories(db, state, selected)
    assert result == expected and list(result) == selected
    assert state.observation_cursor == state.enumeration_cursor == 0
    assert staging_store._replay_categories(db, state, []) == {}


@pytest.mark.parametrize(
    "fault",
    [
        "absent",
        "duplicate",
        "key",
        "run",
        "epoch",
        "category",
        "missing",
        "fingerprint",
    ],
)
def test_incomplete_or_contradictory_points_never_budget_free_work(world, fault):
    # Malformed input must fail explicitly, never overwrite a dictionary entry
    # or silently turn an unresolved creation into an unchanged observation.
    db = world[0]
    state, ids = classified(world, fault=fault)
    with pytest.raises(ComparisonMismatch):
        staging_store._replay_categories(db, state, ids)
    assert state.observation_cursor == state.enumeration_cursor == 0


@pytest.mark.parametrize("fault", ["input", "algorithm", "receipt", "pending", "ids"])
def test_budget_requires_current_input_algorithm_and_exact_membership(world, fault):
    # An old completion receipt or duplicate selection cannot authorize a replay prefix.
    db = world[0]
    state, ids = classified(world)
    if fault == "input":
        state.input_hash = "different-input"
    elif fault == "algorithm":
        # Keep malformed receipt fixtures typed without weakening the JSON contract.
        completion = state.comparison["completion"]
        assert isinstance(completion, dict)
        state.comparison = {
            **state.comparison,
            "completion": {**completion, "version": 999},
        }
    elif fault == "receipt":
        db.execute(
            delete(StagedFinalizationReceipt).where(
                StagedFinalizationReceipt.run_id == state.run_id
            )
        )
    elif fault == "pending":
        state.comparison = {**state.comparison, "status": "pending"}
    else:
        ids.append(ids[0])
    db.commit()
    with pytest.raises(ComparisonMismatch):
        staging_store._replay_categories(db, state, ids)


def test_global_canonical_constraint_rejects_a_second_canonical_claim(world):
    # The existing unique canonical index remains authoritative; no new index is needed.
    db = world[0]
    state, ids = classified(world)
    other = input_state(world, [])
    with pytest.raises(IntegrityError), db.begin_nested():
        db.execute(
            text("""INSERT INTO source_staged_change(run_id,epoch,key,observation_id,locator,category,reason,fingerprint_version,facts,target_state)
            SELECT :other,epoch,key,observation_id,locator,category,reason,fingerprint_version,facts,target_state
            FROM source_staged_change WHERE run_id=:run AND observation_id=:id"""),
            {"run": state.run_id, "other": other.run_id, "id": ids[0]},
        )
    assert len(staging_store._replay_categories(db, state, ids)) == len(ids)


@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
def test_fresh_run_uses_bounded_observation_points_without_statistics(
    world, mode, record_property
):
    # Only older rows are analyzed. The fresh run must use observation-ID points
    # even when no current-run histogram entry exists and parameters are generic.
    db = world[0]
    old = input_state(world, [])
    populate(db, old, 20000)
    db.execute(text("ANALYZE source_staged_change"))
    db.commit()
    state, ids = classified(world, 500)
    db.execute(text("SET LOCAL plan_cache_mode=" + mode))
    db.execute(
        text(
            "PREPARE replay_points(bigint[]) AS "
            + staging_store._REPLAY_CATEGORY_POINTS.text.replace(":identifiers", "$1")
        )
    )
    try:
        plan = db.scalar(
            text(
                "EXPLAIN(ANALYZE,BUFFERS,FORMAT JSON) EXECUTE replay_points(ARRAY["
                + ",".join(map(str, ids))
                + "]::bigint[])"
            )
        )
    finally:
        db.execute(text("DEALLOCATE replay_points"))
    points = [
        n for n in nodes(plan) if n.get("Index Name") == "ix_staged_change_observation"
    ]
    assert points and all(
        n["Actual Rows"] <= 1 and n["Actual Loops"] == 500 for n in points
    )
    assert plan[0]["Plan"]["Actual Rows"] == 500
    assert plan[0]["Execution Time"] < 5000
    statements = []

    def count_sql(*_args):
        # Five hundred selected observations require two round trips, not five
        # hundred application queries: receipt qualification plus one set query.
        statements.append(1)

    event.listen(db.get_bind(), "before_cursor_execute", count_sql)
    try:
        assert len(staging_store._replay_categories(db, state, ids)) == 500
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", count_sql)
    assert len(statements) == 2
    record_property("lookup_plan_execution_ms", plan[0]["Execution Time"])


def test_mixed_catalog_recovery_preserves_budget_ids_and_unchanged_ceiling(
    world, monkeypatch, record_property
):
    # Ten wide catalogs plus ordinary catalogs exercise real mixed new/unchanged
    # preparation, parent order, creation limits and final readiness on PostgreSQL.
    for key, value in {
        "SYNC_UNITY_DISCOVERY_MODE": "staged",
        "UNITY_STAGING_COMPARISON_MODE": "verify",
        "UNITY_STAGING_APPLICATION_MODE": "bulk",
        "UNITY_STAGING_APPLICATION_BATCH_SIZE": "500",
        "UNITY_STAGING_APPLICATION_CREATION_COST": "512",
    }.items():
        monkeypatch.setenv(key, value)
    original, resolve = (
        staging_store.StagingStore._next_replay,
        staging_store._replay_categories,
    )
    resolved, preparations = [], []

    def categories(db, state, identifiers):
        # Capture category order without replacing SQL or application logic.
        result = resolve(db, state, identifiers)
        resolved.append(list(result.values()))
        return result

    def prepare(store):
        # Measure the complete detached unit, including fences and payload preparation.
        start = perf_counter()
        result = original(store)
        preparations.append((perf_counter() - start, len(result[0])))
        if result[0]:
            cost = sum(
                8 + len(asset.attributes)
                for asset, category in zip(result[0], resolved[-1], strict=False)
                if category == "new"
            )
            assert cost <= 512
        return result

    monkeypatch.setattr(staging_store, "_replay_categories", categories)
    monkeypatch.setattr(staging_store.StagingStore, "_next_replay", prepare)
    with provider(world) as remote:
        world[3].import_lineage = False
        world[0].commit()
        remote["catalogs"] = [f"large{i:02}" for i in range(10)] + [
            "normal00",
            "normal01",
        ]
        columns = [dict(name=f"c{i}", type_name="LONG", position=i) for i in range(80)]
        remote["rows"] = [
            item(
                catalog=c, native=c, columns=columns if c.startswith("large") else None
            )
            for c in remote["catalogs"]
            if not c.startswith("large") or int(c[-2:]) < 5
        ]
        initial = scan(world)
        assert initial.status == "succeeded", initial.error_code
        before = {a.external_id: a.id for a in assets(world)}
        preparations.clear()
        remote["rows"].extend(
            item(catalog=f"large{i:02}", native=f"large{i:02}", columns=columns)
            for i in range(5, 10)
        )
        recovery = scan(world)
        assert recovery.status == "succeeded", recovery.error_code
        current = {a.external_id: a.id for a in assets(world)}
        assert all(current[key] == identifier for key, identifier in before.items())
        assert recovery.assets_created == len(current) - len(before)
        assert recovery.assets_unchanged == len(before)
        assert recovery.assets_updated == recovery.assets_marked_missing == 0
        record_property(
            "mixed_preparation_max_seconds",
            max(seconds for seconds, _ in preparations),
        )
        preparations.clear()
        unchanged = scan(world)
        assert unchanged.status == "succeeded", unchanged.error_code
        assert unchanged.assets_created == unchanged.assets_updated == 0
        assert current == {a.external_id: a.id for a in assets(world)}
        assert max(size for _, size in preparations) == 500
        maximum = max(seconds for seconds, _ in preparations)
        assert maximum < 5
        record_property("complete_preparation_max_seconds", maximum)


def test_comparison_off_keeps_conservative_creation_budget(world, monkeypatch):
    # Controlled legacy Unity scans have no comparison claims. Their existing
    # conservative creation budget must remain usable without an invented receipt.
    enable_budget(monkeypatch)
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "off")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "legacy")

    def unexpected(*_args):
        # Missing comparison evidence is not requested or interpreted as zero cost.
        raise AssertionError(
            "Comparison-off replay must conservatively budget creations"
        )

    monkeypatch.setattr(staging_store, "_replay_categories", unexpected)
    with provider(world):
        initial = scan(world)
        assert initial.status == "succeeded", initial.error_code
        identifiers = {a.external_id: a.id for a in assets(world)}
        repeated = scan(world)
        assert repeated.status == "succeeded", repeated.error_code
        assert repeated.assets_created == repeated.assets_updated == 0
        assert identifiers == {a.external_id: a.id for a in assets(world)}


def enable_budget(monkeypatch):
    # Boundary faults exercise the same qualified bulk path as the local run,
    # without changing any shared source, policy or operator configuration.
    for key, value in {
        "SYNC_UNITY_DISCOVERY_MODE": "staged",
        "UNITY_STAGING_COMPARISON_MODE": "verify",
        "UNITY_STAGING_APPLICATION_MODE": "bulk",
        "UNITY_STAGING_APPLICATION_CREATION_COST": "512",
    }.items():
        monkeypatch.setenv(key, value)


@pytest.mark.parametrize("fault", ["cancel", "expired"])
def test_prepared_categories_do_not_authorize_cancelled_or_expired_commit(
    world, monkeypatch, fault
):
    # Revocation happens after the detached read transaction closes, before the
    # Asset transaction starts; cached categories must not act as permission.
    from app.core.config import JobSettings
    from app.source_systems.jobs import fail_stale_syncs
    from app.source_systems.model import SourceSystemSyncRun
    from app.source_systems.progress import cancel_scan
    from app.source_systems.sync_service import run_source_system_sync

    enable_budget(monkeypatch)
    original = staging_store.StagingStore._next_replay
    interrupted = False

    def prepare(store):
        # Use normal cancellation/stale-owner recovery against only this source.
        nonlocal interrupted
        result = original(store)
        if result[0] and not interrupted:
            interrupted = True
            with world[1]() as db:
                if fault == "cancel":
                    cancel_scan(world[3].id, store.context.run_id, db, world[2])
                else:
                    db.get_one(
                        SourceSystemSyncRun, store.context.run_id
                    ).lease_expires_at = datetime.now(UTC).replace(
                        tzinfo=None
                    ) - timedelta(seconds=120)
                    db.commit()
            if fault == "expired":
                assert (
                    fail_stale_syncs(
                        JobSettings(stale_run_seconds=60), session_factory=world[1]
                    )
                    >= 1
                )
                # Check the interrupted run even when the stale-job sweep also recovers another fixture.
                with world[1]() as db:
                    assert (
                        db.get_one(SourceSystemSyncRun, store.context.run_id).status
                        == "queued"
                    )
        return result

    monkeypatch.setattr(staging_store.StagingStore, "_next_replay", prepare)
    with provider(world):
        result = scan(world, resume_queued=False)
        # Advance ordinary discovery yields until the revocation hook runs. Inspect its queue state before recovery.
        for _ in range(20):
            if interrupted or result.status != "queued":
                break
            result = run_source_system_sync(result.id, session_factory=world[1])
        assert interrupted and result.status == (
            "cancelled" if fault == "cancel" else "queued"
        )
        assert not assets(world)
        assert (
            world[0]
            .get_one(staging_store.StagedDiscovery, result.id)
            .observation_cursor
            == 0
        )
        if fault == "expired":
            monkeypatch.setattr(staging_store.StagingStore, "_next_replay", original)
            assert (
                run_source_system_sync(result.id, session_factory=world[1]).status
                == "succeeded"
            )


def test_crash_after_category_preparation_replays_without_provider_refetch(
    world, monkeypatch
):
    # Read-only category resolution creates no application receipt or counter;
    # ordinary expired-owner recovery can safely prepare the same input again.
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    enable_budget(monkeypatch)
    original = staging_store.StagingStore._next_replay
    interrupted = False

    def prepare(store):
        # Simulate process loss after successful preparation, before application.
        nonlocal interrupted
        result = original(store)
        if result[0] and not interrupted:
            interrupted = True
            raise CrashedWorker()
        return result

    monkeypatch.setattr(staging_store.StagingStore, "_next_replay", prepare)
    with provider(world) as remote:
        with pytest.raises(CrashedWorker):
            scan(world)
        requests = len(remote["requests"])
        assert not assets(world)
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        assert result.assets_created == result.assets_discovered == len(assets(world))
        assert len(remote["requests"]) == requests


def test_application_revocation_after_category_preparation_vetoes_commit(
    scan_world, monkeypatch
):
    # Live external-application authorization remains mandatory after the new read.
    from app.external_agents.model import ExternalAgentToken
    from app.external_applications import scan_service as scans
    from tests.external_applications.test_application_catalog_scans_mysql import (
        execute,
        selection,
    )
    from tests.source_systems.test_unity_scan_benchmark_mysql import inventory

    enable_budget(monkeypatch)
    world, _, _, token, _, actor = scan_world
    # This application fixture intentionally starts with imported inventory;
    # revocation must preserve it exactly rather than expect an empty source.
    before = inventory(world)
    clocks = {
        a.id: (a.updated_at, a.last_seen_at, a.assignment_resolved_at)
        for a in assets(world)
    }
    job, _ = scans.submit(world[0], actor, selection(scan_world), "category-revocation")
    original = staging_store.StagingStore._next_replay
    revoked = False

    def prepare(store):
        # The category transaction has committed and released its authority locks.
        nonlocal revoked
        result = original(store)
        if result[0] and not revoked:
            revoked = True
            with world[1]() as db, db.begin():
                db.get_one(ExternalAgentToken, token.id).revoked_at = datetime.now(
                    UTC
                ).replace(tzinfo=None)
        return result

    monkeypatch.setattr(staging_store.StagingStore, "_next_replay", prepare)
    result = execute(scan_world, job)
    assert revoked and result.status == "failed"
    assert before == inventory(world)
    assert clocks == {
        a.id: (a.updated_at, a.last_seen_at, a.assignment_resolved_at)
        for a in assets(world)
    }
    assert result.assets_created == result.assets_discovered == 0


def test_application_claim_points_equal_previous_locator_rows(world):
    # The sibling application lookup must load the same complete ORM claims,
    # including withheld predictions, through bounded observation/name points.
    from app.unity_catalog.sync.comparison import _batch_records

    db = world[0]
    state, _ = classified(world)
    names = list(
        db.scalars(
            select(StagedObservation.locator).where(
                StagedObservation.run_id == state.run_id
            )
        )
    )
    previous = list(
        db.scalars(
            select(StagedChange).where(
                StagedChange.run_id == state.run_id,
                StagedChange.epoch == state.epoch,
                StagedChange.locator.in_(names),
                StagedChange.observation_id.is_not(None),
            )
        )
    )
    current = _batch_records(db, state, names)
    columns = [column.key for column in StagedChange.__table__.columns]

    def contents(records):
        # Compare every persisted claim field, not just row counts or categories.
        return sorted(
            tuple(getattr(row, column) for column in columns) for row in records
        )

    assert contents(current) == contents(previous)
    with pytest.raises(ComparisonMismatch):
        _batch_records(db, state, [names[0], names[0]])
    with pytest.raises(ComparisonMismatch):
        _batch_records(db, state, [names[0].replace("/mixed/", "/MIXED/")])
    assert _batch_records(db, state, []) == []


@pytest.mark.parametrize(
    "fault",
    [
        "absent",
        "duplicate",
        "key",
        "run",
        "epoch",
        "category",
        "missing",
        "fingerprint",
    ],
)
def test_application_name_points_reject_invalid_links(world, fault):
    # Application must not bypass an invalid association merely because the
    # detached payload and qualified name are otherwise familiar.
    from app.unity_catalog.sync.comparison import _batch_records

    db = world[0]
    state, _ = classified(world, fault=fault)
    names = list(
        db.scalars(
            select(StagedObservation.locator).where(
                StagedObservation.run_id == state.run_id
            )
        )
    )
    with pytest.raises(ComparisonMismatch):
        _batch_records(db, state, names)


@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
def test_fresh_application_name_points_do_not_choose_run_prefix(
    world, mode, record_property
):
    # A matching composite locator index did not prevent the old custom plan
    # from favoring a fresh-run prefix. Hash+exact-locator points avoid that choice.
    from app.unity_catalog.sync.comparison import _BATCH_CLAIM_POINTS, _batch_records
    from app.unity_catalog.sync.staging_store import digest

    db = world[0]
    old = input_state(world, [])
    populate(db, old, 20000)
    db.execute(text("ANALYZE source_staged_change"))
    db.execute(text("ANALYZE source_staged_observation"))
    db.commit()
    state, _ = classified(world, 500)
    names = list(
        db.scalars(
            select(StagedObservation.locator)
            .where(StagedObservation.run_id == state.run_id)
            .order_by(StagedObservation.id)
        )
    )
    query = _BATCH_CLAIM_POINTS.text
    for name, slot in [
        (":run", "$1"),
        (":epoch", "$2"),
        (":keys", "$3"),
        (":names", "$4"),
    ]:
        query = query.replace(name, slot)
    db.execute(text("SET LOCAL plan_cache_mode=" + mode))
    db.execute(
        text("PREPARE application_points(integer,integer,text[],text[]) AS " + query)
    )

    def array(values):
        # Fixture values remain safely quoted utility-statement parameters.
        return (
            "ARRAY["
            + ",".join("'" + value.replace("'", "''") + "'" for value in values)
            + "]::text[]"
        )

    try:
        plan = db.scalar(
            text(
                f"EXPLAIN(ANALYZE,BUFFERS,FORMAT JSON) EXECUTE application_points({state.run_id},1,{array([digest(name) for name in names])},{array(names)})"
            )
        )
    finally:
        db.execute(text("DEALLOCATE application_points"))
    indexes = {node.get("Index Name") for node in nodes(plan)}
    assert {
        "ix_staged_observation_parent_point",
        "ix_staged_change_observation",
    } <= indexes
    assert plan[0]["Plan"]["Actual Rows"] == 500 and plan[0]["Execution Time"] < 5000
    assert len(_batch_records(db, state, names)) == 500
    record_property("application_name_plan_ms", plan[0]["Execution Time"])
