"""Missing candidates and completion receipts remain exact under bounded PostgreSQL traversal."""

from pathlib import Path
from urllib.parse import quote

import pytest
from sqlalchemy import select, text

from app.unity_catalog.sync import comparison as unity_comparison
from app.unity_catalog.sync import comparison_units
from app.unity_catalog.sync.staging_model import StagedChange, StagedDiscovery
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world

OLD = (
    Path(__file__)
    .with_name("fixtures")
    .joinpath("unity_missing_previous.sql")
    .read_text()
)


@pytest.fixture(autouse=True)
def bounded_mode(monkeypatch):
    # Tiny windows make matched-only prefixes and group-boundary recovery unavoidable in isolated fixtures.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_MODE", "verify")
    monkeypatch.setenv("UNITY_STAGING_APPLICATION_MODE", "bulk")
    monkeypatch.setenv("UNITY_STAGING_COMPARISON_BATCH_SIZE", "2")


def params(store, state):
    # Reconstruct the exact legacy predicate inputs before any mutating application/finalization runs.
    return {
        "run": state.run_id,
        "epoch": state.epoch,
        "source": state.source_id,
        "cursor": 0,
        "limit": 1000,
        "started": store.context.started_at,
        "all_catalogs": store.context.scope.catalogs is None,
        "catalogs": [quote(n, safe="") for n in store.context.scope.catalogs or ()],
        "all_schemas": store.context.scope.schemas is None,
        "schemas": [quote(n, safe="") for n in store.context.scope.schemas or ()],
    }


@pytest.mark.parametrize(
    "scenario", ["unchanged", "removal", "rename", "recreate", "conflict"]
)
def test_exact_old_new_missing_sets_and_summary(world, monkeypatch, scenario):
    # Independent old SQL and new keyset units must agree on exact IDs, not merely missing totals.
    original = unity_comparison._missing
    expected = set()

    def compare(store):
        with store.transaction(read_only=True) as (db, run):
            state = db.get_one(StagedDiscovery, run.id)
            expected.update(db.execute(text(OLD), params(store, state)).scalars())
        original(store)
        with store.transaction(read_only=True) as (db, run):
            actual = set(
                db.scalars(
                    select(StagedChange.matched_asset_id).where(
                        StagedChange.run_id == run.id,
                        StagedChange.category == "potentially_missing",
                    )
                )
            )
            assert actual == expected

    with provider(world) as remote:
        first = scan(world)
        assert first.status == "succeeded", first.error_code
        stable = {a.external_id: a.id for a in assets(world)}
        if scenario == "removal":
            remote["rows"].pop(0)
        elif scenario == "rename":
            remote["rows"][0]["name"] = "renamed"
        elif scenario == "recreate":
            remote["rows"][0]["table_id"] = "replacement"
        elif scenario == "conflict":
            remote["rows"].append(item("ambiguous", "A"))
        monkeypatch.setattr(unity_comparison, "_missing", compare)
        result = scan(world)
        assert result.status in {"succeeded", "partially_succeeded"}, result.error_code
        assert bool(expected) == (scenario in {"removal", "recreate"})
        db = world[0]
        db.expire_all()
        state = db.get_one(StagedDiscovery, result.id)
        # Compare every category and overlapping fact to the former summary SQL on this small completed fixture.
        rows = db.execute(
            text(
                """SELECT ch.category,count(*) physical,count(DISTINCT coalesce(o.identity_key,'missing:'||ch.matched_asset_id::text)) unique_count FROM source_staged_change ch LEFT JOIN source_staged_observation o ON o.id=ch.observation_id WHERE ch.run_id=:run AND ch.epoch=:epoch GROUP BY ch.category"""
            ),
            {"run": result.id, "epoch": state.epoch},
        ).all()
        assert state.comparison["counts"] == {
            category: unique for category, _, unique in rows
        }
        assert state.comparison["staging_rows"] == sum(
            physical for _, physical, _ in rows
        )
        for fact in comparison_units.FACTS:
            count = db.scalar(
                text(
                    """SELECT count(DISTINCT o.identity_key) FROM source_staged_change ch JOIN source_staged_observation o ON o.id=ch.observation_id WHERE ch.run_id=:run AND ch.category<>'withheld' AND ch.facts->>:fact='true'"""
                ),
                {"run": result.id, "fact": fact},
            )
            assert state.comparison["overlapping_facts"][fact] == count
        assert all(
            a.id == stable[a.external_id]
            for a in assets(world)
            if a.external_id in stable
        )


@pytest.mark.parametrize("point", ["before_commit", "lost_ack"])
def test_summary_crash_and_replay(world, monkeypatch, point):
    # Failure before commit rolls back the unit; loss after commit resumes from its matching receipt.
    from contextlib import contextmanager

    from app.unity_catalog.sync.staging_store import StagingStore
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    original_step = comparison_units.summary_step
    original_transaction = StagingStore.transaction
    crashed = False

    def before(db, state, limit):
        nonlocal crashed
        result = original_step(db, state, limit)
        if not crashed:
            crashed = True
            raise CrashedWorker()
        return result

    @contextmanager
    def after(store, **kwargs):
        nonlocal crashed
        with original_transaction(store, **kwargs) as (db, run):
            yield db, run
            state = db.get(StagedDiscovery, run.id)
            checkpoint = (
                state.comparison.get("completion") if state is not None else None
            )
            eligible = (
                isinstance(checkpoint, dict) and checkpoint.get("sequence", 0) != 0
            )
        if eligible and not crashed:
            crashed = True
            raise CrashedWorker()

    if point == "before_commit":
        monkeypatch.setattr(comparison_units, "summary_step", before)
    else:
        monkeypatch.setattr(StagingStore, "transaction", after)
    with provider(world):
        with pytest.raises(CrashedWorker):
            scan(world)
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        state = world[0].get_one(StagedDiscovery, result.id)
        assert state.comparison["completion"]["done"]
        assert result.assets_created == len(assets(world))


def test_deferred_change_analyze_does_not_prevent_progress(world, monkeypatch):
    # A real independent maintenance lock prevents ANALYZE while ordinary candidate/index work remains valid.
    original = unity_comparison._missing

    def force_refresh(store):
        # Small fixtures normally skip statistics; explicitly attempt real maintenance while the competing lock is held.
        with store.transaction() as (db, run):
            unity_comparison._refresh_change_statistics(db)
            measurement = unity_comparison.current_scan.get()
            assert (
                measurement is not None
                and measurement.coordination["comparison_statistics_deferred"] >= 1
            )
            assert db.scalar(text("SHOW statement_timeout")) == "5s"
        return original(store)

    with provider(world):
        assert scan(world).status == "succeeded"
        monkeypatch.setattr(unity_comparison, "_missing", force_refresh)
        with world[1]() as maintenance, maintenance.begin():
            maintenance.execute(
                text("LOCK TABLE source_staged_change IN SHARE UPDATE EXCLUSIVE MODE")
            )
            result = scan(world)
            assert result.status == "succeeded", result.error_code
            assert (
                result.assets_created
                == result.assets_updated
                == result.assets_marked_missing
                == 0
            )


@pytest.mark.parametrize("point", ["before_commit", "lost_ack"])
def test_matched_only_window_replays_without_counter_growth(world, monkeypatch, point):
    # Replaying a window with no missing objects must retain exact checked counts and never duplicate later effects.
    from contextlib import contextmanager

    from app.unity_catalog.sync.staging_store import StagingStore
    from tests.source_systems.test_unity_durable_staging import CrashedWorker, recover

    original = StagingStore.transaction
    interrupted = False

    @contextmanager
    def interrupt(store, **kwargs):
        # Inject on either side of the first real candidate-window commit, not the empty-source setup receipt.
        nonlocal interrupted
        eligible = False
        with original(store, **kwargs) as (db, run):
            yield db, run
            state = db.get(StagedDiscovery, run.id)
            value = state.comparison.get("missing") if state is not None else None
            eligible = isinstance(value, dict) and value.get("checked", 0) != 0
            if eligible and point == "before_commit" and not interrupted:
                interrupted = True
                raise CrashedWorker()
        if eligible and point == "lost_ack" and not interrupted:
            interrupted = True
            raise CrashedWorker()

    with provider(world):
        assert scan(world).status == "succeeded"
        count = len(assets(world))
        monkeypatch.setattr(StagingStore, "transaction", interrupt)
        with pytest.raises(CrashedWorker):
            scan(world)
        result = recover(world)
        assert result.status == "succeeded", result.error_code
        world[0].expire_all()
        state = world[0].get_one(StagedDiscovery, result.id)
        assert state.comparison["missing"]["checked"] == count
        assert state.comparison["missing"]["classified"] == 0
        assert (
            result.assets_created
            == result.assets_updated
            == result.assets_marked_missing
            == 0
        )


@pytest.mark.parametrize("veto", ["cancel", "takeover", "setup"])
def test_missing_unit_live_execution_veto(world, monkeypatch, veto):
    # New units cannot inherit permission from an earlier commit after cancellation or an ownership/configuration change.
    from contextlib import contextmanager

    from app.source_systems.model import SourceSystem, SourceSystemSyncRun
    from app.source_systems.progress import cancel_scan
    from app.unity_catalog.sync.staging_store import StagingStore

    original = StagingStore.transaction
    changed = False
    db, factory, actor, source, _ = world

    @contextmanager
    def revoke(store, **kwargs):
        # The separate revocation transaction runs only after the source lock from the previous unit is released.
        nonlocal changed
        with original(store, **kwargs) as (session, run):
            yield session, run
            state = session.get(StagedDiscovery, run.id)
            value = state.comparison.get("missing") if state is not None else None
            eligible = isinstance(value, dict) and value.get("checked", 0) != 0
            run_id = run.id
        if eligible and not changed:
            changed = True
            with factory() as current:
                if veto == "cancel":
                    cancel_scan(
                        source.id,
                        run_id,
                        current,
                        current.get_one(type(actor), actor.id),
                    )
                elif veto == "takeover":
                    current.get_one(
                        SourceSystemSyncRun, run_id
                    ).lease_token = "fixture-new-owner"
                    current.commit()
                else:
                    current.get_one(SourceSystem, source.id).execution_generation += 1
                    current.commit()

    with provider(world):
        assert scan(world).status == "succeeded"
        ids = {a.id for a in assets(world)}
        monkeypatch.setattr(StagingStore, "transaction", revoke)
        result = scan(world)
        assert changed
        db.expire_all()
        state = db.get_one(StagedDiscovery, result.id)
        assert not state.comparison["missing"]["done"]
        assert state.comparison["status"] != "verified"
        assert {a.id for a in assets(world)} == ids
        assert all(a.status == "active" for a in assets(world))
        assert result.assets_created == result.assets_marked_missing == 0
