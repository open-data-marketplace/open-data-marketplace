"""Business revisions remain authoritative across old MySQL read views and no-ops."""

import json
from datetime import UTC, datetime, timedelta
from time import perf_counter
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import event, select

from app.assets.model import Asset, AssetType
from app.audit.capture import UnsupportedMutationError
from app.core.database.session import SessionLocal, engine
from app.data_issues import history, service
from app.data_issues.model import (
    DataIssue,
    DataIssueAction,
    DataIssueQualityCondition,
    DataIssueRevision,
)
from app.data_issues.schemas import (
    ActionCreate,
    ActionPatch,
    CompletePlanningCommand,
    IssueCreate,
    IssuePatch,
    ReasonCommand,
    StartTriageCommand,
    SubjectWrite,
)
from app.data_quality import service as quality_service
from app.data_quality.model import DataQualityAssessment, DataQualityCheck
from app.data_quality.schemas import (
    DataQualityCheckUpdate,
    DataQualityExecutionCreate,
    DataQualityResultInput,
)
from app.data_quality.scoring import ASSESSMENT_FIELDS, load_asset_quality
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)


@pytest.fixture
def issue_world():
    with SessionLocal() as db:
        assert not db.autoflush
        token = uuid4().hex
        actor = User(username=token, password="unused", role="admin", email="")
        db.add(actor)
        db.flush()
        domain = Domain(
            name=token, description="Version tests", functional_owner_id=actor.id
        )
        db.add(domain)
        db.commit()
        issue = service.report_issue(
            db,
            actor,
            IssueCreate(
                title=token,
                description="Original issue",
                category="QUALITY",
                data_domain_id=domain.id,
                subjects=[
                    SubjectWrite(
                        subject_type="data_domain", subject_id=domain.id, role="PRIMARY"
                    )
                ],
            ),
        )
        return actor.id, issue.id


def revisions(db, issue_id):
    return list(
        db.scalars(
            select(DataIssueRevision)
            .where(DataIssueRevision.issue_id == issue_id)
            .order_by(DataIssueRevision.revision_number)
        )
    )


def plan(db, actor, issue_id):
    issue = service.read_issue(db, actor, issue_id)
    issue = service.start_triage(
        db, actor, issue_id, StartTriageCommand(expected_version=issue.version)
    )
    data = CompletePlanningCommand(
        expected_version=issue.version,
        remediation_approach="Original approach",
        data_domain_id=issue.data_domain.id,
        owner_id=actor.id,
        priority="medium",
        target_at=datetime.now(UTC).replace(microsecond=0) + timedelta(days=14),
        has_dependencies=False,
        actions=[],
    )
    return service.complete_planning(db, actor, issue_id, data), data


def test_same_status_plan_and_final_stage(issue_world):
    actor_id, issue_id = issue_world
    with SessionLocal() as db:
        actor = db.get(User, actor_id)
        assert actor is not None
        issue, command = plan(db, actor, issue_id)
        before = revisions(db, issue_id)
        original = before[-1].snapshot
        changed = command.model_copy(
            update={
                "expected_version": issue.version,
                "remediation_approach": "Refined approach",
            }
        )
        updated = service.complete_planning(db, actor, issue_id, changed)
        rows = revisions(db, issue_id)
        assert len(rows) == len(before) + 1
        assert [row.status for row in rows[-2:]] == ["PLANNED", "PLANNED"]
        assert rows[-2].snapshot == original
        compared = history.details(db, actor, issue_id, rows[-1].id, revision=True)
        assert compared.previous_version is not None
        assert compared.previous_version.id == rows[-2].id
        approach = next(
            row for row in compared.changes if row.field == "remediation_approach"
        )
        assert (approach.before, approach.after) == (
            "Original approach",
            "Refined approach",
        )
        service.start_issue(
            db,
            actor,
            issue_id,
            ReasonCommand(
                expected_version=updated.version, reason="Begin reviewed work"
            ),
        )
        stage = history.lifecycle_stage(db, actor, issue_id, "PLANNED")
        assert stage.history is not None and stage.history.current_version is not None
        assert stage.history.current_version.id == rows[-1].id


def test_normalized_noop_and_technical_changes_do_not_version(issue_world):
    actor_id, issue_id = issue_world
    with SessionLocal() as db:
        actor = db.get(User, actor_id)
        assert actor is not None
        issue = service.read_issue(db, actor, issue_id)
        before = len(revisions(db, issue_id))
        service.edit_issue(
            db,
            actor,
            issue_id,
            issue.version,
            IssuePatch(
                expected_version=issue.version, description="  Original issue  "
            ),
        )
        assert len(revisions(db, issue_id)) == before
        row = db.get(DataIssue, issue_id)
        assert row is not None
        row.updated_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()
        assert len(revisions(db, issue_id)) == before


def test_nested_noop_and_revision_immutability(issue_world):
    actor_id, issue_id = issue_world
    with SessionLocal() as db:
        actor = db.get(User, actor_id)
        assert actor is not None
        issue, command = plan(db, actor, issue_id)
        before = revisions(db, issue_id)
        original = before[-1].snapshot
        service.complete_planning(
            db,
            actor,
            issue_id,
            command.model_copy(update={"expected_version": issue.version}),
        )
        assert len(revisions(db, issue_id)) == len(before)
        current = service.read_issue(db, actor, issue_id)
        action = service.add_action(
            db,
            actor,
            issue_id,
            ActionCreate(expected_version=current.version, title="Real work"),
        )
        count = len(revisions(db, issue_id))
        current = service.read_issue(db, actor, issue_id)
        service.update_action(
            db,
            actor,
            issue_id,
            action.id,
            ActionPatch(
                expected_version=current.version,
                action_expected_version=action.version,
                title="  Real work  ",
            ),
        )
        assert len(revisions(db, issue_id)) == count
        assert before[-1].snapshot == original
        identity = before[-1].id
    for remove in (False, True):
        with SessionLocal() as db:
            row = db.get(DataIssueRevision, identity)
            assert row is not None
            with pytest.raises(
                (ValueError, UnsupportedMutationError),
                match="append-only|does not support",
            ):
                if remove:
                    db.delete(row)
                else:
                    row.reason = "Cannot rewrite history"
                db.flush()
            db.rollback()


def test_stale_child_snapshot_and_concurrency(issue_world):
    actor_id, issue_id = issue_world
    with SessionLocal() as stale:
        actor = stale.get(User, actor_id)
        assert actor is not None
        reviewed = service.read_issue(stale, actor, issue_id)
        assert not list(
            stale.scalars(
                select(DataIssueAction).where(DataIssueAction.issue_id == issue_id)
            )
        )
        with SessionLocal() as writer:
            other = writer.get(User, actor_id)
            assert other is not None
            action = service.add_action(
                writer,
                other,
                issue_id,
                ActionCreate(
                    expected_version=reviewed.version, title="Committed nested work"
                ),
            )
        current = service.checked_issue(stale, actor, issue_id, lock=True)
        service.edit_issue(
            stale,
            actor,
            issue_id,
            current.row_version,
            IssuePatch(
                expected_version=current.row_version, description="Reviewed latest"
            ),
        )
        latest = revisions(stale, issue_id)[-1]
        assert isinstance(latest.snapshot, dict)
        assert latest.snapshot["actions"][0]["id"] == action.id
        assert latest.snapshot["actions"][0]["title"] == "Committed nested work"
        with pytest.raises(HTTPException) as conflict:
            service.edit_issue(
                stale,
                actor,
                issue_id,
                reviewed.version,
                IssuePatch(
                    expected_version=reviewed.version, description="Must not win"
                ),
            )
        assert conflict.value.status_code == 409
        saved_action = service.update_action(
            stale,
            actor,
            issue_id,
            action.id,
            ActionPatch(
                expected_version=service.read_issue(stale, actor, issue_id).version,
                action_expected_version=action.version,
                title="Updated nested work",
            ),
        )
        snapshot = revisions(stale, issue_id)[-1].snapshot
        assert isinstance(snapshot, dict)
        assert snapshot["actions"][0]["title"] == saved_action.title


def test_stable_quality_references_and_separate_histories(issue_world, record_property):
    actor_id, manual_issue_id = issue_world
    with SessionLocal() as db:
        actor = db.get(User, actor_id)
        assert actor is not None
        domain_id = service.read_issue(db, actor, manual_issue_id).data_domain.id
        kind = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert kind is not None
        token = uuid4().hex
        source = SourceSystem(
            code=token, name=token, source_type="mysql", data_domain_id=domain_id
        )
        db.add(source)
        db.flush()
        asset = Asset(name=token, asset_type_id=kind.id, source_system_id=source.id)
        db.add(asset)
        db.flush()
        check = DataQualityCheck(asset_id=asset.id, name=token)
        db.add(check)
        db.commit()
        quality_service.create_execution(
            db,
            actor,
            DataQualityExecutionCreate(
                execution_status="completed",
                started_at=datetime.now(UTC),
                results=[DataQualityResultInput(check_id=check.id, outcome="fail")],
            ),
        )
        condition = db.scalars(
            select(DataIssueQualityCondition).where(
                DataIssueQualityCondition.check_id == check.id
            )
        ).one()
        issue_id = condition.active_issue_id
        assert issue_id is not None
        old = [(row.id, row.snapshot) for row in revisions(db, issue_id)]
        assert isinstance(old[0][1], dict)
        result_id = old[0][1]["evidence"][0]["result_id"]
        assert isinstance(result_id, int)
        quality_service.update_check(
            db, actor, check.id, DataQualityCheckUpdate(status="inactive")
        )
        assert load_asset_quality(db, asset.id).total_checks == 0
        assert [(row.id, row.snapshot) for row in revisions(db, issue_id)] == old
        assessments = [
            (row.id, tuple(getattr(row, field) for field in ASSESSMENT_FIELDS))
            for row in db.scalars(
                select(DataQualityAssessment).where(
                    DataQualityAssessment.asset_id == asset.id
                )
            )
        ]
        current = service.read_issue(db, actor, issue_id)
        queries = []

        def capture(_conn, _cursor, statement, _params, _context, _many):
            queries.append(statement)

        event.listen(engine, "before_cursor_execute", capture)
        started = perf_counter()
        try:
            service.edit_issue(
                db,
                actor,
                issue_id,
                current.version,
                IssuePatch(
                    expected_version=current.version,
                    description="Reviewed retained evidence",
                ),
            )
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        record_property("issue_update_query_count", len(queries))
        record_property("issue_update_ms", round((perf_counter() - started) * 1000, 3))
        latest = revisions(db, issue_id)[-1]
        assert isinstance(latest.snapshot, dict)
        assert latest.snapshot["evidence"][0]["result_id"] == result_id
        record_property(
            "issue_snapshot_bytes", len(json.dumps(latest.snapshot).encode())
        )
        record_property("validated_issue_id", issue_id)
        record_property("validated_asset_id", asset.id)
        assert [
            (row.id, tuple(getattr(row, field) for field in ASSESSMENT_FIELDS))
            for row in db.scalars(
                select(DataQualityAssessment).where(
                    DataQualityAssessment.asset_id == asset.id
                )
            )
        ] == assessments
        assert [(row.id, row.snapshot) for row in revisions(db, issue_id)[:-1]] == old
