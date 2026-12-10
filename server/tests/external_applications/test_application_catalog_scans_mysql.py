"""Real PostgreSQL, HTTP provider and queue integration for application catalog boundaries."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
import yaml
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.assets.model import Asset, AssetRelationship
from app.core.database.session import get_db
from app.external_agents import service as credentials
from app.external_agents.model import ExternalAgentToken
from app.external_applications import scan_service as scans
from app.external_applications import service as applications
from app.external_applications.scan_model import ApplicationCatalogScanRequest
from app.external_applications.scan_router import router
from app.external_applications.scan_schemas import CatalogScanSubmit
from app.external_applications.schemas import (
    ExternalApplicationConfiguration,
    ExternalApplicationTokenCreate,
)
from app.source_systems import sync_service
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import DomainRuleInput, PolicyInput, ScopeRuleInput
from app.source_systems.setup_service import cancel_source_jobs
from app.unity_catalog.connector.mapping import qualified_name
from tests.connectors.unity_catalog.test_unity_identity_mysql import provider, scan
from tests.json_assertions import json_object
from tests.source_systems.test_scan_policy_mysql import apply, draft
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@pytest.fixture
def scan_world(world):
    # Prime genuine inventory through the existing worker before registering an independent machine caller.
    with provider(world) as state:
        apply(
            world,
            draft(
                world,
                PolicyInput(
                    scope_rules=[
                        ScopeRuleInput(
                            name="Application catalog admission",
                            kind="catalog",
                            match="glob",
                            pattern="*",
                            action="include",
                        )
                    ],
                    domain_rules=[
                        DomainRuleInput(
                            name="Application catalog admission",
                            kind="catalog",
                            match="glob",
                            pattern="*",
                            action="domain",
                            domain_id=world[4][0].id,
                        )
                    ],
                ),
            ),
        )
        assert scan(world).status == "succeeded"
        db, factory, admin, source, domains = world
        registration = applications.create_application(
            db,
            admin,
            ExternalApplicationConfiguration(
                name="Scan pipeline " + uuid4().hex,
                description="Isolated scan acceptance",
                domain_id=domains[0].id,
                api_permissions=sorted(
                    applications.PUBLICATION_PERMISSIONS | applications.SCAN_PERMISSIONS
                ),
            ),
        )
        token, secret = applications.issue_token(
            db, admin, registration.id, ExternalApplicationTokenCreate(expires_at=None)
        )
        actor = applications.authenticate_application(db, "Bearer " + secret)
        source_id = source.id
        try:
            yield world, state, registration, token, secret, actor
        finally:
            # A later real CLI worker must not consume this fixture's abandoned queue entries.
            db.rollback()
            remaining = db.scalar(
                select(SourceSystem)
                .where(SourceSystem.id == source_id)
                .with_for_update(of=SourceSystem)
            )
            if remaining is not None:
                cancel_source_jobs(db, remaining)
                db.commit()


def selection(context, name="main"):
    # Clients select only inventory references returned by the authorized persisted scope endpoint.
    world, _, _, _, _, actor = context
    item = next(
        item
        for item in scans.list_scope(world[0], actor, 0, 100).items
        if item.catalog_name == name
    )
    return CatalogScanSubmit(
        source_system_id=item.source_system_id,
        catalog_id=item.catalog_id,
        expected_scope_revision=item.scope_revision,
    )


def execute(context, job):
    # Run exactly the durable job returned by submission, using the real Unity HTTP connector.
    world = context[0]
    receipt = world[0].scalar(
        select(ApplicationCatalogScanRequest).where(
            ApplicationCatalogScanRequest.public_id == str(job.id)
        )
    )
    assert receipt is not None and receipt.run_id is not None
    run_id = receipt.run_id
    # Release the observer's earlier MySQL snapshot before an independent worker commits progress.
    world[0].rollback()
    result = sync_service.run_source_system_sync(run_id, session_factory=world[1])
    world[0].expire_all()
    return result


def test_scope_and_real_import_idempotency_publication(scan_world, caplog):
    # Lost-response retry reuses one run, whose scanner-produced evidence is immediately usable by publication.
    from app.data_products import application_service
    from app.data_products.application_schemas import ApplicationCreateRequest
    from app.data_products.model import DataProductRelease
    from app.data_products.schemas import DataProductOwnershipAcknowledgement
    from app.data_products.service import acknowledge_ownership

    world, _, _, _, _, actor = scan_world
    db = world[0]
    data = selection(scan_world)
    caplog.set_level("INFO", logger="app.source_systems.scan_logging")
    job, active = scans.submit(db, actor, data, "first")
    # An idempotent submission must preserve the first scan's identity without exposing it.
    run_id = db.scalar(
        select(ApplicationCatalogScanRequest.run_id).where(
            ApplicationCatalogScanRequest.application_id == actor.application_id
        )
    )
    original = db.get_one(SourceSystemSyncRun, run_id).log_correlation_id
    assert original is not None
    repeated, _ = scans.submit(db, actor, data, "first")
    assert active and repeated.id == job.id
    assert (
        db.get_one(
            SourceSystemSyncRun, run_id, populate_existing=True
        ).log_correlation_id
        == original
    )
    assert original not in repeated.model_dump_json()
    assert [r.msg for r in caplog.records].count("scan.queued") == 1
    assert (
        db.scalar(
            select(func.count())
            .select_from(ApplicationCatalogScanRequest)
            .where(ApplicationCatalogScanRequest.application_id == actor.application_id)
        )
        == 1
    )
    result = execute(scan_world, job)
    assert result.status == "succeeded"
    completed = scans.read_job(db, actor, str(job.id))
    assert (
        completed.metadata.complete
        and completed.readiness.ready_for_publication_validation
    )
    assert (
        completed.metadata.target_observed
        and completed.metadata.counts.tables_discovered == 1
    )
    retry, active = scans.submit(db, actor, data, "first")
    assert retry.id == job.id and not active
    rendered = completed.model_dump_json()
    assert all(
        secret not in rendered
        for secret in (
            scan_world[4],
            "mapping_snapshot",
            "lease_token",
            "authorization_inputs",
            "connection_options",
        )
    )
    # Durable operational receipts retain the submitter; scans produce no audit records.
    from app.audit.model import AuditRecord

    submission_audits = list(
        db.scalars(
            select(AuditRecord).where(
                AuditRecord.application_id == actor.application_id,
                AuditRecord.actor_kind == "application",
            )
        )
    )
    worker_audits = list(
        db.scalars(
            select(AuditRecord).where(
                AuditRecord.correlation_id == str(job.id),
                AuditRecord.actor_kind == "system",
            )
        )
    )
    assert submission_audits == worker_audits == []
    document = yaml.safe_load(
        (
            Path(__file__).resolve().parents[3]
            / "docs/design/publishing-examples-odcs/publish-application-data-product.yaml"
        ).read_text()
    )
    document["domain"] = world[4][0].name
    document["name"] = "Isolated application scan product"
    document["customProperties"][0]["value"]["owner_reference_kind"] = world[2].username
    document["outputPorts"][0]["customProperties"][0]["value"]["elements"][0][
        "qualified_name"
    ] = qualified_name(world[3].code, "main", "sales", "first")
    created = application_service.create_product(
        ApplicationCreateRequest(declaration=document, confirmed=True),
        "scan-product",
        db,
        actor,
    )
    assert created.outcome == "ownership_pending"
    # Human acknowledgement uses the existing publication workflow and immutable release, never a fabricated receipt.
    acknowledge_ownership(
        created.data_product.id,
        DataProductOwnershipAcknowledgement(
            motivation="Acceptance test responsibility"
        ),
        db,
        world[2],
    )
    assert (
        db.scalar(
            select(DataProductRelease.id).where(
                DataProductRelease.data_product_id == created.data_product.id
            )
        )
        is not None
    )


def test_scope_filters_before_pagination_and_has_no_live_discovery(
    scan_world, monkeypatch
):
    # Foreign catalogs never contribute names or totals, even when they sort before the visible page.
    world, _, _, _, _, actor = scan_world
    # Persist complete catalog mappings; foreign ownership never contributes a visible page or total.
    apply(
        world,
        draft(
            world,
            PolicyInput(
                scope_rules=[
                    ScopeRuleInput(
                        name=name,
                        kind="catalog",
                        match="exact",
                        pattern=name,
                        action="include",
                    )
                    for name in ("main", "secondary")
                ],
                domain_rules=[
                    DomainRuleInput(
                        name=name,
                        kind="catalog",
                        match="exact",
                        pattern=name,
                        action="domain",
                        domain_id=world[4][0 if name == "main" else 1].id,
                    )
                    for name in ("main", "secondary")
                ],
            ),
        ),
    )
    monkeypatch.setattr(
        "app.unity_catalog.connector.connector.UnityCatalogMetadataConnector.discover_catalogs",
        lambda *_args: pytest.fail("Scope listing must remain persisted-only"),
    )
    page = scans.list_scope(world[0], actor, 0, 1)
    assert page.total == 1 and [item.catalog_name for item in page.items] == ["main"]
    assert not page.items[0].live_existence_verified
    assert scans.list_scope(world[0], actor, 1, 1).items == []


@pytest.mark.parametrize(
    "action",
    [
        "enterprise_shared",
        "unassigned",
        "foreign",
        "excluded",
        "conflict",
        "future_glob",
        "future_regex",
    ],
)
def test_rejects_nonuniform_and_unavailable_catalogs(scan_world, action):
    # Future names are considered even when no currently observed schema matches the rule.
    world, _, _, _, _, actor = scan_world
    settings = PolicyInput()
    if action == "excluded":
        settings.scope_rules = [
            ScopeRuleInput(
                name="Excluded", kind="catalog", pattern="main", action="exclude"
            )
        ]
    elif action in {"future_glob", "future_regex"}:
        settings.domain_rules = [
            DomainRuleInput(
                name="Future",
                kind="schema",
                match="glob" if action == "future_glob" else "regex",
                pattern="future_*" if action == "future_glob" else "future_.*",
                action="domain",
                domain_id=world[4][1].id,
            )
        ]
    elif action == "conflict":
        # Legacy conflicting policies may exist even though new publication normally rejects them.
        from app.source_systems.scan_model import ScanDomainRule, ScanPolicy

        pending = draft(world, PolicyInput())

        world[0].add_all(
            [
                ScanDomainRule(
                    source_system_id=world[3].id,
                    policy_id=pending.id,
                    name="Legacy",
                    kind="catalog",
                    match="exact",
                    pattern="main",
                    action="domain",
                    domain_id=domain.id,
                )
                for domain in world[4]
            ]
        )
        world[0].flush()
        policy = world[0].get_one(ScanPolicy, pending.id)
        policy.status = "published"
        world[0].flush()
        world[3].active_scan_policy_id = policy.id
        world[0].commit()
    else:
        settings.domain_rules = [
            DomainRuleInput(
                name="Other",
                kind="catalog",
                pattern="main",
                action="domain" if action == "foreign" else action,
                domain_id=world[4][1].id if action == "foreign" else None,
            )
        ]
    if action in {"future_glob", "future_regex"}:
        from pydantic import ValidationError

        # Schema ownership overrides belonged to the retired advanced rules and cannot mutate current admission.
        with pytest.raises(
            ValidationError, match="Catalog rules require catalog targets"
        ):
            draft(world, settings)
        assert "main" in {
            item.catalog_name
            for item in scans.list_scope(world[0], actor, 0, 100).items
        }
        return
    if action in {"enterprise_shared", "unassigned", "foreign"}:
        # Ownership is chosen for the catalog as a whole; applications cannot trigger another team's scope.
        settings.scope_rules = [
            ScopeRuleInput(
                name="Other",
                kind="catalog",
                pattern="main",
                action="include",
            )
        ]
    if action != "conflict":
        apply(world, draft(world, settings))
    assert "main" not in {
        item.catalog_name for item in scans.list_scope(world[0], actor, 0, 100).items
    }


def test_retained_explicit_override_rejects_scope(scan_world):
    # A hidden retained column's explicit assignment still prevents another domain's whole-catalog trigger.
    world, _, _, _, _, actor = scan_world
    column = world[0].scalar(
        select(Asset).where(
            Asset.source_system_id == world[3].id,
            Asset.external_qualified_name
            == qualified_name(world[3].code, "main", "sales", "first", "id"),
        )
    )
    assert column is not None
    column.data_domain_id = world[4][1].id
    world[0].commit()
    assert "main" not in {
        item.catalog_name for item in scans.list_scope(world[0], actor, 0, 100).items
    }


def test_stale_conflict_and_queued_requests_keep_other_application_private(scan_world):
    # Distinct requests are accepted without disclosing another application's jobs; stale scope and retry-key conflicts still fail.
    world, _, _, _, _, actor = scan_world
    db = world[0]
    data = selection(scan_world)
    with pytest.raises(HTTPException) as stale:
        scans.submit(
            db,
            actor,
            data.model_copy(update={"expected_scope_revision": "stale"}),
            "stale",
        )
    assert (
        stale.value.status_code == 409
        and json_object(stale.value.detail)["code"] == "SCAN_SCOPE_CHANGED"
    )
    job, _ = scans.submit(db, actor, data, "first")
    with pytest.raises(HTTPException) as conflict:
        scans.submit(
            db,
            actor,
            data.model_copy(update={"expected_scope_revision": "changed"}),
            "first",
        )
    assert json_object(conflict.value.detail)["code"] == "IDEMPOTENCY_CONFLICT"
    waiting, accepted = scans.submit(db, actor, data, "waiting")
    assert accepted and waiting.id == job.id and waiting.status == "queued"
    assert waiting.submission_outcome == "coalesced"
    assert (
        db.scalar(
            select(func.count())
            .select_from(ApplicationCatalogScanRequest)
            .where(ApplicationCatalogScanRequest.application_id == actor.application_id)
        )
        == 1
    )
    second = applications.create_application(
        db,
        world[2],
        ExternalApplicationConfiguration(
            name=uuid4().hex,
            description="Same domain",
            domain_id=actor.domain_id,
            api_permissions=sorted(
                applications.PUBLICATION_PERMISSIONS | applications.SCAN_PERMISSIONS
            ),
        ),
    )
    _, secret = applications.issue_token(
        db, world[2], second.id, ExternalApplicationTokenCreate(expires_at=None)
    )
    other = applications.authenticate_application(db, "Bearer " + secret)
    # Even the same retry key and Domain cannot borrow a different application's queued execution.
    separate, _ = scans.submit(db, other, data, "first")
    assert separate.id != job.id
    with pytest.raises(HTTPException) as hidden:
        scans.read_job(db, other, str(job.id))
    assert hidden.value.status_code == 404


@pytest.mark.parametrize("change", ["replaced", "renamed", "absent", "incomplete"])
def test_target_absence_replacement_and_incomplete_columns_never_ready(
    scan_world, monkeypatch, change
):
    # A terminal provider listing without trustworthy selected metadata cannot certify a publication baseline.
    world, state, _, _, _, actor = scan_world
    job, _ = scans.submit(world[0], actor, selection(scan_world), "target")
    if change != "incomplete":
        from app.unity_catalog.connector.client import UnityCatalogRestClient

        original = UnityCatalogRestClient._get

        def changed_catalogs(client, path, query, **_kwargs):
            # Alter provider responses below both legacy iterators and durable single-page discovery.
            payload = original(client, path, query)
            if not path.endswith("/catalogs"):
                return payload
            rows = payload["catalogs"]
            assert isinstance(rows, list)
            return {
                **payload,
                "catalogs": [
                    {
                        **row,
                        **(
                            {"id": "replacement"}
                            if change == "replaced"
                            else {"name": "renamed_main"}
                        ),
                    }
                    if row["name"] == "main"
                    else row
                    for row in rows
                    if change != "absent" or row["name"] != "main"
                ],
            }

        monkeypatch.setattr(UnityCatalogRestClient, "_get", changed_catalogs)
    else:
        state["rows"][0]["columns"] = None
    result = execute(scan_world, job)
    assert result.status in {"failed", "partially_succeeded"}
    assert not scans.read_job(
        world[0], actor, str(job.id)
    ).readiness.ready_for_publication_validation


def test_cross_catalog_move_fails_without_retyping_or_moving_asset(scan_world):
    # Native identity continuity does not grant an application authority over the former catalog.
    world, state, _, _, _, actor = scan_world
    db = world[0]
    original = db.scalar(
        select(Asset).where(
            Asset.external_qualified_name
            == qualified_name(world[3].code, "main", "sales", "first")
        )
    )
    assert original is not None
    original_id, old_name, old_type = (
        original.id,
        original.external_qualified_name,
        original.asset_type_id,
    )
    parents = list(
        db.scalars(
            select(AssetRelationship.id).where(
                AssetRelationship.target_asset_id == original_id
            )
        )
    )
    state["rows"][0].update(
        catalog_name="secondary", schema_name="moved", table_type="VIEW"
    )
    job, _ = scans.submit(db, actor, selection(scan_world, "secondary"), "move")
    assert execute(scan_world, job).status == "failed"
    db.expire_all()
    retained = db.get_one(Asset, original_id)
    assert (retained.external_qualified_name, retained.asset_type_id) == (
        old_name,
        old_type,
    )
    assert (
        list(
            db.scalars(
                select(AssetRelationship.id).where(
                    AssetRelationship.target_asset_id == original_id
                )
            )
        )
        == parents
    )


@pytest.mark.parametrize("when", ["before", "between_batches"])
def test_credential_revocation_stops_at_safe_boundary(scan_world, monkeypatch, when):
    # Revocation after a committed batch preserves that batch but vetoes every following write.
    world, _, _, token, _, actor = scan_world
    job, _ = scans.submit(world[0], actor, selection(scan_world), "revoke")
    committed = []

    def revoke():
        # An independent administrator transaction exercises current reads rather than an ORM cache change.
        with world[1]() as db, db.begin():
            db.get_one(ExternalAgentToken, token.id).revoked_at = datetime.now(
                UTC
            ).replace(tzinfo=None)

    if when == "before":
        revoke()
    else:
        original = sync_service._batch

        def batch(*args, **kwargs):
            original(*args, **kwargs)
            committed.append(1)
            revoke()

        monkeypatch.setattr(sync_service, "_batch", batch)
    assert execute(scan_world, job).status == "failed"
    assert len(committed) == (1 if when == "between_batches" else 0)
    # A valid rotated credential for the same registration can still inspect the historical failure.
    _, secret = applications.issue_token(
        world[0],
        world[2],
        actor.application_id,
        ExternalApplicationTokenCreate(expires_at=None),
    )
    replacement = applications.authenticate_application(world[0], "Bearer " + secret)
    assert not scans.read_job(world[0], replacement, str(job.id)).metadata.complete


def test_application_http_identity_permissions_and_strict_contract(scan_world):
    # Actual bearer resolution rejects cookies/agents and does not broaden the generic principal contract.
    world, _, registration, _, secret, actor = scan_world
    api = FastAPI()
    api.include_router(router)

    def database():
        # The transport shares only this isolated test session, never development data.
        yield world[0]

    api.dependency_overrides[get_db] = database
    with TestClient(api) as client:
        assert client.get("/application/scan-scope").status_code == 401
        # A browser cookie cannot turn an invalid application credential into an authenticated caller.
        client.cookies.set("marketplace_session", "ignored")
        assert (
            client.get(
                "/application/scan-scope",
                headers={"Authorization": "Bearer invalid"},
            ).status_code
            == 401
        )
        client.cookies.clear()
        headers = {"Authorization": "Bearer " + secret}
        assert client.get("/application/scan-scope", headers=headers).status_code == 200
        body = selection(scan_world).model_dump()
        assert (
            client.post(
                "/application/catalog-scan-jobs",
                headers={**headers, "Idempotency-Key": "http"},
                json={**body, "domain_id": actor.domain_id},
            ).status_code
            == 422
        )
        registration.permissions = sorted(applications.PUBLICATION_PERMISSIONS)
        world[0].commit()
        assert client.get("/application/scan-scope", headers=headers).status_code == 403
        assert (
            applications.authenticate_token(world[0], "Bearer " + secret).application_id
            == registration.id
        )


def test_source_removal_retains_key_without_exposing_or_resurrecting_job(scan_world):
    # Source deletion preserves operational retry tombstones and credential cleanup is unconstrained.
    from app.source_systems.deletion_service import delete_source_system

    world, _, _, token, _, actor = scan_world
    data = selection(scan_world)
    job, _ = scans.submit(world[0], actor, data, "removed")
    alias, _ = scans.submit(world[0], actor, data, "removed-alias")
    assert alias.id == job.id
    delete_source_system(world[3].id, world[0], world[2])
    world[0].expire_all()
    for operation in (
        lambda: scans.read_job(world[0], actor, str(job.id)),
        lambda: scans.submit(world[0], actor, data, "removed"),
        lambda: scans.submit(world[0], actor, data, "removed-alias"),
    ):
        with pytest.raises(HTTPException) as error:
            operation()
        assert error.value.status_code == 404
    retained = world[0].scalar(
        select(ApplicationCatalogScanRequest).where(
            ApplicationCatalogScanRequest.public_id == str(job.id)
        )
    )
    assert (
        retained is not None
        and retained.run_id is None
        and not retained.metadata_complete
    )
    from app.source_systems.model import SourceScanSubmission

    tombstones = list(
        world[0].scalars(
            select(SourceScanSubmission).where(
                SourceScanSubmission.application_request_id == retained.id
            )
        )
    )
    assert len(tombstones) == 2 and all(row.run_id is None for row in tombstones)
    credentials.expire_token(world[0], world[2], token.id, kind="external_application")
    credentials.delete_token(world[0], world[2], token.id, kind="external_application")
    assert world[0].get(ExternalAgentToken, token.id) is None


def test_concurrent_retries_commit_one_request_and_run(scan_world):
    # Two independent API transactions race on one durable intent and recover the same UUID.
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    world, _, _, _, _, actor = scan_world
    data = selection(scan_world)
    world[0].rollback()
    ready = Barrier(2)

    def submit():
        # Connections and transactions are never shared between concurrent request threads.
        with world[1]() as db:
            ready.wait(timeout=10)
            return scans.submit(db, actor, data, "concurrent")[0].id

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = [
            future.result(timeout=30)
            for future in [pool.submit(submit), pool.submit(submit)]
        ]
    assert first == second
    assert (
        world[0].scalar(
            select(func.count())
            .select_from(ApplicationCatalogScanRequest)
            .where(ApplicationCatalogScanRequest.application_id == actor.application_id)
        )
        == 1
    )


def test_failed_response_rolls_back_both_receipt_and_queued_run(
    scan_world, monkeypatch
):
    # Losing the transaction before its response cannot consume the key or leave an orphan queued scan.
    from app.source_systems.model import SourceSystemSyncRun

    world, _, _, _, _, actor = scan_world
    db = world[0]
    data = selection(scan_world)
    baseline = db.scalar(
        select(func.count())
        .select_from(SourceSystemSyncRun)
        .where(SourceSystemSyncRun.source_system_id == world[3].id)
    )
    original = scans.projection

    def failed_response(*_args, **_kwargs):
        # Fail after both rows were flushed, exercising the coordinating service's rollback boundary.
        raise RuntimeError("controlled response failure")

    monkeypatch.setattr(scans, "projection", failed_response)
    with pytest.raises(RuntimeError, match="controlled response failure"):
        scans.submit(db, actor, data, "rollback")
    assert (
        db.scalar(
            select(func.count())
            .select_from(ApplicationCatalogScanRequest)
            .where(ApplicationCatalogScanRequest.application_id == actor.application_id)
        )
        == 0
    )
    assert (
        db.scalar(
            select(func.count())
            .select_from(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.source_system_id == world[3].id)
        )
        == baseline
    )
    monkeypatch.setattr(scans, "projection", original)
    assert scans.submit(db, actor, data, "rollback")[0].status == "queued"


def test_domain_reassignment_does_not_disclose_consumed_keys_or_old_jobs(scan_world):
    # Even a changed replay body must not reveal an original-domain job after registration reassignment.
    world, _, registration, _, secret, actor = scan_world
    data = selection(scan_world)
    job, _ = scans.submit(world[0], actor, data, "old-domain")
    registration.domain_id = world[4][1].id
    world[0].commit()
    reassigned = applications.authenticate_application(world[0], "Bearer " + secret)
    for operation in (
        lambda: scans.read_job(world[0], reassigned, str(job.id)),
        lambda: scans.submit(world[0], reassigned, data, "old-domain"),
        lambda: scans.submit(
            world[0],
            reassigned,
            data.model_copy(update={"expected_scope_revision": "changed"}),
            "old-domain",
        ),
    ):
        with pytest.raises(HTTPException) as error:
            operation()
        assert error.value.status_code == 404


def test_http_agent_cookie_isolation_and_application_budget_across_tokens(
    scan_world, monkeypatch
):
    # Two credentials share one authenticated registration budget; neither an agent nor a cookie can substitute.
    from app.core.rate_limiting import RateLimitSettings, RequestThrottle
    from app.core.security import create_session_token
    from app.external_agents.schemas import ExternalAgentTokenCreate

    world, _, registration, _, secret, actor = scan_world
    _, agent_secret = credentials.create_token(
        world[0],
        world[2],
        ExternalAgentTokenCreate(
            name="Isolated agent",
            description="Identity denial",
            domain_id=actor.domain_id,
        ),
    )
    _, replacement = applications.issue_token(
        world[0],
        world[2],
        registration.id,
        ExternalApplicationTokenCreate(expires_at=None),
    )
    limiter = RequestThrottle(RateLimitSettings(requests_per_minute=1))
    monkeypatch.setattr(
        "app.external_applications.scan_router.request_throttle", lambda: limiter
    )
    api = FastAPI()
    api.include_router(router)

    def database():
        # Identity checks execute against the same isolated application/credential records as production authentication.
        yield world[0]

    api.dependency_overrides[get_db] = database
    with TestClient(api) as client:
        client.cookies.set(
            "marketplace_session",
            create_session_token(world[2].id, session_version=world[2].session_version),
        )
        assert client.get("/application/scan-scope").status_code == 401
        assert (
            client.get(
                "/application/scan-scope",
                headers={"Authorization": "Bearer " + agent_secret},
            ).status_code
            == 401
        )
        assert (
            client.get(
                "/application/scan-scope", headers={"Authorization": "Bearer " + secret}
            ).status_code
            == 200
        )
        throttled = client.get(
            "/application/scan-scope",
            headers={"Authorization": "Bearer " + replacement},
        )
        assert (
            throttled.status_code == 429 and int(throttled.headers["retry-after"]) > 0
        )


def test_scanning_main_preserves_secondary_catalog_inventory_domains_and_lineage(
    scan_world,
):
    # Populate a real sibling graph before proving that an application scan has no sibling writes.
    from app.source_systems.lineage_model import SourceLineageObservation
    from tests.connectors.unity_catalog.test_unity_identity_mysql import item

    world, state, _, _, _, actor = scan_world
    state["rows"].extend(
        [
            item("sibling", "sibling-table", catalog="secondary"),
            item(
                "sibling_view",
                "sibling-view",
                "VIEW",
                catalog="secondary",
                dependencies=("secondary.sales.sibling",),
            ),
        ]
    )
    assert scan(world).status == "succeeded"
    db = world[0]
    prefix = qualified_name(world[3].code, "secondary")

    def sibling_snapshot():
        # Compare every retained field in stable row order across independent scan transactions.
        db.expire_all()
        assets = list(
            db.scalars(
                select(Asset)
                .where(
                    Asset.source_system_id == world[3].id,
                    Asset.external_qualified_name.startswith(
                        prefix + "/", autoescape=True
                    ),
                )
                .order_by(Asset.id)
                .execution_options(include_excluded_assets=True)
            )
        )
        ids = [asset.id for asset in assets]
        edges = list(
            db.scalars(
                select(AssetRelationship)
                .where(
                    AssetRelationship.source_asset_id.in_(ids)
                    | AssetRelationship.target_asset_id.in_(ids)
                )
                .order_by(AssetRelationship.id)
                .execution_options(include_excluded_assets=True)
            )
        )
        containers = list(
            db.scalars(
                select(DiscoveredContainer)
                .where(
                    DiscoveredContainer.source_system_id == world[3].id,
                    (DiscoveredContainer.qualified_name == prefix)
                    | DiscoveredContainer.qualified_name.startswith(
                        prefix + "/", autoescape=True
                    ),
                )
                .order_by(DiscoveredContainer.id)
            )
        )
        evidence = list(
            db.scalars(
                select(SourceLineageObservation)
                .where(
                    SourceLineageObservation.upstream_asset_id.in_(ids)
                    | SourceLineageObservation.downstream_asset_id.in_(ids)
                )
                .order_by(SourceLineageObservation.id)
            )
        )
        return [
            [
                {
                    column.name: getattr(row, column.name)
                    for column in row.__table__.columns
                }
                for row in rows
            ]
            for rows in (assets, edges, containers, evidence)
        ]

    before = sibling_snapshot()
    job, _ = scans.submit(db, actor, selection(scan_world), "sibling-proof")
    assert execute(scan_world, job).status == "succeeded"
    assert sibling_snapshot() == before


@pytest.mark.parametrize("mode", ["lineage_failure", "empty"])
def test_complete_metadata_is_independent_of_optional_lineage_and_empty_population(
    scan_world, monkeypatch, mode
):
    # Complete empty populations and lineage-only failures are distinct from incomplete metadata.
    world, state, _, _, _, actor = scan_world
    called = []
    if mode == "lineage_failure":

        def broken_provider(*_args):
            # A failed optional adapter never alters authoritative metadata enumeration.
            called.append(True)
            raise RuntimeError("controlled optional adapter failure")

        monkeypatch.setattr(
            "app.unity_catalog.connector.connector.UnityCatalogMetadataConnector.lineage_provider",
            broken_provider,
        )
    else:
        state["rows"] = []
    job, _ = scans.submit(world[0], actor, selection(scan_world), "complete-" + mode)
    result = execute(scan_world, job)
    completed = scans.read_job(world[0], actor, str(job.id))
    assert (
        completed.metadata.complete
        and completed.readiness.ready_for_publication_validation
    )
    if mode == "lineage_failure":
        assert (
            result.status == "succeeded"
            and completed.lineage.status == "disabled"
            and result.lineage_result is None
            and not called
        )
    else:
        assert completed.metadata.counts.tables_discovered == 0


@pytest.mark.parametrize("change", ["disabled", "domain", "permission", "expired"])
def test_live_registration_and_credential_authority_vetoes_execution(
    scan_world, change
):
    # The originally authenticated principal cannot freeze authority across a queued request.
    world, _, registration, token, _, actor = scan_world
    job, _ = scans.submit(world[0], actor, selection(scan_world), "authority")
    if change == "disabled":
        registration.enabled = False
    elif change == "domain":
        registration.domain_id = world[4][1].id
    elif change == "permission":
        registration.permissions = sorted(applications.PUBLICATION_PERMISSIONS)
    else:
        token.expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
    world[0].commit()
    assert execute(scan_world, job).status == "failed"


def connect_main_group(scan_world, active=True):
    # Machine scanning inherits source assignment independently of the human group's editor list.
    from app.source_systems import filter_group_service
    from app.source_systems.filter_group_schemas import GroupInput

    world = scan_world[0]
    key = str(uuid4())
    settings = PolicyInput(
        scope_rules=[
            ScopeRuleInput(
                name="Main inclusion",
                kind="catalog",
                pattern="main",
                action="include",
                logical_key=key,
            )
        ],
        domain_rules=[
            DomainRuleInput(
                name="Main inclusion",
                kind="catalog",
                pattern="main",
                action="domain",
                domain_id=world[4][0].id,
                logical_key=key,
            )
        ],
    )
    apply(world, draft(world, settings))
    return filter_group_service.manage_group(
        world[0],
        world[2],
        world[3].id,
        GroupInput(name=uuid4().hex, domain_id=world[4][0].id, active=active),
    )


@pytest.mark.parametrize("active", [False, True])
def test_empty_or_disabled_groups_preserve_source_scope(scan_world, active):
    # An unused or suspended exclusion overlay never removes the source inclusion.
    connect_main_group(scan_world, active)
    assert "main" in {
        item.catalog_name
        for item in scans.list_scope(scan_world[0][0], scan_world[5], 0, 100).items
    }


def test_older_admin_update_preserves_grants_and_new_registrations_default_to_no_access(
    scan_world,
):
    # Compatibility is explicit: omission preserves configured grants, an empty selection revokes them.
    world, _, registration, _, _, actor = scan_world
    configured_permissions = set(registration.scan_permissions)
    data = ExternalApplicationConfiguration(
        name=registration.name,
        description=registration.description,
        domain_id=actor.domain_id,
    )
    updated = applications.update_application(world[0], world[2], registration.id, data)
    assert set(updated.scan_permissions) == configured_permissions
    empty = applications.update_application(
        world[0],
        world[2],
        registration.id,
        data.model_copy(update={"scan_permissions": []}),
    )
    assert (
        empty.scan_permissions == []
        and set(empty.permissions) == applications.PUBLICATION_PERMISSIONS
    )
    created = applications.create_application(
        world[0], world[2], data.model_copy(update={"name": uuid4().hex})
    )
    assert created.scan_permissions == [] and created.api_permissions == []


def test_connected_group_needs_no_application_membership(scan_world):
    # Machines retain independent domain grants; the group's human editor list neither grants nor revokes them.
    from app.source_systems import filter_group_service
    from app.source_systems.filter_group_schemas import GroupDraftInput

    world, _, _, _, _, actor = scan_world
    db, _, admin, source, domains = world
    group = connect_main_group(scan_world)
    policy = filter_group_service.save_policy(
        db, admin, source.id, group.id, GroupDraftInput(settings=PolicyInput())
    )
    preview = filter_group_service.preview(db, admin, source.id, group.id, policy.id)
    filter_group_service.publish(
        db, admin, source.id, group.id, policy.id, preview.token
    )
    job, _ = scans.submit(db, actor, selection(scan_world), "delegated")
    assert execute(scan_world, job).status == "succeeded"
    assert scans.read_job(
        db, actor, str(job.id)
    ).readiness.ready_for_publication_validation
    # A foreign explicit Asset assignment still vetoes a whole-catalog scan for this domain.
    next_job, _ = scans.submit(db, actor, selection(scan_world), "foreign-override")
    asset = db.scalar(
        select(Asset).where(
            Asset.source_system_id == source.id,
            Asset.external_qualified_name == qualified_name(source.code, "main"),
        )
    )
    asset.data_domain_id, asset.assignment_mode = domains[1].id, "domain"
    db.commit()
    assert execute(scan_world, next_job).status == "failed"


def test_live_unity_http_pipeline_with_real_worker_process(world, tmp_path):
    # Opt-in live verification creates and removes only a uniquely named remote catalog on the supplied server.
    import json
    import os
    import subprocess
    import sys
    import time
    from urllib.parse import urlsplit

    import httpx

    from app.core.security import hash_password
    from app.data_products.publication_router import router as publication_router
    from app.external_applications.router import router as administration_router
    from app.source_systems.model import SourceSystemConnection
    from app.unity_catalog.catalog_discovery import discover_catalogs
    from app.users.router import router as user_router
    from tests.connectors.unity_catalog.test_unity_catalog_views_mysql import configure

    endpoint = os.environ.get("MARKETPLACE_LIVE_UNITY_URL")
    if not endpoint:
        pytest.skip(
            "Set MARKETPLACE_LIVE_UNITY_URL for explicitly authorized isolated live catalog verification"
        )
    db, factory, admin, source, domains = world
    catalog_name = "marketplace_scan_acceptance_" + uuid4().hex[:12]
    parsed = urlsplit(endpoint)
    assert parsed.hostname in {"localhost", "127.0.0.1"} and parsed.scheme == "http"
    created = []
    worker = None
    report = {}
    with httpx.Client(base_url=endpoint.rstrip("/") + "/", timeout=30) as remote:
        baseline = remote.get("catalogs")
        baseline.raise_for_status()
        try:
            # Register metadata only through the Unity REST API, without accessing physical data or demo catalogs.
            for resource, name, body in [
                (
                    "catalogs",
                    catalog_name,
                    {
                        "name": catalog_name,
                        "comment": "Isolated Marketplace application scan acceptance",
                        "properties": {"marketplace.acceptance": catalog_name},
                    },
                ),
                (
                    "schemas",
                    catalog_name + ".acceptance",
                    {"name": "acceptance", "catalog_name": catalog_name},
                ),
                (
                    "tables",
                    catalog_name + ".acceptance.scan_table",
                    {
                        "name": "scan_table",
                        "catalog_name": catalog_name,
                        "schema_name": "acceptance",
                        "table_type": "EXTERNAL",
                        "data_source_format": "CSV",
                        "storage_location": "file:///tmp/"
                        + catalog_name
                        + "/scan_table",
                        "columns": [
                            {
                                "name": "id",
                                "type_name": "LONG",
                                "type_text": "bigint",
                                "type_json": json.dumps(
                                    {
                                        "name": "id",
                                        "type": "long",
                                        "nullable": False,
                                        "metadata": {},
                                    }
                                ),
                                "nullable": False,
                                "position": 0,
                            }
                        ],
                    },
                ),
            ]:
                response = remote.post(resource, json=body)
                assert response.status_code in {200, 201}, (
                    resource,
                    response.status_code,
                    response.text,
                )
                created.append((resource, name))
            configure(world)
            connection = db.scalar(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == source.id
                )
            )
            assert connection is not None
            connection.host, connection.port = parsed.hostname, parsed.port or 80
            password = uuid4().hex
            admin.password = hash_password(password)
            db.commit()
            apply(
                world,
                draft(
                    world,
                    PolicyInput(
                        default_scan_action="exclude",
                        scope_rules=[
                            ScopeRuleInput(
                                name="Isolated acceptance",
                                kind="catalog",
                                pattern=catalog_name,
                                action="include",
                            )
                        ],
                        domain_rules=[
                            DomainRuleInput(
                                name="Isolated acceptance",
                                kind="catalog",
                                pattern=catalog_name,
                                action="domain",
                                domain_id=domains[0].id,
                            )
                        ],
                    ),
                ),
            )
            discover_catalogs(source.id, db, admin)
            api = FastAPI()
            for included in (
                router,
                administration_router,
                publication_router,
                user_router,
            ):
                api.include_router(included)

            def database():
                # Independent HTTP request sessions observe committed worker state, never a held test snapshot.
                with factory() as session:
                    yield session

            api.dependency_overrides[get_db] = database
            with TestClient(api) as human, TestClient(api) as machine:
                login = human.post(
                    "/auth/login",
                    json={"username": admin.username, "password": password},
                )
                assert login.status_code == 200
                registration = human.post(
                    "/admin/external-applications",
                    json={
                        "name": catalog_name,
                        "description": "Isolated live scan acceptance",
                        "domain_id": domains[0].id,
                        "scan_permissions": sorted(applications.SCAN_PERMISSIONS),
                    },
                )
                assert registration.status_code == 201
                application_id = registration.json()["id"]
                credential = human.post(
                    f"/admin/external-applications/{application_id}/tokens",
                    json={"expires_at": None},
                )
                assert credential.status_code == 201
                headers = {"Authorization": "Bearer " + credential.json()["token"]}
                # A live browser session cannot substitute for explicit application bearer authentication.
                unauthenticated = machine.get("/application/scan-scope")
                fallback = human.get(
                    "/application/scan-scope",
                    headers={"Authorization": "Bearer invalid"},
                )
                assert unauthenticated.status_code == fallback.status_code == 401
                scope = machine.get("/application/scan-scope", headers=headers)
                assert scope.status_code == 200 and scope.json()["total"] == 1
                item = scope.json()["items"][0]
                assert (
                    item["catalog_name"] == catalog_name
                    and not item["live_existence_verified"]
                )
                body = {
                    "source_system_id": source.id,
                    "catalog_id": item["catalog_id"],
                    "expected_scope_revision": item["scope_revision"],
                }
                submitted = machine.post(
                    "/application/catalog-scan-jobs",
                    headers={**headers, "Idempotency-Key": "live-pipeline"},
                    json=body,
                )
                retry = machine.post(
                    "/application/catalog-scan-jobs",
                    headers={**headers, "Idempotency-Key": "live-pipeline"},
                    json=body,
                )
                assert submitted.status_code == retry.status_code == 202
                job = submitted.json()
                assert (
                    retry.json()["id"] == job["id"]
                    and submitted.headers["location"] == job["status_url"]
                )
                # Launch the unchanged durable worker CLI against this module-owned isolated PostgreSQL database.
                db.rollback()
                isolated_database = db.get_bind().url.database
                assert isolated_database and isolated_database.endswith("_test")
                run_id = db.scalar(
                    select(ApplicationCatalogScanRequest.run_id).where(
                        ApplicationCatalogScanRequest.public_id == job["id"]
                    )
                )
                assert run_id is not None
                # A concurrent staged scan is several durable queue units; --once cannot finish that public job.
                worker_code = """
import sys,time
from app.core.database import model_registry
from app.core.database.session import SessionLocal
from app.source_systems.jobs import process_next_sync
from app.source_systems.model import SourceSystemSyncRun
for _ in range(500):
    process_next_sync()
    with SessionLocal() as db:
        run=db.get_one(SourceSystemSyncRun,int(sys.argv[1]))
        if run.status not in ('queued','running'):break
    time.sleep(.02)
else:raise SystemExit('Application scan did not complete its durable work')
"""
                with (tmp_path / "worker.log").open("w") as output:
                    worker = subprocess.Popen(
                        [sys.executable, "-c", worker_code, str(run_id)],
                        env={**os.environ, "DB_NAME": isolated_database},
                        stdout=output,
                        stderr=subprocess.STDOUT,
                    )
                    deadline = time.monotonic() + 60
                    while (
                        job["status"] in {"queued", "running"}
                        and time.monotonic() < deadline
                    ):
                        time.sleep(0.2)
                        status = machine.get(job["status_url"], headers=headers)
                        assert status.status_code == 200
                        job = status.json()
                    worker.wait(timeout=15)
                assert worker.returncode == 0 and job["status"] in {
                    "succeeded",
                    "partially_succeeded",
                }
                assert (
                    job["readiness"]["ready_for_publication_validation"]
                    and job["metadata"]["complete"]
                )
                # Another registration in the same domain cannot inspect or replay the owned job.
                other = human.post(
                    "/admin/external-applications",
                    json={
                        "name": catalog_name + " other",
                        "description": "Same-domain denial",
                        "domain_id": domains[0].id,
                        "scan_permissions": sorted(applications.SCAN_PERMISSIONS),
                    },
                )
                other_credential = human.post(
                    f"/admin/external-applications/{other.json()['id']}/tokens",
                    json={"expires_at": None},
                )
                assert (
                    machine.get(
                        job["status_url"],
                        headers={
                            "Authorization": "Bearer "
                            + other_credential.json()["token"]
                        },
                    ).status_code
                    == 404
                )
                foreign = human.post(
                    "/admin/external-applications",
                    json={
                        "name": catalog_name + " foreign",
                        "description": "Cross-domain denial",
                        "domain_id": domains[1].id,
                        "scan_permissions": sorted(applications.SCAN_PERMISSIONS),
                    },
                )
                foreign_credential = human.post(
                    f"/admin/external-applications/{foreign.json()['id']}/tokens",
                    json={"expires_at": None},
                )
                foreign_headers = {
                    "Authorization": "Bearer " + foreign_credential.json()["token"]
                }
                assert (
                    machine.get(
                        "/application/scan-scope", headers=foreign_headers
                    ).json()["total"]
                    == 0
                )
                assert (
                    machine.post(
                        "/application/catalog-scan-jobs",
                        headers={**foreign_headers, "Idempotency-Key": "foreign"},
                        json=body,
                    ).status_code
                    == 404
                )
                document = yaml.safe_load(
                    (
                        Path(__file__).resolve().parents[3]
                        / "docs/design/publishing-examples-odcs/publish-application-data-product.yaml"
                    ).read_text()
                )
                document["domain"], document["name"] = (
                    domains[0].name,
                    catalog_name + " product",
                )
                document["customProperties"][0]["value"]["owner_reference_kind"] = (
                    admin.username
                )
                document["outputPorts"][0]["customProperties"][0]["value"]["elements"][
                    0
                ]["qualified_name"] = qualified_name(
                    source.code, catalog_name, "acceptance", "scan_table"
                )
                staged = machine.post(
                    "/application/data-products",
                    headers={**headers, "Idempotency-Key": "live-product"},
                    json={"declaration": document, "confirmed": True},
                )
                assert staged.status_code == 202, staged.text
                product_id = staged.json()["data_product"]["id"]
                assert staged.json()["outcome"] == "ownership_pending"
                validated = machine.post(
                    f"/application/data-products/{product_id}/validate",
                    headers=headers,
                    json={"declaration": document},
                )
                assert validated.status_code == 200
                assert validated.json()["valid"] is True
                detail = machine.get(
                    f"/application/data-products/{product_id}", headers=headers
                )
                assert (
                    detail.status_code == 200
                    and detail.json()["current_release"] is None
                )
                db.rollback()
                receipt = db.scalar(
                    select(ApplicationCatalogScanRequest).where(
                        ApplicationCatalogScanRequest.public_id == job["id"]
                    )
                )
                assert receipt is not None
                table_id = db.scalar(
                    select(Asset.id).where(
                        Asset.source_system_id == source.id,
                        Asset.external_qualified_name
                        == qualified_name(
                            source.code, catalog_name, "acceptance", "scan_table"
                        ),
                    )
                )
                report = {
                    "job": job,
                    "run_id": receipt.run_id,
                    "source_system_id": source.id,
                    "application_id": application_id,
                    "product_id": product_id,
                    "table_id": table_id,
                    "product_outcome": "ownership_pending",
                    "validation": {
                        "valid": validated.json()["valid"],
                        "ready_to_publish": validated.json()["ready_to_publish"],
                        "approval_requirements": validated.json()[
                            "approval_requirements"
                        ],
                    },
                    "http_assertions": {
                        "no_bearer": unauthenticated.status_code,
                        "invalid_bearer_with_browser_cookie": fallback.status_code,
                        "scope": scope.status_code,
                        "submission": submitted.status_code,
                        "retry": retry.status_code,
                        "same_job": retry.json()["id"] == job["id"],
                        "location": submitted.headers["location"],
                        "retry_after": submitted.headers["retry-after"],
                        "poll": status.status_code,
                        "product_staging": staged.status_code,
                        "product_validation": validated.status_code,
                    },
                    "remote_catalog": catalog_name,
                    "same_domain_other_application": 404,
                    "cross_domain_submission": 404,
                }
                # Optional browser fixtures contain only this isolated test user's password, privately on disk.
                manifest = os.environ.get("MARKETPLACE_SCAN_UI_FIXTURE")
                if manifest:
                    with os.fdopen(
                        os.open(manifest, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600),
                        "w",
                    ) as output:
                        json.dump(
                            {
                                "user": {
                                    "username": admin.username,
                                    "password": password,
                                },
                                "job": job,
                                "run_id": receipt.run_id,
                                "source_system_id": source.id,
                                "application_id": application_id,
                                "product_id": product_id,
                                "table_id": table_id,
                                "domain_name": domains[0].name,
                            },
                            output,
                        )
        finally:
            if worker is not None and worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=15)
            # Cleanup is restricted to successful creates from this test's unique catalog, in dependency order.
            for resource, name in reversed(created):
                deleted = remote.delete(resource + "/" + name)
                assert deleted.status_code in {200, 204}, (
                    resource,
                    deleted.status_code,
                )
            after = remote.get("catalogs")
            after.raise_for_status()
            assert {row["name"] for row in after.json()["catalogs"]} == {
                row["name"] for row in baseline.json()["catalogs"]
            }
            report["remote_cleanup"] = "complete"
            evidence = os.environ.get("MARKETPLACE_SCAN_EVIDENCE")
            if evidence:
                Path(evidence).write_text(json.dumps(report, indent=2, default=str))


def test_distinct_application_keys_coalesce_within_minute(scan_world):
    # Separate caller intentions retain their keys and attribution while sharing one fresh execution receipt.
    from concurrent.futures import ThreadPoolExecutor
    from time import monotonic

    from app.source_systems.model import SourceScanSubmission

    world, _, _, _, _, actor = scan_world
    data = selection(scan_world)
    world[0].rollback()
    started = monotonic()

    def submit(index):
        # Separate database transactions exercise the same Source mutex used by process workers.
        with world[1]() as db:
            return scans.submit(db, actor, data, f"burst-{index}")[0]

    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = list(pool.map(submit, range(6)))
    assert monotonic() - started < 60
    assert len({job.id for job in jobs}) == 1
    assert len({job.submission_id for job in jobs}) == 6
    assert sum(job.submission_outcome == "coalesced" for job in jobs) == 5
    original = scans.submit(world[0], actor, data, "burst-2")[0]
    assert original.id == jobs[2].id and original.submission_id == jobs[2].submission_id
    assert original.submission_outcome == "replayed"
    rows = list(
        world[0].scalars(
            select(SourceScanSubmission).where(
                SourceScanSubmission.application_id == actor.application_id
            )
        )
    )
    assert len(rows) == 6
    assert {row.credential_id for row in rows} == {actor.credential_id}
    # A different live credential must retain its independent revocation boundary.
    _, secret = applications.issue_token(
        world[0],
        world[2],
        actor.application_id,
        ExternalApplicationTokenCreate(expires_at=None),
    )
    other = applications.authenticate_application(world[0], "Bearer " + secret)
    separate = scans.submit(world[0], other, data, "other-credential")[0]
    assert separate.id != jobs[0].id
    # The alias still resolves to the original execution after it starts and finishes.
    completed = execute(scan_world, jobs[0])
    assert completed.status == "succeeded"
    replay = scans.submit(world[0], actor, data, "burst-4")[0]
    assert replay.id == jobs[4].id and replay.submission_id == jobs[4].submission_id
    assert replay.status == "succeeded"
    assert (
        scans.submit(world[0], actor, data, "new-after-completion")[0].id != replay.id
    )
