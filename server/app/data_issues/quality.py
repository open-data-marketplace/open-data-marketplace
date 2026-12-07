"""Transactional intake of existing Data Quality results into recurring issues."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.assets.model import Asset
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
)
from app.data_issues.model import (
    QUALITY_FAILURE_OUTCOMES,
    DataIssue,
    DataIssueEvidence,
    DataIssueQualityCondition,
    DataIssueQualityOccurrence,
    DataIssueSubject,
    quality_fingerprint,
)
from app.data_issues.schemas import QualityDimension
from app.data_issues.service import data_domain_assignment_candidates, event_for
from app.data_quality.model import DataQualityCheck, DataQualityResult

# Recognized check types can suggest a dimension for triage without interpreting free text.
QUALITY_DIMENSIONS_BY_CHECK_TYPE: dict[str, QualityDimension] = {
    "missing_count": "COMPLETENESS",
    "duplicate_count": "UNIQUENESS",
    "freshness": "TIMELINESS",
}

# Lead Data Stewards coordinate triage, with operational stewards and Domain Owners as fallbacks.
TRIAGE_ROLE_ORDER = {"lead_data_steward": 0, "steward": 1, "data_domain_owner": 2}


def process_quality_result(
    db: Session, result_id: int, scope: object | None = None
) -> int | None:
    """Attach one retained measurement; the caller owns the surrounding transaction.

    A failure or error opens an issue when its Asset has an accountable Data Domain.
    Passing observations attach to an open issue as verification evidence; they never
    close it. A later failure after closure opens a new issue and records the prior
    issue identity in the new issue's first event.
    """
    result = db.get(DataQualityResult, result_id)
    if result is None:
        raise ValueError("Data Quality result does not exist")
    check = db.get(DataQualityCheck, result.check_id)
    if check is None:
        raise ValueError("Data Quality check does not exist")
    asset = db.get(Asset, check.asset_id)
    if asset is None:
        raise ValueError("Data Quality Asset does not exist")
    domain_id = asset.effective_domain_id
    if domain_id is None:
        # Enterprise-shared or unassigned Assets cannot invent a Data Domain owner.
        return None
    # Retained results may also be processed later; automatic intake is still a new Quality contribution.
    require_background_contribution(
        db, CA.CREATE, [ContributionScope(CS.DATA_ISSUE, domain_id)]
    )
    fingerprint, canonical = quality_fingerprint(check.id, asset.id, scope or {})
    # The unique fingerprint makes concurrent inserts converge before the row lock.
    statement = insert(DataIssueQualityCondition.__table__).values(
        check_id=check.id,
        asset_id=asset.id,
        fingerprint=fingerprint,
        scope_json=canonical,
    )
    # Lock the winner even on conflict, so a concurrent intake or deletion cannot race the reselect.
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[DataIssueQualityCondition.fingerprint],
            set_={"id": DataIssueQualityCondition.id},
        )
    )
    condition = db.scalar(
        select(DataIssueQualityCondition)
        .where(
            DataIssueQualityCondition.fingerprint == fingerprint,
        )
        .with_for_update()
    )
    assert condition is not None
    existing = db.scalar(
        select(DataIssueQualityOccurrence)
        .where(
            DataIssueQualityOccurrence.condition_id == condition.id,
            DataIssueQualityOccurrence.result_id == result.id,
        )
        .with_for_update()
    )
    if existing is not None:
        return existing.issue_id
    # Reselect after the conflict statement sees its committed winner under READ COMMITTED.
    active = (
        db.get(
            DataIssue,
            condition.active_issue_id,
            with_for_update=True,
            populate_existing=True,
        )
        if condition.active_issue_id
        else None
    )
    if active is not None and active.status != "CLOSED":
        require_background_contribution(
            db, CA.EDIT, [ContributionScope(CS.DATA_ISSUE, active.data_domain_id)]
        )
    previous_id = (
        active.id if active is not None and active.status == "CLOSED" else None
    )
    if active is None or active.status == "CLOSED":
        if check.status != "active" or result.outcome not in QUALITY_FAILURE_OUTCOMES:
            return None
        # A delayed observation from before closure does not represent a new recurrence.
        if (
            active is not None
            and active.closed_at is not None
            and result.executed_at <= active.closed_at
        ):
            return None
        # An evaluation error leaves data quality unknown. Severity reflects the check's configured impact.
        if result.outcome == "error":
            title = "Data Quality evaluation error"
            description = "The Data Quality check could not evaluate the data."
        else:
            title = "Data Quality failure"
            description = (
                "The Data Quality check evaluated the data and reported a failure."
            )
        # A stable tie-break keeps suggestions predictable without confirming ownership.
        suggested = min(
            data_domain_assignment_candidates(db, domain_id),
            key=lambda person: (TRIAGE_ROLE_ORDER[person.role], person.id),
            default=None,
        )
        # A recurrence gets a new identity; the closed predecessor remains untouched.
        issue = DataIssue(
            title=f"{title}: {check.name}"[:255],
            description=description,
            observed_outcome=description,
            category="QUALITY",
            quality_dimension=QUALITY_DIMENSIONS_BY_CHECK_TYPE.get(
                check.check_type or ""
            ),
            severity=check.severity,
            priority=check.severity,
            data_domain_id=domain_id,
            suggested_assignee_id=suggested.id if suggested else None,
            origin="DQ_MONITORING",
        )
        db.add(issue)
        db.flush()
        db.add(DataIssueSubject(issue_id=issue.id, role="PRIMARY", asset_id=asset.id))
        # Pin the reporting measurement, not the mutable current assessment, in the first version.
        db.add(
            DataIssueEvidence(
                issue_id=issue.id,
                evidence_type="INVESTIGATION",
                explanation="The Data Quality observation that opened this issue.",
                result_id=result.id,
            )
        )
        condition.active_issue_id = issue.id
        event_for(
            db,
            issue,
            None,
            "AUTOMATED_REPORT",
            new={
                "check_id": check.id,
                "asset_id": asset.id,
                "condition_id": condition.id,
                "result_id": result.id,
                "outcome": result.outcome,
                "recurred_from_issue_id": previous_id,
            },
        )
        active = issue
    db.add(
        DataIssueQualityOccurrence(
            issue_id=active.id,
            condition_id=condition.id,
            result_id=result.id,
            detected_at=result.executed_at,
        )
    )
    if result.outcome == "pass":
        # A passing result is candidate evidence for a human verifier's decision.
        db.add(
            DataIssueEvidence(
                issue_id=active.id,
                evidence_type="VERIFICATION",
                explanation="The Data Quality check passed after this issue was reported.",
                result_id=result.id,
            )
        )
        event_for(db, active, None, "PASSING_OBSERVATION", new={"result_id": result.id})
    else:
        event_for(
            db,
            active,
            None,
            "QUALITY_OBSERVATION",
            new={"result_id": result.id, "outcome": result.outcome},
        )
    db.flush()
    return active.id
