"""Replay, conflicts, quotas and network transaction boundaries on isolated fixtures."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, func, select

from app.source_systems.sync_service import run_source_system_sync
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.sync.staging_model import (
    StagedConflict,
    StagedDiscovery,
    StagedObservation,
)
from app.unity_catalog.sync.staging_store import StagingStore, cleanup_staging
from tests.connectors.unity_catalog.test_unity_identity_mysql import (
    assets,
    item,
    provider,
    scan,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_scan_benchmark_mysql import inventory


def test_exact_page_and_observation_replay_preserve_unique_counters(world, monkeypatch):
    # Identical provider rows and repeated acknowledgment must not apply or count an identity twice.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    read_original, commit_original = (
        UnityCatalogRestClient.read_page,
        StagingStore.commit_page,
    )
    duplicated = False

    def read(client, operation, **kwargs):
        # Repeat one canonical object inside a real provider response.
        nonlocal duplicated
        rows, token = read_original(client, operation, **kwargs)
        if operation == "catalogs" and rows and not duplicated:
            duplicated = True
            rows = [*rows, rows[0]]
        return rows, token

    def commit(store, checkpoint, *args, **kwargs):
        # Repeat every exact receipt after it already committed.
        commit_original(store, checkpoint, *args, **kwargs)
        commit_original(store, checkpoint, *args, **kwargs)

    monkeypatch.setattr(UnityCatalogRestClient, "read_page", read)
    monkeypatch.setattr(StagingStore, "commit_page", commit)
    with provider(world):
        result = scan(world)
        assert result.status == "succeeded"
        db = world[0]
        state = db.get_one(StagedDiscovery, result.id)
        count = db.scalar(
            select(func.count(StagedObservation.id)).where(
                StagedObservation.run_id == result.id
            )
        )
        assert count == result.assets_discovered == result.assets_created
        assert state.attempts == count + 1 and state.replays == 1


def test_repeated_view_preserves_legacy_latest_lineage_projection(world, monkeypatch):
    # Dependency projection can change without changing normalized Asset content; preserve both page receipts.
    from app.unity_catalog.connector.lineage import UnityDependencyLineageProvider

    original = UnityDependencyLineageProvider.__init__

    def initialize(provider, client, source_code, metadata):
        # Consumers retain ordinary dictionary iteration/size semantics on the bounded lazy staging view.
        materialized = dict(metadata)
        assert len(metadata) == len(materialized) == 2
        assert all("table_type" in value for value in materialized.values())
        original(provider, client, source_code, metadata)

    monkeypatch.setattr(UnityDependencyLineageProvider, "__init__", initialize)
    with provider(world) as state:
        state["rows"].append(item("report", "B", "VIEW", dependencies=()))
        first = scan(world)
        assert first.status == "succeeded"
        before = inventory(world)
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
        second = scan(world)
        assert second.status == "succeeded"
        assert (
            second.assets_created
            == second.assets_updated
            == second.assets_marked_missing
            == 0
        )
        assert inventory(world) == before


@pytest.mark.parametrize("collision", ["identity", "locator"])
def test_conflicts_hold_subtrees_without_marking_retained_assets_missing(
    world, monkeypatch, collision
):
    # The selected-scope barrier must run before conflicting provider claims can move retained identities.
    with provider(world) as state:
        assert scan(world).status == "succeeded"
        retained = {
            a.external_id: (a.id, a.external_qualified_name, a.description)
            for a in assets(world)
        }
        state["rows"].append(
            item(
                "other" if collision == "identity" else "first",
                "A" if collision == "identity" else "different-provider",
            )
        )
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
        result = scan(world)
        assert (
            result.status == "partially_succeeded" and result.assets_marked_missing == 0
        )
        assert all(
            (a.id, a.external_qualified_name, a.description) == retained[a.external_id]
            and a.status == "active"
            for a in assets(world)
        )
        assert (
            world[0].scalar(
                select(func.count(StagedConflict.id)).where(
                    StagedConflict.run_id == result.id
                )
            )
            > 0
        )


@pytest.mark.parametrize("cycle", [False, True])
def test_empty_continuation_and_cycles_cannot_certify_unvisited_absence(
    world, monkeypatch, cycle
):
    # A continued empty page cannot be mistaken for a completed empty provider population.
    with provider(world):
        assert scan(world).status == "succeeded"
        retained = {a.external_id: a.id for a in assets(world)}
        original = UnityCatalogRestClient.read_page

        def read(client, operation, **kwargs):
            # The cyclic variant never visits a catalog, and must leave old Assets active.
            if operation == "catalogs":
                if kwargs.get("token") is None:
                    return [], "empty-page"
                if kwargs.get("token") == "empty-page":
                    if cycle:
                        return [], "empty-page"
                    kwargs["token"] = None
            return original(client, operation, **kwargs)

        monkeypatch.setattr(UnityCatalogRestClient, "read_page", read)
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
        result = scan(world)
        assert result.status == ("partially_succeeded" if cycle else "succeeded")
        assert result.assets_marked_missing == 0
        assert {a.external_id: a.id for a in assets(world)} == retained

        assert all(a.status == "active" for a in assets(world))


def test_budget_exhaustion_cannot_apply_truncated_inventory(world, monkeypatch):
    # A bounded failed page remains recoverable and cannot turn absent staged rows into missing Assets.
    with provider(world):
        assert scan(world).status == "succeeded"
        retained = {a.external_id: a.id for a in assets(world)}
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
        monkeypatch.setenv("UNITY_STAGING_MAX_PAGE_ROWS", "1")
        result = scan(world)
        assert result.status == "failed"
        assert (
            result.assets_marked_missing
            == result.assets_created
            == result.assets_updated
            == 0
        )
        assert {a.external_id: a.id for a in assets(world)} == retained
        assert all(a.status == "active" for a in assets(world))
        cleanup_staging(
            world[1], datetime.now(UTC).replace(tzinfo=None) + timedelta(days=100)
        )
        world[0].expire_all()
        assert world[0].get_one(StagedDiscovery, result.id).phase == "discovery"


def test_remote_pages_are_fetched_outside_repository_transactions(world, monkeypatch):
    # Transaction events independently prove the network boundary, rather than infer it from final counts.
    engine = world[1].kw["bind"]
    active = set()
    original = UnityCatalogRestClient.read_page

    def begin(connection):
        # Track this isolated repository only.
        active.add(id(connection))

    def end(connection):
        # Checkpoints must have released their connections before fetching.
        active.discard(id(connection))

    def read(client, operation, **kwargs):
        # The fixture runs below the separate heartbeat interval.
        assert not active
        return original(client, operation, **kwargs)

    with provider(world):
        world[0].rollback()
        event.listen(engine, "begin", begin)
        event.listen(engine, "commit", end)
        event.listen(engine, "rollback", end)
        monkeypatch.setattr(UnityCatalogRestClient, "read_page", read)
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
        try:
            assert scan(world).status == "succeeded"
        finally:
            event.remove(engine, "begin", begin)
            event.remove(engine, "commit", end)
            event.remove(engine, "rollback", end)


def test_conflicting_page_replay_retains_proof_and_holds_all_coverage(
    world, monkeypatch
):
    # A changed page acknowledgment is conflict evidence, not an overwrite or an accepted second page.
    with provider(world):
        assert scan(world).status == "succeeded"
        original = StagingStore.commit_page
        changed = False

        def commit(store, checkpoint, observations, *args, **kwargs):
            # Preserve the original receipt and retain the contradictory normalized payload separately.
            nonlocal changed
            original(store, checkpoint, observations, *args, **kwargs)
            if observations and not changed:
                changed = True
                other = [
                    observations[0].model_copy(
                        update={"description": "Contradictory replay"}
                    ),
                    *observations[1:],
                ]
                original(store, checkpoint, other, *args, **kwargs)
                original(store, checkpoint, other, *args, **kwargs)

        monkeypatch.setattr(StagingStore, "commit_page", commit)
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
        result = scan(world)
        assert result.status == "partially_succeeded"
        assert (
            result.assets_discovered
            == result.assets_created
            == result.assets_marked_missing
            == 0
        )
        conflicts = (
            world[0]
            .scalars(select(StagedConflict).where(StagedConflict.run_id == result.id))
            .all()
        )
        assert len(conflicts) == 1 and conflicts[0].reason == "page_replay_changed"
        assert (
            conflicts[0].payload["observations"][0]["description"]
            == "Contradictory replay"
        )
        assert all(a.status == "active" for a in assets(world))


def test_explicit_resume_and_abandon_protect_recoverability(world, monkeypatch):
    # Terminal recoverable work requires an explicit choice; no retention job silently discards it.
    from app.unity_catalog.sync.staging_store import manage_retained_staging

    with provider(world):
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
        monkeypatch.setenv("UNITY_STAGING_MAX_PAGE_ROWS", "1")
        failed = scan(world)
        assert failed.status == "failed"
        monkeypatch.delenv("UNITY_STAGING_MAX_PAGE_ROWS")
        manage_retained_staging(world[1], failed.id, resume=True)
        result = run_source_system_sync(failed.id, session_factory=world[1])
        assert result.status == "succeeded" and result.started_at == failed.started_at
        assert result.assets_discovered == result.assets_created == len(assets(world))
        with pytest.raises(ValueError):
            manage_retained_staging(world[1], result.id, resume=False)
        retained = {a.external_id: a.id for a in assets(world)}
        # Retention removes only staging, in chunks, while terminal history and authoritative Assets remain.
        for _ in range(300):
            assert (
                cleanup_staging(
                    world[1],
                    datetime.now(UTC).replace(tzinfo=None) + timedelta(days=100),
                    limit=3,
                )
                <= 3
            )
            world[0].expire_all()
            if world[0].get(StagedDiscovery, result.id) is None:
                break
        assert world[0].get(StagedDiscovery, result.id) is None
        assert {a.external_id: a.id for a in assets(world)} == retained

        # A new failed attempt can instead be explicitly abandoned before its staging ages out.
        monkeypatch.setenv("UNITY_STAGING_MAX_PAGE_ROWS", "1")
        abandoned = scan(world)
        assert abandoned.status == "failed"
        manage_retained_staging(world[1], abandoned.id, resume=False)
        world[0].expire_all()
        assert world[0].get_one(StagedDiscovery, abandoned.id).phase == "abandoned"
        for _ in range(300):
            cleanup_staging(
                world[1],
                datetime.now(UTC).replace(tzinfo=None) + timedelta(days=100),
                limit=3,
            )
            world[0].expire_all()
            if world[0].get(StagedDiscovery, abandoned.id) is None:
                break
        assert world[0].get(StagedDiscovery, abandoned.id) is None
        assert {a.external_id: a.id for a in assets(world)} == retained


def test_connection_change_vetoes_page_commit(world, monkeypatch):
    # Connection edits after the remote read cannot commit evidence against the pinned execution contract.
    from app.audit.context import AuditContext, bind_audit_context
    from app.source_systems.model import SourceSystemConnection

    with provider(world):
        original = UnityCatalogRestClient.read_page
        changed = False

        def read(client, operation, **kwargs):
            # Rotate only this disposable source's credential version between read and checkpoint commit.
            nonlocal changed
            result = original(client, operation, **kwargs)
            if not changed:
                changed = True
                with world[1]() as db, db.begin():
                    bind_audit_context(
                        db, AuditContext.for_system("source-system-scanner")
                    )
                    connection = db.scalar(
                        select(SourceSystemConnection).where(
                            SourceSystemConnection.source_system_id == world[3].id
                        )
                    )
                    connection.credential_version += 1
            return result

        monkeypatch.setattr(UnityCatalogRestClient, "read_page", read)
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
        result = scan(world)
        assert result.status == "failed"
        assert result.assets_created == result.assets_marked_missing == 0
        assert not assets(world)


def test_superseded_terminal_work_cannot_overwrite_a_newer_scan(world, monkeypatch):
    # Retained recovery cannot replay older provider content over metadata committed by a later worker.
    from app.unity_catalog.sync.staging_store import manage_retained_staging

    with provider(world) as state:
        monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
        monkeypatch.setenv("UNITY_STAGING_MAX_PAGE_ROWS", "1")
        failed = scan(world)
        assert failed.status == "failed"
        monkeypatch.delenv("UNITY_STAGING_MAX_PAGE_ROWS")
        state["rows"][0]["comment"] = "Newer provider metadata"
        current = scan(world)
        assert current.status == "succeeded"
        before = inventory(world)
        with pytest.raises(ValueError, match="Another scan has executed"):
            manage_retained_staging(world[1], failed.id, resume=True)
        world[0].expire_all()
        assert inventory(world) == before
        assert world[0].get_one(StagedDiscovery, failed.id).phase == "discovery"
        manage_retained_staging(world[1], failed.id, resume=False)
        assert inventory(world) == before
