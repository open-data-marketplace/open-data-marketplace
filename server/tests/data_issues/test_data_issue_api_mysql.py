"""Exercise Data Issue commands, visibility and quality recurrence on MySQL."""

import json
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.application_domains.model import ApplicationDomain
from app.assets.model import Asset, AssetType
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_issues import attachments, service
from app.data_issues.model import (
    DataIssue,
    DataIssueEvent,
    DataIssueQualityCondition,
    DataIssueRevision,
)
from app.data_issues.quality import process_quality_result
from app.data_products.model import DataProduct
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.schemas import DataQualityExecutionCreate, DataQualityResultInput
from app.data_quality.service import _ingest_execution
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.source_systems.model import SourceSystem
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.service import update_source_system
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@dataclass
class World:
    db: Session
    client: TestClient
    current: list[User]
    reporter: User
    steward: User
    owner: User
    outsider: User
    domain: Domain
    product: DataProduct
    asset: Asset

    def as_user(self, user: User) -> None:
        # One browser client can exercise each signed-in person's authority.
        self.current[0] = user


@pytest.fixture
def world(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Generator[World, None, None]:
    # Imported fixtures must retain the database safeguard outside this module's test marks.
    if engine.dialect.name != "postgresql" or not (engine.url.database or "").endswith(
        "_test"
    ):
        pytest.skip("requires an isolated PostgreSQL database ending in _test")
    # Service commits stay in one outer rollback; no issue data enters the shared test database.
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_DIRECTORY", str(tmp_path))
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        token = uuid4().hex
        people = [
            User(
                username=f"di-{label}-{token}",
                password="unused",
                email=f"{label}-{token}@example.test",
            )
            for label in ("reporter", "steward", "owner", "outsider")
        ]
        db.add_all(people)
        db.flush()
        reporter, steward, owner, outsider = people
        domain = Domain(
            name=f"Data {token}",
            description="Data issue test",
            functional_owner_id=owner.id,
        )
        db.add(domain)
        db.flush()
        db.add_all(
            [
                UserDomainResponsibility(
                    user_id=steward.id, domain_id=domain.id, role="steward"
                ),
                UserDomainResponsibility(
                    user_id=owner.id, domain_id=domain.id, role="data_domain_owner"
                ),
            ]
        )
        product = DataProduct(
            name=f"Product {token}",
            definition="Existing parent product",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=owner.id,
            domain_id=domain.id,
            certification_status=False,
        )
        asset_type = AssetType(code=token, name=f"Asset type {token}")
        source = SourceSystem(
            code=token,
            name=f"Source {token}",
            source_type="mysql",
            data_domain_id=domain.id,
        )
        db.add_all([product, asset_type, source])
        db.flush()
        asset = Asset(
            asset_type_id=asset_type.id,
            name=f"Asset {token}",
            source_system_id=source.id,
        )
        db.add(asset)
        db.commit()
        current = [reporter]
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: current[0]
        try:
            yield World(
                db,
                TestClient(app),
                current,
                reporter,
                steward,
                owner,
                outsider,
                domain,
                product,
                asset,
            )
        finally:
            app.dependency_overrides.clear()
            transaction.rollback()


def report(
    world: World, *, subject_type: str = "data_product", subject_id: int | None = None
) -> dict:
    # A missing dataset is described on the issue and linked to its existing parent Product.
    response = world.client.post(
        "/data-issues",
        json={
            "title": "Missing policy dataset",
            "description": "The policy dataset is missing",
            "category": "COVERAGE",
            "severity": "high",
            "priority": "medium",
            "data_domain_id": world.domain.id,
            "subjects": [
                {
                    "subject_type": subject_type,
                    "subject_id": subject_id or world.product.id,
                    "role": "PRIMARY",
                }
            ],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_history_details_selects_event_version_not_latest(world: World) -> None:
    # Older events must keep their own text even after another issue edit.
    issue = report(world)
    baseline = world.client.get(f"/data-issues/{issue['id']}/events").json()["items"][0]
    root = f"/data-issues/{issue['id']}"
    first = world.client.get(f"{root}/events/{baseline['id']}")
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["previous_version"] is None
    assert data["current_version"]["revision_number"] == 1
    assert all(change["before"] is None for change in data["changes"])
    assert any(field["value"] == world.domain.name for field in data["captured_fields"])
    assert not any(
        change["field"] in {"id", "created_at", "updated_at", "row_version"}
        for change in data["changes"]
    )
    changed = world.client.patch(
        root,
        json={
            "expected_version": issue["version"],
            "description": "Policy identifiers are duplicated",
            "expected_state": "One unique identifier",
        },
    )
    assert changed.status_code == 200, changed.text
    selected = world.client.get(f"{root}/events").json()["items"][0]
    latest = world.client.patch(
        root,
        json={
            "expected_version": changed.json()["version"],
            "description": "A later unrelated correction",
            "expected_state": None,
        },
    )
    assert latest.status_code == 200, latest.text
    comparison = world.client.get(f"{root}/events/{selected['id']}").json()
    assert comparison["current_version"]["revision_number"] == 2
    assert comparison["previous_version"]["revision_number"] == 1
    assert comparison["previous_version"]["id"] == data["current_version"]["id"]
    description = next(
        row for row in comparison["changes"] if row["field"] == "description"
    )
    assert description["before"] == issue["description"]
    assert description["after"] == "Policy identifiers are duplicated"
    assert description["kind"] == "text"
    newest = world.client.get(f"{root}/events").json()["items"][0]
    removed = world.client.get(f"{root}/events/{newest['id']}").json()
    assert (
        next(row for row in removed["changes"] if row["field"] == "expected_state")[
            "after"
        ]
        is None
    )
    revision = world.client.get(
        f"{root}/revisions/{data['current_version']['id']}"
    ).json()
    assert revision["current_version"]["revision_number"] == 1
    assert revision["previous_version"] is None
    assert world.client.get(f"{root}/events/999999999").status_code == 404
    other = report(world)
    assert (
        world.client.get(
            f"/data-issues/{other['id']}/events/{selected['id']}"
        ).status_code
        == 404
    )


def test_history_details_compares_action_values_by_identity(world: World) -> None:
    # Updating one action cannot be confused with creating or changing another action.
    issue = report(world)
    world.as_user(world.steward)
    root = f"/data-issues/{issue['id']}"
    action = world.client.post(
        f"{root}/actions",
        json={
            "expected_version": issue["version"],
            "title": "Correct policy identifiers",
            "description": "The original action description",
            "assigned_to_id": world.owner.id,
        },
    )
    assert action.status_code == 201, action.text
    current = world.client.get(root).json()
    updated = world.client.patch(
        f"{root}/actions/{action.json()['id']}",
        json={
            "expected_version": current["version"],
            "action_expected_version": action.json()["version"],
            "description": "The corrected action description",
        },
    )
    assert updated.status_code == 200, updated.text
    event = world.client.get(f"{root}/events").json()["items"][0]
    comparison = world.client.get(f"{root}/events/{event['id']}")
    assert comparison.status_code == 200, comparison.text
    changes = comparison.json()["changes"]
    assert len(changes) == 1
    assert changes[0]["field"] == f"actions.{action.json()['id']}.description"
    assert changes[0]["before"] == "The original action description"
    assert changes[0]["after"] == "The corrected action description"
    assert "attachment_ref" not in comparison.text
    fields = comparison.json()["captured_fields"]
    assert any(
        row["field"].endswith(".assigned_to_id")
        and row["value"] == world.owner.username
        for row in fields
    )


def test_history_details_legacy_events_do_not_fabricate_snapshots(world: World) -> None:
    # Imported timeline entries have recorded deltas but cannot pretend to have full earlier versions.
    issue = report(world)
    event = DataIssueEvent(
        issue_id=issue["id"],
        issue_reference=issue["reference"],
        event_type="DEMO_SEED_MANIFEST",
        actor_kind="system",
        occurred_at=datetime.now(UTC).replace(tzinfo=None),
        previous_value={"description": "An old recorded description"},
        new_value={
            "description": "A recorded correction",
            "seed": "history-test",
            "event_ids": [1, 2],
        },
        reason="Imported recorded history",
    )
    world.db.add(event)
    world.db.commit()
    response = world.client.get(f"/data-issues/{issue['id']}/events/{event.id}")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["current_version"] is None and data["previous_version"] is None
    assert data["source"] == "Import"
    assert data["changes"][0]["after"] == "A recorded correction"
    assert any(
        row["label"] == "Imported history events" and row["value"] == "2"
        for row in data["captured_fields"]
    )
    assert any(
        "No version snapshot" in message for message in data["additional_information"]
    )


def test_history_owner_labels_and_invalid_parent_chain(world: World) -> None:
    # Ownership changes retain readable identities, and corrupted lineage is never silently compared.
    issue = report(world)
    root = f"/data-issues/{issue['id']}"
    world.as_user(world.owner)
    for owner in (world.owner, world.steward):
        response = world.client.post(
            f"{root}/assign",
            json={
                "expected_version": issue["version"],
                "owner_id": owner.id,
                "reason": "Confirm the accountable person",
            },
        )
        assert response.status_code == 200, response.text
        issue = response.json()
    event = world.client.get(f"{root}/events").json()["items"][0]
    comparison = world.client.get(f"{root}/events/{event['id']}").json()
    owner_change = next(
        change for change in comparison["changes"] if change["field"] == "owner_id"
    )
    assert owner_change["before"] == world.owner.username
    assert owner_change["after"] == world.steward.username
    corrupt = DataIssueRevision(
        issue_id=issue["id"],
        revision_number=4,
        parent_revision_id=None,
        status="NEW",
        snapshot={"status": "NEW"},
        actor_kind="system",
        change_type="BASELINE",
    )
    world.db.add(corrupt)
    world.db.commit()
    invalid = world.client.get(f"{root}/revisions/{corrupt.id}")
    assert invalid.status_code == 500
    assert "chain is inconsistent" in invalid.json()["detail"]


def test_lifecycle_stage_preserves_final_values_after_later_edits(world: World) -> None:
    # Completed stages include their final same-status refinements, never today's values.
    issue = planning_issue(world)
    root = f"/data-issues/{issue['id']}"
    triage_revision = world.client.get(f"{root}/revisions").json()[0]["id"]
    response = world.client.post(
        f"{root}/complete-planning",
        json={**planning_data(world, issue), "priority": "medium"},
    )
    assert response.status_code == 200, response.text
    issue = response.json()
    response = world.client.patch(
        f"{root}/planning",
        json={"expected_version": issue["version"], "priority": "high"},
    )
    assert response.status_code == 200, response.text
    response = world.client.patch(
        root,
        json={
            "expected_version": response.json()["version"],
            "description": "A later edited problem",
            "expected_state": "A later expected outcome",
        },
    )
    assert response.status_code == 200, response.text
    planned_revision = world.client.get(f"{root}/revisions").json()[0]["id"]
    response = world.client.post(
        f"{root}/start",
        json={"expected_version": response.json()["version"], "reason": "Begin work"},
    )
    assert response.status_code == 200, response.text
    live = response.json()
    revisions = world.client.get(f"{root}/revisions").json()
    for stage, revision_id in (
        ("NEW", revisions[-1]["id"]),
        ("TRIAGE", triage_revision),
        ("PLANNED", planned_revision),
    ):
        response = world.client.get(f"{root}/lifecycle/{stage}")
        assert response.status_code == 200, response.text
        data = response.json()["history"]
        assert data["current_version"]["id"] == revision_id
        fields = {field["field"]: field["value"] for field in data["captured_fields"]}
        if stage == "NEW":
            assert fields["description"] == "The policy dataset is missing"
            assert fields["reference"] == issue["reference"]
        if stage == "TRIAGE":
            assert (
                fields["expected_state"]
                == "Policy identifiers agree across both sources"
            )
            assert "non_quality_issue_type" not in fields
        if stage == "PLANNED":
            assert fields["priority"] == "High"
            assert (
                fields["remediation_approach"]
                == planning_data(world, issue)["remediation_approach"]
            )
            assert any(key.startswith("actions.") for key in fields)
    assert live["priority"] == "high"
    assert live["expected_state"] == "A later expected outcome"
    assert world.client.get(f"{root}/revisions").json() == revisions
    assert world.client.get(root).json() == live
    for stage in ("IN_PROGRESS", "VERIFICATION", "CLOSED"):
        assert world.client.get(f"{root}/lifecycle/{stage}").status_code == 409
    world.as_user(world.outsider)
    assert world.client.get(f"{root}/lifecycle/NEW").status_code == 404


def test_lifecycle_verification_selects_the_completed_attempt_and_respects_reopening(
    world: World,
) -> None:
    # A failed review cannot replace the eventual successful review or leak its attachments into it.
    issue = verification_issue(world)
    root = f"/data-issues/{issue['id']}"
    failed = verify(
        world,
        issue,
        {
            **verification_data(issue),
            "verification_result": "FAILED",
            "verification_notes": "Review failed",
        },
        [("files", ("failed.csv", b"failed", "text/csv"))],
    )
    assert failed.status_code == 200, failed.text
    repaired = world.client.patch(
        root,
        json={
            "expected_version": failed.json()["version"],
            "resolution_summary": "Corrected the remaining discrepancy.",
        },
    )
    assert repaired.status_code == 200, repaired.text
    response = world.client.post(
        f"{root}/submit-for-verification",
        json={"expected_version": repaired.json()["version"], "reason": "Review again"},
    )
    assert response.status_code == 200, response.text
    passed = verify(
        world, response.json(), files=[("files", ("passed.csv", b"passed", "text/csv"))]
    )
    assert passed.status_code == 200, passed.text
    selected = world.client.get(f"{root}/lifecycle/VERIFICATION")
    assert selected.status_code == 200, selected.text
    history = selected.json()["history"]
    assert history["current_version"]["change_type"] == "VERIFIED_AND_CLOSED"
    assert history["current_version"]["status"] == "CLOSED"
    fields = {row["field"]: row["value"] for row in history["captured_fields"]}
    assert fields["verification_result"] == "Passed"
    assert (
        fields["verification_notes"] == verification_data(issue)["verification_notes"]
    )
    assert "passed.csv" in fields.values()
    assert "failed.csv" not in fields.values()
    start = world.client.get(f"{root}/lifecycle/IN_PROGRESS").json()["history"]
    assert start["current_version"]["change_type"] == "EDITED"
    reopened = world.client.post(
        f"{root}/reopen",
        json={
            "expected_version": passed.json()["version"],
            "status": "IN_PROGRESS",
            "reason": "New review",
        },
    )
    assert reopened.status_code == 200, reopened.text
    assert world.client.get(f"{root}/lifecycle/PLANNED").json()["history"] is not None
    closed = world.client.post(
        f"{root}/close",
        json={
            "expected_version": reopened.json()["version"],
            "outcome": "INVALID",
            "reason": "Not an issue",
        },
    )
    assert closed.status_code == 200, closed.text
    assert world.client.get(f"{root}/lifecycle/VERIFICATION").json()["history"] is None


def test_lifecycle_stage_reports_missing_snapshot_and_rejects_current_or_future(
    world: World,
) -> None:
    # A migration baseline is not proof of the originally reported values.
    issue = planning_issue(world)
    root = f"/data-issues/{issue['id']}"
    original = world.db.scalar(
        select(DataIssueRevision).where(
            DataIssueRevision.issue_id == issue["id"],
            DataIssueRevision.change_type == "CREATED",
        )
    )
    assert original is not None
    world.db.connection().execute(
        text("UPDATE data_issue_revision SET change_type = 'BASELINE' WHERE id = :id"),
        {"id": original.id},
    )
    assert world.client.get(f"{root}/lifecycle/NEW").json() == {
        "stage": "NEW",
        "history": None,
    }
    for stage in ("TRIAGE", "PLANNED", "IN_PROGRESS", "VERIFICATION", "CLOSED"):
        assert world.client.get(f"{root}/lifecycle/{stage}").status_code == 409
    assert world.client.get(f"{root}/lifecycle/UNKNOWN").status_code == 422


def triage_data(world: World, issue: dict) -> dict:
    # Each reviewed field differs from intake so persistence cannot pass by returning old values.
    return {
        "expected_version": issue["version"],
        "category": "QUALITY",
        "quality_dimension": "ACCURACY",
        "non_quality_issue_type": None,
        "related_issue_id": None,
        "description": "Reviewed policy data concern",
        "observed_outcome": "Observed policy identifiers do not agree",
        "expected_state": "Policy identifiers agree across both sources",
        "business_impact": "Policy reporting needs manual reconciliation",
        "severity": "critical",
        "data_domain_id": world.domain.id,
        "affected_data_domain_id": world.domain.id,
        "affected_subject": {
            "subject_type": "data_product",
            "subject_id": world.product.id,
            "role": "AFFECTED",
        },
        "suggested_assignee_id": world.steward.id,
    }


def complete(
    world: World, issue: dict, data: dict | None = None, files: list | None = None
) -> Response:
    # The browser sends the typed review as one JSON form part alongside optional files.
    return world.client.post(
        f"/data-issues/{issue['id']}/complete-triage",
        data={
            "data": json.dumps(data if data is not None else triage_data(world, issue))
        },
        files=files,
    )


def planning_data(world: World, issue: dict) -> dict:
    # Submit every editable planning field, including both person and team-owned work.
    return {
        "expected_version": issue["version"],
        "remediation_approach": "Correct policy mappings and verify reconciliation.",
        "data_domain_id": world.domain.id,
        "owner_id": world.owner.id,
        "responsible_team_name": "Data Engineering",
        "priority": "high",
        "target_at": "2026-11-24T12:00:00Z",
        "has_dependencies": True,
        "dependency_description": "Await approved source mapping.",
        "planning_notes": "Agreed with the accountable owner.",
        "actions": [
            {
                "title": "Correct mappings",
                "assigned_team_name": "Data Engineering",
                "target_at": "2026-11-20T12:00:00Z",
            },
            {
                "title": "Validate reconciliation",
                "assigned_to_id": world.steward.id,
                "target_at": "2026-11-24T12:00:00Z",
            },
        ],
    }


def planning_issue(world: World) -> dict:
    # The new planning form follows triage without requiring legacy acceptance metadata.
    issue = report(world)
    world.as_user(world.steward)
    response = complete(world, issue)
    assert response.status_code == 200, response.text
    return response.json()


def verification_issue(world: World) -> dict:
    # Independent review starts only after remediation supplies a resolution summary.
    issue = report(world)
    world.as_user(world.steward)
    for command, values in (
        (
            "triage",
            {"owner_id": world.owner.id, "acceptance_criteria": "All records agree"},
        ),
        ("plan", {"reason": "Agreed plan"}),
        ("start", {"reason": "Work began"}),
    ):
        response = world.client.post(
            f"/data-issues/{issue['id']}/{command}",
            json={"expected_version": issue["version"], **values},
        )
        assert response.status_code == 200, response.text
        issue = response.json()
    response = world.client.patch(
        f"/data-issues/{issue['id']}",
        json={
            "expected_version": issue["version"],
            "resolution_summary": "Mappings repaired and records reconciled.",
        },
    )
    assert response.status_code == 200, response.text
    response = world.client.post(
        f"/data-issues/{issue['id']}/submit-for-verification",
        json={
            "expected_version": response.json()["version"],
            "reason": "Ready for independent verification",
        },
    )
    assert response.status_code == 200, response.text
    world.as_user(world.owner)
    return response.json()


def verification_data(issue: dict) -> dict:
    # All editable fields are submitted together rather than split across descriptive patches.
    return {
        "expected_version": issue["version"],
        "verification_result": "PASSED",
        "verification_method": "DATA_COMPARISON",
        "verification_notes": "Reconciled the repaired records against both sources.",
        "verification_comments": "Reviewed with the accountable data owner.",
        "resolution_summary": "Corrected mappings and reconciled the implemented records.",
    }


def verify(
    world: World, issue: dict, data: dict | None = None, files: list | None = None
) -> Response:
    # Evidence bytes travel in the same multipart completion request as the reviewed decision.
    return world.client.post(
        f"/data-issues/{issue['id']}/complete-verification",
        data={
            "data": json.dumps(data if data is not None else verification_data(issue))
        },
        files=files,
    )


@pytest.mark.parametrize("outcome", ["PASSED", "FAILED"])
@pytest.mark.parametrize("with_files", [False, True])
def test_complete_verification_saves_one_revision_and_optional_files(
    world: World, outcome: str, with_files: bool
) -> None:
    # A complete review preserves every earlier revision and never stores file bytes in MySQL.
    issue = verification_issue(world)
    identity = issue["id"]
    before = world.client.get(f"/data-issues/{identity}/revisions").json()
    before_snapshots = {
        row.id: json.dumps(row.snapshot, sort_keys=True)
        for row in world.db.scalars(
            select(DataIssueRevision).where(DataIssueRevision.issue_id == identity)
        )
    }
    data = {**verification_data(issue), "verification_result": outcome}
    content = b"identifier,result\n1,valid\n"
    response = verify(
        world,
        issue,
        data,
        [("files", ("verification.csv", content, "text/csv"))] if with_files else None,
    )
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["status"] == ("CLOSED" if outcome == "PASSED" else "IN_PROGRESS")
    assert saved["version"] > issue["version"]
    assert saved["resolution_summary"] == (
        data["resolution_summary"] if outcome == "PASSED" else None
    )
    for field in data.keys() - {"expected_version", "resolution_summary"}:
        assert saved[field] == data[field]
    assert saved["closure_outcome"] == ("REMEDIATED" if outcome == "PASSED" else None)
    assert bool(saved["verified_at"]) == (outcome == "PASSED")
    assert bool(saved["closed_at"]) == (outcome == "PASSED")
    assert saved["resolved_at"] == saved["closed_at"]
    assert saved["resolved_by"] == (
        {"id": world.owner.id, "name": world.owner.username}
        if outcome == "PASSED"
        else None
    )
    stored = world.db.get(DataIssue, identity)
    assert stored is not None
    assert stored.closed_by == (world.owner.id if outcome == "PASSED" else None)
    revisions = world.client.get(f"/data-issues/{identity}/revisions").json()
    assert len(revisions) == len(before) + 1
    assert revisions[1:] == before
    assert revisions[0]["revision_number"] == before[0]["revision_number"] + 1
    latest = world.db.get(DataIssueRevision, revisions[0]["id"])
    assert latest is not None and isinstance(latest.snapshot, dict)
    snapshot = latest.snapshot
    assert snapshot["status"] == saved["status"]
    assert revisions[0]["change_type"] == (
        "VERIFIED_AND_CLOSED" if outcome == "PASSED" else "VERIFICATION_REJECTED"
    )
    assert snapshot["resolution_summary"] == saved["resolution_summary"]
    assert snapshot["closed_by"] == stored.closed_by
    assert (
        snapshot["closed_at"] is not None
        if outcome == "PASSED"
        else snapshot["closed_at"] is None
    )
    for field in data.keys() - {"expected_version", "resolution_summary"}:
        assert snapshot[field] == data[field]
    for row_id, original in before_snapshots.items():
        old = world.db.get(DataIssueRevision, row_id)
        assert old is not None
        world.db.refresh(old)
        assert json.dumps(old.snapshot, sort_keys=True) == original
    evidence = world.client.get(f"/data-issues/{identity}/evidence").json()
    assert len(evidence) == int(with_files)
    if with_files:
        row = evidence[0]
        assert row["evidence_type"] == "VERIFICATION"
        assert row["attachment_filename"] == "verification.csv"
        assert row["attachment_media_type"] == "text/csv"
        assert row["attachment_size_bytes"] == len(content)
        assert row["submitted_by"] == world.owner.id
        key = snapshot["evidence"][0]["attachment_ref"]
        assert attachments.attachment_path(key).read_bytes() == content
        download = f"/data-issues/{identity}/evidence/{row['id']}/file"
        assert world.client.get(download).content == content
        world.as_user(world.outsider)
        assert world.client.get(download).status_code == 404
        world.as_user(world.owner)
    # A repeated click cannot add another outcome, revision or attachment.
    assert verify(world, issue, data).status_code == 409
    assert world.client.get(f"/data-issues/{identity}").json() == saved


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("verification_result", "UNKNOWN"),
        ("verification_method", "UNKNOWN"),
        ("verification_notes", "   "),
        ("verification_notes", "n" * 1001),
        ("verification_comments", "c" * 1001),
        ("expected_version", 0),
        ("verified_by", 123),
        ("resolved_by_id", 123),
        ("resolved_by", {"id": 123, "name": "Forged"}),
        ("resolved_at", "2026-01-01T00:00:00Z"),
        ("closed_at", "2026-01-01T00:00:00Z"),
        ("closed_by", 123),
        ("resolution_summary", None),
        ("resolution_summary", ""),
        ("resolution_summary", "   "),
        ("resolution_summary", "s" * 10001),
    ],
)
def test_complete_verification_rejects_invalid_fields(
    world: World, field: str, value: object
) -> None:
    # Validation rejects incomplete or client-forged decisions without retaining evidence.
    issue = verification_issue(world)
    data = {**verification_data(issue), field: value}
    assert verify(world, issue, data).status_code == 422
    assert (
        world.client.get(f"/data-issues/{issue['id']}").json()["version"]
        == issue["version"]
    )


@pytest.mark.parametrize(
    "status", ["NEW", "TRIAGE", "PLANNED", "IN_PROGRESS", "CLOSED"]
)
def test_complete_verification_checks_permission_stage_and_version(
    world: World,
    status: str,
) -> None:
    # Neither a visible reporter nor a manager without verification authority can close work.
    issue = verification_issue(world)
    for actor in (world.reporter, world.steward, world.outsider):
        world.as_user(actor)
        assert verify(world, issue).status_code in (403, 404)
    world.as_user(world.owner)
    assert (
        verify(
            world,
            issue,
            {**verification_data(issue), "expected_version": issue["version"] - 1},
        ).status_code
        == 409
    )
    stored = world.db.get(DataIssue, issue["id"])
    assert stored is not None
    stored.status = status
    world.db.commit()
    current = world.client.get(f"/data-issues/{issue['id']}").json()
    assert verify(world, current).status_code == 409
    assert world.client.get(f"/data-issues/{issue['id']}").json()["status"] == status


def test_resolution_is_explicit_trimmed_and_retained_in_history(world: World) -> None:
    # The earlier handoff never substitutes for a final resolution, and later edits retain its actor/time.
    issue = verification_issue(world)
    data = verification_data(issue)
    data.pop("resolution_summary")
    assert verify(world, issue, data).status_code == 422
    current = world.client.get(f"/data-issues/{issue['id']}").json()
    assert current["version"] == issue["version"]
    assert current["status"] == "VERIFICATION"
    assert current["resolved_at"] is None
    assert current["resolved_by"] is None
    response = verify(
        world, issue, {**data, "resolution_summary": "  Corrected identifiers.  "}
    )
    assert response.status_code == 200, response.text
    closed = response.json()
    assert closed["resolution_summary"] == "Corrected identifiers."
    revision = world.client.get(f"/data-issues/{issue['id']}/revisions").json()[0]
    original = world.db.get(DataIssueRevision, revision["id"])
    assert original is not None
    snapshot = json.dumps(original.snapshot, sort_keys=True)
    patched = world.client.patch(
        f"/data-issues/{issue['id']}",
        json={"expected_version": closed["version"], "title": "Follow-up context"},
    )
    assert patched.status_code == 409, patched.text
    unchanged = world.client.get(f"/data-issues/{issue['id']}").json()
    assert unchanged["resolved_at"] == closed["resolved_at"]
    assert unchanged["resolved_by"] == closed["resolved_by"]
    world.db.refresh(original)
    assert json.dumps(original.snapshot, sort_keys=True) == snapshot
    stage = world.client.get(f"/data-issues/{issue['id']}/lifecycle/VERIFICATION")
    assert stage.status_code == 200, stage.text
    fields = {
        field["field"]: field for field in stage.json()["history"]["captured_fields"]
    }
    assert fields["resolution_summary"]["value"] == "Corrected identifiers."
    assert fields["closed_by"]["label"] == "Resolved by"
    assert fields["closed_by"]["value"] == closed["resolved_by"]["name"]


@pytest.mark.parametrize("failure", ["revision", "commit", "storage"])
def test_complete_verification_rolls_back_files_and_outcome(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str
) -> None:
    # Failures anywhere in retention or version recording must leave the review unsaved.
    from fastapi import HTTPException

    issue = verification_issue(world)
    before = world.client.get(f"/data-issues/{issue['id']}/revisions").json()

    def fail_revision(*args: object, **kwargs: object) -> None:
        raise HTTPException(409, "Simulated revision conflict")

    def fail_commit() -> None:
        raise StaleDataError("Simulated concurrent commit")

    if failure == "revision":
        monkeypatch.setattr(service, "event_for", fail_revision)
    elif failure == "commit":
        monkeypatch.setattr(world.db, "commit", fail_commit)
    else:
        blocked = tmp_path / "not-a-directory"
        blocked.write_text("Unavailable volume")
        monkeypatch.setenv("DATA_ISSUE_EVIDENCE_DIRECTORY", str(blocked))
    response = verify(
        world, issue, files=[("files", ("verification.csv", b"a,b", "text/csv"))]
    )
    assert response.status_code == (503 if failure == "storage" else 409)
    saved = world.client.get(f"/data-issues/{issue['id']}").json()
    assert saved["status"] == "VERIFICATION"
    assert saved["verification_result"] is None
    assert saved["version"] == issue["version"]
    assert world.client.get(f"/data-issues/{issue['id']}/revisions").json() == before
    if failure != "storage":
        assert list(attachments.directory().iterdir()) == []


@pytest.mark.parametrize(
    ("filename", "content", "status"),
    [
        ("unsafe.exe", b"x", 422),
        ("../escape.pdf", b"x", 422),
        ("empty.csv", b"", 422),
        ("large.pdf", b"x" * (10 * 1024 * 1024 + 1), 413),
    ],
)
def test_complete_verification_rejects_bad_evidence(
    world: World, filename: str, content: bytes, status: int
) -> None:
    # Unsafe or oversized evidence cannot partially close an otherwise valid review.
    issue = verification_issue(world)
    assert (
        verify(
            world,
            issue,
            files=[("files", (filename, content, "application/octet-stream"))],
        ).status_code
        == status
    )
    assert not list(attachments.directory().iterdir())
    assert (
        world.client.get(f"/data-issues/{issue['id']}").json()["version"]
        == issue["version"]
    )


def test_complete_verification_bounds_file_count_and_total_body(world: World) -> None:
    # The multipart guard applies the same bounded storage contract as triage.
    issue = verification_issue(world)
    files = [("files", (f"{index}.csv", b"a,b", "text/csv")) for index in range(6)]
    assert verify(world, issue, files=files).status_code == 422
    content = b"x" * (7 * 1024 * 1024)
    files = [("files", (f"{index}.csv", content, "text/csv")) for index in range(3)]
    assert verify(world, issue, files=files).status_code == 413
    assert not list(attachments.directory().iterdir())
    assert (
        world.client.get(f"/data-issues/{issue['id']}").json()["version"]
        == issue["version"]
    )


def test_start_remediation_saves_one_revision_and_preserves_the_plan(
    world: World,
) -> None:
    # Starting the agreed plan changes only lifecycle state, not the reviewed work.
    triaged = planning_issue(world)
    path = f"/data-issues/{triaged['id']}"
    planned_response = world.client.post(
        f"{path}/complete-planning", json=planning_data(world, triaged)
    )
    assert planned_response.status_code == 200
    planned = planned_response.json()
    before = world.client.get(f"{path}/revisions").json()
    previous = world.db.get(DataIssueRevision, before[0]["id"])
    assert previous is not None
    snapshot = json.loads(json.dumps(previous.snapshot))
    actions = world.client.get(f"{path}/actions").json()
    evidence = world.client.get(f"{path}/evidence").json()
    data = {
        "expected_version": planned["version"],
        "reason": "Remediation started from the agreed plan.",
    }
    response = world.client.post(f"{path}/start", json=data)
    assert response.status_code == 200, response.text
    started = response.json()
    assert started["status"] == "IN_PROGRESS"
    assert started["version"] > planned["version"]
    assert "start" not in started["allowed_actions"]
    assert "submit_for_verification" in started["allowed_actions"]
    assert world.client.get(path).json() == started
    for field in (
        "owner",
        "data_domain",
        "remediation_approach",
        "responsible_team_name",
        "priority",
        "target_at",
        "has_dependencies",
        "dependency_description",
        "planning_notes",
    ):
        assert started[field] == planned[field]
    assert world.client.get(f"{path}/actions").json() == actions
    assert world.client.get(f"{path}/evidence").json() == evidence
    revisions = world.client.get(f"{path}/revisions").json()
    assert len(revisions) == len(before) + 1
    latest = world.db.get(DataIssueRevision, revisions[0]["id"])
    assert latest is not None
    assert latest.change_type == latest.status == "IN_PROGRESS"
    assert latest.parent_revision_id == previous.id
    assert latest.reason == data["reason"]
    assert isinstance(latest.snapshot, dict)
    assert latest.snapshot["status"] == "IN_PROGRESS"
    # MySQL reloads timestamp metadata at second precision; reviewed action content stays identical.
    for current, original in zip(
        latest.snapshot["actions"], snapshot["actions"], strict=True
    ):
        assert {
            key: value
            for key, value in current.items()
            if key not in {"created_at", "updated_at"}
        } == {
            key: value
            for key, value in original.items()
            if key not in {"created_at", "updated_at"}
        }
    assert previous.snapshot == snapshot
    events = world.client.get(f"{path}/events").json()["items"]
    starts = [event for event in events if event["event_type"] == "IN_PROGRESS"]
    assert len(starts) == 1
    assert starts[0]["previous_value"] == {"status": "PLANNED"}
    assert starts[0]["new_value"] == {"status": "IN_PROGRESS"}
    assert world.client.post(f"{path}/start", json=data).status_code == 409
    data["expected_version"] = started["version"]
    assert world.client.post(f"{path}/start", json=data).status_code == 409
    assert world.client.get(f"{path}/revisions").json() == revisions


def test_start_remediation_rejects_unreviewed_or_unauthorized_changes(
    world: World,
) -> None:
    # Rejected starts leave the plan and revision history untouched.
    triaged = planning_issue(world)
    path = f"/data-issues/{triaged['id']}"
    assert (
        world.client.post(
            f"{path}/start",
            json={"expected_version": triaged["version"], "reason": "Start"},
        ).status_code
        == 409
    )
    response = world.client.post(
        f"{path}/complete-planning", json=planning_data(world, triaged)
    )
    assert response.status_code == 200
    planned = response.json()
    before = world.client.get(f"{path}/revisions").json()
    data = {"expected_version": planned["version"], "reason": "Start"}
    for actor, status in ((world.reporter, 403), (world.outsider, 404)):
        world.as_user(actor)
        assert world.client.post(f"{path}/start", json=data).status_code == status
    world.as_user(world.steward)
    assert (
        world.client.post(
            f"{path}/start", json={**data, "expected_version": triaged["version"]}
        ).status_code
        == 409
    )
    assert (
        world.client.post(f"{path}/start", json={**data, "reason": ""}).status_code
        == 422
    )
    assert world.client.get(path).json() == planned
    assert world.client.get(f"{path}/revisions").json() == before


def test_start_remediation_rolls_back_if_the_revision_cannot_be_recorded(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A status change must never commit without its immutable revision.
    triaged = planning_issue(world)
    path = f"/data-issues/{triaged['id']}"
    response = world.client.post(
        f"{path}/complete-planning", json=planning_data(world, triaged)
    )
    assert response.status_code == 200
    planned = response.json()
    before = world.client.get(f"{path}/revisions").json()

    def reject_revision(*args: object, **kwargs: object) -> None:
        from fastapi import HTTPException

        world.db.flush()
        raise HTTPException(503, "Revision unavailable")

    monkeypatch.setattr(service, "event_for", reject_revision)
    assert (
        world.client.post(
            f"{path}/start",
            json={"expected_version": planned["version"], "reason": "Start"},
        ).status_code
        == 503
    )
    assert world.client.get(path).json() == planned
    assert world.client.get(f"{path}/revisions").json() == before


def test_complete_planning_saves_all_fields_actions_and_one_revision(
    world: World,
) -> None:
    issue = planning_issue(world)
    path = f"/data-issues/{issue['id']}"
    before = world.client.get(f"{path}/revisions").json()
    previous = world.db.get(DataIssueRevision, before[0]["id"])
    assert previous is not None
    old_snapshot = json.loads(json.dumps(previous.snapshot))
    data = planning_data(world, issue)
    response = world.client.post(f"{path}/complete-planning", json=data)
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["status"] == "PLANNED"
    assert saved["version"] > issue["version"]
    assert saved["owner"]["id"] == world.owner.id
    assert saved["data_domain"]["id"] == world.domain.id
    assert saved["acceptance_criteria"] is None
    for field in (
        "remediation_approach",
        "responsible_team_name",
        "priority",
        "target_at",
        "has_dependencies",
        "dependency_description",
        "planning_notes",
    ):
        assert saved[field] == data[field]
    assert (
        "start" in saved["allowed_actions"] and "plan" not in saved["allowed_actions"]
    )
    assert world.client.get(path).json() == saved
    actions = world.client.get(f"{path}/actions").json()
    assert len(actions) == 2
    assert actions[0]["assigned_team_name"] == "Data Engineering"
    assert actions[0]["assigned_to_id"] is None
    assert actions[1]["assigned_to_id"] == world.steward.id
    assert [row["title"] for row in actions] == [
        row["title"] for row in data["actions"]
    ]
    assert [row["target_at"] for row in actions] == [
        row["target_at"] for row in data["actions"]
    ]
    revisions = world.client.get(f"{path}/revisions").json()
    assert len(revisions) == len(before) + 1
    latest = world.db.get(DataIssueRevision, revisions[0]["id"])
    assert latest is not None and isinstance(latest.snapshot, dict)
    assert latest.parent_revision_id == previous.id
    assert latest.change_type == "PLANNING_COMPLETED"
    assert latest.snapshot["planning_notes"] == data["planning_notes"]
    assert len(latest.snapshot["actions"]) == 2
    assert previous.snapshot == old_snapshot
    assert world.client.post(f"{path}/complete-planning", json=data).status_code == 409
    assert world.client.get(f"{path}/actions").json() == actions


@pytest.mark.parametrize(
    ("override", "status"),
    [
        ({"remediation_approach": " "}, 422),
        ({"planning_notes": "X" * 1001}, 422),
        ({"owner_id": 2**31 - 1}, 422),
        ({"data_domain_id": 2**31 - 1}, 404),
        ({"actions": [{"title": "X" * 256}]}, 422),
        ({"actions": [{"title": "Invalid", "assigned_to_id": 2**31 - 1}]}, 422),
        ({"actions": [{"id": 2**31 - 1, "title": "Other issue action"}]}, 422),
        ({"removed_action_ids": [2**31 - 1]}, 422),
        (
            {
                "actions": [
                    {
                        "title": "Duplicate owner",
                        "assigned_to_id": 1,
                        "assigned_team_name": "Team",
                    }
                ]
            },
            422,
        ),
        ({"removed_action_ids": [1, 1]}, 422),
    ],
)
def test_complete_planning_rejects_invalid_input_without_partial_saves(
    world: World, override: dict, status: int
) -> None:
    issue = planning_issue(world)
    path = f"/data-issues/{issue['id']}"
    revisions = world.client.get(f"{path}/revisions").json()
    data = {**planning_data(world, issue), **override}
    response = world.client.post(f"{path}/complete-planning", json=data)
    assert response.status_code == status, response.text
    assert world.client.get(path).json() == issue
    assert world.client.get(f"{path}/actions").json() == []
    assert world.client.get(f"{path}/revisions").json() == revisions


def test_complete_planning_checks_authority_and_stale_version(world: World) -> None:
    issue = planning_issue(world)
    path = f"/data-issues/{issue['id']}/complete-planning"
    data = planning_data(world, issue)
    world.as_user(world.reporter)
    assert world.client.post(path, json=data).status_code == 403
    world.as_user(world.outsider)
    assert world.client.post(path, json=data).status_code == 404
    world.as_user(world.steward)
    assert (
        world.client.post(
            path, json={**data, "expected_version": issue["version"] - 1}
        ).status_code
        == 409
    )
    world.outsider.is_disabled = True
    world.db.commit()
    assert (
        world.client.post(
            path, json={**data, "owner_id": world.outsider.id}
        ).status_code
        == 422
    )
    saved = world.client.post(
        path, json={**data, "has_dependencies": False, "dependency_description": None}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["has_dependencies"] is False
    assert not saved.json()["blocked"]


def test_complete_planning_rolls_back_all_changes_on_failure(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    issue = planning_issue(world)
    path = f"/data-issues/{issue['id']}"
    before = world.client.get(f"{path}/revisions").json()

    def reject_revision(*_args: object, **_kwargs: object) -> None:
        # A late revision failure must roll back flushed plan fields and child actions too.
        from fastapi import HTTPException

        world.db.flush()
        raise HTTPException(503, "Revision unavailable")

    monkeypatch.setattr(service, "event_for", reject_revision)
    assert (
        world.client.post(
            f"{path}/complete-planning", json=planning_data(world, issue)
        ).status_code
        == 503
    )
    assert world.client.get(path).json() == issue
    assert world.client.get(f"{path}/actions").json() == []
    assert world.client.get(f"{path}/revisions").json() == before


def test_complete_planning_reviews_existing_actions_without_erasing_history(
    world: World,
) -> None:
    issue = planning_issue(world)
    path = f"/data-issues/{issue['id']}"
    identities = []
    for title in ("Retained", "Removed", "Outside this form"):
        version = world.client.get(path).json()["version"]
        row = world.client.post(
            f"{path}/actions", json={"expected_version": version, "title": title}
        ).json()
        identities.append(row["id"])
    issue = world.client.get(path).json()
    data = planning_data(world, issue)
    data["actions"] = [
        {"id": identities[0], "title": "Reviewed", "assigned_team_name": "Operations"}
    ]
    data["removed_action_ids"] = [identities[1]]
    response = world.client.post(f"{path}/complete-planning", json=data)
    assert response.status_code == 200, response.text
    rows = world.client.get(f"{path}/actions").json()
    assert len(rows) == 3
    assert (
        rows[0]["title"] == "Reviewed" and rows[0]["assigned_team_name"] == "Operations"
    )
    assert rows[1]["status"] == "CANCELLED" and rows[1]["cancellation_reason"]
    assert rows[2]["title"] == "Outside this form" and rows[2]["status"] == "TODO"
    # The existing action editor can subsequently replace a saved team with a person.
    updated = world.client.patch(
        f"{path}/actions/{identities[0]}",
        json={
            "expected_version": response.json()["version"],
            "action_expected_version": rows[0]["version"],
            "assigned_to_id": world.owner.id,
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["assigned_team_name"] is None
    assert updated.json()["assigned_to_id"] == world.owner.id


def test_complete_triage_stores_review_files_and_one_immutable_revision(
    world: World,
) -> None:
    issue = report(world)
    previous = world.db.scalar(
        select(DataIssueRevision).where(DataIssueRevision.issue_id == issue["id"])
    )
    assert previous is not None
    assert isinstance(previous.snapshot, dict)
    old_snapshot = dict(previous.snapshot)
    related = report(world)
    data = triage_data(world, issue)
    data["related_issue_id"] = related["id"]
    world.as_user(world.steward)
    content = b"policy,observed,expected\n1,4,5\n"
    response = complete(
        world,
        issue,
        data,
        [
            ("files", ("policy.csv", content, "text/csv")),
            (
                "files",
                ("review.pdf", b"%PDF-1.4\nReview evidence\n%%EOF", "application/pdf"),
            ),
        ],
    )
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["status"] == "TRIAGE"
    assert saved["version"] > issue["version"]
    assert saved["owner"] is None
    for field in (
        "description",
        "observed_outcome",
        "expected_state",
        "business_impact",
        "severity",
        "quality_dimension",
        "non_quality_issue_type",
        "related_issue_id",
        "suggested_assignee_id",
        "category",
    ):
        assert saved[field] == data[field]
    assert {
        (subject["subject_type"], subject["subject_id"])
        for subject in saved["subjects"]
        if subject["role"] == "AFFECTED"
    } == {("data_domain", world.domain.id), ("data_product", world.product.id)}
    assert world.client.get(f"/data-issues/{issue['id']}").json() == saved
    assert "plan" in saved["allowed_actions"]
    revisions = list(
        world.db.scalars(
            select(DataIssueRevision)
            .where(DataIssueRevision.issue_id == issue["id"])
            .order_by(DataIssueRevision.id)
        )
    )
    assert len(revisions) == 2
    assert revisions[0].snapshot == old_snapshot
    assert revisions[1].parent_revision_id == previous.id
    assert revisions[1].change_type == "TRIAGE_COMPLETED"
    assert isinstance(revisions[1].snapshot, dict)
    assert revisions[1].snapshot["observed_outcome"] == data["observed_outcome"]
    evidence = world.client.get(f"/data-issues/{issue['id']}/evidence").json()
    assert len(evidence) == 2
    assert evidence[0]["attachment_filename"] == "policy.csv"
    assert evidence[0]["attachment_size_bytes"] == len(content)
    assert evidence[0]["attachment_media_type"] == "text/csv"
    retained = list(attachments.directory().iterdir())
    assert len(retained) == 2
    assert all(path.name not in {"policy.csv", "review.pdf"} for path in retained)
    assert content in {path.read_bytes() for path in retained}
    download = f"/data-issues/{issue['id']}/evidence/{evidence[0]['id']}/file"
    result = world.client.get(download)
    assert result.content == content
    assert result.headers["x-content-type-options"] == "nosniff"
    assert "attachment" in result.headers["content-disposition"]
    world.as_user(world.outsider)
    assert world.client.get(download).status_code == 404


def test_complete_triage_retains_non_quality_subtype_without_confirming_owner(
    world: World,
) -> None:
    issue = report(world)
    world.as_user(world.steward)
    data = triage_data(world, issue)
    data.update(category="ACCESS", non_quality_issue_type="ACCESS")
    response = complete(world, issue, data)
    assert response.status_code == 200, response.text
    assert response.json()["non_quality_issue_type"] == "ACCESS"
    assert response.json()["quality_dimension"] == "ACCURACY"
    assert response.json()["owner"] is None
    assert complete(world, response.json()).status_code == 409


@pytest.mark.parametrize(
    "filename,content,status",
    [
        ("script.exe", b"no", 422),
        ("../policy.csv", b"no", 422),
        ("empty.csv", b"", 422),
        ("big.csv", b"x" * (attachments.MAX_FILE_BYTES + 1), 413),
    ],
)
def test_complete_triage_rejects_bad_files_without_writes(
    world: World, filename: str, content: bytes, status: int
) -> None:
    issue = report(world)
    world.as_user(world.steward)
    response = complete(
        world,
        issue,
        files=[
            ("files", ("valid.csv", b"a,b\n1,2\n", "text/csv")),
            ("files", (filename, content, "application/octet-stream")),
        ],
    )
    assert response.status_code == status, response.text
    assert list(attachments.directory().iterdir()) == []
    assert world.client.get(f"/data-issues/{issue['id']}").json()["status"] == "NEW"
    assert len(world.client.get(f"/data-issues/{issue['id']}/revisions").json()) == 1


def test_complete_triage_checks_authority_stale_versions_and_references(
    world: World,
) -> None:
    issue = report(world)
    assert complete(world, issue).status_code == 403
    world.as_user(world.outsider)
    assert complete(world, issue).status_code == 404
    world.as_user(world.steward)
    for changes, expected in [
        ({"expected_version": issue["version"] + 1}, 409),
        ({"related_issue_id": issue["id"]}, 422),
        ({"related_issue_id": 9223372036854775807}, 404),
        ({"suggested_assignee_id": world.outsider.id}, 422),
        ({"category": "ACCESS"}, 422),
        ({"quality_dimension": "INVENTED"}, 422),
        ({"observed_outcome": " "}, 422),
        ({"observed_outcome": "x" * 501}, 422),
    ]:
        data = triage_data(world, issue)
        data.update(changes)
        assert complete(world, issue, data).status_code == expected
    assert list(attachments.directory().iterdir()) == []
    assert (
        world.client.get(f"/data-issues/{issue['id']}").json()["version"]
        == issue["version"]
    )


def test_complete_triage_removes_files_when_database_write_fails(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    issue = report(world)
    world.as_user(world.steward)

    def fail_revision(*args: object, **kwargs: object) -> None:
        # A failed revision must roll back both the reviewed concern and retained files.
        from fastapi import HTTPException

        raise HTTPException(409, "Simulated revision conflict")

    monkeypatch.setattr(service, "event_for", fail_revision)
    response = complete(
        world, issue, files=[("files", ("policy.csv", b"a,b", "text/csv"))]
    )
    assert response.status_code == 409
    assert list(attachments.directory().iterdir()) == []
    assert world.client.get(f"/data-issues/{issue['id']}").json()["status"] == "NEW"


def test_complete_triage_reports_storage_failure_without_saving(
    world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    issue = report(world)
    world.as_user(world.steward)
    blocked = tmp_path / "not-a-directory"
    blocked.write_text("Unavailable volume")
    monkeypatch.setenv("DATA_ISSUE_EVIDENCE_DIRECTORY", str(blocked))
    response = complete(
        world, issue, files=[("files", ("policy.csv", b"a,b", "text/csv"))]
    )
    assert response.status_code == 503
    assert "no triage changes were saved" in response.json()["detail"]
    assert world.client.get(f"/data-issues/{issue['id']}").json()["status"] == "NEW"


def test_complete_triage_enforces_file_count_and_total_body_limit(world: World) -> None:
    # Multipart limits reject excess bytes before any retained file or revision is created.
    issue = report(world)
    world.as_user(world.steward)
    too_many = [
        ("files", (f"policy-{index}.csv", b"a,b", "text/csv"))
        for index in range(attachments.MAX_FILES + 1)
    ]
    assert complete(world, issue, files=too_many).status_code == 422
    content = b"x" * (7 * 1024 * 1024)
    too_large = [
        ("files", (f"policy-{index}.csv", content, "text/csv")) for index in range(3)
    ]
    assert complete(world, issue, files=too_large).status_code == 413
    assert list(attachments.directory().iterdir()) == []
    assert world.client.get(f"/data-issues/{issue['id']}").json()["status"] == "NEW"


def test_complete_triage_cleans_files_after_commit_conflict(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A conflict at commit must not leave evidence files from an uncommitted revision.
    issue = report(world)
    world.as_user(world.steward)

    def fail_commit() -> None:
        raise StaleDataError("Simulated concurrent commit")

    monkeypatch.setattr(world.db, "commit", fail_commit)
    response = complete(
        world, issue, files=[("files", ("policy.csv", b"a,b", "text/csv"))]
    )
    assert response.status_code == 409
    assert list(attachments.directory().iterdir()) == []
    assert (
        world.client.get(f"/data-issues/{issue['id']}").json()["version"]
        == issue["version"]
    )
    assert len(world.client.get(f"/data-issues/{issue['id']}/revisions").json()) == 1


def test_reporting_visibility_and_filtered_results(world: World) -> None:
    # Reporters see their issue; unrelated accounts receive no names or counts.
    issue = report(world)
    assert issue["primary_subject"]["subject_id"] == world.product.id
    assert issue["reporter"]["id"] == world.reporter.id
    page = world.client.get(
        "/data-issues",
        params={"subject_type": "data_product", "subject_id": world.product.id},
    ).json()
    assert page["total"] == 1
    assert page["items"][0]["id"] == issue["id"]
    assert world.client.get("/data-issues/summary").json()["total"] == 1
    world.as_user(world.outsider)
    assert world.client.get(f"/data-issues/{issue['id']}").status_code == 404
    assert world.client.get("/data-issues").json()["total"] == 0


def test_issue_detail_and_list_preserve_update_timestamp_precision(
    world: World,
) -> None:
    # Closely spaced changes can occur in the same second, so both views expose the saved instant.
    issue = report(world)
    persisted = world.db.scalar(
        select(DataIssue.updated_at).where(DataIssue.id == issue["id"])
    )
    assert persisted is not None
    expected = persisted.replace(tzinfo=UTC)
    assert datetime.fromisoformat(issue["updated_at"]) == expected

    detail = world.client.get(f"/data-issues/{issue['id']}")
    assert detail.status_code == 200, detail.text
    assert datetime.fromisoformat(detail.json()["updated_at"]) == expected

    listing = world.client.get("/data-issues", params={"sort": "updated"})
    assert listing.status_code == 200, listing.text
    listed = next(row for row in listing.json()["items"] if row["id"] == issue["id"])
    assert datetime.fromisoformat(listed["updated_at"]) == expected


def test_asset_reporting_uses_source_domains_and_links_application_context(
    world: World,
) -> None:
    # Source provenance fixes Data Domain routing when assigned, while Application Domain remains context.
    other_domain = Domain(
        name=f"Other {uuid4().hex}",
        description="Another triage queue",
        functional_owner_id=world.owner.id,
    )
    application_domain = ApplicationDomain(
        name=f"Applications {uuid4().hex}",
        description="Asset application context",
        application_domain_owner_id=world.owner.id,
    )
    world.db.add_all([other_domain, application_domain])
    world.db.flush()
    source = world.db.get(SourceSystem, world.asset.source_system_id)
    assert source is not None
    source.application_domain_id = application_domain.id
    world.db.commit()

    def submit(domain_id: int) -> Response:
        # Exercise the same Asset identity against fixed and enterprise-shared triage routes.
        return world.client.post(
            "/data-issues",
            json={
                "title": "Asset quality concern",
                "description": "The observed result needs investigation",
                "category": "QUALITY",
                "data_domain_id": domain_id,
                "subjects": [
                    {
                        "subject_type": "asset",
                        "subject_id": world.asset.id,
                        "role": "PRIMARY",
                    }
                ],
            },
        )

    # A client cannot reroute a domain-owned Source System to another Data Domain.
    assert submit(other_domain.id).status_code == 422
    owned = submit(world.domain.id)
    assert owned.status_code == 201, owned.text
    subjects = {
        (row["subject_type"], row["subject_id"], row["role"])
        for row in owned.json()["subjects"]
    }
    assert ("asset", world.asset.id, "PRIMARY") in subjects
    assert ("source_system", source.id, "AFFECTED") in subjects
    assert ("application_domain", application_domain.id, "AFFECTED") in subjects

    # Enterprise-shared Sources have no fixed Data Domain, so the reporter chooses triage.
    # Managed updates also refresh the inherited Asset domain used for issue routing.
    admin = User(
        username=f"source-admin-{uuid4().hex}",
        password="unused-test-hash",
        email=f"source-admin-{uuid4().hex}@example.test",
        role="admin",
    )
    world.db.add(admin)
    world.db.flush()
    update_source_system(
        source.id, SourceSystemUpdate(data_domain_id=None), world.db, admin
    )
    shared = submit(other_domain.id)
    assert shared.status_code == 201, shared.text
    assert shared.json()["data_domain"]["id"] == other_domain.id


def test_shared_comments_follow_issue_visibility(world: World) -> None:
    # A reporter can discuss an issue, while unrelated people cannot read or post to its thread.
    issue = report(world)
    path = f"/comments/entities/data_issue/{issue['id']}"
    created = world.client.post(
        path, json={"body": "Please confirm the delivery window."}
    )
    assert created.status_code == 201, created.text
    assert created.json()["entity_type"] == "data_issue"
    assert created.json()["entity_id"] == issue["id"]
    assert world.client.get(path).json()["items"][0]["body"] == (
        "Please confirm the delivery window."
    )
    world.as_user(world.outsider)
    assert world.client.get(path).status_code == 404
    assert world.client.post(path, json={"body": "Hidden"}).status_code == 404
    assert world.client.get(f"/comments/{created.json()['id']}").status_code == 404


def test_initial_review_and_planning_keep_owner_explicit(world: World) -> None:
    # Beginning triage does not claim a person; planning then enforces the confirmed owner and criteria.
    issue = report(world)
    world.as_user(world.steward)
    started = world.client.post(
        f"/data-issues/{issue['id']}/start-triage",
        json={"expected_version": issue["version"]},
    )
    assert started.status_code == 200, started.text
    review = started.json()
    assert review["status"] == "TRIAGE" and review["owner"] is None
    blocked = world.client.post(
        f"/data-issues/{issue['id']}/plan",
        json={"expected_version": review["version"], "reason": "Scope confirmed"},
    )
    assert blocked.status_code == 422
    planned = world.client.post(
        f"/data-issues/{issue['id']}/plan",
        json={
            "expected_version": review["version"],
            "reason": "Scope confirmed",
            "owner_id": world.owner.id,
            "acceptance_criteria": "Dataset available to consumers",
        },
    )
    assert planned.status_code == 200, planned.text
    assert planned.json()["status"] == "PLANNED"
    assert planned.json()["owner"]["id"] == world.owner.id
    changed = world.client.patch(
        f"/data-issues/{issue['id']}/planning",
        json={
            "expected_version": planned.json()["version"],
            "severity": "critical",
            "priority": "high",
        },
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["severity"] == "critical"
    assert changed.json()["priority"] == "high"
    assert world.client.get(f"/data-issues/{issue['id']}").json()["priority"] == "high"
    assert (
        world.client.patch(
            f"/data-issues/{issue['id']}/planning",
            json={"expected_version": planned.json()["version"], "priority": "low"},
        ).status_code
        == 409
    )
    world.as_user(world.outsider)
    assert (
        world.client.patch(
            f"/data-issues/{issue['id']}/planning",
            json={"expected_version": changed.json()["version"], "priority": "low"},
        ).status_code
        == 404
    )
    assert world.client.get("/data-issues/summary").json()["total"] == 0


def test_issue_revisions_capture_field_changes_across_repeated_stages(
    world: World,
) -> None:
    # A complete state survives every edit and stage visit, including a later return to triage.
    issue = report(world)
    identity = issue["id"]
    world.as_user(world.steward)
    edited = world.client.patch(
        f"/data-issues/{identity}",
        json={
            "expected_version": issue["version"],
            "expected_state": "Updated outcome",
        },
    )
    assert edited.status_code == 200, edited.text
    suggested = world.client.patch(
        f"/data-issues/{identity}",
        json={
            "expected_version": edited.json()["version"],
            "suggested_assignee_id": world.owner.id,
        },
    )
    assert suggested.status_code == 200, suggested.text
    started = world.client.post(
        f"/data-issues/{identity}/start-triage",
        json={"expected_version": suggested.json()["version"]},
    )
    assert started.status_code == 200, started.text
    planned = world.client.post(
        f"/data-issues/{identity}/plan",
        json={
            "expected_version": started.json()["version"],
            "reason": "Scope confirmed",
            "owner_id": world.owner.id,
            "acceptance_criteria": "Expected outcome is verified",
        },
    )
    assert planned.status_code == 200, planned.text
    closed = world.client.post(
        f"/data-issues/{identity}/close",
        json={
            "expected_version": planned.json()["version"],
            "outcome": "INVALID",
            "reason": "Review needed",
        },
    )
    assert closed.status_code == 200, closed.text
    reopened = world.client.post(
        f"/data-issues/{identity}/reopen",
        json={
            "expected_version": closed.json()["version"],
            "status": "TRIAGE",
            "reason": "New information",
        },
    )
    assert reopened.status_code == 200, reopened.text
    replanned = world.client.post(
        f"/data-issues/{identity}/plan",
        json={
            "expected_version": reopened.json()["version"],
            "reason": "Reviewed again",
        },
    )
    assert replanned.status_code == 200, replanned.text
    revisions = world.client.get(f"/data-issues/{identity}/revisions")
    assert revisions.status_code == 200
    rows = revisions.json()
    assert [row["status"] for row in rows] == [
        "PLANNED",
        "TRIAGE",
        "CLOSED",
        "PLANNED",
        "TRIAGE",
        "NEW",
        "NEW",
        "NEW",
    ]
    comparison = world.client.get(
        f"/data-issues/{identity}/revisions/{rows[3]['id']}/compare"
    )
    assert comparison.status_code == 200, comparison.text
    changes = {change["field"]: change for change in comparison.json()["changes"]}
    assert changes["owner_id"]["before"] is None
    assert changes["owner_id"]["after"] == world.owner.id
    assert changes["acceptance_criteria"]["after"] == "Expected outcome is verified"
    suggestion_diff = world.client.get(
        f"/data-issues/{identity}/revisions/{rows[5]['id']}/compare"
    ).json()
    assert (
        next(
            change
            for change in suggestion_diff["changes"]
            if change["field"] == "suggested_assignee_id"
        )["after"]
        == world.owner.id
    )
    outcome_diff = world.client.get(
        f"/data-issues/{identity}/revisions/{rows[6]['id']}/compare"
    ).json()
    assert (
        next(
            change
            for change in outcome_diff["changes"]
            if change["field"] == "expected_state"
        )["after"]
        == "Updated outcome"
    )
    assert (
        world.client.get(
            f"/data-issues/{identity}/revisions/{rows[-1]['id']}/compare"
        ).status_code
        == 404
    )


def test_landing_filters_facets_and_export_share_visibility(world: World) -> None:
    # The overview, its counts and CSV all resolve the same authorized issue set.
    issue = report(world)
    base = {"scope": "open", "data_domain_ids": world.domain.id}
    page = world.client.get(
        "/data-issues", params={**base, "search": world.product.name}
    )
    assert page.status_code == 200, page.text
    assert [row["id"] for row in page.json()["items"]] == [issue["id"]]
    assert (
        world.client.get("/data-issues/summary", params=base).json()["unassigned"] == 1
    )
    assert (
        world.client.get("/data-issues", params={**base, "owned_by_me": True}).json()[
            "total"
        ]
        == 0
    )
    world.owner.firstname = "Alex"
    world.owner.lastname = "Morgan"
    world.owner.display_name = "A. Morgan"
    world.db.flush()
    world.as_user(world.steward)
    triage = world.client.post(
        f"/data-issues/{issue['id']}/triage",
        json={
            "expected_version": issue["version"],
            "owner_id": world.owner.id,
            "acceptance_criteria": "The missing dataset is available",
        },
    )
    assert triage.status_code == 200, triage.text
    assert triage.json()["owner"]["name"] == "Alex Morgan"
    world.as_user(world.reporter)
    page = world.client.get("/data-issues", params=base)
    assert page.json()["items"][0]["owner"]["name"] == "Alex Morgan"
    detail = world.client.get(f"/data-issues/{issue['id']}")
    assert detail.json()["owner"]["name"] == "Alex Morgan"
    facets = world.client.get("/data-issues/filter-options").json()
    assert {row["id"] for row in facets["domains"]} == {world.domain.id}
    assert facets["owners"] == [{"id": world.owner.id, "name": "Alex Morgan"}]
    csv = world.client.get("/data-issues/export", params=base)
    assert csv.status_code == 200, csv.text
    assert issue["reference"] in csv.text
    assert "Alex Morgan" in csv.text
    assert "A. Morgan" not in csv.text
    world.as_user(world.outsider)
    assert world.client.get("/data-issues/filter-options").json() == {
        "domains": [],
        "owners": [],
    }
    assert issue["reference"] not in world.client.get("/data-issues/export").text


def test_unclassified_filter_and_csv_formula_escape(world: World) -> None:
    # An undecided category remains discoverable while exported titles stay inert in spreadsheets.
    response = world.client.post(
        "/data-issues",
        json={
            "title": "=SUM(1,1)",
            "description": "A category has not yet been agreed",
            "category": None,
            "data_domain_id": world.domain.id,
            "subjects": [
                {
                    "subject_type": "data_product",
                    "subject_id": world.product.id,
                    "role": "PRIMARY",
                }
            ],
        },
    )
    assert response.status_code == 201, response.text
    assert (
        world.client.get("/data-issues", params={"unclassified": True}).json()["total"]
        == 1
    )
    assert "'=SUM(1,1)" in world.client.get("/data-issues/export").text


def test_lifecycle_stale_version_and_risk_authority(world: World) -> None:
    issue = report(world)
    identity = issue["id"]
    world.as_user(world.steward)
    bad = world.client.post(
        f"/data-issues/{identity}/plan",
        json={"expected_version": issue["version"], "reason": "Too early"},
    )
    assert bad.status_code == 409
    triage = world.client.post(
        f"/data-issues/{identity}/triage",
        json={
            "expected_version": issue["version"],
            "owner_id": world.owner.id,
            "acceptance_criteria": "The missing dataset is available",
        },
    )
    assert triage.status_code == 200, triage.text
    version = triage.json()["version"]
    assert (
        world.client.post(
            f"/data-issues/{identity}/plan",
            json={"expected_version": issue["version"], "reason": "Stale"},
        ).status_code
        == 409
    )
    assert (
        world.client.post(
            f"/data-issues/{identity}/accept-risk",
            json={
                "expected_version": version,
                "rationale": "Accept temporarily",
                "review_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
            },
        ).status_code
        == 403
    )
    world.as_user(world.owner)
    accepted = world.client.post(
        f"/data-issues/{identity}/accept-risk",
        json={
            "expected_version": version,
            "rationale": "Accept temporarily",
            "review_at": (datetime.now(UTC) + timedelta(days=30)).isoformat(),
        },
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["closure_outcome"] == "RISK_ACCEPTED"
    reopened = world.client.post(
        f"/data-issues/{identity}/reopen",
        json={
            "expected_version": accepted.json()["version"],
            "status": "TRIAGE",
            "reason": "Review found an issue",
        },
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["closure_outcome"] is None
    events = world.client.get(f"/data-issues/{identity}/events").json()["items"]
    assert {row["event_type"] for row in events} >= {
        "CREATED",
        "TRIAGED",
        "RISK_ACCEPTED",
        "REOPENED",
    }


def test_atomic_primary_replacement_and_action_queue(world: World) -> None:
    issue = report(world)
    world.as_user(world.steward)
    updated = world.client.patch(
        f"/data-issues/{issue['id']}/subjects/{issue['primary_subject']['id']}",
        params={"expected_version": issue["version"]},
        json={
            "subject_type": "asset",
            "subject_id": world.asset.id,
            "role": "PRIMARY",
        },
    )
    assert updated.status_code == 200, updated.text
    assert (
        world.client.get(f"/data-issues/{issue['id']}/subjects").json()[0][
            "subject_type"
        ]
        == "asset"
    )
    detail = world.client.get(f"/data-issues/{issue['id']}").json()
    action = world.client.post(
        f"/data-issues/{issue['id']}/actions",
        json={
            "expected_version": detail["version"],
            "title": "Prepare dataset",
            "assigned_to_id": world.outsider.id,
        },
    )
    assert action.status_code == 201, action.text
    world.as_user(world.outsider)
    queue = world.client.get(
        "/data-issues/actions", params={"assigned_to_me": True}
    ).json()
    assert queue["total"] == 1
    assert queue["items"][0]["id"] == action.json()["id"]


def test_primary_promotion_is_atomic_after_triage(world: World) -> None:
    # Promoting another subject demotes the old primary within one accepted issue update.
    issue = report(world)
    world.as_user(world.steward)
    affected = world.client.post(
        f"/data-issues/{issue['id']}/subjects",
        params={
            "expected_version": issue["version"],
        },
        json={
            "subject_type": "asset",
            "subject_id": world.asset.id,
            "role": "AFFECTED",
        },
    )
    assert affected.status_code == 201, affected.text
    version = world.client.get(f"/data-issues/{issue['id']}").json()["version"]
    triaged = world.client.post(
        f"/data-issues/{issue['id']}/triage",
        json={
            "expected_version": version,
            "owner_id": world.owner.id,
            "acceptance_criteria": "Asset exists",
        },
    )
    assert triaged.status_code == 200, triaged.text
    promoted = world.client.patch(
        f"/data-issues/{issue['id']}/subjects/{affected.json()['id']}",
        params={
            "expected_version": triaged.json()["version"],
        },
        json={"subject_type": "asset", "subject_id": world.asset.id, "role": "PRIMARY"},
    )
    assert promoted.status_code == 200, promoted.text
    subjects = world.client.get(f"/data-issues/{issue['id']}/subjects").json()
    assert [row["role"] for row in subjects].count("PRIMARY") == 1
    assert (
        world.client.delete(
            f"/data-issues/{issue['id']}/subjects/{promoted.json()['id']}",
            params={
                "expected_version": world.client.get(
                    f"/data-issues/{issue['id']}"
                ).json()["version"],
            },
        ).status_code
        == 409
    )


def test_verification_requires_completed_work_and_evidence(world: World) -> None:
    # A completed engineering action cannot close the governed issue by itself.
    issue = report(world)
    identity = issue["id"]
    world.as_user(world.steward)
    triaged = world.client.post(
        f"/data-issues/{identity}/triage",
        json={
            "expected_version": issue["version"],
            "owner_id": world.owner.id,
            "acceptance_criteria": "The dataset is available",
        },
    ).json()
    planned = world.client.post(
        f"/data-issues/{identity}/plan",
        json={"expected_version": triaged["version"], "reason": "Work approved"},
    ).json()
    started = world.client.post(
        f"/data-issues/{identity}/start",
        json={"expected_version": planned["version"], "reason": "Work began"},
    ).json()
    action_response = world.client.post(
        f"/data-issues/{identity}/actions",
        json={
            "expected_version": started["version"],
            "title": "Publish dataset",
            "assigned_to_id": world.reporter.id,
        },
    )
    assert action_response.status_code == 201, action_response.text
    action = action_response.json()
    current = world.client.get(f"/data-issues/{identity}").json()
    assert (
        world.client.post(
            f"/data-issues/{identity}/submit-for-verification",
            json={"expected_version": current["version"], "reason": "Ready"},
        ).status_code
        == 422
    )
    completed = world.client.patch(
        f"/data-issues/{identity}/actions/{action['id']}",
        json={
            "expected_version": current["version"],
            "action_expected_version": action["version"],
            "status": "DONE",
            "completion_summary": "Published and checked",
        },
    )
    assert completed.status_code == 200, completed.text
    assert (
        world.client.get(f"/data-issues/{identity}").json()["status"] == "IN_PROGRESS"
    )
    current = world.client.get(f"/data-issues/{identity}").json()
    edited = world.client.patch(
        f"/data-issues/{identity}",
        json={
            "expected_version": current["version"],
            "resolution_summary": "Dataset published",
        },
    )
    assert edited.status_code == 200, edited.text
    submitted = world.client.post(
        f"/data-issues/{identity}/submit-for-verification",
        json={
            "expected_version": edited.json()["version"],
            "reason": "Ready for independent review",
        },
    )
    assert submitted.status_code == 200, submitted.text
    assert "reject_verification" not in submitted.json()["allowed_actions"]
    world.as_user(world.owner)
    assert (
        "reject_verification"
        in world.client.get(f"/data-issues/{identity}").json()["allowed_actions"]
    )
    assert (
        world.client.post(
            f"/data-issues/{identity}/verify-and-close",
            json={
                **verification_data(submitted.json()),
            },
        ).status_code
        == 422
    )
    evidence = world.client.post(
        f"/data-issues/{identity}/evidence",
        json={
            "expected_version": submitted.json()["version"],
            "evidence_type": "VERIFICATION",
            "explanation": "The published dataset was reviewed",
            "external_url": "https://example.test/review",
        },
    )
    assert evidence.status_code == 201, evidence.text
    closed = world.client.post(
        f"/data-issues/{identity}/verify-and-close",
        json={
            **verification_data(world.client.get(f"/data-issues/{identity}").json()),
        },
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["closure_outcome"] == "REMEDIATED"


def test_private_subject_does_not_leak_to_issue_domain(world: World) -> None:
    # A private Glossary in another Data Domain stays hidden from issue-domain stewards.
    other = Domain(
        name=f"Other {uuid4().hex}",
        description="Other",
        functional_owner_id=world.outsider.id,
    )
    world.db.add(other)
    world.db.flush()
    glossary = Glossary(
        name=f"Private {uuid4().hex}",
        description="Sensitive",
        domain_id=other.id,
        glossary_owner_id=world.reporter.id,
        status="private",
    )
    world.db.add(glossary)
    world.db.commit()
    issue = report(world, subject_type="glossary", subject_id=glossary.id)
    world.as_user(world.steward)
    assert world.client.get(f"/data-issues/{issue['id']}").status_code == 404
    assert world.client.get("/data-issues").json()["total"] == 0
    assert world.client.get("/data-issues/summary").json()["total"] == 0


def test_event_cursor_returns_every_event_once(world: World) -> None:
    issue = report(world)
    identity = issue["id"]
    world.as_user(world.steward)
    triaged = world.client.post(
        f"/data-issues/{identity}/triage",
        json={
            "expected_version": issue["version"],
            "owner_id": world.owner.id,
            "acceptance_criteria": "Dataset exists",
        },
    ).json()
    world.client.post(
        f"/data-issues/{identity}/plan",
        json={
            "expected_version": triaged["version"],
            "reason": "Plan approved",
        },
    )
    first = world.client.get(
        f"/data-issues/{identity}/events", params={"limit": 2}
    ).json()
    assert first["next_cursor"] is not None
    second = world.client.get(
        f"/data-issues/{identity}/events",
        params={"limit": 2, "cursor": first["next_cursor"]},
    ).json()
    assert len(first["items"] + second["items"]) == 3
    assert len({row["id"] for row in first["items"] + second["items"]}) == 3


def test_cross_domain_owner_and_duplicate_closure_rules(world: World) -> None:
    # An authorized lead may persist a cross-domain owner without changing governance scope.
    first = report(world)
    second = report(world)
    world.as_user(world.owner)
    assigned = world.client.post(
        f"/data-issues/{first['id']}/assign",
        json={
            "expected_version": first["version"],
            "owner_id": world.outsider.id,
            "reason": "Operations owns the remediation",
        },
    )
    assert assigned.status_code == 200, assigned.text
    assert assigned.json()["owner"]["id"] == world.outsider.id
    assert assigned.json()["data_domain"]["id"] == world.domain.id
    invalid = world.client.post(
        f"/data-issues/{first['id']}/close",
        json={
            "expected_version": assigned.json()["version"],
            "outcome": "DUPLICATE",
            "duplicate_of_id": first["id"],
            "reason": "Same issue",
        },
    )
    assert invalid.status_code == 422
    closed = world.client.post(
        f"/data-issues/{first['id']}/close",
        json={
            "expected_version": assigned.json()["version"],
            "outcome": "DUPLICATE",
            "duplicate_of_id": second["id"],
            "reason": "Already tracked",
        },
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["duplicate_of_id"] == second["id"]
    assert (
        world.client.post(
            f"/data-issues/{second['id']}/close",
            json={
                "expected_version": second["version"],
                "outcome": "DUPLICATE",
                "duplicate_of_id": first["id"],
                "reason": "Cycle",
            },
        ).status_code
        == 422
    )


def test_failed_triage_and_stale_edit_leave_no_event(world: World) -> None:
    # Validation failure rolls back both issue fields and timeline changes.
    response = world.client.post(
        "/data-issues",
        json={
            "title": "Unlinked",
            "description": "No catalogue subject yet",
            "category": "QUALITY",
            "severity": "low",
            "priority": "low",
            "data_domain_id": world.domain.id,
        },
    )
    assert response.status_code == 201, response.text
    issue = response.json()
    world.as_user(world.steward)
    bad = world.client.post(
        f"/data-issues/{issue['id']}/triage",
        json={
            "expected_version": issue["version"],
            "owner_id": world.owner.id,
            "acceptance_criteria": "Resolved",
        },
    )
    assert bad.status_code == 422
    assert world.client.get(f"/data-issues/{issue['id']}").json()["status"] == "NEW"
    assert (
        len(world.client.get(f"/data-issues/{issue['id']}/events").json()["items"]) == 1
    )
    stale = world.client.patch(
        f"/data-issues/{issue['id']}",
        json={
            "expected_version": issue["version"] + 1,
            "title": "Changed",
        },
    )
    assert stale.status_code == 409
    assert world.client.get(f"/data-issues/{issue['id']}").json()["title"] == "Unlinked"


def test_search_sort_and_summary_share_visibility(world: World) -> None:
    # Filtered counts describe the same visible population as the paged list.
    first = report(world)
    second = world.client.post(
        "/data-issues",
        json={
            "title": "Contract gap",
            "description": "A usage rule is missing",
            "category": "PRODUCT_CONTRACT",
            "severity": "medium",
            "priority": "high",
            "data_domain_id": world.domain.id,
        },
    )
    assert second.status_code == 201, second.text
    page = world.client.get(
        "/data-issues", params={"search": "Contract gap", "limit": 1}
    ).json()
    summary = world.client.get(
        "/data-issues/summary", params={"search": "Contract gap"}
    ).json()
    assert page["total"] == summary["total"] == 1
    assert page["items"][0]["id"] == second.json()["id"]
    assert (
        world.client.get(
            "/data-issues", params={"reported_by_me": True, "limit": 1}
        ).json()["total"]
        == 2
    )
    assert (
        world.client.get(
            "/data-issues",
            params={"subject_type": "data_product", "subject_id": world.product.id},
        ).json()["total"]
        == 1
    )
    assert first["id"] != second.json()["id"]


def test_quality_result_recurrence_does_not_rewrite_closure(world: World) -> None:
    # Repeated observations reuse one condition; a failure after closure opens another issue.
    db = world.db
    check = DataQualityCheck(
        asset_id=world.asset.id, name="Completeness", severity="high"
    )
    execution = DataQualityExecution(
        execution_status="completed", started_at=datetime.now(UTC).replace(tzinfo=None)
    )
    db.add_all([check, execution])
    db.flush()
    first = DataQualityResult(
        check_id=check.id,
        execution_id=execution.id,
        outcome="fail",
        record_status="archived",
        executed_at=execution.started_at,
    )
    db.add(first)
    db.flush()
    first_issue_id = process_quality_result(db, first.id)
    assert first_issue_id is not None
    assert process_quality_result(db, first.id) == first_issue_id
    condition = db.scalar(
        select(DataIssueQualityCondition).where(
            DataIssueQualityCondition.check_id == check.id
        )
    )
    assert condition is not None
    original = db.get(DataIssue, first_issue_id)
    assert original is not None
    original.status = "CLOSED"
    original.closure_outcome = "INVALID"
    db.flush()
    second_execution = DataQualityExecution(
        execution_status="completed", started_at=datetime.now(UTC).replace(tzinfo=None)
    )
    db.add(second_execution)
    db.flush()
    second = DataQualityResult(
        check_id=check.id,
        execution_id=second_execution.id,
        outcome="fail",
        record_status="archived",
        executed_at=second_execution.started_at,
    )
    db.add(second)
    db.flush()
    second_issue_id = process_quality_result(db, second.id)
    assert second_issue_id not in (None, first_issue_id)
    assert original.closure_outcome == "INVALID"
    assert condition.active_issue_id == second_issue_id
    event = db.scalar(
        select(DataIssueEvent).where(
            DataIssueEvent.issue_id == second_issue_id,
            DataIssueEvent.event_type == "AUTOMATED_REPORT",
        )
    )
    assert event is not None and isinstance(event.new_value, dict)
    assert event.new_value["recurred_from_issue_id"] == first_issue_id


def test_live_quality_ingestion_creates_issue_and_pass_does_not_close(
    world: World,
) -> None:
    # Live execution processing stores the condition alongside the original results.
    db = world.db
    check = DataQualityCheck(asset_id=world.asset.id, name="Validity", severity="high")
    db.add(check)
    db.commit()
    started = datetime.now(UTC)
    _ingest_execution(
        db,
        DataQualityExecutionCreate(
            started_at=started,
            results=[DataQualityResultInput(check_id=check.id, outcome="fail")],
        ),
        actor=None,
        commit=False,
    )
    condition = db.scalar(
        select(DataIssueQualityCondition).where(
            DataIssueQualityCondition.check_id == check.id
        )
    )
    assert condition is not None and condition.active_issue_id is not None
    issue = db.get(DataIssue, condition.active_issue_id)
    assert issue is not None and issue.status == "NEW"
    _ingest_execution(
        db,
        DataQualityExecutionCreate(
            started_at=started + timedelta(seconds=1),
            results=[DataQualityResultInput(check_id=check.id, outcome="pass")],
        ),
        actor=None,
        commit=False,
    )
    db.refresh(issue)
    assert issue.status == "NEW"
    assert condition.active_issue_id == issue.id


def test_concurrent_quality_observations_reuse_one_issue() -> None:
    # Two transactions race on the fingerprint and must converge on one condition and issue.
    token = uuid4().hex
    with Session(engine) as setup:
        user = User(
            username=f"dq-race-{token}",
            password="unused",
            email=f"{token}@example.test",
        )
        setup.add(user)
        setup.flush()
        domain = Domain(
            name=token, description="Concurrent intake", functional_owner_id=user.id
        )
        asset_type = AssetType(code=token, name=token)
        source = SourceSystem(
            code=token, name=token, source_type="mysql", data_domain=domain
        )
        setup.add_all([domain, asset_type, source])
        setup.flush()
        asset = Asset(
            asset_type_id=asset_type.id, name=token, source_system_id=source.id
        )
        setup.add(asset)
        setup.flush()
        check = DataQualityCheck(asset_id=asset.id, name="Concurrent check")
        execution = DataQualityExecution(
            execution_status="completed",
            started_at=datetime.now(UTC).replace(tzinfo=None),
        )
        setup.add_all([check, execution])
        setup.flush()
        result = DataQualityResult(
            check_id=check.id,
            execution_id=execution.id,
            outcome="fail",
            record_status="archived",
            executed_at=execution.started_at,
        )
        setup.add(result)
        setup.commit()
        ids = (
            user.id,
            domain.id,
            asset_type.id,
            source.id,
            asset.id,
            check.id,
            execution.id,
            result.id,
        )

    def observe(result_id: int) -> int | None:
        # Independent sessions exercise the database lock and unique fingerprint.
        with Session(engine) as session:
            issue_id = process_quality_result(session, result_id)
            session.commit()
            return issue_id

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(observe, ids[-1]) for _ in range(2)]
            observed = [future.result(timeout=20) for future in futures]
        assert observed[0] is not None and observed[0] == observed[1]
        with Session(engine) as verify:
            assert (
                verify.scalar(
                    select(DataIssueQualityCondition).where(
                        DataIssueQualityCondition.check_id == ids[5],
                    )
                )
                is not None
            )
            assert (
                verify.scalar(select(DataIssue).where(DataIssue.id == observed[0]))
                is not None
            )
    finally:
        # Only rows created by this disposable-test scenario are removed, in FK order.
        with engine.begin() as cleanup:
            issue_ids = [
                row[0]
                for row in cleanup.exec_driver_sql(
                    "SELECT id FROM data_issue WHERE data_domain_id = %s", (ids[1],)
                ).all()
            ]
            for issue_id in issue_ids:
                cleanup.execute(
                    text(
                        "UPDATE data_issue SET current_revision_id = NULL WHERE id = :issue_id"
                    ),
                    {"issue_id": issue_id},
                )
                cleanup.execute(
                    text(
                        "UPDATE data_issue_revision SET parent_revision_id = NULL WHERE issue_id = :issue_id"
                    ),
                    {"issue_id": issue_id},
                )
                cleanup.execute(
                    text("DELETE FROM data_issue_revision WHERE issue_id = :issue_id"),
                    {"issue_id": issue_id},
                )
                for table in (
                    "data_issue_event",
                    "data_issue_evidence",
                    "data_issue_quality_occurrence",
                    "data_issue_subject",
                    "data_issue_external_link",
                    "data_issue_action",
                ):
                    cleanup.execute(
                        text(f"DELETE FROM {table} WHERE issue_id = :issue_id"),
                        {"issue_id": issue_id},
                    )
            cleanup.execute(
                text(
                    "UPDATE data_issue_quality_condition SET active_issue_id = NULL WHERE check_id = :check_id"
                ),
                {"check_id": ids[5]},
            )
            cleanup.execute(
                text(
                    "DELETE FROM data_issue_quality_condition WHERE check_id = :check_id"
                ),
                {"check_id": ids[5]},
            )
            for table, identifier in (
                ("data_issue", ids[1]),
                ("data_quality_result", ids[7]),
                ("data_quality_execution", ids[6]),
                ("data_quality_check", ids[5]),
                ("asset", ids[4]),
                ("source_system", ids[3]),
                ("asset_type", ids[2]),
                ("domain", ids[1]),
                ("users", ids[0]),
            ):
                column = "data_domain_id" if table == "data_issue" else "id"
                cleanup.execute(
                    text(f"DELETE FROM {table} WHERE {column} = :identifier"),
                    {"identifier": identifier},
                )


def product_intake(world: World, **changes: object) -> dict:
    # The product entry point needs only a title and explanation from its reporter.
    return {
        "title": "Missing data for renewal",
        "description": "The renewal dataset is unavailable",
        "data_domain_id": world.domain.id,
        "subjects": [
            {
                "subject_type": "data_product",
                "subject_id": world.product.id,
                "role": "PRIMARY",
            }
        ],
        **changes,
    }


@pytest.mark.parametrize("suggest", [False, True])
def test_product_intake_persists_routing_suggestion_and_evidence(
    world: World, suggest: bool
) -> None:
    # All intake records and actor receipts persist together; a suggestion never assigns accountability.
    from app.audit.model import AuditRecord
    from app.data_issues.model import DataIssueEvidence, DataIssueSubject

    response = world.client.post(
        "/data-issues",
        json=product_intake(
            world,
            suggested_assignee_id=world.owner.id if suggest else None,
            expected_state="Renewal data is available",
            business_impact="Renewals are delayed",
            evidence_url="https://example.test/evidence",
        ),
    )
    assert response.status_code == 201, response.text
    body = response.json()
    read = world.client.get(f"/data-issues/{body['id']}").json()
    assert {key: value for key, value in read.items() if key != "created_at"} == {
        key: value for key, value in body.items() if key != "created_at"
    }
    assert body["category"] is None and body["owner"] is None
    assert body["reporter"]["id"] == world.reporter.id
    assert body["data_domain"]["id"] == world.domain.id
    assert body["suggested_assignee_id"] == (world.owner.id if suggest else None)
    assert body["origin"] == "MANUAL"
    issue = world.db.get(DataIssue, body["id"])
    assert issue is not None
    assert issue.title == "Missing data for renewal"
    assert issue.expected_state == "Renewal data is available"
    assert issue.business_impact == "Renewals are delayed"
    assert issue.reporter_id == world.reporter.id and issue.owner_id is None
    assert issue.suggested_assignee_id == (world.owner.id if suggest else None)
    subjects = list(
        world.db.scalars(
            select(DataIssueSubject).where(DataIssueSubject.issue_id == issue.id)
        )
    )
    assert len(subjects) == 1
    assert (subjects[0].role, subjects[0].data_product_id) == (
        "PRIMARY",
        world.product.id,
    )
    evidence = world.db.scalar(
        select(DataIssueEvidence).where(DataIssueEvidence.issue_id == issue.id)
    )
    assert (
        evidence is not None
        and evidence.external_url == "https://example.test/evidence"
    )
    event = world.db.scalar(
        select(DataIssueEvent).where(DataIssueEvent.issue_id == issue.id)
    )
    assert (
        event is not None
        and event.event_type == "CREATED"
        and event.actor_id == world.reporter.id
    )
    assert world.db.scalar(
        select(AuditRecord.id).where(
            AuditRecord.object_type == "data_issue",
            AuditRecord.object_id == str(issue.id),
            AuditRecord.user_id == world.reporter.id,
        )
    )


def test_product_candidates_deduplicate_roles_and_search(world: World) -> None:
    # A Product owner who also governs its Domain appears once with both responsibilities.
    url = f"/data-issues/assignment-candidates?data_product_id={world.product.id}"
    rows = world.client.get(url).json()
    assert {row["id"] for row in rows} == {world.owner.id, world.steward.id}
    owner = next(row for row in rows if row["id"] == world.owner.id)
    assert owner["suggested"] is True and len(owner["contexts"]) == 2
    assert any(world.product.name in value for value in owner["contexts"])
    assert any(world.domain.name in value for value in owner["contexts"])
    assert (
        world.client.get(url + "&search=Data%20steward").json()[0]["id"]
        == world.steward.id
    )
    assert (
        world.client.get(url + f"&search={world.owner.username}").json()[0]["id"]
        == world.owner.id
    )
    assert world.client.get(url + "&search=no-such-person").json() == []
    assert len(world.client.get(url + "&limit=1").json()) == 1
    world.owner.is_disabled = True
    world.db.flush()
    assert all(row["id"] != world.owner.id for row in world.client.get(url).json())


@pytest.mark.parametrize(
    "invalid",
    [
        "domain",
        "candidate",
        "product",
        "duplicate",
        "category",
        "length",
        "reporter",
        "disabled",
    ],
)
def test_product_intake_rejects_invalid_input_without_orphans(
    world: World, invalid: str
) -> None:
    # Invalid routing, untrusted people and invalid subjects cannot leave a partial issue.
    payload = product_intake(world)
    if invalid == "domain":
        other = Domain(
            name=uuid4().hex, description="Other", functional_owner_id=world.owner.id
        )
        world.db.add(other)
        world.db.flush()
        payload["data_domain_id"] = other.id
    elif invalid == "candidate":
        payload["suggested_assignee_id"] = world.outsider.id
    elif invalid == "product":
        payload["subjects"][0]["subject_id"] = 2**31 - 1
    elif invalid == "duplicate":
        payload["subjects"] *= 2
    elif invalid == "category":
        payload["category"] = "NOT_SURE"
    elif invalid == "length":
        payload["title"] = "x" * 256
    elif invalid == "reporter":
        payload["reporter_id"] = world.outsider.id
    else:
        world.reporter.is_disabled = True
        world.db.flush()
    response = world.client.post("/data-issues", json=payload)
    assert response.status_code in {403, 404, 422}, response.text
    assert (
        world.db.scalar(select(DataIssue.id).where(DataIssue.title == payload["title"]))
        is None
    )


def test_unclassified_intake_requires_classification_at_triage(world: World) -> None:
    # Domain triage supplies the classification the reporter could not confidently choose.
    created = world.client.post("/data-issues", json=product_intake(world)).json()
    world.as_user(world.steward)
    url = f"/data-issues/{created['id']}/triage"
    command = {
        "expected_version": created["version"],
        "owner_id": world.owner.id,
        "acceptance_criteria": "Dataset available",
    }
    assert world.client.post(url, json=command).status_code == 422
    response = world.client.post(url, json={**command, "category": "COVERAGE"})
    assert response.status_code == 200, response.text
    assert response.json()["category"] == "COVERAGE"
