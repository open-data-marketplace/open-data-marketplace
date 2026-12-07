"""Staging retains the external application's live authority and exact catalog boundary."""

from datetime import UTC, datetime

from sqlalchemy import func, select

from app.external_agents.model import ExternalAgentToken
from app.external_applications import scan_service as scans
from app.unity_catalog.sync.staging_model import StagedObservation
from app.unity_catalog.sync.staging_store import StagingStore
from tests.external_applications.test_application_catalog_scans_mysql import (
    execute,
    selection,
)
from tests.external_applications.test_application_catalog_scans_mysql import (
    scan_world as scan_world,
)
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


def test_credential_revoked_after_page_read_vetoes_staging_commit(
    scan_world, monkeypatch
):
    # No durable observation may commit once the submitting application's credential is revoked.
    world, _, _, token, _, actor = scan_world
    job, _ = scans.submit(world[0], actor, selection(scan_world), "staging-revocation")
    original = StagingStore.commit_page
    revoked = False

    def commit(store, *args, **kwargs):
        # Revoke through an independent fixture-owned transaction after normalization but before its receipt.
        nonlocal revoked
        if not revoked:
            revoked = True
            with world[1]() as db, db.begin():
                db.get_one(ExternalAgentToken, token.id).revoked_at = datetime.now(
                    UTC
                ).replace(tzinfo=None)
        return original(store, *args, **kwargs)

    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setattr(StagingStore, "commit_page", commit)
    result = execute(scan_world, job)
    assert (
        result.status == "failed"
        and result.assets_marked_missing == result.assets_created == 0
    )
    assert (
        world[0].scalar(
            select(func.count(StagedObservation.id)).where(
                StagedObservation.run_id == result.id
            )
        )
        == 0
    )
