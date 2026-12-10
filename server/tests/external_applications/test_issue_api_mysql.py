"""Application Issue authority remains separate from human ownership and approval."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.assets.model import Asset
from app.audit.model import AuditRecord
from app.authorization.principal import ApplicationPrincipal
from app.business_terms import service as terms
from app.business_terms.schemas import BusinessTermCreate, WorkingRevisionWrite
from app.data_issues import service
from app.data_issues.model import (
    DataIssue,
    DataIssueEvent,
    DataIssueEvidence,
    DataIssueRevision,
    DataIssueSubject,
)
from app.data_issues.schemas import ReasonCommand
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.domains.feature_scope import DomainFeatureScope
from tests.external_applications.test_catalog_reads_mysql import catalogue as catalogue
from tests.external_applications.test_catalog_reads_mysql import (
    pytestmark as pytestmark,
)
from tests.external_applications.test_catalog_reads_mysql import transport as transport
from tests.external_applications.test_catalog_reads_mysql import world as world
from tests.external_applications.test_external_applications_mysql import login


@pytest.fixture
def integration(world, catalogue):
    # Each new Issue grant starts disabled and must be explicitly selected for this application.
    application = catalogue[3]
    application.permissions = sorted(
        {
            *application.permissions,
            "issue_read",
            "issue_create",
            "issue_evidence_write",
            "issue_workflow_write",
        }
    )
    world.db.commit()
    return catalogue


def create(transport, integration, **changes):
    # UUID retry keys belong to the application, not to the administrator who registered it.
    body = {
        "title": "Literal 10%_needle concern",
        "description": "Incorrect source balance",
        **changes,
    }
    headers = {**integration[5], "Idempotency-Key": str(uuid4())}
    result = transport.post("/application/issues", headers=headers, json=body)
    assert result.status_code == 201, result.text
    return result, headers, body


def test_intake_retry_and_actor_history(world, transport, integration):
    # Intake, immutable revisions and audit all attribute the application without a human reporter.
    response, headers, body = create(transport, integration)
    value = response.json()
    assert value["data_domain"]["id"] == integration[0].domain_id
    assert value["reporter"] is None and value["allowed_actions"] == []
    assert response.headers["cache-control"] == "no-store"
    retry = transport.post("/application/issues", headers=headers, json=body)
    assert retry.status_code == 201 and retry.json()["id"] == value["id"]
    conflict = transport.post(
        "/application/issues",
        headers=headers,
        json={**body, "title": "Different concern"},
    )
    assert conflict.status_code == 409
    events = list(
        world.db.scalars(
            select(DataIssueEvent).where(DataIssueEvent.issue_id == value["id"])
        )
    )
    assert len(events) == 1
    event = events[0]
    assert (event.actor_kind, event.actor_id, event.actor_name) == (
        "application",
        integration[3].id,
        integration[3].name,
    )
    revision = world.db.scalar(
        select(DataIssueRevision).where(DataIssueRevision.event_id == event.id)
    )
    assert (
        revision.actor_kind == "application" and revision.actor_id == integration[3].id
    )
    audit = world.db.scalar(
        select(AuditRecord).where(
            AuditRecord.subject_type == "data_issue",
            AuditRecord.subject_id == str(value["id"]),
        )
    )
    assert audit is not None and audit.actor_kind == "application"


def test_reads_scope_subjects_counts_search_and_related_ids(
    world, transport, integration
):
    # A same-domain Issue with hidden affected context must not affect list totals or direct lookup.
    visible, _, _ = create(transport, integration)
    domain_id = integration[0].domain_id
    hidden = []
    for domain, glossary in [
        (integration[6].id, None),
        (domain_id, integration[7][2]),
        (domain_id, integration[7][3]),
    ]:
        issue = DataIssue(
            title="Literal 10%_needle concern",
            description="Hidden",
            data_domain_id=domain,
            severity="medium",
            priority="medium",
            origin="MANUAL",
        )
        world.db.add(issue)
        world.db.flush()
        if glossary is not None:
            world.db.add(
                DataIssueSubject(
                    issue_id=issue.id, role="AFFECTED", glossary_id=glossary.id
                )
            )
        hidden.append(issue.id)
    world.db.get_one(DataIssue, visible.json()["id"]).related_issue_id = hidden[0]
    world.db.commit()
    headers = integration[5]
    result = transport.get(
        "/application/issues",
        headers=headers,
        params={"search": "10%_needle", "limit": 1},
    )
    assert result.status_code == 200, result.text
    assert (
        result.json()["total"] == 1
        and result.json()["items"][0]["id"] == visible.json()["id"]
    )
    for identity in hidden:
        assert (
            transport.get(
                f"/application/issues/{identity}", headers=headers
            ).status_code
            == 404
        )
    assert (
        transport.get(
            f"/application/issues/{visible.json()['id']}", headers=headers
        ).json()["related_issue_id"]
        is None
    )
    assert (
        transport.get(
            "/application/issues", headers=headers, params={"search": "10ZZneedle"}
        ).json()["total"]
        == 0
    )
    assert (
        transport.get(
            "/application/issues", headers=headers, params={"limit": 101}
        ).status_code
        == 422
    )


def test_linked_intake_and_domain_override_rejected(world, transport, integration):
    # Application Domain scope is server-owned
    # Private and foreign links never enter an Issue.
    headers = {**integration[5], "Idempotency-Key": str(uuid4())}
    body = {"title": "Concern", "description": "Details"}
    for glossary in integration[7][2:]:
        result = transport.post(
            "/application/issues",
            headers=headers,
            json={
                **body,
                "subjects": [{"subject_type": "glossary", "subject_id": glossary.id}],
            },
        )
        assert result.status_code == 404, result.text
    assert (
        transport.post(
            "/application/issues",
            headers=headers,
            json={**body, "data_domain_id": integration[6].id},
        ).status_code
        == 422
    )
    result, _, _ = create(
        transport,
        integration,
        subjects=[
            {
                "subject_type": "asset",
                "subject_id": integration[1].id,
                "role": "PRIMARY",
            }
        ],
    )
    assert result.json()["primary_subject"]["subject_id"] == integration[1].id


def test_evidence_versions_and_independent_grants(world, transport, integration):
    # Evidence-only integrations can append retained context without editing progress or approving verification.
    created, _, _ = create(transport, integration)
    value = created.json()
    path = f"/application/issues/{value['id']}"
    headers = integration[5]
    body = {
        "expected_version": value["version"],
        "evidence_type": "INVESTIGATION",
        "explanation": "Reconciled source records",
    }
    evidence = transport.post(path + "/evidence", headers=headers, json=body)
    assert evidence.status_code == 201, evidence.text
    assert evidence.json()["submitted_by"] is None
    assert (
        transport.post(path + "/evidence", headers=headers, json=body).status_code
        == 409
    )
    listed = transport.get(path + "/evidence", headers=headers).json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == evidence.json()["id"]
    event = world.db.scalar(
        select(DataIssueEvent).where(
            DataIssueEvent.issue_id == value["id"],
            DataIssueEvent.event_type == "EVIDENCE_ADDED",
        )
    )
    assert event.actor_kind == "application" and event.actor_id == integration[3].id
    integration[3].permissions = [
        p for p in integration[3].permissions if p != "issue_workflow_write"
    ]
    world.db.commit()
    current = transport.get(path, headers=headers).json()
    assert (
        transport.patch(
            path,
            headers=headers,
            json={"expected_version": current["version"], "title": "Forbidden"},
        ).status_code
        == 403
    )
    # No attachment storage key appears in the public evidence DTO.
    assert "attachment_ref" not in evidence.json()
    assert (
        transport.get(
            path + f"/evidence/{evidence.json()['id']}/attachment", headers=headers
        ).status_code
        == 404
    )


def test_progress_commands_preserve_human_decisions(world, transport, integration):
    # Progress can request review but cannot assign ownership or approve lifecycle decisions.
    created, _, _ = create(transport, integration)
    path = f"/application/issues/{created.json()['id']}"
    headers = integration[5]

    def command(suffix, **fields):
        # Always review the current Issue version before asking for the next progress change.
        current = transport.get(path, headers=headers).json()
        return transport.post(
            path + suffix,
            headers=headers,
            json={"expected_version": current["version"], **fields},
        )

    assert command("/start-triage").json()["status"] == "TRIAGE"
    blocked = command("/block", reason="Waiting on source correction")
    assert blocked.status_code == 200 and blocked.json()["blocked"]
    assert command("/unblock", reason="Source ready").json()["blocked"] is False
    assert command("/start", reason="Begin").status_code == 409
    current = transport.get(path, headers=headers).json()
    assert (
        transport.patch(
            path,
            headers=headers,
            json={"expected_version": current["version"], "owner_id": world.owner.id},
        ).status_code
        == 422
    )
    issue = world.db.get_one(DataIssue, created.json()["id"])
    actor = ApplicationPrincipal(
        integration[3].id,
        integration[4].id,
        integration[3].name,
        integration[0].domain_id,
        frozenset(integration[3].permissions),
    )
    with pytest.raises(HTTPException) as denied:
        service.require(
            world.db,
            actor,
            issue,
            service.IssuePermission.ASSIGN,
        )
    assert denied.value.status_code == 403
    with pytest.raises(HTTPException) as denied:
        service._command(
            world.db,
            actor,
            issue.id,
            ReasonCommand(expected_version=issue.row_version, reason="Close"),
            "CLOSED",
            "CLOSED",
        )
    assert denied.value.status_code == 403
    # A human-approved plan allows work and subsequent review submission, without approving the review.
    issue = world.db.get_one(DataIssue, created.json()["id"])
    issue.status = "PLANNED"
    issue.owner_id = world.owner.id
    world.db.commit()
    assert (
        command("/start", reason="Begin planned work").json()["status"] == "IN_PROGRESS"
    )
    assert command("/submit-for-verification", reason="Ready").status_code == 422
    current = transport.get(path, headers=headers).json()
    edited = transport.patch(
        path,
        headers=headers,
        json={
            "expected_version": current["version"],
            "resolution_summary": "Corrected source records",
        },
    )
    assert edited.status_code == 200, edited.text
    assert (
        command("/submit-for-verification", reason="Ready for human review").json()[
            "status"
        ]
        == "VERIFICATION"
    )
    assert command("/close", reason="Close").status_code in {404, 405}


def test_revoked_read_and_contribution_pause(world, transport, integration):
    # Pausing contributions stops writes while retained Issues remain readable
    # Revocation stops both.
    created, _, _ = create(transport, integration)
    path = f"/application/issues/{created.json()['id']}"
    headers = integration[5]
    scope = world.db.get(DomainFeatureScope, integration[0].domain_id)
    if scope is None:
        scope = DomainFeatureScope(domain_id=integration[0].domain_id)
        world.db.add(scope)
    scope.quality_remediation_enabled = False
    world.db.commit()
    current = transport.get(path, headers=headers)
    assert current.status_code == 200
    assert (
        transport.patch(
            path,
            headers=headers,
            json={"expected_version": current.json()["version"], "title": "Paused"},
        ).status_code
        == 403
    )
    integration[3].permissions = [
        p for p in integration[3].permissions if not p.startswith("issue_")
    ]
    world.db.commit()
    assert transport.get(path, headers=headers).status_code == 403


def test_evidence_revision_and_quality_scope_precede_counts(
    world, transport, integration
):
    # Private vocabulary, working revisions and foreign result pointers cannot leak through evidence totals.
    created, _, _ = create(transport, integration)
    issue_id = created.json()["id"]
    public = terms.create_term(
        world.db,
        BusinessTermCreate(
            glossary_id=integration[7][0].id,
            name="Public meaning",
            definition="Approved",
            business_term_owner_id=world.requester.id,
            status="published",
        ),
        world.requester,
    )
    private = terms.create_term(
        world.db,
        BusinessTermCreate(
            glossary_id=integration[7][2].id,
            name="Private meaning",
            definition="Private",
            business_term_owner_id=world.requester.id,
            status="published",
        ),
        world.requester,
    )
    public_revision = public.published_revision_id
    terms.save_working_revision(
        world.db,
        public.id,
        WorkingRevisionWrite(
            name="Private working name", definition="Working", properties=[]
        ),
        world.requester,
        public.row_version,
    )
    foreign_asset = Asset(
        name="Foreign evidence Asset",
        asset_type_id=integration[1].asset_type_id,
        data_domain_id=integration[6].id,
        origin="manual",
        scan_eligible=True,
    )
    world.db.add(foreign_asset)
    world.db.flush()
    execution = DataQualityExecution(
        execution_status="completed", started_at=datetime.now(UTC).replace(tzinfo=None)
    )
    checks = [
        DataQualityCheck(asset_id=asset.id, name="Reconciliation", severity="high")
        for asset in (integration[1], foreign_asset)
    ]
    world.db.add_all([execution, *checks])
    world.db.flush()
    results = [
        DataQualityResult(
            check_id=check.id,
            execution_id=execution.id,
            outcome="pass",
            executed_at=execution.started_at,
            record_status="archived",
        )
        for check in checks
    ]
    world.db.add_all(results)
    world.db.flush()
    world.db.add_all(
        [
            DataIssueSubject(
                issue_id=issue_id, role="AFFECTED", business_term_id=public.id
            ),
            DataIssueSubject(
                issue_id=issue_id, role="PRIMARY", asset_id=integration[1].id
            ),
        ]
    )
    for fields in [
        {"business_term_revision_id": private.published_revision_id},
        {"business_term_revision_id": public.working_revision_id},
        {"result_id": results[1].id},
    ]:
        world.db.add(
            DataIssueEvidence(
                issue_id=issue_id,
                evidence_type="INVESTIGATION",
                explanation="Hidden context",
                **fields,
            )
        )
    world.db.commit()
    headers = integration[5]
    path = f"/application/issues/{issue_id}"
    listing = transport.get(path + "/evidence", headers=headers)
    assert listing.status_code == 200, listing.text
    assert listing.json()["total"] == 0
    for fields in [
        {"business_term_revision_id": private.published_revision_id},
        {"business_term_revision_id": public.working_revision_id},
        {"result_id": results[1].id},
    ]:
        current = transport.get(path, headers=headers).json()
        result = transport.post(
            path + "/evidence",
            headers=headers,
            json={
                "expected_version": current["version"],
                "evidence_type": "VERIFICATION",
                "explanation": "Review source",
                **fields,
            },
        )
        assert result.status_code == 404, result.text
    for fields in [
        {"business_term_revision_id": public_revision},
        {"result_id": results[0].id},
    ]:
        current = transport.get(path, headers=headers).json()
        result = transport.post(
            path + "/evidence",
            headers=headers,
            json={
                "expected_version": current["version"],
                "evidence_type": "VERIFICATION",
                "explanation": "Retained approved source",
                **fields,
            },
        )
        assert result.status_code == 201, result.text
    assert (
        transport.get(
            path + "/evidence", headers=headers, params={"limit": 1, "offset": 1}
        ).json()["total"]
        == 2
    )


@pytest.mark.parametrize(
    "change,expected",
    [
        ("disabled", 401),
        ("revoked", 401),
        ("expired", 401),
        ("moved", 404),
        ("grant", 403),
    ],
)
def test_current_application_authority_never_falls_back_to_human_cookie(
    world, transport, integration, change, expected
):
    # Even an administrator's browser cookie cannot rescue a revoked or unprivileged application credential.
    created, _, _ = create(transport, integration)
    path = f"/application/issues/{created.json()['id']}"
    login(transport, world.requester)
    assert transport.get(path).status_code == 401
    application, credential = integration[3:5]
    if change == "disabled":
        application.enabled = False
    elif change == "revoked":
        credential.revoked_at = datetime.now(UTC).replace(tzinfo=None)
    elif change == "expired":
        credential.expires_at = datetime(2000, 1, 1)
    elif change == "moved":
        application.domain_id = integration[6].id
    else:
        application.permissions = [
            p for p in application.permissions if not p.startswith("issue_")
        ]
    world.db.commit()
    assert transport.get(path, headers=integration[5]).status_code == expected
    assert (
        transport.patch(
            path,
            headers=integration[5],
            json={"expected_version": created.json()["version"], "title": "Denied"},
        ).status_code
        == expected
    )
    if change == "moved":
        # A newly resolved principal uses the new domain; an in-flight old-domain principal is invalidated.
        stale = ApplicationPrincipal(
            application.id,
            credential.id,
            application.name,
            integration[0].domain_id,
            frozenset(application.permissions),
        )
        with pytest.raises(HTTPException) as denied:
            service.read_issue(world.db, stale, created.json()["id"])
        assert denied.value.status_code == 401


def test_retained_file_download_checks_issue_evidence_pair(
    world, transport, integration, tmp_path, monkeypatch
):
    # A readable Issue grants delivery of its retained attachment, never arbitrary file storage access.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_STORAGE", "local")
    first, _, _ = create(transport, integration)
    second, _, _ = create(transport, integration)
    key = uuid4().hex
    payload = b"%PDF-1.4\nRetained evidence\n%%EOF"
    (tmp_path / key).write_bytes(payload)
    row = DataIssueEvidence(
        issue_id=first.json()["id"],
        evidence_type="INVESTIGATION",
        explanation="Reviewed attachment",
        attachment_ref=key,
        attachment_filename="review.pdf",
        attachment_media_type="application/pdf",
        attachment_size_bytes=len(payload),
    )
    world.db.add(row)
    world.db.commit()
    path = f"/application/issues/{first.json()['id']}/evidence/{row.id}/attachment"
    response = transport.get(path, headers=integration[5])
    assert response.status_code == 200 and response.content == payload
    assert response.headers["content-type"] == "application/pdf"
    assert (
        "attachment" in response.headers["content-disposition"]
        and "no-store" in response.headers["cache-control"]
    )
    assert (
        transport.get(
            f"/application/issues/{second.json()['id']}/evidence/{row.id}/attachment",
            headers=integration[5],
        ).status_code
        == 404
    )
