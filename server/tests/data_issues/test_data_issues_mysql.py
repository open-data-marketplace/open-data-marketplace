"""Exercise Data Issue database rules against the supported MySQL engine."""

from collections.abc import Generator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi.encoders import jsonable_encoder
from sqlalchemy import text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.assets.model import Asset, AssetType
from app.core.database.session import engine
from app.data_issues.model import (
    DataIssue,
    DataIssueAction,
    DataIssueEvent,
    DataIssueEvidence,
    DataIssueQualityCondition,
    DataIssueQualityOccurrence,
    DataIssueSubject,
    quality_fingerprint,
)
from app.data_issues.service import issue_snapshot
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.domains.model import Domain
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def world() -> Generator[tuple[Session, DataIssue, Asset], None, None]:
    # Roll back each scenario so catalogue fixtures cannot leak between tests.
    db = Session(engine)
    try:
        token = uuid4().hex
        user = User(username=token, password="unused", email=f"{token}@example.test")
        db.add(user)
        db.flush()
        domain = Domain(
            name=token, description="Test domain", functional_owner_id=user.id
        )
        asset_type = AssetType(code=token, name=token)
        db.add_all([domain, asset_type])
        db.flush()
        asset = Asset(asset_type_id=asset_type.id, name=token)
        db.add(asset)
        db.flush()
        issue = DataIssue(
            title="Missing field",
            description="A business field is absent",
            category="QUALITY",
            severity="high",
            priority="medium",
            data_domain_id=domain.id,
            origin="MANUAL",
        )
        db.add(issue)
        db.flush()
        yield db, issue, asset
    finally:
        db.rollback()
        db.close()


def rejects(db: Session, row: object) -> None:
    # A savepoint keeps the surrounding fixture available after an expected rejection.
    with pytest.raises(DBAPIError):
        with db.begin_nested():
            db.add(row)
            db.flush()


def test_reference_and_foreign_keys(world: tuple[Session, DataIssue, Asset]) -> None:
    # Issue references stay unique and invalid catalogue or assignee identities are rejected.
    db, issue, asset = world
    assert issue.reference.startswith("DI-")
    assert len(issue.reference) == 35
    rejects(
        db,
        DataIssue(
            reference=issue.reference,
            title="Collision",
            description="Duplicate reference",
            category="QUALITY",
            severity="high",
            priority="high",
            data_domain_id=issue.data_domain_id,
            origin="API",
        ),
    )
    rejects(
        db, DataIssueSubject(issue_id=issue.id, role="AFFECTED", asset_id=2**31 - 1)
    )
    rejects(
        db, DataIssueAction(issue_id=issue.id, title="Assign", assigned_to_id=2**31 - 1)
    )
    assert asset.id is not None


def test_triage_fields_and_attachment_metadata_are_retained(
    world: tuple[Session, DataIssue, Asset],
) -> None:
    # Triage stores observations independently without assigning ownership or planning work.
    db, issue, _asset = world
    related = DataIssue(
        title="Related concern",
        description="A related issue, not a duplicate",
        category="GOVERNANCE",
        severity="medium",
        priority="medium",
        data_domain_id=issue.data_domain_id,
        origin="MANUAL",
    )
    db.add(related)
    db.flush()
    issue.observed_outcome = "The reconciliation contains missing identifiers."
    issue.quality_dimension = "COMPLETENESS"
    issue.non_quality_issue_type = "METADATA"
    issue.related_issue_id = related.id
    evidence = DataIssueEvidence(
        issue_id=issue.id,
        evidence_type="INVESTIGATION",
        explanation="Reporter-provided reconciliation",
        attachment_ref="test-evidence/reconciliation.csv",
        attachment_filename="reconciliation.csv",
        attachment_media_type="text/csv",
        attachment_size_bytes=2**32,
    )
    db.add(evidence)
    db.flush()
    db.expire_all()
    assert issue.description == "A business field is absent"
    assert issue.observed_outcome == "The reconciliation contains missing identifiers."
    assert issue.quality_dimension == "COMPLETENESS"
    assert issue.non_quality_issue_type == "METADATA"
    assert issue.related_issue_id == related.id
    assert issue.duplicate_of_id is None
    assert issue.status == "NEW"
    assert issue.owner_id is None
    assert evidence.attachment_filename == "reconciliation.csv"
    assert evidence.attachment_media_type == "text/csv"
    assert evidence.attachment_size_bytes == 2**32
    # New revisions include the new fields automatically; old snapshots are not rewritten.
    snapshot = issue_snapshot(db, issue)
    assert snapshot["observed_outcome"] == issue.observed_outcome
    assert snapshot["quality_dimension"] == "COMPLETENESS"
    assert snapshot["non_quality_issue_type"] == "METADATA"
    assert snapshot["related_issue_id"] == related.id
    assert snapshot["evidence"] == jsonable_encoder(
        [
            {
                column.name: getattr(evidence, column.name)
                for column in DataIssueEvidence.__table__.columns
            }
        ]
    )


def test_triage_database_constraints(world: tuple[Session, DataIssue, Asset]) -> None:
    # MySQL enforces related identities, supported classifications and nonnegative file sizes.
    db, issue, _asset = world
    for statement in (
        "UPDATE data_issue SET related_issue_id = 9223372036854775807 WHERE id = :id",
        "UPDATE data_issue SET quality_dimension = 'INVALID' WHERE id = :id",
        "UPDATE data_issue SET non_quality_issue_type = 'INVALID' WHERE id = :id",
    ):
        with pytest.raises(DBAPIError), db.begin_nested():
            db.connection().execute(text(statement), {"id": issue.id})
    rejects(
        db,
        DataIssueEvidence(
            issue_id=issue.id,
            evidence_type="INVESTIGATION",
            explanation="Invalid attachment size",
            attachment_size_bytes=-1,
        ),
    )
    # Zero-byte evidence metadata and older evidence without metadata remain representable.
    db.add_all(
        [
            DataIssueEvidence(
                issue_id=issue.id,
                evidence_type="INVESTIGATION",
                explanation="Empty evidence file",
                attachment_size_bytes=0,
            ),
            DataIssueEvidence(
                issue_id=issue.id,
                evidence_type="LINK",
                explanation="Legacy link evidence",
                external_url="https://example.test/evidence",
            ),
        ]
    )
    db.flush()


def test_subject_target_and_primary_rules(
    world: tuple[Session, DataIssue, Asset],
) -> None:
    # A subject names one catalogue identity, and triage can select only one primary.
    db, issue, asset = world
    rejects(db, DataIssueSubject(issue_id=issue.id, role="AFFECTED"))
    rejects(
        db,
        DataIssueSubject(
            issue_id=issue.id,
            role="AFFECTED",
            asset_id=asset.id,
            data_domain_id=issue.data_domain_id,
        ),
    )
    db.add(DataIssueSubject(issue_id=issue.id, role="PRIMARY", asset_id=asset.id))
    db.add(
        DataIssueSubject(
            issue_id=issue.id, role="AFFECTED", data_domain_id=issue.data_domain_id
        )
    )
    db.flush()
    rejects(
        db,
        DataIssueSubject(
            issue_id=issue.id, role="PRIMARY", data_domain_id=issue.data_domain_id
        ),
    )
    rejects(
        db,
        DataIssueSubject(
            issue_id=issue.id, role="AFFECTED", data_domain_id=issue.data_domain_id
        ),
    )


def test_condition_and_occurrence_are_idempotent(
    world: tuple[Session, DataIssue, Asset],
) -> None:
    # A recurring condition and an individual observation each keep one durable identity.
    db, issue, asset = world
    check = DataQualityCheck(asset_id=asset.id, name="Completeness")
    execution = DataQualityExecution(
        execution_status="completed", started_at=datetime.now(UTC).replace(tzinfo=None)
    )
    db.add_all([check, execution])
    db.flush()
    result = DataQualityResult(
        check_id=check.id,
        execution_id=execution.id,
        outcome="fail",
        record_status="archived",
        executed_at=execution.started_at,
    )
    db.add(result)
    db.flush()
    fingerprint, scope = quality_fingerprint(
        check.id, asset.id, {"partition": "north", "date": "2026-01-01"}
    )
    same, _ = quality_fingerprint(
        check.id, asset.id, {"date": "2026-01-01", "partition": "north"}
    )
    assert fingerprint == same
    condition = DataIssueQualityCondition(
        check_id=check.id,
        asset_id=asset.id,
        fingerprint=fingerprint,
        scope_json=scope,
        active_issue_id=issue.id,
    )
    db.add(condition)
    db.flush()
    rejects(
        db,
        DataIssueQualityCondition(
            check_id=check.id,
            asset_id=asset.id,
            fingerprint=fingerprint,
            scope_json=scope,
        ),
    )
    db.add(
        DataIssueQualityOccurrence(
            issue_id=issue.id,
            condition_id=condition.id,
            result_id=result.id,
            detected_at=result.executed_at,
        )
    )
    db.flush()
    rejects(
        db,
        DataIssueQualityOccurrence(
            issue_id=issue.id,
            condition_id=condition.id,
            result_id=result.id,
            detected_at=result.executed_at,
        ),
    )


def test_evidence_action_must_belong_to_issue(
    world: tuple[Session, DataIssue, Asset],
) -> None:
    # Evidence cannot be attributed to work on a different issue.
    db, issue, _asset = world
    other = DataIssue(
        title="Other",
        description="Other issue",
        category="QUALITY",
        severity="low",
        priority="low",
        data_domain_id=issue.data_domain_id,
        origin="API",
    )
    db.add(other)
    db.flush()
    action = DataIssueAction(issue_id=other.id, title="Fix")
    db.add(action)
    db.flush()
    rejects(
        db,
        DataIssueEvidence(
            issue_id=issue.id,
            action_id=action.id,
            evidence_type="note",
            explanation="Wrong issue",
        ),
    )


def test_issue_version_rejects_stale_write(
    world: tuple[Session, DataIssue, Asset],
) -> None:
    # A later issue version prevents a stale editor from overwriting it.
    db, issue, _asset = world
    # A direct version advance emulates another editor's committed update.
    db.connection().execute(
        update(DataIssue)
        .where(DataIssue.id == issue.id)
        .values(row_version=issue.row_version + 1),
        execution_options={"synchronize_session": False},
    )
    issue.title = "Revised"
    with pytest.raises(StaleDataError):
        with db.begin_nested():
            db.flush()


def test_action_version_rejects_stale_write(
    world: tuple[Session, DataIssue, Asset],
) -> None:
    # Remediation work has its own concurrency boundary.
    db, issue, _asset = world
    action = DataIssueAction(issue_id=issue.id, title="Fix")
    db.add(action)
    db.flush()
    db.connection().execute(
        update(DataIssueAction)
        .where(DataIssueAction.id == action.id)
        .values(row_version=action.row_version + 1),
        execution_options={"synchronize_session": False},
    )
    action.title = "Revise"
    with pytest.raises(StaleDataError):
        db.flush()


def test_issue_events_are_append_only(world: tuple[Session, DataIssue, Asset]) -> None:
    # Application sessions preserve the decision timeline after insertion.
    db, issue, _asset = world
    event = DataIssueEvent(
        issue_id=issue.id,
        issue_reference=issue.reference,
        event_type="CREATED",
        actor_kind="user",
        actor_id=None,
        occurred_at=datetime.now(UTC).replace(tzinfo=None),
    )
    db.add(event)
    db.flush()
    with pytest.raises(ValueError, match="cannot be updated or deleted"):
        db.execute(
            update(DataIssueEvent)
            .where(DataIssueEvent.id == event.id)
            .values(reason="edited")
        )
