"""Configuration and read-only identity validation against isolated PostgreSQL."""

import logging
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event, select, update
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.business_rules import repository as rule_repository
from app.business_rules import service as rules
from app.business_rules.model import BusinessRule
from app.business_rules.schemas import BusinessRuleCreate, BusinessRuleVersionCreate
from app.connectors.errors import ConnectorConnectionError
from app.core.credentials import decrypt_password, encrypt_password
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.data_issues import service as issues
from app.data_issues.model import (
    DataIssue,
    DataIssueEvent,
    DataIssueEvidence,
    DataIssueQualityCondition,
    DataIssueQualityOccurrence,
    DataIssueSubject,
)
from app.data_issues.router import router as issue_router
from app.data_issues.schemas import (
    CompleteTriageCommand,
    CompleteVerificationCommand,
    PlanCommand,
    StartTriageCommand,
    SubjectWrite,
)
from app.data_quality import service as quality
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.domains.model import Domain
from app.external_applications import quality_service
from app.external_applications import service as application_service
from app.external_applications.quality_router import (
    router as application_quality_router,
)
from app.external_applications.quality_schemas import QualityScanSubmit
from app.external_applications.schemas import (
    ExternalApplicationConfiguration,
    ExternalApplicationTokenCreate,
)
from app.soda import mapping_service as soda_service
from app.soda import scan_service as soda_scan_service
from app.soda.configuration import SodaConnectionOptions
from app.soda.schemas import SodaMetadataRequest
from app.source_systems import (
    connection_service,
    deletion_service,
    operations_service,
    scheduler,
)
from app.source_systems.model import (
    SourceScanSubmission,
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
    SourceSystemSyncSchedule,
)
from app.source_systems.router import router
from app.source_systems.scan_model import ScanDomainRule, ScanPolicy, ScanScopeRule
from app.source_systems.schemas import (
    SourceSystemConnectionUpdate,
    SourceSystemSyncScheduleCreate,
)
from app.source_systems.sync_service import run_source_system_sync
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

SOURCE_ID = "d23f917d-db34-4ef9-9f1d-c3291a9144bb"


@pytest.fixture
def quality_scan(world, monkeypatch):
    db, actor, soda, target, other = world
    kinds = dict(db.execute(select(AssetType.code, AssetType.id)).all())
    prefix = f"unity_catalog://{target.code}/bank"
    catalog = Asset(
        asset_type_id=kinds["catalog"],
        source_system_id=target.id,
        name="Bank",
        external_qualified_name=prefix,
    )
    table = Asset(
        asset_type_id=kinds["table"],
        source_system_id=target.id,
        name="Customers",
        external_qualified_name=prefix + "/schema/customers",
    )
    view = Asset(
        asset_type_id=kinds["view"],
        source_system_id=target.id,
        name="Customers view",
        external_qualified_name=prefix + "/schema/view",
    )
    column = Asset(
        asset_type_id=kinds["column"],
        source_system_id=target.id,
        name="Identifier",
        external_qualified_name=prefix + "/schema/customers/id",
    )
    db.add_all([catalog, table, view, column])
    db.flush()
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == soda.id
        )
    )
    connection.connection_options_json = {
        **selected_options(target, catalog),
        "datasource_ids": [SOURCE_ID, "unmapped-source"],
        "catalog_asset_ids": {SOURCE_ID: catalog.id},
    }
    db.commit()
    metadata = MagicMock()
    rows = []
    datasets = [
        {
            "id": identity,
            "datasource": {"name": "bnkfrtdldev"},
            "datasetQualifiedName": f"bnkfrtdldev/bank/schema/{name}",
        }
        for identity, name in [
            ("table", "customers"),
            ("alternate-table-scope", "customers"),
            ("view", "view"),
            ("absent", "absent"),
            ("case", "Customers"),
        ]
    ]
    metadata.read.side_effect = lambda endpoint, **filters: (
        [{"id": SOURCE_ID, "name": "bnkfrtdldev"}]
        if endpoint == "datasources"
        else datasets
        if endpoint == "datasets"
        else rows
    )
    monkeypatch.setattr(soda_scan_service, "SodaMetadataClient", lambda *args: metadata)
    yield db, actor, soda, target, catalog, table, view, column, rows, metadata


def evaluation(identity, dataset="table", **changes):
    # Separate provider evaluation time from the time of the measured data.
    return {
        "id": identity,
        "name": "Customer quality",
        "datasets": [{"id": dataset}],
        "definition": "missing_count(id) = 0",
        "evaluationStatus": "pass",
        "lastCheckRunTime": "2026-11-21T12:00:00Z",
        "lastCheckResultValue": {
            "id": f"result-{identity}",
            "value": 0,
            "dataTimestamp": "2026-11-20T12:00:00Z",
            "diagnostics": {
                "missing": {"failedRowsCount": 0, "failedRows": [{"id": "private"}]}
            },
        },
        **changes,
    }


def run_quality(fixture):
    db, actor, soda, *_ = fixture
    queued = operations_service.request_manual_sync(soda.id, db, actor)
    result = run_source_system_sync(
        queued.id, session_factory=lambda: Session(db.get_bind())
    )
    db.expire_all()
    return result


def test_human_api_quality_scan_retains_administrator_admission(quality_scan):
    db, actor, soda, _, _, table, _, _, rows, _ = quality_scan
    rows.append(evaluation("human-api"))
    queued = operations_service.request_manual_sync(
        soda.id, db, actor, trigger_type="api"
    )
    result = run_source_system_sync(
        queued.id, session_factory=lambda: Session(db.get_bind())
    )
    db.expire_all()
    assert result.status == "succeeded"
    assert [check.asset_id for check in quality_checks(quality_scan)] == [table.id]


def test_soda_standard_links_existing_rules_once_and_preserves_history(quality_scan):
    # A shared Soda standard can provide evidence for several versioned Business Rules.
    db, actor, soda, _, _, table, _, _, rows, _ = quality_scan
    govern_quality_asset(quality_scan)
    assert table.data_domain_id is not None
    originals = [
        rules.create(
            db,
            actor,
            BusinessRuleCreate(
                rule_key=f"customer-{uuid4().hex}",
                name=f"Customer rule {number}",
                code="CUSTOMER-ID",
                rule_type="VALIDATION",
                data_domain_id=table.data_domain_id,
            ),
        )
        for number in range(2)
    ]
    rules.create_version(
        db, actor, originals[0].id, BusinessRuleVersionCreate(code="CUSTOMER-ID-NEW")
    )
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == soda.id
        )
    )
    assert connection is not None and connection.connection_options_json is not None
    connection.connection_options_json = {
        **connection.connection_options_json,
        "business_rule_mapping": {
            "attribute": "Standard",
            "standard_codes": {
                "ID-REQUIRED": [rule.rule_key for rule in originals] + ["missing"],
            },
        },
    }
    db.commit()
    rows.extend(
        [
            evaluation("linked", attributes={"Standard": "ID-REQUIRED"}),
            evaluation("unconfigured", attributes={"Standard": originals[0].rule_key}),
        ]
    )
    result = run_quality(quality_scan)
    assert result.status == "succeeded", (result.error_code, result.error_message)
    assert {"reason": "business_rule_unavailable", "count": 1} in (
        result.diagnostics_json or []
    )
    check_id = next(
        check.id
        for check in quality_checks(quality_scan)
        if check.external_check_id == "linked"
    )
    latest_versions = []
    for original, expected_version in zip(originals, [3, 2], strict=True):
        latest_id, version = rule_repository.latest(db, original.rule_key)
        latest_versions.append((latest_id, version))
        assert version == expected_version
        assert rule_repository.link_ids(db, latest_id)["data_quality_check_ids"] == [
            check_id
        ]
        assert rule_repository.link_ids(db, original.id)["data_quality_check_ids"] == []
        assert db.get_one(BusinessRule, latest_id).created_by_id == actor.id

    # Replaying an evaluation or importing a code that matches a rule key directly adds no links.
    replay = run_quality(quality_scan)
    assert replay.status == "succeeded"
    assert [
        rule_repository.latest(db, rule.rule_key) for rule in originals
    ] == latest_versions


def test_soda_import_preview_reports_saved_scope_without_writes(quality_scan):
    # Verify the HTTP contract, exact provider scope, skip reasons and redaction.
    db, actor, soda, target, catalog, table, view, _, rows, metadata = quality_scan
    rows.append(evaluation("existing"))
    assert run_quality(quality_scan).status == "succeeded"
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == soda.id
        )
    )
    assert connection is not None and connection.connection_options_json is not None
    connection.connection_options_json = {
        **connection.connection_options_json,
        "business_rule_mapping": {
            "attribute": "Standard",
            "standard_codes": {"DQ-01": ["missing-rule"]},
        },
    }
    db.add(
        Asset(
            asset_type_id=view.asset_type_id,
            source_system_id=target.id,
            name="Duplicate view",
            external_id=uuid4().hex,
            external_qualified_name=view.external_qualified_name,
        )
    )
    db.commit()
    rows[:] = [
        evaluation("existing", name="Known check", attributes={"Standard": "DQ-01"}),
        evaluation("new", name="New check"),
        evaluation("missing", name="Missing column", column="absent"),
        evaluation("ambiguous", dataset="view", name="Ambiguous view"),
    ]
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    path = f"/source-systems/{soda.id}/soda/datasources"
    metadata.reset_mock()
    with TestClient(app) as client:
        assert client.get(f"{path}/unmapped-source/import-preview").status_code == 409
        assert not metadata.read.called
        response = client.get(f"{path}/{SOURCE_ID}/import-preview")
        assert response.status_code == 200, response.text
        assert response.headers["cache-control"] == "no-store"
        payload = response.json()
        assert payload["catalog_asset_id"] == catalog.id
        checks = {row["name"]: row for row in payload["checks"]}
        assert checks["Known check"]["evaluation"] == "already_imported"
        assert checks["Known check"]["unavailable_rules"] == 1
        assert checks["New check"]["evaluation"] == "new"
        assert checks["Missing column"]["reason"] == "column_missing"
        assert checks["Ambiguous view"]["reason"] == "asset_match_ambiguous"
        assert (
            checks["Missing column"]["asset_path"]
            == f"{table.external_qualified_name}/absent"
        )
        assert "failedRows" not in response.text and "private" not in response.text
        assert "missing-rule" not in response.text
        metadata.read.assert_any_call("checks", datasource_id=SOURCE_ID)
        metadata.read.assert_any_call("datasets", datasource_name="bnkfrtdldev")
        assert (
            len(quality_checks(quality_scan)) == len(quality_results(quality_scan)) == 1
        )
        assert (
            len(
                db.scalars(
                    select(SourceSystemSyncRun.id).where(
                        SourceSystemSyncRun.source_system_id == soda.id
                    )
                ).all()
            )
            == 1
        )
        metadata.reset_mock()
        app.dependency_overrides[get_current_user] = lambda: User(
            role="user", is_disabled=False
        )
        assert client.get(f"{path}/{SOURCE_ID}/import-preview").status_code == 403
        assert not metadata.read.called


def test_soda_schedule_queues_quality_only_for_saved_eligible_catalogs(
    quality_scan, monkeypatch
):
    # Drive the real scheduler and worker against the same isolated saved connection.
    db, actor, soda, _, _, table, _, _, rows, metadata = quality_scan
    engine = db.get_bind()

    def session_factory() -> Session:
        return Session(engine)

    monkeypatch.setattr(scheduler, "SessionLocal", session_factory)
    timing = operations_service.set_schedule(
        soda.id,
        SourceSystemSyncScheduleCreate(is_enabled=True, interval_minutes=60),
        db,
        actor,
    )
    due = timing.next_run_at
    assert due is not None
    rows.append(evaluation("scheduled"))
    assert scheduler.schedule_due_syncs(now=due - timedelta(seconds=1)) == 0
    assert scheduler.schedule_due_syncs(now=due) == 1
    assert scheduler.schedule_due_syncs(now=due) == 0
    assert not metadata.read.called
    runs = select(SourceSystemSyncRun).where(
        SourceSystemSyncRun.source_system_id == soda.id
    )
    queued = db.scalars(runs).one()
    assert (queued.trigger_type, queued.job_kind, queued.status) == (
        "scheduled",
        "quality",
        "queued",
    )
    assert queued.requested_by_id is None and queued.scan_policy_id is None
    assert queued.mapping_snapshot is None
    result = run_source_system_sync(queued.id, session_factory=session_factory)
    assert result.status == "succeeded"
    assert [check.asset_id for check in quality_checks(quality_scan)] == [table.id]
    db.expire_all()
    assert soda.active_scan_policy_id is None

    # Losing a catalog mapping skips the next due import and advances the schedule.
    connection = db.scalars(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == soda.id
        )
    ).one()
    assert connection.connection_options_json is not None
    connection.connection_options_json = {
        **connection.connection_options_json,
        "catalog_asset_ids": {},
    }
    db.commit()
    metadata.reset_mock()
    assert scheduler.schedule_due_syncs(now=due + timedelta(hours=1)) == 0
    assert not metadata.read.called
    assert len(db.scalars(runs).all()) == 1
    schedule = db.scalars(
        select(SourceSystemSyncSchedule).where(
            SourceSystemSyncSchedule.source_system_id == soda.id
        )
    ).one()
    assert schedule.last_enqueued_at == due
    assert schedule.next_run_at == due + timedelta(hours=2)


def test_soda_reconciliation_requires_fresh_complete_inventory(quality_scan):
    # Verify read-only snapshots, current live inventory checks and history preservation.
    db, actor, soda, _, catalog, _, _, _, rows, metadata = quality_scan
    present = evaluation("present", name="Present")
    missing = evaluation("missing", name="Missing")
    rows[:] = [present, missing, evaluation("outside", name="Other datasource")]
    assert run_quality(quality_scan).status == "succeeded"
    checks = {check.external_check_id: check for check in quality_checks(quality_scan)}
    checks["outside"].scope_json = {
        "dataset_id": "table",
        "datasource_id": "different-source",
        "catalog_asset_id": catalog.id,
    }
    # Earlier imports can establish scope through retained result provenance.
    checks["missing"].scope_json = {"dataset_id": "table", "column": None}
    db.commit()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    path = f"/source-systems/{soda.id}/soda/datasources/{SOURCE_ID}/reconciliation"
    rows[:] = [present]
    metadata.reset_mock()
    with TestClient(app) as client:
        snapshot = client.post(f"{path}/preview", json={"snapshot_check_ids": []})
        assert snapshot.status_code == 200, snapshot.text
        assert snapshot.json()["complete_inventory"] is False
        assert snapshot.json()["confirmation"] is None
        assert {row["name"] for row in snapshot.json()["missing_checks"]} == {
            "Present",
            "Missing",
        }
        assert not metadata.read.called

        review = client.post(f"{path}/preview", json={})
        assert review.status_code == 200, review.text
        assert review.json()["complete_inventory"] is True
        assert [row["id"] for row in review.json()["missing_checks"]] == [
            checks["missing"].id
        ]
        assert checks["missing"].status == "active"
        confirmation = {"confirmation": review.json()["confirmation"]}
        rows.append(missing)
        assert client.post(f"{path}/retire", json=confirmation).status_code == 409
        rows.pop()
        read = metadata.read.side_effect

        def incomplete(endpoint, **filters):
            # A provider failure must prevent retirement even with a prior complete preview.
            if endpoint == "checks":
                raise ConnectorConnectionError()
            return read(endpoint, **filters)

        metadata.read.side_effect = incomplete
        assert client.post(f"{path}/retire", json=confirmation).status_code == 502
        assert checks["missing"].status == "active"
        metadata.read.side_effect = read
        # A check attached to a dataset outside the verified mapping blocks retirement.
        rows.append(evaluation("foreign", "unverified"))
        assert client.post(f"{path}/retire", json=confirmation).status_code == 409
        rows.pop()
        retired = client.post(f"{path}/retire", json=confirmation)
        assert retired.status_code == 200, retired.text
        assert retired.json() == {"retired_count": 1}
        db.expire_all()
        assert checks["missing"].status == "deprecated"
        assert checks["present"].status == checks["outside"].status == "active"
        assert len(quality_results(quality_scan)) == 3
        assert client.post(f"{path}/retire", json=confirmation).status_code == 409
        app.dependency_overrides[get_current_user] = lambda: User(
            role="guest", is_disabled=False
        )
        metadata.reset_mock()
        assert client.post(f"{path}/preview", json={}).status_code == 403
        assert client.post(f"{path}/retire", json=confirmation).status_code == 403
        assert not metadata.read.called


def test_quality_queue_preserves_submissions_and_fifo_without_scan_policies(
    quality_scan,
):
    from app.source_systems.sync_service import _claim

    db, actor, soda, *_ = quality_scan
    first = operations_service.request_manual_sync(soda.id, db, actor)
    joined = operations_service.request_manual_sync(soda.id, db, actor)
    assert joined.id == first.id
    assert joined.submission_outcome == "coalesced"
    assert joined.submission_id != first.submission_id
    run = db.get_one(SourceSystemSyncRun, first.id)
    assert run.scan_policy_id is None and run.mapping_snapshot is None
    assert soda.active_scan_policy_id is None
    submissions = list(
        db.scalars(
            select(SourceScanSubmission).where(SourceScanSubmission.run_id == first.id)
        )
    )
    assert len(submissions) == 2
    assert {item.requested_by_id for item in submissions} == {actor.id}
    # Started work cannot be joined or overtaken by a later quality request.
    run.status = "running"
    run.started_at = datetime(2026, 11, 21, 12)
    run.lease_token = "predecessor"
    db.commit()
    later = operations_service.request_manual_sync(soda.id, db, actor)
    assert later.id != first.id and later.status == "queued"
    with pytest.raises(HTTPException, match="earlier Source scan"):
        _claim(later.id, lambda: Session(db.get_bind()))
    db.expire_all()
    assert db.get_one(SourceSystemSyncRun, first.id).lease_token == "predecessor"


def test_quality_admission_rechecks_admin_even_with_source_operation_access(
    quality_scan, monkeypatch
):
    from app.source_systems import access
    from app.source_systems.sync_service import _claim

    db, actor, soda, *_ = quality_scan
    run = operations_service.request_manual_sync(soda.id, db, actor)
    actor.role = "guest"
    db.commit()
    # A retained Application Domain ownership grant cannot replace Soda administrator authority.
    monkeypatch.setattr(access, "can_operate_source_system", lambda *args: True)
    with pytest.raises(HTTPException, match="no longer has Source operation authority"):
        _claim(run.id, lambda: Session(db.get_bind()))
    db.expire_all()
    assert (
        db.get_one(SourceSystemSyncRun, run.id).error_code
        == "request_authority_revoked"
    )


def quality_checks(fixture):
    db, _, soda, *_ = fixture
    return db.scalars(
        select(DataQualityCheck).where(
            DataQualityCheck.external_instance == f"source-system:{soda.id}"
        )
    ).all()


def quality_results(fixture):
    db, _, soda, *_ = fixture
    return db.scalars(
        select(DataQualityResult)
        .join(DataQualityCheck)
        .where(DataQualityCheck.external_instance == f"source-system:{soda.id}")
    ).all()


def quality_executions(fixture):
    db, _, soda, *_ = fixture
    return db.scalars(
        select(DataQualityExecution).where(
            DataQualityExecution.external_instance == f"source-system:{soda.id}"
        )
    ).all()


def govern_quality_asset(quality_scan):
    # An accountable Data Domain makes this Asset eligible for automatic issue intake.
    db, actor, _, _, _, table, *_ = quality_scan
    domain = Domain(
        name=uuid4().hex, description="Customer quality", functional_owner_id=actor.id
    )
    db.add(domain)
    db.flush()
    table.data_domain_id = domain.id
    db.commit()


@pytest.mark.parametrize(
    "final_removal", ["break", "catalog", "datasource", "connection"]
)
def test_removing_mapping_purges_only_its_evidence_and_keeps_issues(
    quality_scan, monkeypatch, final_removal
):
    use_save = final_removal != "break"
    db, actor, soda, target, catalog, table, _, _, rows, metadata = quality_scan
    govern_quality_asset(quality_scan)
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == soda.id
        )
    )
    assert connection is not None
    connection.connection_options_json = {
        **selected_options(target, catalog),
        "datasource_ids": [SOURCE_ID, "another"],
        "catalog_asset_ids": {SOURCE_ID: catalog.id, "another": catalog.id},
    }
    db.commit()
    existing_reader = metadata.read.side_effect

    def read(endpoint, **filters):
        response = existing_reader(endpoint, **filters)
        if endpoint == "datasources":
            return [*response, {"id": "another", "name": "another"}]
        if endpoint == "datasets":
            return [
                *response,
                {
                    "id": "another-table",
                    "datasource": {"name": "another"},
                    "datasetQualifiedName": "another/bank/schema/customers",
                },
            ]
        return response

    metadata.read.side_effect = read
    rows[:] = [
        evaluation("kept", dataset="another-table"),
        evaluation("shared", dataset="another-table"),
    ]
    assert run_quality(quality_scan).status == "succeeded"
    rows[:] = [
        evaluation("removed", evaluationStatus="fail"),
        evaluation(
            "shared", lastCheckResultValue={"id": "result-shared-new", "value": 0}
        ),
        {**evaluation("no-result"), "lastCheckResultValue": None},
    ]
    run = run_quality(quality_scan)
    assert run.status == "succeeded"
    assert {check.external_check_id for check in quality_checks(quality_scan)} == {
        "removed",
        "kept",
        "shared",
        "no-result",
    }
    issue = db.scalars(
        select(DataIssue)
        .join(DataIssueSubject)
        .where(DataIssueSubject.asset_id == table.id)
    ).one()
    issue_id = issue.id
    occurrence = db.scalars(
        select(DataIssueQualityOccurrence).where(
            DataIssueQualityOccurrence.issue_id == issue_id
        )
    ).one()
    db.add(
        DataIssueEvidence(
            issue_id=issue_id,
            evidence_type="verification",
            explanation="Reviewed",
            result_id=occurrence.result_id,
            attachment_size_bytes=0,
        )
    )
    db.commit()
    metadata.read.reset_mock()
    monkeypatch.setattr(soda_service, "SodaMetadataClient", lambda *args: metadata)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    root = f"/source-systems/{soda.id}/soda/catalog-mapping"
    with TestClient(app) as client:
        before = client.get(root).json()
        body = {"revision": before["revision"], "catalog_asset_id": catalog.id}
        assert (
            client.post(
                f"{root}/{SOURCE_ID}/break",
                json={**body, "catalog_asset_id": catalog.id + 1},
            ).status_code
            == 409
        )
        db.rollback()
        assert len(quality_results(quality_scan)) == 4
        if use_save:
            draft = {
                **selected_options(target, catalog),
                "revision": before["revision"],
                "datasource_ids": ["another"],
            }
            assert client.post(f"{root}/test", json=draft).status_code == 200
            assert len(quality_results(quality_scan)) == 4
            invalid = client.put(root, json={**draft, "datasource_ids": ["missing"]})
            assert invalid.status_code == 422
            db.rollback()
            assert len(quality_results(quality_scan)) == 4
            response = client.put(root, json=draft)
        else:
            response = client.post(f"{root}/{SOURCE_ID}/break", json=body)
        assert response.status_code == 200, response.text
        assert response.json()["datasource_ids"] == ["another"]
        assert client.post(f"{root}/another/break", json=body).status_code == 409
        db.rollback()
    checks = {check.external_check_id: check for check in quality_checks(quality_scan)}
    assert set(checks) == {"kept", "shared"}
    assert checks["shared"].scope_json["datasource_id"] == "another"
    assert {
        result.external_result_id: result.record_status
        for result in quality_results(quality_scan)
    } == {
        "result-kept": "current",
        "result-shared": "current",
    }
    assert len(quality_executions(quality_scan)) == 2
    assert db.get(DataIssue, issue_id) is not None
    assert db.get(Asset, table.id) is not None
    evidence = db.scalars(
        select(DataIssueEvidence).where(DataIssueEvidence.issue_id == issue_id)
    ).all()
    assert any(item.explanation == "Reviewed" for item in evidence)
    assert all(item.result_id is None for item in evidence)
    assert (
        db.scalar(
            select(DataIssueQualityOccurrence.id).where(
                DataIssueQualityOccurrence.issue_id == issue_id
            )
        )
        is None
    )
    if use_save:
        metadata.read.reset_mock()
    else:
        metadata.read.assert_not_called()
    with TestClient(app) as client:
        revision = response.json()["revision"]
        if final_removal == "catalog":
            final = client.put(
                root,
                json={
                    "revision": revision,
                    "datasource_ids": ["another"],
                    "target_connections": [
                        {"source_system_id": target.id, "selected_catalog_ids": []}
                    ],
                    "selected_catalog_locators": {},
                },
            )
        elif final_removal == "datasource":
            final = client.put(
                root,
                json={
                    **selected_options(target, catalog),
                    "revision": revision,
                    "datasource_ids": [],
                },
            )
        elif final_removal == "connection":
            final = client.put(
                root,
                json={
                    "revision": revision,
                    "datasource_ids": [],
                    "target_connections": [],
                    "selected_catalog_locators": {},
                },
            )
        else:
            final = client.post(
                f"{root}/another/break", json={**body, "revision": revision}
            )
        assert final.status_code == 200, final.text
        if final_removal == "catalog":
            assert final.json()["datasource_ids"] == ["another"]
            assert final.json()["results"][0]["mapping_status"] == "not_mapped"
            assert final.json()["targets"][0]["catalogs"] == []
        elif final_removal == "datasource":
            assert final.json()["datasource_ids"] == []
            assert final.json()["targets"][0]["catalogs"][0]["id"] == catalog.id
        else:
            assert final.json()["datasource_ids"] == []
            assert final.json()["targets"] == []
    assert not quality_checks(quality_scan)
    assert not quality_results(quality_scan)
    assert not quality_executions(quality_scan)
    assert db.get(DataIssue, issue_id) is not None
    metadata.read.assert_not_called()


def test_soda_issues_suggest_domain_responsibility_without_assigning_owner(
    quality_scan,
):
    # Import real observations with and without an eligible Data Domain roster.
    db, actor, _, _, _, table, _, _, rows, _ = quality_scan
    govern_quality_asset(quality_scan)
    domain_id = table.data_domain_id
    assert domain_id is not None

    def open_issue(identity: str) -> DataIssue:
        # Each check opens its own recurring condition on the same governed Asset.
        rows[:] = [evaluation(identity, name=identity, evaluationStatus="fail")]
        assert run_quality(quality_scan).status == "succeeded"
        return db.scalars(
            select(DataIssue)
            .join(DataIssueSubject)
            .where(
                DataIssueSubject.asset_id == table.id,
                DataIssue.title.endswith(identity),
            )
        ).one()

    original = open_issue("without-candidate")
    assert original.data_domain_id == domain_id
    assert original.suggested_assignee_id is None and original.owner_id is None

    # An enabled Lead Data Steward wins over a Steward. Disabled users are excluded.
    people = []
    for disabled in (True, False, False):
        token = uuid4().hex
        person = User(
            username=token,
            email=f"{token}@example.test",
            password="unused",
            role="guest",
            is_disabled=disabled,
        )
        db.add(person)
        people.append(person)
    db.flush()
    disabled_lead, lead, steward = people
    db.add_all(
        [
            UserDomainResponsibility(
                user_id=disabled_lead.id, domain_id=domain_id, role="lead_data_steward"
            ),
            UserDomainResponsibility(
                user_id=lead.id, domain_id=domain_id, role="lead_data_steward"
            ),
            UserDomainResponsibility(
                user_id=steward.id, domain_id=domain_id, role="steward"
            ),
            UserDomainResponsibility(
                user_id=actor.id, domain_id=domain_id, role="data_domain_owner"
            ),
        ]
    )
    db.commit()
    issue = open_issue("with-lead")
    assert issue.data_domain_id == domain_id
    assert issue.suggested_assignee_id == lead.id and issue.owner_id is None
    detail = issues.read_issue(db, actor, issue.id)
    assert detail.suggested_assignee_id == lead.id and detail.owner is None

    # The planner can choose someone other than the suggested person.
    triaged = issues.start_triage(
        db, actor, issue.id, StartTriageCommand(expected_version=issue.row_version)
    )
    planned = issues.plan_issue(
        db,
        actor,
        issue.id,
        PlanCommand(
            expected_version=triaged.version,
            reason="Scope reviewed",
            owner_id=steward.id,
            acceptance_criteria="Confirm the corrected measurement.",
        ),
    )
    assert planned.owner is not None and planned.owner.id == steward.id
    assert planned.suggested_assignee_id == lead.id

    lead.is_disabled = True
    db.commit()
    fallback = open_issue("with-steward")
    assert fallback.suggested_assignee_id == steward.id and fallback.owner_id is None
    assert db.get_one(DataIssue, original.id).suggested_assignee_id is None


def test_soda_issue_prefills_known_dimension_and_preserves_review(quality_scan):
    # Drive intake through a real scan and review the suggested dimension through triage.
    db, actor, _, _, _, table, view, _, rows, _ = quality_scan
    govern_quality_asset(quality_scan)
    domain_id = table.data_domain_id
    assert domain_id is not None
    first_run = datetime.now(UTC).replace(microsecond=0) - timedelta(days=1)
    for identity, check_type in (
        ("missing", "missing_count"),
        ("duplicate", "duplicate_count"),
        ("fresh", "freshness"),
        ("ambiguous", "freshness/missing_count"),
        ("unknown", "custom_sql"),
        ("unspecified", None),
    ):
        rows.append(
            evaluation(
                identity,
                name=f"Completeness and freshness {identity}",
                checkType=check_type,
                evaluationStatus="fail",
                lastCheckRunTime=first_run.isoformat(),
            )
        )
    assert run_quality(quality_scan).status == "succeeded"
    created = {
        issue.title.rsplit(" ", 1)[-1]: issue
        for issue in db.scalars(
            select(DataIssue)
            .join(DataIssueSubject)
            .where(DataIssueSubject.asset_id == table.id)
        )
    }
    assert {key: issue.quality_dimension for key, issue in created.items()} == {
        "missing": "COMPLETENESS",
        "duplicate": "UNIQUENESS",
        "fresh": "TIMELINESS",
        "ambiguous": None,
        "unknown": None,
        "unspecified": None,
    }
    issue = created["missing"]
    reviewed = issues.complete_triage(
        db,
        actor,
        issue.id,
        CompleteTriageCommand(
            expected_version=issue.row_version,
            category="QUALITY",
            quality_dimension="VALIDITY",
            description="The input rejects valid identifiers.",
            observed_outcome="Valid identifiers are reported as missing.",
            expected_state="Valid identifiers are accepted.",
            business_impact="Customer records require manual review.",
            severity="medium",
            data_domain_id=domain_id,
            affected_data_domain_id=domain_id,
            affected_subject=SubjectWrite(
                subject_type="asset", subject_id=view.id, role="AFFECTED"
            ),
        ),
        [],
    )
    assert reviewed.quality_dimension == "VALIDITY"
    # A later failure adds evidence to the reviewed issue and keeps the triager's classification.
    rows[:] = [
        evaluation(
            "missing",
            checkType="missing_count",
            evaluationStatus="fail",
            lastCheckRunTime=(first_run + timedelta(hours=1)).isoformat(),
            lastCheckResultValue={"id": "result-missing-next", "value": 2},
        )
    ]
    assert run_quality(quality_scan).status == "succeeded"
    assert db.get_one(DataIssue, reviewed.id).quality_dimension == "VALIDITY"


def test_soda_issue_distinguishes_evaluation_error_and_preserves_severity(quality_scan):
    # Configure two existing checks, then import a runtime error and a failed evaluation.
    db, _, _, _, _, table, _, _, rows, _ = quality_scan
    govern_quality_asset(quality_scan)
    rows.extend([evaluation("customer-id"), evaluation("customer-email")])
    assert run_quality(quality_scan).status == "succeeded"
    checks = {check.external_check_id: check for check in quality_checks(quality_scan)}
    checks["customer-id"].severity = "low"
    checks["customer-email"].severity = "critical"
    db.commit()
    rows[:] = [
        evaluation(
            "customer-id",
            name="Customer ID",
            evaluationStatus="error",
            lastCheckResultValue={"id": "id-error"},
        ),
        evaluation(
            "customer-email",
            name="Customer email",
            evaluationStatus="fail",
            lastCheckResultValue={"id": "email-fail", "value": 3},
        ),
    ]
    assert run_quality(quality_scan).status == "succeeded"
    issues_by_title = {
        issue.title: issue
        for issue in db.scalars(
            select(DataIssue)
            .join(DataIssueSubject)
            .where(DataIssueSubject.asset_id == table.id)
        )
    }
    error = issues_by_title["Data Quality evaluation error: Customer ID"]
    failed = issues_by_title["Data Quality failure: Customer email"]
    assert (
        error.observed_outcome == "The Data Quality check could not evaluate the data."
    )
    assert (error.severity, error.priority) == ("low", "low")
    assert (
        failed.observed_outcome
        == "The Data Quality check evaluated the data and reported a failure."
    )
    assert (failed.severity, failed.priority) == ("critical", "critical")
    for issue, outcome in ((error, "error"), (failed, "fail")):
        report = db.scalars(
            select(DataIssueEvent).where(
                DataIssueEvent.issue_id == issue.id,
                DataIssueEvent.event_type == "AUTOMATED_REPORT",
            )
        ).one()
        assert isinstance(report.new_value, dict)
        assert report.new_value["outcome"] == outcome
        assert report.new_value["result_id"] == issue.evidence[0].result_id


def test_soda_scan_records_issue_recurrence(quality_scan):
    # Drive the durable queue through repeated failure, replay, verification and recurrence.
    db, actor, _, _, _, table, _, _, rows, _ = quality_scan
    asset_issues = (
        select(DataIssue)
        .join(DataIssueSubject)
        .where(DataIssueSubject.asset_id == table.id)
    )
    govern_quality_asset(quality_scan)
    app = FastAPI()
    app.include_router(issue_router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    client = TestClient(app)
    first_run = datetime.now(UTC).replace(microsecond=0) - timedelta(days=3)

    def scan(
        result_id, outcome, observed_at, value, dataset="table", check="soda-check"
    ):
        # Keep the provider check identity stable while independently varying the result and scope.
        rows[:] = [
            evaluation(
                check,
                dataset,
                evaluationStatus=outcome,
                lastCheckRunTime=observed_at.isoformat(),
                lastCheckResultValue={"id": result_id, "value": value},
            )
        ]
        result = run_quality(quality_scan)
        assert result.status == "succeeded", result.error_code
        assert result.quality_metrics_json is not None
        return result.quality_metrics_json

    def occurrences(issue_id):
        # Assess the stored occurrences rather than relying on scan summary counters.
        return db.scalars(
            select(DataIssueQualityOccurrence)
            .where(DataIssueQualityOccurrence.issue_id == issue_id)
            .order_by(DataIssueQualityOccurrence.id)
        ).all()

    assert scan("monday", "fail", first_run, 100)["results_created"] == 1
    original = db.scalars(asset_issues).one()
    original_id, reference = original.id, original.reference
    assert original.subjects[0].asset_id == table.id
    assert original.subjects[0].role == "PRIMARY"
    assert original.evidence[0].result_id == occurrences(original_id)[0].result_id

    second_run = first_run + timedelta(days=1)
    assert scan("tuesday", "fail", second_run, 100)["results_created"] == 1
    assert scan("tuesday", "fail", second_run, 100)["results_duplicate"] == 1
    assert len(quality_results(quality_scan)) == 2
    assert len(occurrences(original_id)) == 2
    assert db.scalars(asset_issues).one().id == original_id
    assert client.get(f"/data-issues/{original_id}").json()["quality_last_seen_at"] == (
        second_run.isoformat().replace("+00:00", "Z")
    )

    scan("wednesday", "pass", second_run + timedelta(days=1), 0)
    db.refresh(original)
    assert original.status == "NEW"
    evidence = db.scalars(
        select(DataIssueEvidence).where(
            DataIssueEvidence.issue_id == original_id,
            DataIssueEvidence.evidence_type == "VERIFICATION",
        )
    ).one()
    assert evidence.result_id == occurrences(original_id)[-1].result_id
    assert client.get(f"/data-issues/{original_id}").json()["quality_last_seen_at"] == (
        second_run.isoformat().replace("+00:00", "Z")
    )

    # Set up a reviewed issue and use the normal verification workflow to close it.
    original.status = "VERIFICATION"
    db.commit()
    closed = issues.complete_verification(
        db,
        actor,
        original_id,
        CompleteVerificationCommand(
            expected_version=original.row_version,
            verification_result="PASSED",
            verification_method="DATA_QUALITY_CHECK",
            verification_notes="Reviewed Soda's passing result.",
            resolution_summary="Corrected customer identifiers.",
        ),
        [],
    )
    assert closed.closed_at is not None
    scan("late-delivery", "fail", second_run - timedelta(hours=1), 110)
    assert db.scalars(asset_issues).one().id == original_id
    assert len(occurrences(original_id)) == 3

    after_close = closed.closed_at + timedelta(seconds=1)
    scan("recurrence", "fail", after_close, 120)
    recurrence_id = db.scalars(asset_issues.where(DataIssue.id != original_id)).one().id
    detail = client.get(f"/data-issues/{recurrence_id}")
    assert detail.status_code == 200
    assert detail.json()["recurred_from_issue"] == {
        "id": original_id,
        "name": reference,
    }
    assert detail.json()["quality_last_seen_at"] == after_close.isoformat().replace(
        "+00:00", "Z"
    )
    assert len(occurrences(recurrence_id)) == 1
    assert db.get_one(DataIssue, original_id).closure_outcome == "REMEDIATED"

    # The same mapped check on the same Asset can have separate provider dataset scopes.
    scan("alternate-scope", "fail", after_close, 130, dataset="alternate-table-scope")
    assert len(quality_checks(quality_scan)) == 1
    assert (
        len(
            db.scalars(
                select(DataIssueQualityCondition).where(
                    DataIssueQualityCondition.asset_id == table.id
                )
            ).all()
        )
        == 2
    )
    assert len(db.scalars(asset_issues).all()) == 3


def test_soda_scan_rolls_back_issue_and_result_for_retry(quality_scan, monkeypatch):
    # Existing retained results are left alone and a failed issue write is retryable.
    db, _, _, _, _, table, _, _, rows, _ = quality_scan
    asset_issues = (
        select(DataIssue)
        .join(DataIssueSubject)
        .where(DataIssueSubject.asset_id == table.id)
    )
    govern_quality_asset(quality_scan)
    rows.append(evaluation("historical", evaluationStatus="fail"))
    process_result = quality.process_quality_result
    with monkeypatch.context() as patch:
        patch.setattr(quality, "process_quality_result", lambda *args, **kwargs: None)
        assert run_quality(quality_scan).status == "succeeded"
    replay = run_quality(quality_scan)
    assert replay.quality_metrics_json is not None
    assert replay.quality_metrics_json["results_duplicate"] == 1
    assert db.scalars(asset_issues).first() is None

    def fail_after_issue(*args, **kwargs):
        # Exercise rollback after both the result and the issue have been written.
        assert process_result(*args, **kwargs) is not None
        raise RuntimeError("Issue intake interrupted")

    rows[0]["lastCheckResultValue"]["id"] = "new-failure"
    with monkeypatch.context() as patch:
        patch.setattr(quality, "process_quality_result", fail_after_issue)
        failed = run_quality(quality_scan)
        assert failed.status == "failed"
        # The total survives a failed write, but its rolled-back observation cannot advance the bar.
        progress = db.get_one(SourceSystemSyncRun, failed.id).progress_json
        assert progress and progress["work"] == {
            "unit": "observations",
            "total": 1,
            "completed": 0,
        }
    assert len(quality_results(quality_scan)) == 1
    assert db.scalars(asset_issues).first() is None
    assert (
        db.scalars(
            select(DataIssueQualityCondition).where(
                DataIssueQualityCondition.asset_id == table.id
            )
        ).first()
        is None
    )
    assert run_quality(quality_scan).status == "succeeded"
    assert len(quality_results(quality_scan)) == 2
    assert db.scalars(asset_issues).one().origin == "DQ_MONITORING"


def test_quality_scan_exact_scopes_replay_and_provenance(quality_scan, caplog):
    db, _, _, _, _, table, view, column, rows, _ = quality_scan
    original_assets = list(db.scalars(select(Asset.id).order_by(Asset.id)))
    rows.extend(
        [
            evaluation("table"),
            evaluation("view", "view"),
            evaluation("column", column="id"),
            evaluation("missing-column", column="unknown"),
            evaluation("missing-table", "absent"),
            evaluation("wrong-case", "case"),
            evaluation("cross-dataset", datasets=[{"id": "table"}, {"id": "view"}]),
            {
                "datasets": [{"id": "unmapped-dataset"}],
                "lastCheckResultValue": {"value": "invalid"},
            },
        ]
    )
    with caplog.at_level(logging.WARNING, logger="app.source_systems.scan_logging"):
        result = run_quality(quality_scan)
    assert result.status == "succeeded" and result.job_kind == "quality", (
        result.error_code,
        [getattr(record, "scan_trace", None) for record in caplog.records],
    )
    assert result.quality_metrics_json is not None
    assert result.quality_metrics_json["checks_created"] == 3
    assert result.quality_metrics_json["results_created"] == 3
    assert result.quality_metrics_json["mapping_failures"] == 4
    warnings = [
        record
        for record in caplog.records
        if record.msg == "scan.quality_mapping_unresolved"
    ]
    missing_column = next(
        record
        for record in warnings
        if record.scan_fields["external_check_id"] == "missing-column"
    )
    assert missing_column.levelno == logging.WARNING
    assert missing_column.scan_fields["source_system_id"] == result.source_system_id
    assert (
        missing_column.scan_fields["target_source_system_id"] == table.source_system_id
    )
    assert missing_column.scan_fields["catalog_name"] == "bank"
    assert missing_column.scan_fields["database_name"] == "schema"
    assert missing_column.scan_fields["table_name"] == "customers"
    assert missing_column.scan_fields["column_name"] == "unknown"
    assert missing_column.scan_fields["table_match_count"] == 1
    assert missing_column.scan_fields["subject_match_count"] == 0
    assert missing_column.scan_fields["expected_qualified_name"] == (
        table.external_qualified_name + "/unknown"
    )
    assert "private" not in str([record.scan_fields for record in warnings])
    assert {check.asset_id for check in quality_checks(quality_scan)} == {
        table.id,
        view.id,
        column.id,
    }
    stored = quality_results(quality_scan)
    assert len(stored) == 3
    assert all(row.executed_at == datetime(2026, 11, 21, 12) for row in stored)
    assert all(row.data_timestamp == datetime(2026, 11, 20, 12) for row in stored)
    assert all(row.ingestion_run_id == result.id for row in stored)
    assert all("private" not in str(row.provider_metadata_json) for row in stored)
    assert {
        execution.execution_kind for execution in quality_executions(quality_scan)
    } == {"observation"}
    assert list(db.scalars(select(Asset.id).order_by(Asset.id))) == original_assets
    assert db.get(SourceSystem, result.source_system_id).active_scan_policy_id is None
    repeated = run_quality(quality_scan)
    assert repeated.quality_metrics_json is not None
    assert repeated.quality_metrics_json["results_created"] == 0
    assert repeated.quality_metrics_json["results_duplicate"] == 3
    assert len(quality_results(quality_scan)) == 3
    # A changing snapshot imports only its new observation, preserving older evidence.
    rows[0]["lastCheckResultValue"]["id"] = "new-table-result"
    rows[0]["evaluationStatus"] = "fail"
    rows[0]["lastCheckRunTime"] = "2026-11-21T13:00:00Z"
    changed = run_quality(quality_scan)
    assert changed.quality_metrics_json is not None
    assert changed.quality_metrics_json["results_created"] == 1
    assert changed.quality_metrics_json["results_duplicate"] == 2
    current = [
        row
        for row in quality_results(quality_scan)
        if row.check.asset_id == table.id and row.record_status == "current"
    ]
    assert len(current) == 1 and current[0].outcome == "fail"
    assert next(
        row for row in quality_results(quality_scan) if row.id == stored[0].id
    ).executed_at == datetime(2026, 11, 21, 12)


def test_quality_scan_warns_on_unmapped_selected_catalogs_not_unselected_sources(
    quality_scan, caplog
):
    *_, rows, metadata = quality_scan
    sources = metadata.read("datasources")
    sources.extend(
        [
            {"id": "unmapped-source", "name": "unmapped"},
            {"id": "unselected-source", "name": "unselected"},
        ]
    )
    original = metadata.read.side_effect
    metadata.read.side_effect = lambda endpoint: (
        sources if endpoint == "datasources" else original(endpoint)
    )
    datasets = metadata.read("datasets")
    datasets.extend(
        [
            {
                "id": "wrong-catalog",
                "datasource": {"name": "bnkfrtdldev"},
                "datasetQualifiedName": "bnkfrtdldev/other/schema/customers",
            },
            {
                "id": "no-catalog",
                "datasource": {"name": "unmapped"},
                "datasetQualifiedName": "unmapped/bank/schema/customers",
            },
            {
                "id": "outside-selection",
                "datasource": {"name": "unselected"},
                "datasetQualifiedName": "unselected/bank/schema/customers",
            },
        ]
    )
    rows.extend(
        [
            evaluation("wrong-catalog-check", "wrong-catalog"),
            evaluation("unmapped-check", "no-catalog"),
            evaluation("unselected-check", "outside-selection"),
        ]
    )
    with caplog.at_level(logging.WARNING, logger="app.source_systems.scan_logging"):
        result = run_quality(quality_scan)
    assert result.status == "succeeded"
    warnings = [
        record.scan_fields
        for record in caplog.records
        if record.msg == "scan.quality_mapping_unresolved"
    ]
    assert {
        warning["external_check_id"]: warning["reason_code"] for warning in warnings
    } == {
        "wrong-catalog-check": "catalog_identity_mismatch",
        "unmapped-check": "catalog_not_mapped",
    }
    assert all(warning["database_name"] == "schema" for warning in warnings)
    assert all(warning["table_name"] == "customers" for warning in warnings)
    assert not quality_checks(quality_scan)
    assert not quality_results(quality_scan)


def test_quality_scan_warns_when_a_matched_asset_becomes_ineligible(
    quality_scan, monkeypatch, caplog
):
    db, _, _, _, _, table, *_, rows, _ = quality_scan
    rows.append(evaluation("changed-asset"))
    collect = soda_scan_service._collect

    def make_asset_ineligible(client, configuration, catalogs, db_factory):
        outcome = collect(client, configuration, catalogs, db_factory)
        db.execute(
            update(Asset).where(Asset.id == table.id).values(scan_eligible=False)
        )
        db.commit()
        return outcome

    monkeypatch.setattr(soda_scan_service, "_collect", make_asset_ineligible)
    with caplog.at_level(logging.WARNING, logger="app.source_systems.scan_logging"):
        result = run_quality(quality_scan)
    assert result.status == "succeeded"
    warning = next(
        record.scan_fields
        for record in caplog.records
        if record.msg == "scan.quality_mapping_unresolved"
    )
    assert warning["reason_code"] == "asset_became_unavailable"
    assert warning["catalog_name"] == "bank"
    assert warning["database_name"] == "schema"
    assert warning["table_name"] == "customers"
    assert not quality_checks(quality_scan)
    assert not quality_results(quality_scan)


def test_quality_scan_result_identity_is_scoped_to_the_matched_check(quality_scan):
    _, _, _, _, _, table, _, column, rows, _ = quality_scan
    rows.append(evaluation("check"))
    assert run_quality(quality_scan).status == "succeeded"
    rows[0]["column"] = "id"
    assert run_quality(quality_scan).status == "succeeded"
    stored = quality_results(quality_scan)
    assert len(stored) == 2
    assert {row.check.asset_id for row in stored} == {table.id, column.id}
    assert len({row.execution_id for row in stored}) == 2
    assert {row.external_result_id for row in stored} == {"result-check"}


def test_quality_scan_new_mapping_imports_unchanged_evaluation(quality_scan):
    db, _, _, target, _, _, _, _, rows, _ = quality_scan
    rows.append(evaluation("new-table", "absent"))
    first = run_quality(quality_scan)
    assert first.quality_metrics_json is not None
    assert first.quality_metrics_json["results_created"] == 0
    assert not quality_checks(quality_scan)
    kind = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
    db.add(
        Asset(
            asset_type_id=kind,
            source_system_id=target.id,
            name="New table",
            external_qualified_name=f"unity_catalog://{target.code}/bank/schema/absent",
        )
    )
    db.commit()
    second = run_quality(quality_scan)
    assert second.quality_metrics_json is not None
    assert second.quality_metrics_json["results_created"] == 1


@pytest.mark.parametrize("missing", ["lastCheckRunTime", "result_id", "unknown_status"])
def test_quality_scan_never_fabricates_evaluations(quality_scan, missing):
    _, *_, rows, _ = quality_scan
    row = evaluation("check")
    if missing == "result_id":
        row["lastCheckResultValue"].pop("id")
    elif missing == "unknown_status":
        row["evaluationStatus"] = "notEvaluated"
    else:
        row.pop(missing)
    rows.append(row)
    result = run_quality(quality_scan)
    assert result.status == "succeeded"
    assert len(quality_checks(quality_scan)) == 1
    assert not quality_results(quality_scan)
    assert not quality_executions(quality_scan)


def test_quality_scan_connection_test_bookkeeping_does_not_invalidate_scan(
    quality_scan,
):
    db, _, source, *_, rows, metadata = quality_scan
    rows.append(evaluation("check"))
    original = metadata.read.side_effect

    def record_test(endpoint):
        if endpoint == "checks":
            db.execute(
                update(SourceSystemConnection)
                .where(SourceSystemConnection.source_system_id == source.id)
                .values(
                    last_connection_test_at=datetime(2026, 11, 21, 13),
                    last_connection_test_status="success",
                    last_connection_test_message="Connection verified",
                )
            )
            db.commit()
        return original(endpoint)

    metadata.read.side_effect = record_test
    result = run_quality(quality_scan)
    assert result.status == "succeeded"
    assert len(quality_results(quality_scan)) == 1


def test_quality_scan_rechecks_source_activity_before_writing(quality_scan):
    db, _, source, *_, rows, metadata = quality_scan
    rows.append(evaluation("check"))
    original = metadata.read.side_effect

    def deactivate_source(endpoint):
        if endpoint == "checks":
            db.execute(
                update(SourceSystem)
                .where(SourceSystem.id == source.id)
                .values(is_active=False)
            )
            db.commit()
        return original(endpoint)

    metadata.read.side_effect = deactivate_source
    result = run_quality(quality_scan)
    assert result.status == "failed"
    assert result.error_code == "soda_configuration_changed"
    assert not quality_checks(quality_scan)
    assert not quality_results(quality_scan)


def test_quality_scan_provider_failure_writes_no_evidence(quality_scan):
    _, *_, rows, metadata = quality_scan
    rows.append(evaluation("check"))
    original = metadata.read.side_effect
    metadata.read.side_effect = lambda endpoint: (
        original(endpoint)
        if endpoint != "checks"
        else (_ for _ in ()).throw(ConnectorConnectionError())
    )
    result = run_quality(quality_scan)
    assert result.status == "failed"
    assert result.error_code == "ConnectorConnectionError"
    assert not quality_checks(quality_scan)
    assert not quality_results(quality_scan)


def test_quality_scan_rejects_unmapped_catalogs_and_non_admins(quality_scan):
    db, actor, soda, _, catalog, *_, metadata = quality_scan
    catalog.scan_eligible = False
    db.commit()
    with pytest.raises(HTTPException) as caught:
        operations_service.request_manual_sync(soda.id, db, actor)
    assert caught.value.status_code == 409
    db.rollback()
    actor.role = "guest"
    db.commit()
    with pytest.raises(HTTPException) as caught:
        operations_service.request_manual_sync(soda.id, db, actor)
    assert caught.value.status_code == 403
    metadata.read.assert_not_called()


@pytest.fixture
def application_quality(quality_scan):
    # Real application credentials exercise the same bearer/domain boundary as publishing.
    db, actor, _, target, catalog, *_ = quality_scan
    domain = Domain(
        name=uuid4().hex, description="Quality domain", functional_owner_id=actor.id
    )
    foreign = Domain(
        name=uuid4().hex, description="Other domain", functional_owner_id=actor.id
    )
    db.add_all([domain, foreign])
    db.flush()
    target.data_domain_id = domain.id
    for asset in quality_scan[4:8]:
        asset.data_domain_id = domain.id
    kind = db.scalar(select(AssetType.id).where(AssetType.code == "catalog"))
    db.add_all(
        [
            Asset(
                asset_type_id=kind,
                source_system_id=target.id,
                name="Excluded",
                external_qualified_name=f"unity_catalog://{target.code}/excluded_demo",
            ),
            Asset(
                asset_type_id=kind,
                source_system_id=target.id,
                name="Private",
                data_domain_id=foreign.id,
                external_qualified_name=f"unity_catalog://{target.code}/private",
            ),
        ]
    )
    db.commit()
    registration = application_service.create_application(
        db,
        actor,
        ExternalApplicationConfiguration(
            name=uuid4().hex,
            description="Quality pipeline",
            domain_id=domain.id,
            scan_permissions=[
                "data_quality_mapping_read",
                "data_quality_scan_submit",
                "data_quality_scan_job_read",
            ],
        ),
    )
    credential, secret = application_service.issue_token(
        db, actor, registration.id, ExternalApplicationTokenCreate(expires_at=None)
    )
    principal = application_service.authenticate_application(db, f"Bearer {secret}")
    api = FastAPI()
    api.include_router(application_quality_router)
    api.dependency_overrides[get_db] = lambda: db
    with TestClient(api) as client:
        yield (
            quality_scan,
            registration,
            credential,
            principal,
            client,
            {"Authorization": f"Bearer {secret}"},
            foreign,
        )


def test_application_quality_mapping_read_is_local_and_domain_filtered(
    application_quality,
):
    fixture, _, _, _, client, headers, _ = application_quality
    *_, metadata = fixture
    response = client.get("/application/data-quality/mappings", headers=headers)
    assert response.status_code == 200
    assert {row["catalog_name"]: row["label"] for row in response.json()["items"]} == {
        "bank": "Included in scans",
        "excluded_demo": "Excluded from scans",
    }
    assert response.json()["total"] == 2
    assert (
        client.get(
            "/application/data-quality/mappings?offset=1&limit=1", headers=headers
        ).json()["total"]
        == 2
    )
    assert client.get("/application/data-quality/mappings").status_code == 401
    assert (
        client.get(
            "/application/data-quality/mappings",
            headers={"Authorization": "Bearer invalid"},
        ).status_code
        == 401
    )
    metadata.read.assert_not_called()


def test_application_quality_queue_retains_scope_and_separates_credentials(
    application_quality,
):
    fixture, registration, _, principal, _, _, _ = application_quality
    db, actor, soda, target, catalog, *_ = fixture
    request = QualityScanSubmit(catalog_name="bank")
    first = quality_service.submit(db, principal, request)
    joined = quality_service.submit(db, principal, request)
    assert joined.id == first.id
    credential, secret = application_service.issue_token(
        db, actor, registration.id, ExternalApplicationTokenCreate(expires_at=None)
    )
    other = application_service.authenticate_application(db, f"Bearer {secret}")
    separate = quality_service.submit(db, other, request)
    assert separate.id != first.id
    run = db.get_one(SourceSystemSyncRun, first.id)
    assert run.scope_json is not None
    assert {
        key: run.scope_json[key]
        for key in (
            "kind",
            "application_id",
            "credential_id",
            "domain_id",
            "catalog_asset_id",
            "source_system_id",
            "target_source_system_id",
            "datasource_id",
        )
    } == {
        "kind": "application_quality",
        "application_id": principal.application_id,
        "credential_id": principal.credential_id,
        "domain_id": principal.domain_id,
        "catalog_asset_id": catalog.id,
        "source_system_id": soda.id,
        "target_source_system_id": target.id,
        "datasource_id": SOURCE_ID,
    }
    assert len(str(run.scope_json["scope_revision"])) == 64
    # Same-credential submissions retain separate receipts; another credential owns a separate execution.
    receipts = list(
        db.scalars(
            select(SourceScanSubmission).where(
                SourceScanSubmission.source_system_id == soda.id
            )
        )
    )
    assert len(receipts) == 3
    assert {row.credential_id for row in receipts if row.run_id == first.id} == {
        principal.credential_id
    }
    assert {row.credential_id for row in receipts if row.run_id == separate.id} == {
        credential.id
    }


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({"catalog_name": "private"}, 404),
        ({"catalog_name": "BANK"}, 404),
        ({"catalog_name": "excluded_demo"}, 409),
        ({"catalog_name": "bank", "datasource_id": "other"}, 422),
        ({"catalog_name": "bank", "application_id": 123}, 422),
    ],
)
def test_application_quality_rejects_unknown_unmapped_and_body_authority(
    application_quality, body, status
):
    fixture, _, _, _, client, headers, _ = application_quality
    db, _, soda, *_ = fixture
    assert (
        client.post(
            "/application/data-quality/scan-jobs", json=body, headers=headers
        ).status_code
        == status
    )
    assert not db.scalars(
        select(SourceSystemSyncRun).where(
            SourceSystemSyncRun.source_system_id == soda.id
        )
    ).all()


def test_application_quality_permissions_are_independent(application_quality):
    fixture, registration, _, _, client, headers, _ = application_quality
    db, *_ = fixture
    registration.permissions = sorted(
        application_service.PUBLICATION_PERMISSIONS
        | {"catalog_scan_scope_read", "catalog_scan_submit"}
    )
    db.commit()
    assert (
        client.get("/application/data-quality/mappings", headers=headers).status_code
        == 403
    )
    assert (
        client.post(
            "/application/data-quality/scan-jobs",
            json={"catalog_name": "bank"},
            headers=headers,
        ).status_code
        == 403
    )


def test_application_quality_scans_only_one_uuid_and_retains_shared_metrics(
    application_quality,
):
    fixture, domain, _, _, client, headers, _ = application_quality
    db, actor, soda, target, catalog, table, _, _, rows, metadata = fixture
    # An application can import the evaluation even when its standard maps to an existing rule.
    rule = rules.create(
        db,
        actor,
        BusinessRuleCreate(
            rule_key=f"application-rule-{uuid4().hex}",
            name="Application quality rule",
            code="DQ-01",
            rule_type="VALIDATION",
            data_domain_id=domain.id,
        ),
    )
    kinds = dict(db.execute(select(AssetType.code, AssetType.id)).all())
    other_catalog = Asset(
        asset_type_id=kinds["catalog"],
        source_system_id=target.id,
        name="Other",
        external_qualified_name=f"unity_catalog://{target.code}/other",
    )
    other_table = Asset(
        asset_type_id=kinds["table"],
        source_system_id=target.id,
        name="Other table",
        external_qualified_name=f"unity_catalog://{target.code}/other/schema/customers",
    )
    db.add_all([other_catalog, other_table])
    db.flush()
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == soda.id
        )
    )
    connection.connection_options_json = {
        **selected_options(target, catalog, other_catalog),
        "datasource_ids": [SOURCE_ID, "second-uuid"],
        "catalog_asset_ids": {SOURCE_ID: catalog.id, "second-uuid": other_catalog.id},
        "business_rule_mapping": {
            "attribute": "Standard",
            "standard_codes": {"DQ-01": [rule.rule_key]},
        },
    }
    db.commit()
    original = metadata.read.side_effect

    def read(endpoint, **filters):
        values = original(endpoint)
        if endpoint == "datasources":
            return values + [{"id": "second-uuid", "name": "other-source"}]
        if endpoint == "datasets":
            return values + [
                {
                    "id": "other-dataset",
                    "datasource": {"name": "other-source"},
                    "datasetQualifiedName": "other-source/other/schema/customers",
                }
            ]
        return values

    metadata.read.side_effect = read
    rows.extend(
        [
            evaluation("owned", attributes={"Standard": "DQ-01"}),
            evaluation("other-check", "other-dataset"),
        ]
    )
    response = client.post(
        "/application/data-quality/scan-jobs",
        json={"catalog_name": "bank"},
        headers=headers,
    )
    assert response.status_code == 202
    job = response.json()
    assert job["datasource_id"] == SOURCE_ID
    joined = client.post(
        "/application/data-quality/scan-jobs",
        json={"catalog_name": "bank"},
        headers=headers,
    )
    assert joined.status_code == 202
    assert joined.json()["id"] == job["id"]
    result = run_source_system_sync(
        job["id"], session_factory=lambda: Session(db.get_bind())
    )
    assert result.status == "succeeded"
    assert rule_repository.latest(db, rule.rule_key) == (rule.id, 1)
    assert rule_repository.link_ids(db, rule.id)["data_quality_check_ids"] == []
    assert result.quality_metrics_json is not None
    assert result.quality_metrics_json["results_created"] == 1
    assert [check.asset_id for check in quality_checks(fixture)] == [table.id]
    metadata.read.assert_any_call("checks", datasource_id=SOURCE_ID)
    metadata.read.assert_any_call("datasets", datasource_name="bnkfrtdldev")
    status = client.get(job["status_url"], headers=headers)
    assert status.status_code == 200
    assert status.json()["metrics"]["results_created"] == 1
    assert (
        not {"scope_json", "diagnostics_json", "worker_id", "lease_owner"}
        & status.json().keys()
    )
    assert target.data_domain_id is not None
    second = application_service.create_application(
        db,
        fixture[1],
        ExternalApplicationConfiguration(
            name=uuid4().hex,
            description="Other pipeline",
            domain_id=target.data_domain_id,
            scan_permissions=["data_quality_scan_job_read"],
        ),
    )
    _, other_secret = application_service.issue_token(
        db, fixture[1], second.id, ExternalApplicationTokenCreate(expires_at=None)
    )
    assert (
        client.get(
            job["status_url"], headers={"Authorization": f"Bearer {other_secret}"}
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    "change", ["revoke", "domain", "permissions", "mapping", "missing_scope"]
)
def test_application_quality_rechecks_authority_before_provider_reads(
    application_quality, change
):
    fixture, registration, credential, principal, _, _, foreign = application_quality
    db, _, soda, *_ = fixture
    job = quality_service.submit(db, principal, QualityScanSubmit(catalog_name="bank"))
    if change == "revoke":
        credential.revoked_at = datetime.now()
    elif change == "domain":
        registration.domain_id = foreign.id
    elif change == "permissions":
        registration.permissions = []
    elif change == "missing_scope":
        run = db.get_one(SourceSystemSyncRun, job.id)
        run.scope_json = None
    else:
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == soda.id
            )
        )
        connection.connection_options_json = {
            **selected_options(fixture[3], fixture[4]),
            "datasource_ids": [SOURCE_ID],
            "catalog_asset_ids": {},
        }
    db.commit()
    result = run_source_system_sync(
        job.id, session_factory=lambda: Session(db.get_bind())
    )
    assert result.status == "failed"
    assert result.error_code == "application_quality_authorization_changed"
    fixture[-1].read.assert_not_called()
    assert not quality_results(fixture)


def test_application_quality_rechecks_asset_domain_before_commit(
    application_quality, monkeypatch
):
    fixture, _, _, principal, _, _, foreign = application_quality
    db, _, _, _, _, table, *_, rows, _ = fixture
    rows.append(evaluation("moved"))
    collect = soda_scan_service._collect

    def transfer(*args, **kwargs):
        outcome = collect(*args, **kwargs)
        db.execute(
            update(Asset).where(Asset.id == table.id).values(data_domain_id=foreign.id)
        )
        db.commit()
        return outcome

    monkeypatch.setattr(soda_scan_service, "_collect", transfer)
    job = quality_service.submit(db, principal, QualityScanSubmit(catalog_name="bank"))
    result = run_source_system_sync(
        job.id, session_factory=lambda: Session(db.get_bind())
    )
    assert result.status == "succeeded"
    assert result.quality_metrics_json is not None
    assert result.quality_metrics_json["mapping_failures"] == 1
    assert not quality_checks(fixture)
    assert not quality_results(fixture)


def test_application_quality_rechecks_revocation_for_an_empty_collection(
    application_quality,
):
    fixture, _, credential, principal, _, _, _ = application_quality
    db, *_, metadata = fixture
    original = metadata.read.side_effect

    def revoke(endpoint, **filters):
        if endpoint == "checks":
            credential.revoked_at = datetime.now()
            db.commit()
        return original(endpoint, **filters)

    metadata.read.side_effect = revoke
    job = quality_service.submit(db, principal, QualityScanSubmit(catalog_name="bank"))
    result = run_source_system_sync(
        job.id, session_factory=lambda: Session(db.get_bind())
    )
    assert result.status == "failed"
    assert result.error_code == "application_quality_authorization_changed"
    assert not quality_results(fixture)


@pytest.mark.parametrize("endpoint", ["datasources", "datasets"])
def test_application_quality_rejects_ambiguous_provider_identities(
    application_quality, endpoint
):
    fixture, _, _, principal, _, _, _ = application_quality
    db, *_, metadata = fixture
    original = metadata.read.side_effect

    def read(kind, **filters):
        values = original(kind, **filters)
        if kind != endpoint:
            return values
        duplicate = dict(values[0])
        if kind == "datasources":
            duplicate["id"] = "other-uuid"
        return values + [duplicate]

    metadata.read.side_effect = read
    job = quality_service.submit(db, principal, QualityScanSubmit(catalog_name="bank"))
    result = run_source_system_sync(
        job.id, session_factory=lambda: Session(db.get_bind())
    )
    assert result.status == "failed"
    assert result.error_code == "soda_metadata_unavailable"
    assert not quality_results(fixture)


@pytest.fixture
def world(mysql_catalogue, monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    engine, _ = mysql_catalogue
    with Session(engine, expire_on_commit=False) as db:
        token = uuid4().hex
        actor = User(
            username=token,
            email=f"{token}@example.test",
            password="unused",
            role="admin",
        )
        soda = SourceSystem(
            code=f"soda_{token}", name=f"Soda {token}", source_type="soda"
        )
        target = SourceSystem(
            code=f"uc_{token}", name=f"Unity {token}", source_type="unity_catalog"
        )
        other = SourceSystem(
            code=f"other_{token}", name=f"Other {token}", source_type="unity_catalog"
        )
        db.add_all([actor, soda, target, other])
        db.flush()
        for source in (target, other):
            db.add(
                SourceSystemConnection(
                    source_system_id=source.id,
                    connector_type="unity_catalog",
                    host="unity.example",
                    port=443,
                    username="token",
                    connection_options_json={"scan_all_catalogs": True},
                    is_enabled=True,
                )
            )
            # Model eligible catalogs on a Unity connection without a Data Domain.
            policy = ScanPolicy(
                source_system_id=source.id, version=1, author_id=actor.id
            )
            db.add(policy)
            db.flush()
            logical_key = str(uuid4())
            rule = {
                "source_system_id": source.id,
                "policy_id": policy.id,
                "name": "Include discovered fixture catalogs",
                "kind": "catalog",
                "match": "glob",
                "pattern": "*",
                "logical_key": logical_key,
            }
            db.add_all(
                [
                    ScanScopeRule(**rule, action="include"),
                    ScanDomainRule(**rule, action="unassigned"),
                ]
            )
            db.flush()
            policy.status = "published"
            db.flush()
            source.active_scan_policy_id = policy.id
        db.add(
            SourceSystemConnection(
                source_system_id=soda.id,
                connector_type="soda",
                host="cloud.soda.io",
                port=443,
                username="synthetic-id",
                encrypted_password=encrypt_password(SecretStr("synthetic-secret")),
                credential_version=1,
                is_enabled=True,
            )
        )
        db.commit()
        metadata = MagicMock()
        metadata.read.side_effect = lambda kind: (
            [{"id": SOURCE_ID, "name": "bnkfrtdldev", "label": "bnkfrtdl-dev"}]
            if kind == "datasources"
            else []
        )
        monkeypatch.setattr(soda_service, "SodaMetadataClient", lambda *args: metadata)
        yield db, actor, soda, target, other
        db.rollback()


def selected_options(target, *catalogs):
    return {
        "target_connections": [
            {
                "source_system_id": target.id,
                "selected_catalog_ids": [item.id for item in catalogs],
            }
        ],
        "selected_catalog_locators": {
            str(item.id): item.external_qualified_name for item in catalogs
        },
    }


def mapping_catalog(db, target, name="bank"):
    asset = Asset(
        asset_type_id=db.scalar(
            select(AssetType.id).where(AssetType.code == "catalog")
        ),
        source_system_id=target.id,
        name="Bank catalog",
        external_qualified_name=f"unity_catalog://{target.code}/{name}",
    )
    db.add(asset)
    db.commit()
    return asset


def draft(soda, target, catalog):
    return SodaMetadataRequest.model_validate(
        {
            "source_system_id": soda.id,
            "connection": {
                "connector_type": "soda",
                "host": "cloud.soda.io",
                "port": 443,
                "username": "synthetic-id",
                "connection_options_json": {
                    **selected_options(target, catalog),
                    "datasource_ids": [SOURCE_ID],
                },
            },
        }
    )


def test_mapping_persists_with_encrypted_credentials_and_blocks_target_deletion(world):
    db, actor, soda, target, _ = world
    catalog = mapping_catalog(db, target)
    data = draft(soda, target, catalog).connection
    stored = connection_service.upsert_source_connection(soda.id, data, db, actor)
    assert stored.connection_options_json is not None
    assert stored.connection_options_json.model_dump(exclude_none=True) == {
        **selected_options(target, catalog),
        "datasource_ids": [SOURCE_ID],
        "catalog_asset_ids": {},
        "datasource_names": {SOURCE_ID: "bnkfrtdldev"},
        "catalog_mapping_issues": {SOURCE_ID: "not_mapped"},
    }
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == soda.id
        )
    )
    assert (
        decrypt_password(connection.encrypted_password).get_secret_value()
        == "synthetic-secret"
    )
    assert "synthetic-secret" not in stored.model_dump_json()
    assert connection.credential_version == 1
    with pytest.raises(HTTPException) as caught:
        deletion_service.delete_source_system(target.id, db, actor)
    assert caught.value.status_code == 409
    assert db.get(SourceSystem, target.id) is not None
    with pytest.raises(HTTPException) as caught:
        connection_service.update_source_connection(
            soda.id,
            SourceSystemConnectionUpdate.model_validate(
                {
                    "connection_options_json": {
                        **selected_options(soda, catalog),
                        "datasource_ids": [SOURCE_ID],
                    },
                }
            ),
            db,
            actor,
        )
    assert caught.value.status_code == 422
    db.rollback()
    cleared = connection_service.update_source_connection(
        soda.id, SourceSystemConnectionUpdate(connection_options_json=None), db, actor
    )
    assert cleared.connection_options_json is None and cleared.credentials_configured


def test_soda_rule_mapping_connection_api_preserves_omitted_configuration(world):
    # Catalogue edits from older clients preserve the rule mapping until explicitly cleared.
    db, actor, soda, target, _ = world
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    base = {
        **selected_options(target, mapping_catalog(db, target)),
        "datasource_ids": [SOURCE_ID],
    }
    mapping = {"attribute": "Standard", "standard_codes": {"DQ-01": ["customer-id"]}}
    path = f"/source-systems/{soda.id}/connection"
    with TestClient(app) as client:
        for options, expected in (
            ({**base, "business_rule_mapping": mapping}, mapping),
            (base, mapping),
            ({"target_connections": [], "datasource_ids": []}, mapping),
            ({**base, "business_rule_mapping": None}, None),
        ):
            response = client.patch(path, json={"connection_options_json": options})
            assert response.status_code == 200, response.text
            assert (
                response.json()["connection_options_json"]["business_rule_mapping"]
                == expected
            )


def test_soda_credential_saves_and_catalog_saves_are_independent(world, monkeypatch):
    db, actor, soda, target, _ = world
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == soda.id
        )
    )
    assert connection is not None
    connection.last_connection_test_status = "succeeded"
    db.commit()
    path = f"/source-systems/{soda.id}/connection"
    selection = {
        **selected_options(target, mapping_catalog(db, target)),
        "datasource_ids": [SOURCE_ID],
    }
    with TestClient(app) as client:
        mapped = client.patch(path, json={"connection_options_json": selection})
        assert mapped.status_code == 200, mapped.text
        assert mapped.json()["last_connection_test_status"] == "succeeded"
        assert mapped.json()["connection_options_json"]["catalog_asset_ids"] == {}
        assert mapped.json()["credential_version"] == 1

        provider = MagicMock(
            side_effect=AssertionError("Credential save called Soda metadata")
        )
        monkeypatch.setattr(soda_service, "SodaMetadataClient", provider)
        settings = {
            "connector_type": "soda",
            "host": "cloud.soda.io",
            "port": 443,
            "username": "synthetic-id",
            "is_enabled": True,
        }
        unchanged = client.put(path, json=settings)
        assert unchanged.status_code == 200, unchanged.text
        assert unchanged.json()["connection_options_json"]["catalog_asset_ids"] == {}

        changed = client.put(path, json={**settings, "password": "replacement-secret"})
        assert changed.status_code == 200, changed.text
        options = changed.json()["connection_options_json"]
        assert options["target_connections"] == selection["target_connections"]
        assert options["datasource_ids"] == [SOURCE_ID]
        assert options["catalog_asset_ids"] is None
        assert changed.json()["credential_version"] == 2
        provider.assert_not_called()


def test_multi_catalog_mapping_api_uses_explicit_scope_and_rejects_stale_saves(
    world, monkeypatch
):
    db, actor, soda, first, second = world
    kind = db.scalar(select(AssetType.id).where(AssetType.code == "catalog"))
    assert kind is not None

    def catalog(target, component):
        return Asset(
            asset_type_id=kind,
            source_system_id=target.id,
            name=f"Display {component}",
            external_qualified_name=f"unity_catalog://{target.code}/{component}",
        )

    banking, payments = catalog(first, "banking"), catalog(second, "payments")
    duplicate, unselected = (
        catalog(second, "%20BANKING%20"),
        catalog(first, "unselected"),
    )
    table_kind = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
    assert table_kind is not None
    tables = [
        Asset(
            asset_type_id=table_kind,
            source_system_id=asset.source_system_id,
            name="Table",
            external_qualified_name=f"{asset.external_qualified_name}/schema/table",
        )
        for asset in (banking, payments)
    ]
    db.add_all([banking, payments, duplicate, unselected, *tables])
    db.commit()
    sources = {
        "first": ["first/banking/schema/table"],
        "second": [f"{payments.external_qualified_name}/schema/table"],
        "wrong-workspace": [f"unity_catalog://{first.code}/payments/schema/table"],
        "unselected": ["unselected/unselected/schema/table"],
        "ambiguous": ["ambiguous/banking/schema/a", "ambiguous/payments/schema/b"],
        "unknown": [],
        "same-catalog": ["same-catalog/banking/schema/another"],
    }
    metadata = MagicMock()
    metadata.read.side_effect = lambda endpoint, **_filters: (
        [{"id": name, "name": name} for name in sources]
        if endpoint == "datasources"
        else [
            evaluation(name, dataset=f"{name}-0")
            for name in ("first", "second", "wrong-workspace")
        ]
        if endpoint == "checks"
        else [
            {
                "id": f"{name}-{i}",
                "datasource": {"name": name},
                "datasetQualifiedName": path,
            }
            for name, paths in sources.items()
            for i, path in enumerate(paths)
        ]
    )
    monkeypatch.setattr(soda_service, "SodaMetadataClient", lambda *args: metadata)
    monkeypatch.setattr(soda_scan_service, "SodaMetadataClient", lambda *args: metadata)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    path = f"/source-systems/{soda.id}/soda/catalog-mapping"
    with TestClient(app) as client:
        before = client.get(path).json()
        assert before["targets"] == []
        targets = client.get("/source-systems/soda/target-connections").json()
        assert (
            next(row for row in targets if row["id"] == first.id)["available_catalogs"]
            == 2
        )
        choices = client.get(
            f"/source-systems/soda/target-connections/{second.id}/catalogs"
        ).json()
        assert (
            next(row for row in choices if row["id"] == duplicate.id)["normalized_name"]
            == "banking"
        )
        body = {
            "revision": before["revision"],
            "target_connections": [
                {"source_system_id": first.id, "selected_catalog_ids": [banking.id]},
                {"source_system_id": second.id, "selected_catalog_ids": [payments.id]},
            ],
            "datasource_ids": list(sources),
            "selected_catalog_locators": {
                str(asset.id): asset.external_qualified_name
                for asset in [banking, payments]
            },
        }
        wrong_owner = {
            **body,
            "target_connections": [
                {
                    "source_system_id": first.id,
                    "selected_catalog_ids": [banking.id, payments.id],
                }
            ],
        }
        assert client.put(path, json=wrong_owner).status_code == 422
        db.rollback()
        conflict = {
            **body,
            "target_connections": [
                body["target_connections"][0],
                {
                    "source_system_id": second.id,
                    "selected_catalog_ids": [payments.id, duplicate.id],
                },
            ],
            "selected_catalog_locators": {
                **body["selected_catalog_locators"],
                str(duplicate.id): duplicate.external_qualified_name,
            },
        }
        blocked = client.put(path, json=conflict)
        assert blocked.status_code == 422, blocked.text
        assert blocked.json()["detail"]["connection_ids"] == [first.id, second.id]
        db.rollback()
        metadata.read.assert_not_called()
        assert client.get(path).json() == before

        preview = client.post(f"{path}/test", json=body)
        assert preview.status_code == 200, preview.text
        assert client.get(path).json() == before
        rows = {row["id"]: row for row in preview.json()["datasources"]}
        assert rows["first"]["target_source_system_id"] == first.id
        assert rows["second"]["target_source_system_id"] == second.id
        assert rows["same-catalog"]["catalog_asset_id"] == banking.id
        assert {key: row["mapping_status"] for key, row in rows.items()} == {
            "first": "mapped",
            "second": "mapped",
            "same-catalog": "mapped",
            "wrong-workspace": "not_mapped",
            "unselected": "not_mapped",
            "ambiguous": "ambiguous",
            "unknown": "not_mapped",
        }
        stored = client.put(path, json=body)
        assert stored.status_code == 200, stored.text
        assert client.get(path).json() == stored.json()
        assert client.put(path, json=body).status_code == 409
        db.rollback()
        connection = connection_service.read_source_connection(soda.id, db, actor)
        assert {
            key: catalog.target_id
            for key, catalog in soda_scan_service.eligible_catalogs(
                connection, db
            ).items()
        } == {
            "first": first.id,
            "second": second.id,
            "same-catalog": first.id,
        }
        assert run_quality(world).status == "succeeded"
        assert {
            result.mapping_snapshot_json["target_source_system_id"]
            for result in quality_results(world)
            if result.mapping_snapshot_json
        } == {first.id, second.id}
        payments.external_qualified_name = f"unity_catalog://{second.code}/renamed"
        db.commit()
        stale = client.get(path).json()
        assert stale["targets"][1]["catalogs"][0]["available"] is False
        assert "second" not in soda_scan_service.eligible_catalogs(connection, db)
        assert (
            client.delete(f"/source-systems/{second.id}/permanent").status_code == 409
        )


def test_catalog_validation_does_not_substitute_table_matches_or_write_assets(
    world, monkeypatch
):
    db, actor, soda, target, other = world
    catalog = mapping_catalog(db, target, "catalog")
    prefix = f"unity_catalog://{target.code}/"
    kind = db.scalar(select(AssetType.id).where(AssetType.code == "table"))
    assets = [
        Asset(
            asset_type_id=kind,
            source_system_id=source.id,
            name=path,
            external_id=uuid4().hex,
            external_qualified_name=prefix + path,
            scan_eligible=eligible,
        )
        for source, path, eligible in [
            (target, "catalog/schema/table", True),
            (target, "catalog/Schema/case", True),
            (target, "catalog/schema/duplicate", True),
            (target, "catalog/schema/duplicate", True),
            (target, "catalog/schema/excluded", False),
            (other, "catalog/schema/other", True),
            (target, "catalog/schema/with%20space", True),
        ]
    ]
    db.add_all(assets)
    db.add(
        SourceSystemSyncRun(
            source_system_id=target.id, trigger_type="manual", status="running"
        )
    )
    db.commit()
    # Ordinary manual-Asset writes restore eligibility; seed excluded inventory explicitly.
    db.execute(
        update(Asset).where(Asset.id == assets[4].id).values(scan_eligible=False)
    )
    db.commit()
    dataset_names = [
        "catalog/schema/table",
        "catalog/schema/case",
        "catalog/schema/duplicate",
        "catalog/schema/excluded",
        "catalog/schema/other",
        "invalid",
        "catalog/schema/with space",
    ]
    datasets = [
        {
            "id": str(i),
            "datasource": {"name": "bnkfrtdldev"},
            "datasetQualifiedName": f"bnkfrtdldev/{name}"
            if name != "invalid"
            else "wrong/catalog/table",
        }
        for i, name in enumerate(dataset_names)
    ]
    datasets.extend(
        {
            "id": f"unmatched-{i}",
            "datasource": {"name": "bnkfrtdldev"},
            "datasetQualifiedName": f"bnkfrtdldev/catalog/schema/unknown_{i}",
        }
        for i in range(55)
    )
    datasets.append(
        {
            "id": "ignored",
            "datasource": {"name": "another-source"},
            "datasetQualifiedName": "another-source/catalog/schema/table",
        }
    )
    client = MagicMock()
    client.read.side_effect = lambda kind: (
        [{"id": SOURCE_ID, "name": "bnkfrtdldev", "label": "bnkfrtdl-dev"}]
        if kind == "datasources"
        else datasets
    )
    monkeypatch.setattr(soda_service, "SodaMetadataClient", lambda *args: client)
    statements = []

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(db.bind, "before_cursor_execute", capture)
    try:
        result = soda_service.test_mapping(draft(soda, target, catalog), db, actor)
    finally:
        event.remove(db.bind, "before_cursor_execute", capture)
    assert result.datasources[0].catalog_asset_id is None
    assert result.datasources[0].mapping_status == "ambiguous"
    assert {call.args[0] for call in client.read.call_args_list} == {
        "datasources",
        "datasets",
    }
    assert not any(
        statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        for statement in statements
    )
    assert not db.new and not db.dirty and not db.deleted


def test_api_reads_reuse_secret_and_require_admin(world, monkeypatch):
    db, actor, soda, target, _ = world
    metadata = MagicMock()
    metadata.read.side_effect = lambda kind: (
        [{"id": SOURCE_ID, "name": "bnkfrtdldev", "label": "bnkfrtdl-dev"}]
        if kind == "datasources"
        else []
    )
    passwords = []

    def client(_host, _port, _id, password):
        passwords.append(password.get_secret_value())
        return metadata

    monkeypatch.setattr(soda_service, "SodaMetadataClient", client)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: actor
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as http:
        body = draft(soda, target, mapping_catalog(db, target)).model_dump(mode="json")
        response = http.post("/source-systems/soda/datasources", json=body)
        assert (
            response.status_code == 200 and response.json()[0]["name"] == "bnkfrtdldev"
        )
        assert (
            passwords == ["synthetic-secret"]
            and "synthetic-secret" not in response.text
        )
        # A saved Soda credential is only valid for its registered endpoint and API key ID.
        for change in ({"host": "replacement.example"}, {"username": "replacement-id"}):
            changed = {**body, "connection": {**body["connection"], **change}}
            response = http.post("/source-systems/soda/datasources", json=changed)
            assert response.status_code == 422
            assert "requires a new credential" in response.json()["detail"]
        assert passwords == ["synthetic-secret"]
        targets = http.get("/source-systems/soda/target-connections").json()
        assert target.id in [row["id"] for row in targets]
        assert soda.id not in [row["id"] for row in targets]
        app.dependency_overrides[get_current_user] = lambda: User(
            id=actor.id, role="guest"
        )
        for method, path in [
            ("get", "target-connections"),
            ("post", "datasources"),
        ]:
            url = f"/source-systems/soda/{path}"
            response = http.get(url) if method == "get" else http.post(url, json=body)
            assert response.status_code == 403
        assert len(passwords) == 1


@pytest.mark.parametrize(
    "scenario",
    [
        "single",
        "multiple",
        "ambiguous",
        "excluded",
        "archived",
        "wrong_source",
        "wrong_case",
        "invalid_path",
        "empty",
    ],
)
def test_datasource_catalog_links_require_one_complete_exact_target_identity(
    world, monkeypatch, scenario
):
    db, actor, soda, target, other = world
    kind = db.scalar(select(AssetType.id).where(AssetType.code == "catalog"))
    assert kind is not None
    # Display labels are deliberately different: only encoded physical paths establish the link.
    locator = f"unity_catalog://{target.code}/bank%20dev"
    asset = Asset(
        asset_type_id=kind,
        source_system_id=other.id if scenario == "wrong_source" else target.id,
        name="Friendly catalog",
        external_id=uuid4().hex,
        external_qualified_name=locator.replace("bank", "Bank")
        if scenario == "wrong_case"
        else locator,
        status="archived" if scenario == "archived" else "active",
    )
    db.add(asset)
    if scenario == "ambiguous":
        db.add(
            Asset(
                asset_type_id=kind,
                source_system_id=target.id,
                name="Duplicate catalog",
                external_id=uuid4().hex,
                external_qualified_name=locator,
            )
        )
    db.commit()
    if scenario == "excluded":
        db.execute(
            update(Asset).where(Asset.id == asset.id).values(scan_eligible=False)
        )
        db.commit()
    datasets = [
        {
            "id": str(i),
            "datasource": {"name": "bnkfrtdldev"},
            "datasetQualifiedName": f"bnkfrtdldev/bank dev/schema/table_{i}",
        }
        for i in range(51)
    ]
    if scenario == "multiple":
        # A second root beyond the 50-row preview must still prevent an arbitrary link.
        datasets.append(
            {
                "id": "other-catalog",
                "datasource": {"name": "bnkfrtdldev"},
                "datasetQualifiedName": "bnkfrtdldev/other/schema/table",
            }
        )
    if scenario == "invalid_path":
        datasets.append(
            {
                "id": "invalid",
                "datasource": {"name": "bnkfrtdldev"},
                "datasetQualifiedName": "wrong/bank dev/schema/table",
            }
        )
    if scenario == "empty":
        datasets = []
    metadata = MagicMock()
    metadata.read.side_effect = lambda kind: (
        [{"id": SOURCE_ID, "name": "bnkfrtdldev", "label": "bnkfrtdl-dev"}]
        if kind == "datasources"
        else datasets
    )
    monkeypatch.setattr(soda_service, "SodaMetadataClient", lambda *args: metadata)
    statements = []

    def capture(_connection, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(db.bind, "before_cursor_execute", capture)
    try:
        request = draft(soda, target, asset)
        if scenario in {"ambiguous", "excluded", "archived", "wrong_source"}:
            with pytest.raises(HTTPException) as error:
                soda_service.test_mapping(request, db, actor)
            assert error.value.status_code == 422
            return
        response = soda_service.test_mapping(request, db, actor).datasources
    finally:
        event.remove(db.bind, "before_cursor_execute", capture)
    assert response[0].catalog_asset_id == (asset.id if scenario == "single" else None)
    assert response[0].name == "bnkfrtdldev"
    assert response[0].catalog_name == (
        "Friendly catalog" if scenario == "single" else None
    )
    assert not any(
        statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        for statement in statements
    )


def test_datasource_listing_without_mapping_does_not_read_datasets(world, monkeypatch):
    db, actor, soda, target, _ = world
    request = draft(soda, target, mapping_catalog(db, target))
    request.connection.connection_options_json = None
    metadata = MagicMock()
    metadata.read.return_value = [{"id": SOURCE_ID, "name": "bnkfrtdldev"}]
    monkeypatch.setattr(soda_service, "SodaMetadataClient", lambda *args: metadata)
    response = soda_service.list_datasources(request, db, actor)
    assert response[0].catalog_asset_id is None
    metadata.read.assert_called_once_with("datasources")


def test_catalog_metadata_reads_overlap_without_sharing_the_database_session(
    world, monkeypatch
):
    db, actor, soda, target, _ = world
    both_started = Barrier(2, timeout=5)
    metadata = MagicMock()

    def read(kind):
        # Neither provider read can finish until its independent counterpart has started.
        both_started.wait()
        return (
            [{"id": SOURCE_ID, "name": "bnkfrtdldev"}] if kind == "datasources" else []
        )

    metadata.read.side_effect = read
    monkeypatch.setattr(soda_service, "SodaMetadataClient", lambda *args: metadata)
    response = soda_service.test_mapping(
        draft(soda, target, mapping_catalog(db, target)), db, actor
    ).datasources
    assert response[0].catalog_asset_id is None
    assert metadata.read.call_count == 2


def test_catalog_relationship_is_verified_saved_atomically_and_read_without_soda(
    world, monkeypatch
):
    db, actor, soda, target, other = world
    kind = db.scalar(select(AssetType.id).where(AssetType.code == "catalog"))
    assert kind is not None
    catalog = Asset(
        asset_type_id=kind,
        source_system_id=target.id,
        name="Bank catalog",
        external_qualified_name=f"unity_catalog://{target.code}/bank",
    )
    unrelated = Asset(
        asset_type_id=kind, source_system_id=other.id, name="Other catalog"
    )
    db.add_all([catalog, unrelated])
    db.commit()
    metadata = MagicMock()
    metadata.read.side_effect = lambda endpoint: (
        [{"id": SOURCE_ID, "name": "bnkfrtdldev", "label": "Soda label"}]
        if endpoint == "datasources"
        else [
            {
                "id": "dataset",
                "datasource": {"name": "bnkfrtdldev"},
                "datasetQualifiedName": "bnkfrtdldev/bank/schema/table_not_yet_imported",
            }
        ]
    )
    monkeypatch.setattr(soda_service, "SodaMetadataClient", lambda *args: metadata)
    data = draft(soda, target, catalog).connection
    assert isinstance(data.connection_options_json, SodaConnectionOptions)
    data.connection_options_json.catalog_asset_ids = {SOURCE_ID: unrelated.id}
    data.connection_options_json.datasource_names = {SOURCE_ID: "Client-supplied name"}
    # A configuration transaction can stage source changes before its connection is validated.
    original_description = soda.description
    soda.description = "Staged source description"
    connection_service.upsert_source_connection(soda.id, data, db, actor, commit=False)
    assert (
        db.scalar(select(SourceSystem.description).where(SourceSystem.id == soda.id))
        == "Staged source description"
    )
    db.rollback()
    assert db.get(SourceSystem, soda.id).description == original_description
    stored = connection_service.upsert_source_connection(soda.id, data, db, actor)
    assert isinstance(stored.connection_options_json, SodaConnectionOptions)
    assert stored.connection_options_json.model_dump(exclude_none=True) == {
        **selected_options(target, catalog),
        "datasource_ids": [SOURCE_ID],
        "catalog_asset_ids": {SOURCE_ID: catalog.id},
        "datasource_names": {SOURCE_ID: "bnkfrtdldev"},
        "catalog_mapping_issues": {},
    }
    # The page uses current golden-source names even when Soda cannot be reached.
    monkeypatch.setattr(
        soda_service,
        "SodaMetadataClient",
        lambda *args: pytest.fail("Saved page contacted Soda"),
    )
    existing = soda_service.read_catalog_mapping(soda.id, db, actor)
    assert [item.id for item in existing.targets[0].catalogs] == [catalog.id]
    assert (
        connection_service.read_source_connection(
            soda.id, db, actor
        ).connection_options_json
        == stored.connection_options_json
    )
    catalog.name = "Renamed bank catalog"
    db.commit()
    rows = soda_service.saved_datasources(soda.id, db, actor)
    assert rows[0].label == "Renamed bank catalog"
    assert rows[0].catalog_name == "Renamed bank catalog"
    assert rows[0].name == "bnkfrtdldev"
    assert rows[0].catalog_asset_id == catalog.id and rows[0].mapping_status == "mapped"
    catalog.status = "archived"
    db.commit()
    rows = soda_service.saved_datasources(soda.id, db, actor)
    assert rows[0].catalog_asset_id is None and rows[0].mapping_status == "not_mapped"
    assert rows[0].catalog_name is None


@pytest.mark.parametrize("failure", ["provider", "invalid_name"])
def test_failed_catalog_validation_does_not_save_configuration(
    world, monkeypatch, failure
):
    from app.connectors.errors import ConnectorConnectionError

    db, actor, soda, target, _ = world
    catalog = mapping_catalog(db, target)
    original = connection_service.read_source_connection(soda.id, db, actor)
    metadata = MagicMock()
    metadata.read.side_effect = (
        ConnectorConnectionError()
        if failure == "provider"
        else lambda endpoint: (
            [{"id": SOURCE_ID, "name": "n" * 256}] if endpoint == "datasources" else []
        )
    )
    monkeypatch.setattr(soda_service, "SodaMetadataClient", lambda *args: metadata)
    data = draft(soda, target, catalog).connection
    data.host = "changed.soda.example"
    with pytest.raises(HTTPException) as error:
        connection_service.upsert_source_connection(soda.id, data, db, actor)
    assert error.value.status_code == 422
    db.rollback()
    assert connection_service.read_source_connection(soda.id, db, actor) == original


def test_retired_mapping_reads_as_unconfigured_without_losing_rule_settings(
    world, monkeypatch
):
    db, actor, soda, target, _ = world
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == soda.id
        )
    )
    connection.connection_options_json = {
        "target_source_system_id": target.id,
        "datasource_ids": [SOURCE_ID],
        "catalog_asset_ids": {SOURCE_ID: 1},
        "business_rule_mapping": {
            "attribute": "Standard",
            "standard_codes": {"DQ-01": ["customer-id"]},
        },
    }
    db.commit()
    monkeypatch.setattr(
        soda_service,
        "SodaMetadataClient",
        lambda *args: pytest.fail("Legacy page contacted Soda"),
    )
    assert soda_service.saved_datasources(soda.id, db, actor) == []
    assert soda_service.read_catalog_mapping(soda.id, db, actor).targets == []
    configuration = connection_service.read_source_connection(soda.id, db, actor)
    assert isinstance(configuration.connection_options_json, SodaConnectionOptions)
    assert configuration.connection_options_json.business_rule_mapping is not None
    with pytest.raises(HTTPException) as retired:
        soda_scan_service.eligible_catalogs(configuration, db, required=True)
    assert retired.value.status_code == 409
    with pytest.raises(HTTPException) as error:
        soda_service.saved_datasources(soda.id, db, User(id=actor.id, role="guest"))
    assert error.value.status_code == 403
