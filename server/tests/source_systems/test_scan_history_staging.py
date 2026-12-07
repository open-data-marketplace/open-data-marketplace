"""Accepted staging pages retain categorized diagnostics exactly once."""

import pytest
from sqlalchemy import select

from app.connectors.errors import ConnectorAuthenticationError, ConnectorTimeoutError
from app.source_systems.scan_history_model import ScanDiagnostic, ScanOperation
from app.source_systems.scan_history_service import read
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.sync.staging_store import StagingStore
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
from tests.source_systems.test_scan_policy_mysql import world as world  # noqa: F401


@pytest.mark.parametrize("mode", ["legacy", "staged"])
@pytest.mark.parametrize(
    "exception,code",
    [
        (ConnectorAuthenticationError, "authentication_failed"),
        (ConnectorTimeoutError, "request_timeout"),
    ],
)
def test_root_listing_cause_reaches_durable_history(
    world, monkeypatch, mode, exception, code
):  # noqa: F811
    # Root listing failures are incomplete inventories, not successful empty scans or lost generic warnings.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", mode)
    with provider(world):

        def failed(*_args, **_kwargs):
            # Both paths exercise the same safe adapter category without retaining a source message.
            raise exception()

        monkeypatch.setattr(UnityCatalogRestClient, "_get", failed)
        result = scan(world)
        assert result.status == "partially_succeeded", result
        assert result.error_code == "incomplete_discovery"
        db, _, actor, _, _ = world
        operation = db.scalar(
            select(ScanOperation).where(ScanOperation.run_id == result.id)
        )
        assert operation is not None
        history = read(db, world[3].id, actor, operation.id)
        assert history.inventory_complete is False
        assert history.warnings == 1
        assert (
            history.diagnostics[0].stage == "list_catalogs"
            and history.diagnostics[0].code == code
        )
        assert history.action and result.error_message


def test_staging_page_replay_does_not_duplicate_diagnostics(world, monkeypatch):  # noqa: F811
    # Replaying an already acknowledged failed page does not turn one source failure into two reported occurrences.
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    original = StagingStore.commit_page
    replayed = False

    def commit(store, checkpoint, *args, **kwargs):
        nonlocal replayed
        outcome = original(store, checkpoint, *args, **kwargs)
        if kwargs.get("diagnostic") and not replayed:
            replayed = True
            assert original(store, checkpoint, *args, **kwargs) == outcome
        return outcome

    monkeypatch.setattr(StagingStore, "commit_page", commit)
    with provider(world):
        monkeypatch.setattr(
            UnityCatalogRestClient,
            "_get",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(ConnectorTimeoutError()),
        )
        result = scan(world)
        assert replayed and result.status == "partially_succeeded"
        db = world[0]
        operation = db.scalar(
            select(ScanOperation).where(ScanOperation.run_id == result.id)
        )
        assert operation is not None
        assert (
            db.scalar(
                select(ScanDiagnostic.occurrences).where(
                    ScanDiagnostic.operation_id == operation.id,
                    ScanDiagnostic.code == "request_timeout",
                )
            )
            == 1
        )
