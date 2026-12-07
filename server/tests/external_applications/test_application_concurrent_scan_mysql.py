"""Live machine authorization remains a veto across independent catalog processes."""

from datetime import UTC, datetime
from threading import Event

from sqlalchemy import func, select

from app.external_agents.model import ExternalAgentToken
from app.external_applications import scan_service as scans
from app.external_applications.scan_model import ApplicationCatalogScanRequest
from app.source_systems.model import SourceSystemSyncRun
from app.unity_catalog.sync.staging_model import StagedCatalogWork, StagedObservation
from tests.external_applications.test_application_catalog_scans_mysql import (
    scan_world as scan_world,
)
from tests.external_applications.test_application_catalog_scans_mysql import selection
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world
from tests.source_systems.test_unity_concurrency import workers


def test_revocation_during_concurrent_catalog_io_vetoes_delayed_page(
    scan_world, monkeypatch
):
    # The actual provider response arrives after a separate administrator transaction revoked its credential.
    world, state, _, token, _, actor = scan_world
    db, factory, _, _, _ = world
    monkeypatch.setenv("SYNC_UNITY_DISCOVERY_MODE", "staged")
    monkeypatch.setenv("UNITY_STAGING_CONCURRENT_CATALOGS", "true")
    job, _ = scans.submit(db, actor, selection(scan_world), "concurrent-revocation")
    receipt = db.scalar(
        select(ApplicationCatalogScanRequest).where(
            ApplicationCatalogScanRequest.public_id == str(job.id)
        )
    )
    assert receipt is not None and receipt.run_id is not None
    run_id = receipt.run_id
    entered, release = Event(), Event()

    def hold(path):
        if "/schemas?" in path:
            entered.set()
            release.wait(20)

    state["before_request"] = hold
    processes = workers(world, run_id, 3)
    try:
        assert entered.wait(15)
        db.rollback()
        before = db.scalar(
            select(func.count())
            .select_from(StagedObservation)
            .where(StagedObservation.run_id == run_id)
        )
        with factory() as session, session.begin():
            session.get_one(ExternalAgentToken, token.id).revoked_at = datetime.now(
                UTC
            ).replace(tzinfo=None)
        release.set()
        for p in processes:
            assert p.wait(timeout=20) == 0, p.stderr.read().decode() if p.stderr else ""
        db.expire_all()
        result = db.get_one(SourceSystemSyncRun, run_id)
        assert result.status == "failed"
        assert (
            db.scalar(
                select(func.count())
                .select_from(StagedObservation)
                .where(StagedObservation.run_id == run_id)
            )
            == before
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(StagedCatalogWork)
                .where(
                    StagedCatalogWork.run_id == run_id,
                    StagedCatalogWork.status.in_(("queued", "running")),
                )
            )
            == 0
        )
        assert not db.get_one(
            ApplicationCatalogScanRequest, receipt.id
        ).metadata_complete
    finally:
        release.set()
        for p in processes:
            if p.poll() is None:
                p.kill()
            p.wait()
