"""Read-only, business-facing comparisons of stored Data Issue history."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data_issues import service
from app.data_issues.model import (
    SUBJECT_TARGETS,
    DataIssueEvent,
    DataIssueRevision,
)
from app.data_issues.schemas import (
    EventRead,
    HistoryChange,
    HistoryField,
    IssueHistoryDetails,
    IssueStatus,
    LifecycleStageDetails,
)
from app.domains.model import Domain
from app.users.model import User

# These are business fields; storage references, audit bookkeeping and ORM objects stay private.
FIELDS = {
    "title": "Title",
    "description": "Brief description of the issue",
    "observed_outcome": "Observed outcome",
    "expected_state": "Expected outcome",
    "business_impact": "Business impact",
    "status": "Status",
    "category": "Issue type",
    "quality_dimension": "Quality dimension",
    "non_quality_issue_type": "Other issue type",
    "severity": "Severity",
    "priority": "Priority",
    "data_domain_id": "Responsible data domain",
    "owner_id": "Responsible owner",
    "reporter_id": "Reported by",
    "suggested_assignee_id": "Suggested assignee",
    "related_issue_id": "Related issue",
    "root_cause": "Root cause",
    "acceptance_criteria": "Acceptance criteria",
    "resolution_summary": "Resolution summary",
    "remediation_approach": "Remediation approach",
    "responsible_team_name": "Responsible team",
    "target_at": "Target resolution date",
    "has_dependencies": "Dependencies identified",
    "dependency_description": "Dependencies / blockers",
    "planning_notes": "Planning notes",
    "blocked_reason": "Blocked reason",
    "verification_result": "Verification result",
    "verification_method": "Verification method",
    "verification_notes": "Verification notes",
    "verification_comments": "Additional comments",
    "verified_by": "Verified by",
    "verified_at": "Verified at",
    "closed_by": "Closed by",
    "closed_at": "Closed at",
    "closure_outcome": "Closure outcome",
    "duplicate_of_id": "Duplicate of",
    "risk_accepted_by": "Risk accepted by",
    "risk_acceptance_rationale": "Risk acceptance rationale",
    "risk_review_at": "Risk review date",
}
CHILDREN = {
    "actions": (
        "Remediation action",
        {
            "title": "Title",
            "description": "Description",
            "status": "Status",
            "assigned_to_id": "Assigned to",
            "assigned_team_name": "Assigned team",
            "application_domain_id": "Application domain",
            "target_at": "Target date",
            "completion_summary": "Completion summary",
            "cancellation_reason": "Cancellation reason",
            "completed_at": "Completed at",
        },
    ),
    "evidence": (
        "Evidence",
        {
            "evidence_type": "Type",
            "explanation": "Explanation",
            "attachment_filename": "File",
            "external_url": "External URL",
            "submitted_by": "Submitted by",
            "result_id": "Data Quality result",
            "business_term_revision_id": "Business Term version",
        },
    ),
    "subjects": ("Affected entity", {"role": "Role", "entity": "Entity"}),
    "external_links": (
        "External reference",
        {
            "external_system": "System",
            "external_identifier": "Reference",
            "url": "URL",
        },
    ),
}
TEXT = {
    "title",
    "description",
    "observed_outcome",
    "expected_state",
    "business_impact",
    "root_cause",
    "acceptance_criteria",
    "resolution_summary",
    "remediation_approach",
    "planning_notes",
    "dependency_description",
    "verification_notes",
    "verification_comments",
    "completion_summary",
    "cancellation_reason",
    "explanation",
    "risk_acceptance_rationale",
    "blocked_reason",
}
PEOPLE = {
    "owner_id",
    "reporter_id",
    "suggested_assignee_id",
    "verified_by",
    "closed_by",
    "risk_accepted_by",
    "assigned_to_id",
    "submitted_by",
}
CAPTURED = {
    "CREATED": {
        "title",
        "description",
        "data_domain_id",
        "subjects",
        "observed_outcome",
        "expected_state",
        "business_impact",
        "severity",
        "reporter_id",
    },
    "TRIAGE": {
        "category",
        "quality_dimension",
        "non_quality_issue_type",
        "related_issue_id",
        "description",
        "observed_outcome",
        "expected_state",
        "business_impact",
        "severity",
        "data_domain_id",
        "owner_id",
        "suggested_assignee_id",
        "subjects",
        "evidence",
    },
    "PLANN": {
        "remediation_approach",
        "data_domain_id",
        "owner_id",
        "responsible_team_name",
        "priority",
        "target_at",
        "has_dependencies",
        "dependency_description",
        "planning_notes",
        "actions",
    },
    "IN_PROGRESS": {
        "owner_id",
        "priority",
        "target_at",
        "resolution_summary",
    },
    "SUBMITTED_FOR_VERIFICATION": {
        "resolution_summary",
        "acceptance_criteria",
        "expected_state",
        "actions",
    },
    "VERIF": {
        "verification_result",
        "verification_method",
        "verification_notes",
        "verification_comments",
        "acceptance_criteria",
        "expected_state",
        "evidence",
        "resolution_summary",
        "closed_at",
        "closed_by",
    },
    "ASSIGNED": {"owner_id"},
    "ACTION": {"actions"},
    "EVIDENCE": {"evidence"},
}


@dataclass
class Value:
    # Keep identity separate from display text: two people can share a name.
    label: str
    raw: object
    display: str | None
    kind: Literal["text", "date", "value"]


def project(snapshot: dict, resolve: Callable[[str, int], str]) -> dict[str, Value]:
    """Flatten stable child identities into readable fields, excluding bookkeeping."""
    result: dict[str, Value] = {}

    def add(path: str, key: str, label: str, raw: object) -> None:
        # Plain values are formatted deliberately; arbitrary JSON never reaches the dialog.
        kind: Literal["text", "date", "value"] = (
            "text" if key in TEXT else "date" if key.endswith("_at") else "value"
        )
        if raw is None or raw == "":
            display = None
        elif isinstance(raw, bool):
            display = "Yes" if raw else "No"
        elif isinstance(raw, int) and key in {
            "result_id",
            "business_term_revision_id",
        }:
            # Immutable evidence identities are references, not mutable catalogue subjects.
            display = str(raw)
        elif isinstance(raw, int) and (key in PEOPLE or key.endswith("_id")):
            display = resolve(key, raw)
        elif isinstance(raw, (str, int, float)):
            display = str(raw)
            if key in {
                "status",
                "category",
                "quality_dimension",
                "non_quality_issue_type",
                "verification_result",
                "verification_method",
                "closure_outcome",
                "evidence_type",
                "role",
            }:
                display = display.replace("_", " ").capitalize()
            elif key in {
                "status",
                "category",
                "severity",
                "priority",
                "verification_result",
                "role",
            }:
                display = display.capitalize()
        else:
            return
        result[path] = Value(label, raw, display, kind)

    for key, label in FIELDS.items():
        if key in snapshot:
            if snapshot.get("closure_outcome") == "REMEDIATED":
                label = {"closed_at": "Resolved at", "closed_by": "Resolved by"}.get(
                    key, label
                )
            add(key, key, label, snapshot[key])
    for group, (label, definitions) in CHILDREN.items():
        children = snapshot.get(group)
        if not isinstance(children, list):
            continue
        for child in children:
            if not isinstance(child, dict) or not isinstance(child.get("id"), int):
                raise HTTPException(500, "Historical collection identity is invalid")
            name = child.get("title") or child.get("attachment_filename") or label
            if group == "subjects":
                name = next(
                    (
                        resolve(column, child[column])
                        for column in SUBJECT_TARGETS
                        if isinstance(child.get(column), int)
                    ),
                    label,
                )
            heading = f"{label}: {name}" if name != label else label
            for key, caption in definitions.items():
                if key == "entity":
                    for column in SUBJECT_TARGETS:
                        identity = child.get(column)
                        if isinstance(identity, int):
                            add(
                                f"{group}.{child['id']}.entity",
                                column,
                                f"{heading} / {caption}",
                                identity,
                            )
                elif key in child:
                    add(
                        f"{group}.{child['id']}.{key}",
                        key,
                        f"{heading} / {caption}",
                        child[key],
                    )
    return result


def details(
    db: Session,
    actor: User,
    issue_id: int,
    identity: int,
    *,
    revision: bool = False,
    capture_stage: IssueStatus | None = None,
) -> IssueHistoryDetails:
    """Use event linkage and revision order, never today's mutable issue state."""
    service.checked_issue(db, actor, issue_id)
    event = None
    if revision:
        current = db.scalar(
            select(DataIssueRevision).where(
                DataIssueRevision.issue_id == issue_id, DataIssueRevision.id == identity
            )
        )
        if current is None:
            raise HTTPException(404, "Data Issue revision not found")
        event = db.get(DataIssueEvent, current.event_id) if current.event_id else None
    else:
        event = db.scalar(
            select(DataIssueEvent).where(
                DataIssueEvent.issue_id == issue_id, DataIssueEvent.id == identity
            )
        )
        if event is None:
            raise HTTPException(404, "Data Issue event not found")
        linked = list(
            db.scalars(
                select(DataIssueRevision).where(
                    DataIssueRevision.issue_id == issue_id,
                    DataIssueRevision.event_id == event.id,
                )
            )
        )
        if len(linked) > 1:
            raise HTTPException(500, "Historical event has ambiguous version linkage")
        current = linked[0] if linked else None
    previous = None
    if current:
        previous = db.scalar(
            select(DataIssueRevision)
            .where(
                DataIssueRevision.issue_id == issue_id,
                DataIssueRevision.revision_number < current.revision_number,
            )
            .order_by(DataIssueRevision.revision_number.desc())
            .limit(1)
        )
        if (previous.id if previous else None) != current.parent_revision_id:
            raise HTTPException(500, "Historical version chain is inconsistent")
    if event and event.issue_id != issue_id:
        raise HTTPException(500, "Historical event linkage is inconsistent")

    # Old imported events predate snapshots. Their recorded deltas remain honest, bounded evidence.
    messages = []
    if current:
        before = previous.snapshot if previous else {}
        after = current.snapshot
        if previous is None:
            messages.append(
                "This is the first recorded version. Populated values are shown as added."
            )
    else:
        before = event.previous_value if event else {}
        after = event.new_value if event else {}
        messages.append(
            "No version snapshot was recorded for this historical event. Only recorded event values are shown."
        )
    if current and (not isinstance(before, dict) or not isinstance(after, dict)):
        raise HTTPException(500, "Historical version snapshot is invalid")
    if not isinstance(before, dict):
        before = {}
    if not isinstance(after, dict):
        after = {}
    if current and after.get("status", current.status) != current.status:
        raise HTTPException(500, "Historical version status is inconsistent")
    if current is None and event and event.event_type.startswith("ACTION"):
        action_id = after.get("action_id", before.get("action_id"))
        if isinstance(action_id, int):
            before = {"actions": [{"id": action_id, **before}]} if before else {}
            after = {"actions": [{"id": action_id, **after}]} if after else {}

    cache: dict[tuple[str, int], str] = {}

    def resolve(key: str, value: int) -> str:
        # Reuse catalogue authorization and cache labels across the two selected snapshots.
        pair = (key, value)
        if pair in cache:
            return cache[pair]
        if key in PEOPLE:
            person = db.get(User, value)
            name = service._person_name(person) if person else "Unavailable person"
        elif key == "data_domain_id":
            domain = db.get(Domain, value)
            name = domain.name if domain else "Unavailable data domain"
        elif key in {"related_issue_id", "duplicate_of_id"}:
            related = service.checked_issue(db, actor, value)
            name = f"{related.reference}: {related.title}"
        else:
            kind = key.removesuffix("_id")
            try:
                entity = service.target(db, actor, kind, value)
                name = service.target_name(entity, kind, value)
            except HTTPException as error:
                if error.status_code not in {403, 404}:
                    raise
                name = "Unavailable catalogue entity"
        cache[pair] = name
        return name

    old, new = project(before, resolve), project(after, resolve)
    changes = []
    for key in dict.fromkeys([*new, *old]):
        left, right = old.get(key), new.get(key)
        if (left is None or left.display is None) and (
            right is None or right.display is None
        ):
            continue
        if (left.raw if left else None) == (right.raw if right else None):
            continue
        field = right or left
        if field is not None:
            changes.append(
                HistoryChange(
                    field=key,
                    label=field.label,
                    kind=field.kind,
                    before=left.display if left else None,
                    after=right.display if right else None,
                )
            )
    event_type = event.event_type if event else current.change_type if current else ""
    relevant = next(
        (fields for prefix, fields in CAPTURED.items() if prefix in event_type), set()
    )
    changed = {item.field for item in changes}
    captured = [
        HistoryField(field=key, label=value.label, value=value.display, kind=value.kind)
        for key, value in new.items()
        if value.display is not None
        and (
            key in changed
            or key.split(".")[0] in relevant
            or (current and previous is None)
        )
    ]
    if event_type == "IN_PROGRESS" and isinstance(after.get("actions"), list):
        captured.append(
            HistoryField(
                field="action_count",
                label="Remediation action count",
                value=str(len(after["actions"])),
            )
        )
    if "TRIAG" in event_type and after.get("category") is not None:
        captured.append(
            HistoryField(
                field="is_quality",
                label="Is this a data quality issue?",
                value="Yes" if after["category"] == "QUALITY" else "No",
            )
        )
    if "TRIAG" in event_type and "related_issue_id" in after:
        captured.append(
            HistoryField(
                field="is_new",
                label="Is this a new issue?",
                value="No" if after.get("related_issue_id") else "Yes",
            )
        )
    metadata = event.new_value if event and isinstance(event.new_value, dict) else {}
    source = (
        event.actor_kind if event else current.actor_kind if current else ""
    ).capitalize()
    if "seed" in metadata:
        source = "Import"
        messages.append("This event records an imported demo history manifest.")
        for key, label in (
            ("event_ids", "Imported history events"),
            ("action_ids", "Imported actions"),
            ("evidence_ids", "Imported evidence records"),
        ):
            if isinstance(metadata.get(key), list):
                captured.append(
                    HistoryField(field=key, label=label, value=str(len(metadata[key])))
                )
    if capture_stage is not None:
        captured = stage_fields(after, new, capture_stage, before)
    return IssueHistoryDetails(
        event=EventRead(
            id=event.id,
            event_type=event.event_type,
            previous_value=None,
            new_value=None,
            actor_kind=event.actor_kind,
            actor_id=event.actor_id,
            actor_name=event.actor_name,
            occurred_at=service.api_time_required(event.occurred_at),
            reason=event.reason,
        )
        if event
        else None,
        current_version=service._revision_read(current) if current else None,
        previous_version=service._revision_read(previous) if previous else None,
        source=source,
        captured_fields=captured,
        changes=changes,
        additional_information=messages,
    )


STAGE_EVENTS = {
    "NEW": ("CREATED", "AUTOMATED_REPORT"),
    "TRIAGE": ("TRIAGE_STARTED", "TRIAGED", "TRIAGE_COMPLETED", "REOPENED"),
    "PLANNED": ("PLANNED", "PLANNING_COMPLETED", "REOPENED"),
    "IN_PROGRESS": ("IN_PROGRESS", "REOPENED"),
    "VERIFICATION": ("VERIFIED_AND_CLOSED",),
}


def lifecycle_stage(
    db: Session, actor: User, issue_id: int, stage: IssueStatus
) -> LifecycleStageDetails:
    # Stage order governs navigation; missing imported snapshots never become current-state substitutes.
    issue = service.checked_issue(db, actor, issue_id)
    if service.STATUSES.index(stage) >= service.STATUSES.index(issue.status):
        raise HTTPException(409, "Only previous lifecycle stages have historical views")
    query = select(DataIssueRevision).where(
        DataIssueRevision.issue_id == issue_id,
        DataIssueRevision.status == ("CLOSED" if stage == "VERIFICATION" else stage),
    )
    if stage in {"NEW", "VERIFICATION"}:
        # Reporting and completed review retain their special entry/outcome semantics.
        query = query.where(
            DataIssueRevision.change_type.in_(STAGE_EVENTS.get(stage, ()))
        )
    if stage != "NEW":
        # A reopened issue starts a new visit; an old successful review cannot stand in for this visit.
        reopened = db.scalar(
            select(DataIssueRevision)
            .where(
                DataIssueRevision.issue_id == issue_id,
                DataIssueRevision.change_type == "REOPENED",
            )
            .order_by(DataIssueRevision.revision_number.desc())
            .limit(1)
        )
        if reopened is not None and service.STATUSES.index(
            stage
        ) >= service.STATUSES.index(reopened.status):
            query = query.where(
                DataIssueRevision.revision_number >= reopened.revision_number
            )
    order = DataIssueRevision.revision_number
    selected = db.scalar(
        query.order_by(order.asc() if stage == "NEW" else order.desc()).limit(1)
    )
    result = (
        details(db, actor, issue_id, selected.id, revision=True, capture_stage=stage)
        if selected
        else None
    )
    if (
        result
        and result.event
        and selected
        and result.event.event_type != selected.change_type
    ):
        raise HTTPException(500, "Historical stage event linkage is inconsistent")
    return LifecycleStageDetails(stage=stage, history=result)


def stage_fields(
    snapshot: dict, values: dict[str, Value], stage: IssueStatus, previous: dict
) -> list[HistoryField]:
    # Stage views reuse the history projection, but show complete stage fields rather than edit deltas.
    relevant = CAPTURED[
        {
            "NEW": "CREATED",
            "TRIAGE": "TRIAGE",
            "PLANNED": "PLANN",
            "IN_PROGRESS": "IN_PROGRESS",
            "VERIFICATION": "VERIF",
        }[stage]
    ].copy()
    if stage == "NEW":
        relevant.add("evidence")
    if stage == "VERIFICATION":
        relevant.update({"owner_id", "priority", "target_at", "actions"})
    if stage == "IN_PROGRESS":
        relevant.discard("resolution_summary")
    labels = {
        # The completed verification revision is the closure snapshot, not the earlier handoff.
        "closed_at": "Resolved at" if stage == "VERIFICATION" else "Closed at",
        "closed_by": "Resolved by" if stage == "VERIFICATION" else "Closed by",
        "data_domain_id": "Responsible domain"
        if stage == "PLANNED"
        else "Responsible data domain"
        if stage == "TRIAGE"
        else "Affected data domain",
        "category": "Issue category",
        "quality_dimension": "Issue type",
        "non_quality_issue_type": "What type of issue is this?",
        "related_issue_id": "Related to existing issue",
        "has_dependencies": "Dependencies / blockers",
        "dependency_description": "Describe dependencies or blockers",
    }
    previous_evidence = {
        row["id"] for row in previous.get("evidence", []) if isinstance(row, dict)
    }
    actions = {
        row["id"]: row for row in snapshot.get("actions", []) if isinstance(row, dict)
    }
    evidence = {
        row["id"]: row for row in snapshot.get("evidence", []) if isinstance(row, dict)
    }
    captured = []
    for key, value in values.items():
        group = key.split(".")[0]
        if group not in relevant or value.display is None:
            continue
        if stage == "TRIAGE" and (
            (key == "non_quality_issue_type" and snapshot.get("category") == "QUALITY")
            or (key == "quality_dimension" and snapshot.get("category") != "QUALITY")
        ):
            continue
        if key == "dependency_description" and not snapshot.get("has_dependencies"):
            continue
        if group == "actions" and stage == "PLANNED":
            _, identity, column = key.split(".")
            if actions[int(identity)].get("status") == "CANCELLED" or column not in {
                "title",
                "assigned_to_id",
                "assigned_team_name",
                "target_at",
            }:
                continue
        if group == "evidence" and stage == "VERIFICATION":
            identity = int(key.split(".")[1])
            if evidence[identity].get("evidence_type") != "VERIFICATION":
                continue
            if snapshot.get("verification_result") and identity in previous_evidence:
                continue
        captured.append(
            HistoryField(
                field=key,
                label=(
                    value.label.rsplit(" / ", 1)[0]
                    + " / "
                    + {
                        "title": "Action",
                        "assigned_to_id": "Owner",
                        "assigned_team_name": "Owner",
                    }.get(key.split(".")[-1], value.label.rsplit(" / ", 1)[-1])
                    if group == "actions"
                    else labels.get(key, value.label)
                ),
                value=value.display,
                kind=value.kind,
            )
        )
    if stage == "NEW":
        # The issue reference is durable business identity, not a database row number.
        for key, label in (
            ("reference", "Issue ID"),
            ("created_at", "Reported date/time"),
        ):
            if snapshot.get(key):
                captured.insert(
                    0,
                    HistoryField(
                        field=key,
                        label=label,
                        value=str(snapshot[key]),
                        kind="date" if key.endswith("_at") else "value",
                    ),
                )
    if stage == "TRIAGE":
        for key, label, answer in (
            (
                "is_quality",
                "Is this a data quality issue?",
                snapshot.get("category") == "QUALITY",
            ),
            ("is_new", "Is this a new issue?", not snapshot.get("related_issue_id")),
        ):
            if (key == "is_quality" and snapshot.get("category") is None) or (
                key == "is_new" and "related_issue_id" not in snapshot
            ):
                continue
            captured.append(
                HistoryField(field=key, label=label, value="Yes" if answer else "No")
            )
    if stage == "IN_PROGRESS":
        captured.append(
            HistoryField(
                field="action_count",
                label="Remediation actions",
                value=str(len(actions)),
            )
        )
    if stage == "VERIFICATION" and not snapshot.get("verification_result"):
        captured.append(
            HistoryField(
                field="verification_result", label="Verification result", value=None
            )
        )
    return captured
