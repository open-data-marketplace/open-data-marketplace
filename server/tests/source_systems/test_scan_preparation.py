"""Both scan coordinators and Unity catalog workers prepare under a live claim."""

from dataclasses import replace
from threading import Event
from unittest.mock import patch

import pytest
from sqlalchemy import event

from app.audit.scan_activity import scan_session
from app.connectors import create_default_registry
from app.core.config import JobSettings
from app.source_systems.execution_lease import LeaseLost, ScanCancelled
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.progress import cancel_scan
from app.source_systems.sync_service import prepare_scan
from app.unity_catalog.sync.concurrency import claim
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_concurrency import provider
from tests.source_systems.test_unity_coordination import claimed
from tests.source_systems.test_unity_discovery_quanta import (
    children_ready,
)
from tests.source_systems.test_unity_discovery_quanta import (
    concurrent as concurrent,
)
from tests.source_systems.test_unity_discovery_quanta import (
    release_fixture_work as release_fixture_work,
)


@pytest.fixture(params=["coordinator", "catalog"])
def preparation(world, request):
    # Use the actual claim paths, including root discovery before a catalog can be claimed.
    settings = JobSettings(unity_discovery_mode="staged", stale_run_seconds=60)
    stopped = Event()
    with provider(world) as remote:
        if request.param == "coordinator":
            run_id, lease, factory = claimed(world, stopped.is_set)
        else:
            run_id = children_ready(world)

            def factory():
                # Child work uses its own scanner session after the parent parks.
                return scan_session(world[1])

            lease = claim(factory, settings, stopped.is_set)
            assert lease is not None and lease.child_id is not None
        assert lease.run_id == run_id
        yield lease, factory, settings, stopped, remote


def test_preparation_releases_session_before_connector(preparation):
    # Parent setup publishes the resolved scope. Children only consume that snapshot.
    lease, factory, settings, _, remote = preparation
    with factory() as reader:
        prior = reader.get_one(SourceSystemSyncRun, lease.run_id).scope_json
    session = factory()
    outcomes: list[str] = []
    event.listen(session, "after_commit", lambda _: outcomes.append("commit"))
    event.listen(session, "after_rollback", lambda _: outcomes.append("rollback"))
    requests = list(remote["requests"])
    registry = create_default_registry()
    create = registry.create

    with patch.object(session, "close", wraps=session.close) as closed:

        def open_connector(*args, **kwargs):
            # Even connector construction must not hold scan locks or a pooled connection.
            closed.assert_called_once()
            assert not session.in_transaction()
            assert outcomes == ["commit" if lease.child_id is None else "rollback"]
            assert kwargs["is_cancelled"] == lease.stop_provider_read
            return create(*args, **kwargs)

        with patch.object(registry, "create", side_effect=open_connector):
            context, connector = prepare_scan(
                lease.run_id,
                lease=lease,
                session_factory=lambda: session,
                registry=registry,
                settings=settings,
            )
    try:
        assert context.lease is lease
        assert context.source_id == lease.source_id
        assert context.discovery_mode == "staged" and context.staging_input_hash
        assert remote["requests"] == requests
        with factory() as reader:
            saved = reader.get_one(SourceSystemSyncRun, lease.run_id).scope_json
            if lease.child_id is None:
                assert saved["effective"]["connector_type"] == "unity_catalog"
            else:
                assert saved == prior
    finally:
        connector.close()


def test_stale_or_cancelled_claim_cannot_prepare(world, preparation):
    # A worker may have been replaced, stopped locally or cancelled by an administrator since claim.
    lease, factory, settings, stopped, remote = preparation
    registry = create_default_registry()
    requests = list(remote["requests"])
    stale = (
        replace(lease, generation=lease.generation - 1)
        if lease.child_id is None
        else replace(lease, child_attempt=lease.child_attempt - 1)
    )

    def prepare(current):
        # Keep the requested run fixed while checking the worker's authority.
        return prepare_scan(
            lease.run_id,
            lease=current,
            session_factory=factory,
            registry=registry,
            settings=settings,
        )

    with patch.object(registry, "create") as create:
        with pytest.raises(LeaseLost):
            prepare(stale)
        stopped.set()
        with pytest.raises(ScanCancelled):
            prepare(lease)
        stopped.clear()
        db, _, admin, source, _ = world
        cancel_scan(source.id, lease.run_id, db, admin)
        with pytest.raises(LeaseLost):
            prepare(lease)
        create.assert_not_called()
    assert remote["requests"] == requests


def test_preparation_fences_parent_scope_at_commit(world):
    # Revocation after the entry check must roll back even a fully assembled scope.
    stopped = Event()
    with provider(world):
        run_id, lease, factory = claimed(world, stopped.is_set)
        with factory() as reader:
            before = reader.get_one(SourceSystemSyncRun, run_id).scope_json
        registry = create_default_registry()
        policy = registry.create_sync_policy

        def stop_during_setup(*args, **kwargs):
            # A local shutdown arrives after the claim was checked but before publication.
            stopped.set()
            return policy(*args, **kwargs)

        with (
            patch.object(registry, "create_sync_policy", side_effect=stop_during_setup),
            patch.object(registry, "create") as create,
        ):
            with pytest.raises(ScanCancelled):
                prepare_scan(
                    run_id,
                    lease=lease,
                    session_factory=factory,
                    registry=registry,
                    settings=JobSettings(unity_discovery_mode="staged"),
                )
            create.assert_not_called()
        with factory() as reader:
            assert reader.get_one(SourceSystemSyncRun, run_id).scope_json == before
