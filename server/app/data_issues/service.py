"""Checked Data Issue workflows, visibility and bounded read projections."""

import csv
import hashlib
import json
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from io import StringIO
from uuid import UUID

from fastapi import HTTPException, UploadFile
from fastapi.encoders import jsonable_encoder
from sqlalchemy import and_, case, exists, func, literal, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.orm.exc import StaleDataError

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.assets.model import Asset
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.authorization.agent_scope import scoped_agent_session
from app.authorization.contribution_capabilities import (
    availability,
    contributing_domains,
)
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contribution_catalogue import ContributionSubject
from app.authorization.contribution_catalogue import ContributionSubject as CS
from app.authorization.contributions import (
    ContributionScope,
    require_contribution,
    require_resource_contribution,
)
from app.authorization.domain_scope import responsibility_in_domain
from app.authorization.principal import AgentPrincipal, ApplicationPrincipal, Principal
from app.business_terms.models.revision import BusinessTermRevision
from app.business_terms.models.term import BusinessTerm
from app.business_terms.service import readable_term
from app.core.database.expressions import catalogue_text
from app.data_issues.attachments import store_files
from app.data_issues.authorization import DataIssuePermission as IssuePermission
from app.data_issues.authorization import issue_rights
from app.data_issues.indexing import register as register_semantic_indexing
from app.data_issues.model import (
    QUALITY_FAILURE_OUTCOMES,
    SUBJECT_TARGETS,
    DataIssue,
    DataIssueAction,
    DataIssueEvent,
    DataIssueEvidence,
    DataIssueExternalLink,
    DataIssueQualityOccurrence,
    DataIssueRevision,
    DataIssueSubject,
)
from app.data_issues.schemas import (
    ActionCreate,
    ActionPatch,
    ActionQueuePage,
    ActionRead,
    AssignCommand,
    AssignmentCandidate,
    BlockCommand,
    CloseCommand,
    CompletePlanningCommand,
    CompleteTriageCommand,
    CompleteVerificationCommand,
    EventPage,
    EventRead,
    EvidenceCreate,
    EvidenceRead,
    ExternalLinkCreate,
    ExternalLinkRead,
    IssueCreate,
    IssueDetail,
    IssueFieldChange,
    IssueFilterOptions,
    IssueListItem,
    IssueOptions,
    IssuePage,
    IssuePatch,
    IssueRevisionComparison,
    IssueRevisionRead,
    IssueSummary,
    PlanCommand,
    PlanningPatch,
    ReasonCommand,
    RefSummary,
    ReopenCommand,
    RiskCommand,
    StartTriageCommand,
    SubjectRead,
    SubjectWrite,
    TriageCommand,
)
from app.data_products.model import DataProduct
from app.data_quality.model import DataQualityCheck, DataQualityResult
from app.data_use_contracts.models import DataUseContract
from app.domains.model import Domain
from app.external_agents.issue_principal import IssueAgentPrincipal
from app.external_agents.model import ExternalAgent, ExternalApplication
from app.external_agents.permissions import require_tool
from app.external_applications import issue_scope
from app.external_applications.issue_scope import API_ISSUE_ACTORS
from app.glossaries.model import Glossary
from app.glossaries.repository import reference_visibility_clause, restrict_to_visible
from app.glossaries.service import get_readable_glossary
from app.source_systems.model import SourceSystem
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

IssueActor = Principal | ApplicationPrincipal

TARGET_MODELS = {
    "asset": Asset,
    "data_product": DataProduct,
    "business_term": BusinessTerm,
    "glossary": Glossary,
    "data_domain": Domain,
    "application_domain": ApplicationDomain,
    "source_system": SourceSystem,
    "use_case": UseCase,
    "data_use_contract": DataUseContract,
}
# Every issue write path shares this listener, so the semantic index follows all commits.
register_semantic_indexing()

STATUSES = ("NEW", "TRIAGE", "PLANNED", "IN_PROGRESS", "VERIFICATION", "CLOSED")
CATEGORIES = (
    "QUALITY",
    "COVERAGE",
    "SEMANTICS",
    "GOVERNANCE",
    "PRODUCT_CONTRACT",
    "ACCESS",
)
SEVERITIES = ("low", "medium", "high", "critical")

# Every command has one permitted origin; verification rejection and reopening are explicit exceptions.
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "TRIAGE": ("NEW",),
    "PLANNED": ("TRIAGE",),
    "IN_PROGRESS": ("PLANNED",),
    "VERIFICATION": ("IN_PROGRESS",),
    "CLOSED": ("VERIFICATION",),
    "REJECT_VERIFICATION": ("VERIFICATION",),
    "ALTERNATIVE_CLOSE": ("NEW", "TRIAGE", "PLANNED", "IN_PROGRESS", "VERIFICATION"),
    "RISK_ACCEPT": ("TRIAGE", "PLANNED", "IN_PROGRESS", "VERIFICATION"),
    "REOPEN": ("CLOSED",),
}


def now_utc() -> datetime:
    # Database timestamps are UTC without tzinfo under the existing MySQL convention.
    return datetime.now(UTC).replace(tzinfo=None)


def db_time(value: datetime | None) -> datetime | None:
    # Input timestamps have offsets; persist the same instant in UTC.
    return value.astimezone(UTC).replace(tzinfo=None) if value is not None else None


def api_time(value: datetime | None) -> datetime | None:
    # Responses mark MySQL's UTC values as aware instants.
    return value.replace(tzinfo=UTC) if value is not None else None


def api_time_required(value: datetime) -> datetime:
    # Required persisted timestamps retain their UTC meaning in API responses.
    return value.replace(tzinfo=UTC)


def _person_name(person: User) -> str:
    # Issue participants use their full name, with identity fallbacks for incomplete profiles.
    return (
        " ".join(
            part
            for part in (
                (person.firstname or "").strip(),
                (person.lastname or "").strip(),
            )
            if part
        )
        or person.display_name
        or person.username
    )


@contextmanager
def write_transaction(db: Session, actor: IssueActor) -> Iterator[None]:
    # One commit includes the business row, timeline event and shared audit receipt.
    set_audit_actor(db, actor)
    try:
        yield
        db.commit()
    except (IntegrityError, StaleDataError) as error:
        db.rollback()
        raise HTTPException(
            409, "Data Issue changed or conflicts with another record"
        ) from error
    except Exception:
        db.rollback()
        raise


def check_version(issue: DataIssue, expected: int) -> None:
    # The client must confirm the exact issue version it reviewed.
    if issue.row_version != expected:
        raise HTTPException(409, "Data Issue was changed by someone else")


def changed(issue: DataIssue) -> None:
    # Child changes advance the parent version so its work queue and controls refresh.
    issue.updated_at = now_utc()


def _business_state(value: object) -> object:
    """Compare business state without turning technical timestamps into versions."""
    if isinstance(value, dict):
        normalized = {
            key: _business_state(item)
            for key, item in value.items()
            if key
            not in {
                "created_at",
                "updated_at",
                "row_version",
                "current_revision_id",
                "sync_metadata",
            }
        }
        return {key: item for key, item in normalized.items() if item is not None}
    if isinstance(value, list):
        return [_business_state(item) for item in value]
    if isinstance(value, str):
        return value.strip() or None
    return value


def event_for(
    db: Session,
    issue: DataIssue,
    actor: IssueActor | None,
    event_type: str,
    *,
    previous: object | None = None,
    new: object | None = None,
    reason: str | None = None,
) -> None:
    # Flush the completed write before capturing its full, ordered issue state.
    db.flush()
    # A current issue pointer may reference a revision newer than this transaction's read view.
    parent = (
        db.scalar(
            select(DataIssueRevision)
            .where(DataIssueRevision.id == issue.current_revision_id)
            .with_for_update(read=True)
        )
        if issue.current_revision_id is not None
        else None
    )
    if issue.current_revision_id is not None and parent is None:
        raise HTTPException(409, "Data Issue version history is unavailable")
    snapshot = issue_snapshot(db, issue, current=True)
    meaningful = parent is None or _business_state(parent.snapshot) != _business_state(
        snapshot
    )
    if not meaningful and event_type not in {
        "QUALITY_OBSERVATION",
        "PASSING_OBSERVATION",
    }:
        return
    event = DataIssueEvent(
        issue_id=issue.id,
        issue_reference=issue.reference,
        event_type=event_type,
        previous_value=jsonable_encoder(previous),
        new_value=jsonable_encoder(new),
        actor_kind="application"
        if isinstance(actor, ApplicationPrincipal)
        else "agent"
        if isinstance(actor, AgentPrincipal)
        else "user"
        if actor is not None
        else "system",
        actor_id=actor.application_id
        if isinstance(actor, ApplicationPrincipal)
        else actor.agent_id
        if isinstance(actor, AgentPrincipal)
        else actor.id
        if actor is not None
        else None,
        actor_name=actor.name
        if isinstance(actor, (AgentPrincipal, ApplicationPrincipal))
        else _person_name(actor)
        if actor is not None
        else None,
        occurred_at=now_utc(),
        reason=reason,
    )
    db.add(event)
    db.flush()
    # Observations remain activity even when they do not change the issue's business state.
    if not meaningful:
        return
    revision = DataIssueRevision(
        issue_id=issue.id,
        revision_number=parent.revision_number + 1 if parent else 1,
        parent_revision_id=parent.id if parent else None,
        event_id=event.id,
        status=issue.status,
        snapshot=snapshot,
        actor_kind=event.actor_kind,
        actor_id=event.actor_id,
        actor_name=event.actor_name,
        change_type=event_type,
        reason=reason,
        created_at=event.occurred_at,
        updated_at=event.occurred_at,
    )
    db.add(revision)
    db.flush()
    issue.current_revision_id = revision.id
    db.flush()


def issue_snapshot(
    db: Session, issue: DataIssue, *, current: bool = False
) -> dict[str, object]:
    """Keep complete values and stable child identities for future field comparisons."""
    children: dict[
        str,
        list[
            DataIssueSubject
            | DataIssueAction
            | DataIssueEvidence
            | DataIssueExternalLink
        ],
    ] = {}
    for name, model in (
        ("subjects", DataIssueSubject),
        ("actions", DataIssueAction),
        ("evidence", DataIssueEvidence),
        ("external_links", DataIssueExternalLink),
    ):
        statement = select(model).where(model.issue_id == issue.id).order_by(model.id)
        if current:
            # The issue lock serializes child writers; current reads include their committed state.
            statement = statement.with_for_update(read=True).execution_options(
                populate_existing=True
            )
        children[name] = list(db.scalars(statement))
    return snapshot_from_state(issue, children)


def snapshot_from_state(
    issue: DataIssue,
    children: Mapping[
        str,
        Iterable[
            DataIssueSubject
            | DataIssueAction
            | DataIssueEvidence
            | DataIssueExternalLink
        ],
    ],
) -> dict[str, object]:
    """Serialize persisted or explicitly staged business state with one snapshot contract."""
    fields = {
        column.name: getattr(issue, column.name)
        for column in DataIssue.__table__.columns
        if column.name not in {"current_revision_id", "row_version"}
    }
    values: dict[str, object] = {}
    for name, omitted in (
        ("subjects", {"primary_issue_id"}),
        ("actions", {"row_version"}),
        ("evidence", set()),
        ("external_links", {"sync_metadata"}),
    ):
        values[name] = [
            {
                column.name: getattr(row, column.name)
                for column in row.__table__.columns
                if column.name not in omitted
            }
            for row in sorted(children[name], key=lambda row: row.id)
        ]
    return jsonable_encoder({**fields, **values})


def _roles(db: Session, actor: User, domain_id: int) -> set[str]:
    # Current responsibility rows govern actions; stored owner IDs remain accountability metadata.
    return set(
        db.scalars(
            select(UserDomainResponsibility.role).where(
                UserDomainResponsibility.user_id == actor.id,
                UserDomainResponsibility.domain_id == domain_id,
            )
        )
    )


def permissions(
    db: Session, actor: User, issue: DataIssue
) -> dict[IssuePermission, bool]:
    rights = issue_rights(actor, issue, _roles(db, actor, issue.data_domain_id))
    if not availability(
        db, actor, ContributionSubject.DATA_ISSUE, issue.data_domain_id
    ).allowed:
        return dict.fromkeys(rights, False)
    return rights


def require(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue: DataIssue,
    permission: IssuePermission,
) -> None:
    # Service entry points enforce the same decisions returned as allowed_actions.
    if (
        not isinstance(actor, User)
        or actor.is_disabled
        or not issue_rights(actor, issue, _roles(db, actor, issue.data_domain_id))[
            permission
        ]
    ):
        raise HTTPException(403, "You cannot perform this Data Issue action")
    require_resource_contribution(db, actor, issue)


def require_progress(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue: DataIssue,
    permission: IssuePermission,
    grant: str = "issue_workflow_write",
) -> None:
    # Application progress never substitutes for owner assignment or independent approval.
    if isinstance(actor, API_ISSUE_ACTORS):
        issue_scope.authorize(db, actor, grant, lock=True)
        require_resource_contribution(db, actor, issue)
    else:
        require(db, actor, issue, permission)


def allowed_actions(
    db: Session,
    actor: User,
    issue: DataIssue,
    rights: dict[IssuePermission, bool] | None = None,
) -> list[str]:
    rights = rights if rights is not None else permissions(db, actor, issue)
    commands = []
    if rights[IssuePermission.EDIT] and issue.status != "CLOSED":
        commands.append("edit")
    if rights[IssuePermission.SUBJECTS] and issue.status != "CLOSED":
        commands.append("manage_subjects")
    if rights[IssuePermission.TRIAGE] and issue.status == "NEW":
        commands.extend(["start_triage", "triage"])
    if rights[IssuePermission.ASSIGN] and issue.status != "CLOSED":
        commands.append("assign")
    if rights[IssuePermission.MANAGE]:
        if issue.status != "CLOSED":
            commands.append("edit_planning")
        commands.extend(
            {
                "TRIAGE": ["plan", "close"],
                "PLANNED": ["start", "close"],
                "IN_PROGRESS": ["submit_for_verification", "close"],
                "VERIFICATION": ["close"],
                "CLOSED": [],
                "NEW": ["close"],
            }[issue.status]
        )
        if issue.status not in {"NEW", "CLOSED"}:
            commands.extend(["manage_actions", "add_evidence"])
        if issue.status != "CLOSED":
            commands.append("unblock" if issue.blocked_reason else "block")
    if rights[IssuePermission.VERIFY] and issue.status == "VERIFICATION":
        commands.extend(["reject_verification", "verify_and_close"])
    if rights[IssuePermission.RISK] and issue.status in TRANSITIONS["RISK_ACCEPT"]:
        commands.append("accept_risk")
    if rights[IssuePermission.MANAGE] and issue.status == "CLOSED":
        commands.append("reopen")
    return commands


def visible_issues(actor: User):
    # Filter before counting or paging, including hidden private Glossaries and Terms.
    participant = or_(
        DataIssue.reporter_id == actor.id,
        DataIssue.owner_id == actor.id,
        responsibility_in_domain(actor, DataIssue.data_domain_id.expression),
        exists(
            select(DataIssueAction.id)
            .where(
                DataIssueAction.issue_id == DataIssue.id,
                DataIssueAction.assigned_to_id == actor.id,
            )
            .correlate(DataIssue)
        ),
    )
    readable_glossaries = restrict_to_visible(select(Glossary.id), actor)
    hidden = exists(
        select(DataIssueSubject.id).where(
            DataIssueSubject.issue_id == DataIssue.id,
            or_(
                and_(
                    DataIssueSubject.glossary_id.is_not(None),
                    DataIssueSubject.glossary_id.not_in(readable_glossaries),
                ),
                and_(
                    DataIssueSubject.business_term_id.is_not(None),
                    exists(
                        select(BusinessTerm.id).where(
                            BusinessTerm.id == DataIssueSubject.business_term_id,
                            or_(
                                BusinessTerm.glossary_id.not_in(readable_glossaries),
                                ~reference_visibility_clause(actor),
                            ),
                        )
                    ),
                ),
            ),
        )
    )
    return ~hidden if policy.is_admin(actor) else and_(participant, ~hidden)


def checked_issue(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    *,
    lock: bool = False,
) -> DataIssue:
    # Hidden and missing issues share a 404 response, including direct IDs and child routes.
    if isinstance(actor, API_ISSUE_ACTORS):
        issue_scope.authorize(db, actor, "issue_read", lock=lock)
    elif not isinstance(actor, User) or actor.is_disabled:
        raise HTTPException(403, "An enabled Marketplace user is required")
    statement = (
        select(DataIssue)
        .where(
            DataIssue.id == issue_id,
            issue_scope.visible_issues(actor)
            if isinstance(actor, API_ISSUE_ACTORS)
            else visible_issues(actor),
        )
        .options(selectinload(DataIssue.subjects))
        .execution_options(populate_existing=True)
    )
    if lock:
        statement = statement.with_for_update()
    issue = db.scalar(statement)
    if issue is None:
        raise HTTPException(404, "Data Issue not found")
    return issue


def checked_comment_issue(
    db: Session, actor: Principal, issue_id: int, *, lock: bool = False
) -> DataIssue:
    """Allow scoped independent issue discussion without granting general issue-read or lifecycle tools."""
    if isinstance(actor, User):
        return checked_issue(db, actor, issue_id, lock=lock)
    require_tool(actor, "data_issue_add_comment", None)
    if actor.domain_role not in {"steward", "lead_data_steward"}:
        raise HTTPException(
            403, "Issue discussion requires assigned-domain stewardship"
        )
    with scoped_agent_session(db, actor):
        statement = (
            select(DataIssue)
            .where(
                DataIssue.id == issue_id, DataIssue.data_domain_id == actor.domain_id
            )
            .execution_options(populate_existing=True)
        )
        issue = db.scalar(statement.with_for_update() if lock else statement)
        if issue is None:
            raise HTTPException(404, "Data Issue not found")
        # Every linked subject independently retains its existing visibility and scope restrictions.
        for link in db.scalars(
            select(DataIssueSubject).where(DataIssueSubject.issue_id == issue.id)
        ):
            kind, identity = _subject_pair(link)
            target(db, actor, kind, identity)
        # Independent discussion is an Issue contribution, including access to a saved MCP retry.
        require_resource_contribution(db, actor, issue)
        return issue


def target(
    db: Session, actor: IssueActor, subject_type: str, subject_id: int
) -> object:
    # Existing catalogue visibility, including private Glossaries, applies to every link.
    if subject_type not in TARGET_MODELS:
        raise HTTPException(422, "Unsupported Data Issue subject type")
    if isinstance(actor, API_ISSUE_ACTORS):
        return issue_scope.resolve_subject(
            db, actor, TARGET_MODELS[subject_type], subject_type, subject_id
        )
    if subject_type == "business_term":
        return readable_term(db, subject_id, actor)
    if subject_type == "glossary":
        return get_readable_glossary(db, subject_id, actor)
    model = TARGET_MODELS[subject_type]
    # SQL selection keeps agent scope enforced even when a row is already in the identity map.
    entity = (
        db.scalar(select(model).where(model.id == subject_id))
        if isinstance(actor, AgentPrincipal)
        else db.get(model, subject_id)
    )
    if isinstance(actor, AgentPrincipal) and entity is not None:
        if subject_type == "application_domain":
            visible = db.scalar(
                select(SourceSystem.id)
                .where(SourceSystem.application_domain_id == subject_id)
                .limit(1)
            )
            if visible is None:
                raise HTTPException(404, "Subject not found")
        elif subject_type == "data_use_contract":
            assert isinstance(entity, DataUseContract)
            if (
                db.scalar(select(UseCase.id).where(UseCase.id == entity.use_case_id))
                is None
            ):
                raise HTTPException(404, "Subject not found")
    if entity is None:
        raise HTTPException(404, "Subject not found")
    return entity


def target_name(entity: object, subject_type: str, subject_id: int) -> str:
    # Contracts have a stable ID but no name; display a neutral identity label.
    name = getattr(entity, "name", None)
    return (
        name
        if isinstance(name, str)
        else f"{subject_type.replace('_', ' ').title()} #{subject_id}"
    )


def _subject_pair(row: DataIssueSubject) -> tuple[str, int]:
    for column in SUBJECT_TARGETS:
        value = getattr(row, column)
        if value is not None:
            return column.removesuffix("_id"), value
    raise AssertionError("Subject has no target")


def subject_read(db: Session, actor: IssueActor, row: DataIssueSubject) -> SubjectRead:
    kind, identity = _subject_pair(row)
    entity = target(db, actor, kind, identity)
    return SubjectRead(
        id=row.id,
        role=row.role,
        subject_type=kind,
        subject_id=identity,
        name=target_name(entity, kind, identity),
    )


def _references(
    db: Session, issue: DataIssue
) -> tuple[RefSummary | None, RefSummary, RefSummary | None]:
    owner = db.get(User, issue.owner_id) if issue.owner_id is not None else None
    domain = db.get(Domain, issue.data_domain_id)
    reporter = (
        db.get(User, issue.reporter_id) if issue.reporter_id is not None else None
    )
    assert domain is not None
    return (
        RefSummary(id=owner.id, name=_person_name(owner)) if owner else None,
        RefSummary(id=domain.id, name=domain.name),
        RefSummary(id=reporter.id, name=_person_name(reporter)) if reporter else None,
    )


def issue_list_item(db: Session, actor: IssueActor, issue: DataIssue) -> IssueListItem:
    # Keep the saved update instant intact when an issue is read or returned by a command.
    owner, domain, _reporter = _references(db, issue)
    primary = next((row for row in issue.subjects if row.role == "PRIMARY"), None)
    return IssueListItem(
        id=issue.id,
        reference=issue.reference,
        title=issue.title,
        category=issue.category,
        status=issue.status,
        closure_outcome=issue.closure_outcome,
        severity=issue.severity,
        priority=issue.priority,
        owner=owner,
        data_domain=domain,
        primary_subject=subject_read(db, actor, primary) if primary else None,
        target_at=api_time(issue.target_at),
        created_at=api_time_required(issue.created_at),
        updated_at=api_time_required(issue.updated_at),
        blocked=issue.blocked_reason is not None,
        overdue=issue.target_at is not None
        and issue.target_at < now_utc()
        and issue.status != "CLOSED",
        version=issue.row_version,
        allowed_actions=[]
        if not isinstance(actor, User)
        else allowed_actions(db, actor, issue),
    )


def _quality_recurrence(
    db: Session, actor: IssueActor, issue: DataIssue
) -> tuple[datetime | None, RefSummary | None]:
    # Last seen follows the latest failure's observation time, including delayed delivery.
    if issue.origin != "DQ_MONITORING":
        return None, None
    last_seen = db.scalar(
        select(func.max(DataIssueQualityOccurrence.detected_at))
        .join(
            DataQualityResult,
            DataQualityResult.id == DataIssueQualityOccurrence.result_id,
        )
        .where(
            DataIssueQualityOccurrence.issue_id == issue.id,
            DataQualityResult.outcome.in_(QUALITY_FAILURE_OUTCOMES),
            DataQualityResult.id.in_(issue_scope.result_ids(actor))
            if isinstance(actor, API_ISSUE_ACTORS)
            else literal(True),
        )
    )
    if not isinstance(actor, User):
        return api_time(last_seen), None
    opening = db.scalar(
        select(DataIssueEvent.new_value)
        .where(
            DataIssueEvent.issue_id == issue.id,
            DataIssueEvent.event_type == "AUTOMATED_REPORT",
        )
        .order_by(DataIssueEvent.id)
        .limit(1)
    )
    previous_id = (
        opening.get("recurred_from_issue_id") if isinstance(opening, dict) else None
    )
    # A recurrence only links to a prior issue this reader can open.
    previous = (
        db.scalar(
            select(DataIssue).where(DataIssue.id == previous_id, visible_issues(actor))
        )
        if isinstance(previous_id, int)
        else None
    )
    return (
        api_time(last_seen),
        RefSummary(id=previous.id, name=previous.reference) if previous else None,
    )


def issue_detail(db: Session, actor: IssueActor, issue: DataIssue) -> IssueDetail:
    item = issue_list_item(db, actor, issue)
    _owner, _domain, reporter = _references(db, issue)
    # Successful resolution reuses the existing closure identity; other outcomes are not remediation.
    resolver = (
        db.get(User, issue.closed_by)
        if issue.closure_outcome == "REMEDIATED" and issue.closed_by is not None
        else None
    )
    last_seen, recurred_from = _quality_recurrence(db, actor, issue)

    # Related Issue identities share the reader's visibility rather than leaking foreign references.
    def related(identity: int | None) -> int | None:
        if identity is None or not isinstance(actor, API_ISSUE_ACTORS):
            return identity
        return db.scalar(
            select(DataIssue.id).where(
                DataIssue.id == identity, issue_scope.visible_issues(actor)
            )
        )

    return IssueDetail(
        **item.model_dump(),
        quality_last_seen_at=last_seen,
        recurred_from_issue=recurred_from,
        description=issue.description,
        expected_state=issue.expected_state,
        business_impact=issue.business_impact,
        reporter=reporter,
        suggested_assignee_id=issue.suggested_assignee_id,
        origin=issue.origin,
        root_cause=issue.root_cause,
        acceptance_criteria=issue.acceptance_criteria,
        resolution_summary=issue.resolution_summary,
        verification_result=issue.verification_result,
        verification_method=issue.verification_method,
        verification_notes=issue.verification_notes,
        verification_comments=issue.verification_comments,
        blocked_reason=issue.blocked_reason,
        verified_at=api_time(issue.verified_at),
        closed_at=api_time(issue.closed_at),
        resolved_at=api_time(issue.closed_at)
        if issue.closure_outcome == "REMEDIATED"
        else None,
        resolved_by=RefSummary(id=resolver.id, name=_person_name(resolver))
        if resolver
        else None,
        duplicate_of_id=related(issue.duplicate_of_id),
        risk_acceptance_rationale=issue.risk_acceptance_rationale,
        risk_review_at=api_time(issue.risk_review_at),
        subjects=[subject_read(db, actor, row) for row in issue.subjects],
        observed_outcome=issue.observed_outcome,
        quality_dimension=issue.quality_dimension,
        non_quality_issue_type=issue.non_quality_issue_type,
        related_issue_id=related(issue.related_issue_id),
        remediation_approach=issue.remediation_approach,
        responsible_team_name=issue.responsible_team_name,
        has_dependencies=issue.has_dependencies,
        dependency_description=issue.dependency_description,
        planning_notes=issue.planning_notes,
    )


def read_issue(
    db: Session, actor: User | ApplicationPrincipal | IssueAgentPrincipal, issue_id: int
) -> IssueDetail:
    return issue_detail(db, actor, checked_issue(db, actor, issue_id))


def _owner(db: Session, owner_id: int) -> User:
    # An assignment persists a current, enabled person, independent of later roster changes.
    owner = db.get(User, owner_id)
    if owner is None or owner.is_disabled:
        raise HTTPException(422, "Choose an enabled owner")
    return owner


def _check_subject(
    db: Session, actor: IssueActor, data: SubjectWrite
) -> dict[str, int]:
    # Resolve the target with the caller's catalogue visibility before linking it.
    target(db, actor, data.subject_type, data.subject_id)
    return {f"{data.subject_type}_id": data.subject_id}


def _subject_count(db: Session, issue_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(DataIssueSubject)
            .where(
                DataIssueSubject.issue_id == issue_id,
                DataIssueSubject.role == "PRIMARY",
            )
        )
        or 0
    )


def asset_source_issue_links(
    source: SourceSystem | None,
    data_domain_id: int,
    subjects: list[SubjectWrite],
    *,
    asset: Asset | None = None,
) -> list[dict[str, int]]:
    # Intake follows effective Asset governance; source and application links remain contextual.
    effective = (
        asset.effective_domain_id
        if asset is not None
        else (source.data_domain_id if source else None)
    )
    if effective is not None and effective != data_domain_id:
        raise HTTPException(422, "Report this Asset to its Data Domain")
    if source is None:
        return []
    linked = {(row.subject_type, row.subject_id) for row in subjects}
    related: list[dict[str, int]] = []
    if ("source_system", source.id) not in linked:
        related.append({"source_system_id": source.id})
    if (
        source.application_domain_id is not None
        and ("application_domain", source.application_domain_id) not in linked
    ):
        related.append({"application_domain_id": source.application_domain_id})
    return related


def report_issue(
    db: Session,
    actor: IssueActor,
    data: IssueCreate,
    *,
    request_key: UUID | None = None,
) -> IssueDetail:
    """Share governed intake and its atomic history across HTTP and MCP callers."""
    if isinstance(actor, API_ISSUE_ACTORS):
        issue_scope.authorize(db, actor, "issue_create", lock=True)
        if data.data_domain_id != actor.domain_id:
            raise HTTPException(404, "Data Domain not found")
        return _report_request(db, actor, data, request_key)
    # Agent creation is a new explicit grant, never a human issuer's reporting rights.
    if isinstance(actor, AgentPrincipal):
        require_tool(actor, "data_issue_create", None)
        if actor.domain_id != data.data_domain_id or actor.domain_role not in {
            "steward",
            "lead_data_steward",
        }:
            raise HTTPException(
                403, "Issue creation requires assigned-domain stewardship"
            )
        with scoped_agent_session(db, actor):
            return _report_request(db, actor, data, request_key)
    if actor.is_disabled or not actor.id:
        raise HTTPException(403, "An enabled Marketplace user is required")
    return _report_request(db, actor, data, request_key)


def _report_request(
    db: Session, actor: IssueActor, data: IssueCreate, request_key: UUID | None
) -> IssueDetail:
    # The existing immutable creation event stores only retry hashes, not a second payload archive.
    request = None
    if request_key is not None:
        payload = data.model_dump(mode="json")
        payload["subjects"] = sorted(
            payload["subjects"],
            key=lambda row: (row["subject_type"], row["subject_id"], row["role"]),
        )
        request = {
            "key": hashlib.sha256(str(request_key).encode()).hexdigest(),
            "payload": hashlib.sha256(
                json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
        }
    with write_transaction(db, actor):
        if request is not None:
            # Serialize retries on the stable caller row, shared across credentials and worker processes.
            model = (
                ExternalApplication
                if isinstance(actor, ApplicationPrincipal)
                else ExternalAgent
                if isinstance(actor, AgentPrincipal)
                else User
            )
            identity = (
                actor.application_id
                if isinstance(actor, ApplicationPrincipal)
                else actor.agent_id
                if isinstance(actor, AgentPrincipal)
                else actor.id
            )
            caller = db.scalar(
                select(model)
                .where(model.id == identity)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if caller is None:
                raise HTTPException(403, "Caller is unavailable")
            if isinstance(actor, AgentPrincipal):
                assert isinstance(caller, ExternalAgent)
                if (
                    not caller.enabled
                    or caller.domain_id != actor.domain_id
                    or caller.domain_role != actor.domain_role
                    or (
                        "data_issue_report"
                        if isinstance(actor, IssueAgentPrincipal)
                        else "data_issue_create"
                    )
                    not in caller.permissions
                ):
                    raise HTTPException(403, "Caller authority changed")
            elif isinstance(caller, User) and caller.is_disabled:
                raise HTTPException(403, "Caller is unavailable")
            previous = db.scalar(
                select(DataIssueEvent)
                .where(
                    DataIssueEvent.actor_kind
                    == (
                        "application"
                        if isinstance(actor, ApplicationPrincipal)
                        else "agent"
                        if isinstance(actor, AgentPrincipal)
                        else "user"
                    ),
                    DataIssueEvent.actor_id == identity,
                    DataIssueEvent.event_type == "CREATED",
                    DataIssueEvent.new_value["creation_request"]["key"].as_string()
                    == request["key"],
                )
                .with_for_update()
            )
            if previous is not None:
                if (
                    not isinstance(previous.new_value, dict)
                    or previous.new_value.get("creation_request") != request
                ):
                    raise HTTPException(
                        409, "Request key was already used with different input"
                    )
                # Locking reads see the committed winner even when authentication opened an older snapshot.
                issue = (
                    checked_issue(db, actor, previous.issue_id, lock=True)
                    if isinstance(actor, (User, *API_ISSUE_ACTORS))
                    else db.scalar(
                        select(DataIssue)
                        .where(DataIssue.id == previous.issue_id)
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                )
                if issue is None or (
                    isinstance(actor, AgentPrincipal)
                    and issue.data_domain_id != actor.domain_id
                ):
                    raise HTTPException(404, "Data Issue not found")
                if isinstance(actor, AgentPrincipal) and not isinstance(
                    actor, IssueAgentPrincipal
                ):
                    # A creation grant can replay intake, never reveal later human remediation history.
                    current = db.scalar(
                        select(DataIssueRevision)
                        .where(DataIssueRevision.id == issue.current_revision_id)
                        .with_for_update()
                    )
                    if current is None or current.event_id != previous.id:
                        raise HTTPException(
                            409,
                            "Issue changed since creation; use an authorized issue reader",
                        )
                links = list(
                    db.scalars(
                        select(DataIssueSubject)
                        .where(DataIssueSubject.issue_id == issue.id)
                        .order_by(DataIssueSubject.id)
                        .with_for_update()
                    )
                )
                # A saved intake receipt cannot bypass the current contribution setting.
                require_resource_contribution(db, actor, issue, CA.CREATE)
                set_committed_value(issue, "subjects", links)
                return issue_detail(db, actor, issue)
        return _report_issue(db, actor, data, request)


def _report_issue(
    db: Session,
    actor: IssueActor,
    data: IssueCreate,
    request: dict[str, str] | None = None,
) -> IssueDetail:
    # Any enabled person can report a concern; governance takes ownership during triage.
    if isinstance(actor, User) and (actor.is_disabled or not actor.id):
        raise HTTPException(403, "An enabled Marketplace user is required")
    if db.get(Domain, data.data_domain_id) is None:
        raise HTTPException(404, "Data Domain not found")
    pairs = [(row.subject_type, row.subject_id, row.role) for row in data.subjects]
    if (
        len(set(pairs)) != len(pairs)
        or sum(row.role == "PRIMARY" for row in data.subjects) > 1
    ):
        raise HTTPException(422, "Subjects must be distinct with at most one primary")
    subjects = [(row, _check_subject(db, actor, row)) for row in data.subjects]
    # Product intake uses the catalogue's routing domain, never a client-selected replacement.
    primary_product = next(
        (
            row
            for row in data.subjects
            if row.role == "PRIMARY" and row.subject_type == "data_product"
        ),
        None,
    )
    if primary_product is not None:
        product = db.get(DataProduct, primary_product.subject_id)
        assert product is not None
        if product.domain_id != data.data_domain_id:
            raise HTTPException(422, "Report this product to its own Data Domain")
    # Asset intake follows its Source System's Data Domain when one is assigned.
    primary_asset = next(
        (
            row
            for row in data.subjects
            if row.role == "PRIMARY" and row.subject_type == "asset"
        ),
        None,
    )
    asset_source = None
    asset_record = None
    if primary_asset is not None:
        asset = db.get(Asset, primary_asset.subject_id)
        assert asset is not None
        asset_record = asset
        if asset.source_system_id is not None:
            asset_source = db.get(SourceSystem, asset.source_system_id)
    source_links = asset_source_issue_links(
        asset_source, data.data_domain_id, data.subjects, asset=asset_record
    )
    for values in source_links:
        kind, identity = next(iter(values.items()))
        target(db, actor, kind.removesuffix("_id"), identity)
    if data.suggested_assignee_id is not None:
        candidates = assignment_candidates(
            db,
            actor,
            data.data_domain_id,
            None,
            primary_product.subject_id if primary_product else None,
            candidate_id=data.suggested_assignee_id,
        )
        if not any(row.id == data.suggested_assignee_id for row in candidates):
            raise HTTPException(
                422, "Choose a current product or Data Domain responsibility holder"
            )
    require_contribution(
        db,
        actor,
        authorized=True,
        action=CA.CREATE,
        scopes=[ContributionScope(CS.DATA_ISSUE, data.data_domain_id)],
    )
    issue = DataIssue(
        title=data.title.strip(),
        description=data.description.strip(),
        expected_state=data.expected_state,
        business_impact=data.business_impact,
        category=data.category,
        severity=data.severity,
        priority=data.priority,
        data_domain_id=data.data_domain_id,
        reporter_id=actor.id if isinstance(actor, User) else None,
        suggested_assignee_id=data.suggested_assignee_id,
        origin="MANUAL",
        acceptance_criteria=data.acceptance_criteria,
        target_at=db_time(data.target_at),
    )
    db.add(issue)
    db.flush()
    for row, values in subjects:
        db.add(DataIssueSubject(issue_id=issue.id, role=row.role, **values))
    for values in source_links:
        db.add(DataIssueSubject(issue_id=issue.id, role="AFFECTED", **values))
    db.flush()
    # URL evidence shares the intake transaction, avoiding a created issue with a failed second write.
    if data.evidence_url is not None:
        db.add(
            DataIssueEvidence(
                issue_id=issue.id,
                evidence_type="LINK",
                explanation="Evidence supplied when reporting.",
                submitted_by=actor.id if isinstance(actor, User) else None,
                external_url=str(data.evidence_url),
            )
        )
    event_for(
        db,
        issue,
        actor,
        "CREATED",
        new={
            "status": "NEW",
            "subjects": pairs,
            "suggested_assignee_id": data.suggested_assignee_id,
            **({"creation_request": request} if request else {}),
        },
    )
    return (
        issue_detail(db, actor, issue)
        if not isinstance(actor, User)
        else read_issue(db, actor, issue.id)
    )


def edit_issue(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    expected: int,
    data: IssuePatch,
) -> IssueDetail:
    # Generic edits can only change narrative and scheduling fields, never workflow authority.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require_progress(db, actor, issue, IssuePermission.EDIT)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before editing")
        check_version(issue, expected)
        fields = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        if "suggested_assignee_id" in fields and data.suggested_assignee_id is not None:
            # A revised suggestion must still belong to the current domain responsibility pool.
            primary_product = next(
                (
                    row.data_product_id
                    for row in issue.subjects
                    if row.role == "PRIMARY" and row.data_product_id
                ),
                None,
            )
            candidates = assignment_candidates(
                db,
                actor,
                issue.data_domain_id,
                None,
                primary_product,
                candidate_id=data.suggested_assignee_id,
            )
            if not any(row.id == data.suggested_assignee_id for row in candidates):
                raise HTTPException(
                    422, "Choose a current product or Data Domain responsibility holder"
                )
        if (
            fields.get("title") is None
            and "title" in fields
            or fields.get("description") is None
            and "description" in fields
        ):
            raise HTTPException(422, "Title and description cannot be cleared")
        before = {name: getattr(issue, name) for name in fields}
        for name, value in fields.items():
            setattr(issue, name, db_time(value) if name == "target_at" else value)
        event_for(db, issue, actor, "EDITED", previous=before, new=fields)
    return read_issue(db, actor, issue_id)


def _transition(issue: DataIssue, destination: str, operation: str) -> None:
    # The transition matrix prevents a generic command from skipping lifecycle review.
    if issue.status not in TRANSITIONS[operation]:
        raise HTTPException(
            409, f"Cannot {operation.lower().replace('_', ' ')} from {issue.status}"
        )
    issue.status = destination


def triage_issue(
    db: Session, actor: User, issue_id: int, data: TriageCommand
) -> IssueDetail:
    # Triage records accountable ownership and an objective before planning can begin.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.TRIAGE)
        check_version(issue, data.expected_version)
        _transition(issue, "TRIAGE", "TRIAGE")
        if _subject_count(db, issue.id) != 1:
            raise HTTPException(422, "Triage requires exactly one primary subject")
        if not data.acceptance_criteria.strip():
            raise HTTPException(422, "Acceptance criteria are required")
        if data.category is not None:
            issue.category = data.category
        if issue.category is None:
            raise HTTPException(422, "Classify the issue before completing triage")
        owner = _owner(db, data.owner_id)
        issue.owner_id = owner.id
        issue.acceptance_criteria = data.acceptance_criteria.strip()
        event_for(
            db, issue, actor, "TRIAGED", new={"owner_id": owner.id, "status": "TRIAGE"}
        )
    return read_issue(db, actor, issue_id)


def start_triage(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    data: StartTriageCommand,
) -> IssueDetail:
    # Initial review is an explicit lifecycle step; it does not silently confirm an owner.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require_progress(db, actor, issue, IssuePermission.TRIAGE)
        check_version(issue, data.expected_version)
        _transition(issue, "TRIAGE", "TRIAGE")
        event_for(db, issue, actor, "TRIAGE_STARTED", new={"status": "TRIAGE"})
    return read_issue(db, actor, issue_id)


def complete_triage(
    db: Session,
    actor: User,
    issue_id: int,
    data: CompleteTriageCommand,
    files: list[UploadFile],
) -> IssueDetail:
    # Review authority and all referenced identities before retaining any evidence files.
    issue = checked_issue(db, actor, issue_id, lock=True)
    require(db, actor, issue, IssuePermission.TRIAGE)
    check_version(issue, data.expected_version)
    if issue.status != "NEW":
        raise HTTPException(409, "Triage can only be completed for a new issue")
    if db.get(Domain, data.data_domain_id) is None:
        raise HTTPException(404, "Responsible Data Domain not found")
    if data.data_domain_id != issue.data_domain_id and not (
        policy.is_admin(actor) or _roles(db, actor, data.data_domain_id)
    ):
        raise HTTPException(403, "You cannot route triage to this Data Domain")
    require_resource_contribution(
        db,
        actor,
        issue,
        destination=ContributionScope(CS.DATA_ISSUE, data.data_domain_id),
    )
    affected = [
        SubjectWrite(
            subject_type="data_domain", subject_id=data.affected_data_domain_id
        ),
        data.affected_subject,
    ]
    subject_values = [_check_subject(db, actor, row) for row in affected]
    if data.related_issue_id is not None:
        if data.related_issue_id == issue.id:
            raise HTTPException(422, "An issue cannot be related to itself")
        checked_issue(db, actor, data.related_issue_id)
    if data.suggested_assignee_id is not None:
        candidates = assignment_candidates(
            db,
            actor,
            data.data_domain_id,
            None,
            data.affected_subject.subject_id
            if data.affected_subject.subject_type == "data_product"
            else None,
            candidate_id=data.suggested_assignee_id,
        )
        if not any(row.id == data.suggested_assignee_id for row in candidates):
            raise HTTPException(
                422, "Choose a current product or Data Domain responsibility holder"
            )
    # Commit one immutable revision containing every reviewed value and evidence reference.
    with store_files(files) as attachments, write_transaction(db, actor):
        fields = data.model_dump(
            exclude={
                "expected_version",
                "affected_data_domain_id",
                "affected_subject",
            }
        )
        for name, value in fields.items():
            setattr(issue, name, value)
        existing = {(*_subject_pair(row), row.role) for row in issue.subjects}
        for subject, values in zip(affected, subject_values, strict=True):
            identity = (subject.subject_type, subject.subject_id, "AFFECTED")
            if identity not in existing:
                db.add(DataIssueSubject(issue_id=issue.id, role="AFFECTED", **values))
                existing.add(identity)
        for attachment in attachments:
            db.add(
                DataIssueEvidence(
                    issue_id=issue.id,
                    evidence_type="INVESTIGATION",
                    explanation="Supporting evidence supplied during triage.",
                    submitted_by=actor.id,
                    attachment_ref=attachment.key,
                    attachment_filename=attachment.filename,
                    attachment_media_type=attachment.media_type,
                    attachment_size_bytes=attachment.size_bytes,
                )
            )
        _transition(issue, "TRIAGE", "TRIAGE")
        event_for(db, issue, actor, "TRIAGE_COMPLETED", new={"status": "TRIAGE"})
    return read_issue(db, actor, issue_id)


def edit_planning(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    data: PlanningPatch,
) -> IssueDetail:
    # Domain coordinators set priority and timing without changing the issue's lifecycle.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require_progress(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before editing planning")
        fields = data.model_dump(exclude_unset=True, exclude={"expected_version"})
        if not fields:
            raise HTTPException(422, "Choose a planning field to change")
        if any(
            fields.get(name) is None
            for name in ("severity", "priority")
            if name in fields
        ):
            raise HTTPException(422, "Severity and priority cannot be cleared")
        before = {name: getattr(issue, name) for name in fields}
        for name, value in fields.items():
            setattr(issue, name, db_time(value) if name == "target_at" else value)
        event_for(db, issue, actor, "PLANNING_EDITED", previous=before, new=fields)
    return read_issue(db, actor, issue_id)


def assign_issue(
    db: Session, actor: User, issue_id: int, data: AssignCommand
) -> IssueDetail:
    # Only the domain's lead/owner or an administrator changes issue accountability.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.ASSIGN)
        check_version(issue, data.expected_version)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before reassigning")
        owner = _owner(db, data.owner_id)
        previous = issue.owner_id
        issue.owner_id = owner.id
        event_for(
            db,
            issue,
            actor,
            "ASSIGNED",
            previous={"owner_id": previous},
            new={"owner_id": owner.id},
            reason=data.reason,
        )
    return read_issue(db, actor, issue_id)


def _command(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    data: ReasonCommand | None,
    operation: str,
    destination: str,
    permission: IssuePermission = IssuePermission.MANAGE,
) -> IssueDetail:
    # Simple transitions still require checked authority, version and an atomic event.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        if isinstance(actor, API_ISSUE_ACTORS) and operation != "IN_PROGRESS":
            raise HTTPException(403, "This decision requires a human reviewer")
        require_progress(db, actor, issue, permission)
        assert data is not None
        check_version(issue, data.expected_version)
        previous = issue.status
        _transition(issue, destination, operation)
        event_for(
            db,
            issue,
            actor,
            operation,
            previous={"status": previous},
            new={"status": destination},
            reason=data.reason,
        )
    return read_issue(db, actor, issue_id)


def plan_issue(
    db: Session, actor: User, issue_id: int, data: PlanCommand
) -> IssueDetail:
    # Planning confirms accountable ownership, classification and review criteria before work starts.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        _transition(issue, "PLANNED", "PLANNED")
        if data.owner_id is not None:
            issue.owner_id = _owner(db, data.owner_id).id
        if data.category is not None:
            issue.category = data.category
        if data.acceptance_criteria is not None:
            issue.acceptance_criteria = data.acceptance_criteria.strip()
        if issue.owner_id is None:
            raise HTTPException(422, "Accountable owner is required")
        if issue.category is None:
            raise HTTPException(422, "Classify the issue before planning")
        if not issue.acceptance_criteria or not issue.acceptance_criteria.strip():
            raise HTTPException(422, "Acceptance criteria are required")
        if _subject_count(db, issue.id) != 1:
            raise HTTPException(422, "Planning requires exactly one primary subject")
        event_for(
            db,
            issue,
            actor,
            "PLANNED",
            new={"status": "PLANNED", "owner_id": issue.owner_id},
            reason=data.reason,
        )
    return read_issue(db, actor, issue_id)


def complete_planning(
    db: Session, actor: User, issue_id: int, data: CompletePlanningCommand
) -> IssueDetail:
    # One locked transaction confirms the reviewed form and appends exactly one revision.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        previous_status = issue.status
        if issue.status != "PLANNED":
            _transition(issue, "PLANNED", "PLANNED")
        if issue.category is None or _subject_count(db, issue.id) != 1:
            raise HTTPException(
                422, "Planning requires classification and one primary subject"
            )
        if db.get(Domain, data.data_domain_id) is None:
            raise HTTPException(404, "Responsible Data Domain not found")
        if data.data_domain_id != issue.data_domain_id and not (
            policy.is_admin(actor) or _roles(db, actor, data.data_domain_id)
        ):
            raise HTTPException(403, "You cannot route planning to this Data Domain")
        _owner(db, data.owner_id)
        existing = {
            row.id: row
            for row in db.scalars(
                select(DataIssueAction)
                .where(DataIssueAction.issue_id == issue.id)
                .order_by(DataIssueAction.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        }
        referenced = {row.id for row in data.actions if row.id is not None} | set(
            data.removed_action_ids
        )
        if referenced - existing.keys():
            raise HTTPException(422, "Choose actions belonging to this Data Issue")
        for row in data.actions:
            if row.assigned_to_id is not None:
                _owner(db, row.assigned_to_id)
        # Legacy acceptance criteria remain intact; this command validates the new form's plan.
        for name in (
            "remediation_approach",
            "data_domain_id",
            "owner_id",
            "responsible_team_name",
            "priority",
            "has_dependencies",
            "dependency_description",
            "planning_notes",
        ):
            setattr(issue, name, getattr(data, name))
        issue.target_at = db_time(data.target_at)
        for values in data.actions:
            action = (
                existing[values.id]
                if values.id is not None
                else DataIssueAction(issue_id=issue.id, title=values.title)
            )
            action.title = values.title
            action.assigned_to_id = values.assigned_to_id
            action.assigned_team_name = values.assigned_team_name
            action.target_at = db_time(values.target_at)
            db.add(action)
        # Retain removed work and its evidence/history instead of deleting persisted actions.
        for identity in data.removed_action_ids:
            action = existing[identity]
            action.status = "CANCELLED"
            action.cancellation_reason = (
                "Removed while completing the remediation plan."
            )
            action.completed_at = None
            action.completion_summary = None
        event_for(
            db,
            issue,
            actor,
            "PLANNING_COMPLETED" if previous_status == "TRIAGE" else "PLANNING_EDITED",
            previous={"status": previous_status},
            new={"status": "PLANNED", "owner_id": issue.owner_id},
        )
    return read_issue(db, actor, issue_id)


def start_issue(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    data: ReasonCommand,
) -> IssueDetail:
    return _command(db, actor, issue_id, data, "IN_PROGRESS", "IN_PROGRESS")


def block_issue(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    data: BlockCommand,
) -> IssueDetail:
    # Blocking is independent of lifecycle status and can be cleared later.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require_progress(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        if issue.status == "CLOSED" or issue.blocked_reason is not None:
            raise HTTPException(409, "Issue cannot be blocked in its current state")
        issue.blocked_reason = data.reason.strip()
        event_for(db, issue, actor, "BLOCKED", new={"reason": issue.blocked_reason})
    return read_issue(db, actor, issue_id)


def unblock_issue(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    data: ReasonCommand,
) -> IssueDetail:
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require_progress(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        if issue.blocked_reason is None or issue.status == "CLOSED":
            raise HTTPException(409, "Issue is not blocked")
        old = issue.blocked_reason
        issue.blocked_reason = None
        event_for(
            db, issue, actor, "UNBLOCKED", previous={"reason": old}, reason=data.reason
        )
    return read_issue(db, actor, issue_id)


def submit_for_verification(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    data: ReasonCommand,
) -> IssueDetail:
    # All action outcomes and a resolution narrative are required before independent review.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require_progress(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        if not issue.resolution_summary or not issue.resolution_summary.strip():
            raise HTTPException(422, "Resolution summary is required")
        unfinished = db.scalar(
            select(DataIssueAction.id)
            .where(
                DataIssueAction.issue_id == issue.id,
                or_(
                    DataIssueAction.status.not_in(("DONE", "CANCELLED")),
                    and_(
                        DataIssueAction.status == "DONE",
                        DataIssueAction.completion_summary.is_(None),
                    ),
                    and_(
                        DataIssueAction.status == "CANCELLED",
                        DataIssueAction.cancellation_reason.is_(None),
                    ),
                ),
            )
            .limit(1)
        )
        if unfinished is not None:
            raise HTTPException(
                422, "All actions must be done or cancelled with reasons"
            )
        _transition(issue, "VERIFICATION", "VERIFICATION")
        event_for(
            db,
            issue,
            actor,
            "SUBMITTED_FOR_VERIFICATION",
            new={"status": "VERIFICATION"},
            reason=data.reason,
        )
    return read_issue(db, actor, issue_id)


def reject_verification(
    db: Session, actor: User, issue_id: int, data: ReasonCommand
) -> IssueDetail:
    # A verifier returns unresolved work without erasing the submitted evidence.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.VERIFY)
        check_version(issue, data.expected_version)
        _transition(issue, "IN_PROGRESS", "REJECT_VERIFICATION")
        event_for(
            db,
            issue,
            actor,
            "VERIFICATION_REJECTED",
            new={"status": "IN_PROGRESS"},
            reason=data.reason,
        )
    return read_issue(db, actor, issue_id)


def verify_and_close(
    db: Session, actor: User, issue_id: int, data: CompleteVerificationCommand
) -> IssueDetail:
    # Remediation closes only after an authorized verifier sees durable verification evidence.
    issue = checked_issue(db, actor, issue_id, lock=True)
    require(db, actor, issue, IssuePermission.VERIFY)
    check_version(issue, data.expected_version)
    if data.verification_result != "PASSED":
        raise HTTPException(422, "Closing requires Passed verification")
    if (
        db.scalar(
            select(DataIssueEvidence.id)
            .where(
                DataIssueEvidence.issue_id == issue.id,
                DataIssueEvidence.evidence_type == "VERIFICATION",
            )
            .limit(1)
        )
        is None
    ):
        raise HTTPException(422, "Verification evidence is required")
    return complete_verification(db, actor, issue_id, data, [])


def complete_verification(
    db: Session,
    actor: User,
    issue_id: int,
    data: CompleteVerificationCommand,
    files: list[UploadFile],
) -> IssueDetail:
    # Only an authorized verifier can complete the exact verification version reviewed.
    issue = checked_issue(db, actor, issue_id, lock=True)
    require(db, actor, issue, IssuePermission.VERIFY)
    check_version(issue, data.expected_version)
    if issue.status != "VERIFICATION":
        raise HTTPException(409, "Verification can only be completed in verification")
    # The reviewed final outcome must be explicit, never inferred from the remediation handoff.
    summary = data.resolution_summary.strip() if data.resolution_summary else None
    if data.verification_result == "PASSED" and not summary:
        raise HTTPException(
            422, "Resolution summary is required for Passed verification"
        )
    if not data.verification_notes.strip():
        raise HTTPException(422, "Verification notes are required")
    with store_files(files) as attachments, write_transaction(db, actor):
        for name, value in data.model_dump(
            exclude={"expected_version", "resolution_summary"}
        ).items():
            setattr(issue, name, value)
        issue.resolution_summary = (
            summary if data.verification_result == "PASSED" else None
        )
        for attachment in attachments:
            db.add(
                DataIssueEvidence(
                    issue_id=issue.id,
                    evidence_type="VERIFICATION",
                    explanation=data.verification_notes,
                    submitted_by=actor.id,
                    attachment_ref=attachment.key,
                    attachment_filename=attachment.filename,
                    attachment_media_type=attachment.media_type,
                    attachment_size_bytes=attachment.size_bytes,
                )
            )
        # A failed review retains its evidence while returning unresolved work to remediation.
        if data.verification_result == "FAILED":
            _transition(issue, "IN_PROGRESS", "REJECT_VERIFICATION")
            event_type = "VERIFICATION_REJECTED"
        else:
            _transition(issue, "CLOSED", "CLOSED")
            issue.closure_outcome = "REMEDIATED"
            issue.verified_by = actor.id
            issue.verified_at = now_utc()
            issue.closed_by = actor.id
            issue.closed_at = issue.verified_at
            event_type = "VERIFIED_AND_CLOSED"
        event_for(
            db,
            issue,
            actor,
            event_type,
            new={
                "status": issue.status,
                "verification_result": data.verification_result,
            },
            reason=data.verification_notes,
        )
    return read_issue(db, actor, issue_id)


def _valid_duplicate(
    db: Session, actor: User, issue: DataIssue, candidate_id: int | None
) -> int:
    # Follow the chain to prevent a newly closed issue from creating a duplicate cycle.
    if candidate_id is None or candidate_id == issue.id:
        raise HTTPException(422, "Choose a different duplicate issue")
    target_issue = checked_issue(db, actor, candidate_id)
    visited = {issue.id}
    while target_issue is not None:
        if target_issue.id in visited:
            raise HTTPException(422, "Duplicate references cannot form a cycle")
        visited.add(target_issue.id)
        target_issue = (
            db.get(DataIssue, target_issue.duplicate_of_id)
            if target_issue.duplicate_of_id
            else None
        )
    return candidate_id


def close_issue(
    db: Session, actor: User, issue_id: int, data: CloseCommand
) -> IssueDetail:
    # Alternative outcomes never bypass the separate remediation and risk decisions.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        if data.outcome == "DUPLICATE":
            duplicate_id = _valid_duplicate(db, actor, issue, data.duplicate_of_id)
        elif data.duplicate_of_id is not None:
            raise HTTPException(
                422, "Duplicate target is only valid for duplicate closure"
            )
        else:
            duplicate_id = None
        _transition(issue, "CLOSED", "ALTERNATIVE_CLOSE")
        issue.closure_outcome = data.outcome
        issue.duplicate_of_id = duplicate_id
        issue.closed_by = actor.id
        issue.closed_at = now_utc()
        event_for(
            db,
            issue,
            actor,
            "CLOSED",
            new={"outcome": data.outcome, "duplicate_of_id": duplicate_id},
            reason=data.reason,
        )
    return read_issue(db, actor, issue_id)


def accept_risk(
    db: Session, actor: User, issue_id: int, data: RiskCommand
) -> IssueDetail:
    # Risk acceptance is reserved for the accountable Domain Owner or administrator.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.RISK)
        check_version(issue, data.expected_version)
        review_at = db_time(data.review_at)
        if review_at is None or review_at <= now_utc():
            raise HTTPException(422, "Risk review must be in the future")
        _transition(issue, "CLOSED", "RISK_ACCEPT")
        issue.closure_outcome = "RISK_ACCEPTED"
        issue.risk_accepted_by = actor.id
        issue.risk_acceptance_rationale = data.rationale.strip()
        issue.risk_review_at = review_at
        issue.closed_by = actor.id
        issue.closed_at = now_utc()
        event_for(
            db,
            issue,
            actor,
            "RISK_ACCEPTED",
            new={"review_at": api_time(review_at)},
            reason=data.rationale,
        )
    return read_issue(db, actor, issue_id)


def reopen_issue(
    db: Session, actor: User, issue_id: int, data: ReopenCommand
) -> IssueDetail:
    # The closure event keeps historical evidence while current closure fields reset.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        _transition(issue, data.status, "REOPEN")
        if data.status == "IN_PROGRESS" and (
            issue.owner_id is None
            or not issue.acceptance_criteria
            or _subject_count(db, issue.id) != 1
        ):
            raise HTTPException(422, "Remediation requires completed triage")
        previous = {
            "outcome": issue.closure_outcome,
            "closed_at": api_time(issue.closed_at),
        }
        issue.closure_outcome = None
        issue.closed_by = None
        issue.closed_at = None
        issue.verified_by = None
        issue.verified_at = None
        issue.duplicate_of_id = None
        issue.risk_accepted_by = None
        issue.risk_acceptance_rationale = None
        issue.risk_review_at = None
        event_for(
            db,
            issue,
            actor,
            "REOPENED",
            previous=previous,
            new={"status": data.status},
            reason=data.reason,
        )
    return read_issue(db, actor, issue_id)


def list_subjects(db: Session, actor: User, issue_id: int) -> list[SubjectRead]:
    issue = checked_issue(db, actor, issue_id)
    return [subject_read(db, actor, row) for row in issue.subjects]


def add_subject(
    db: Session, actor: User, issue_id: int, expected: int, data: SubjectWrite
) -> SubjectRead:
    # Subjects remain editable during work, but accepted issues keep one primary.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.SUBJECTS)
        check_version(issue, expected)
        values = _check_subject(db, actor, data)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before changing subjects")
        if data.role == "PRIMARY" and _subject_count(db, issue.id):
            raise HTTPException(409, "Use subject replacement to change the primary")
        row = DataIssueSubject(issue_id=issue.id, role=data.role, **values)
        db.add(row)
        changed(issue)
        db.flush()
        event_for(
            db,
            issue,
            actor,
            "SUBJECT_ADDED",
            new={
                "subject_id": row.id,
                "type": data.subject_type,
                "target_id": data.subject_id,
                "role": data.role,
            },
        )
    return subject_read(db, actor, row)


def update_subject(
    db: Session,
    actor: User,
    issue_id: int,
    subject_id: int,
    expected: int,
    data: SubjectWrite,
) -> SubjectRead:
    # Demote the old primary and promote the replacement in one transaction.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.SUBJECTS)
        check_version(issue, expected)
        values = _check_subject(db, actor, data)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before changing subjects")
        row = db.get(DataIssueSubject, subject_id)
        if row is None or row.issue_id != issue.id:
            raise HTTPException(404, "Subject not found")
        before = {"role": row.role, "target": _subject_pair(row)}
        if data.role == "PRIMARY":
            old = db.scalar(
                select(DataIssueSubject).where(
                    DataIssueSubject.issue_id == issue.id,
                    DataIssueSubject.role == "PRIMARY",
                    DataIssueSubject.id != row.id,
                )
            )
            if old is not None:
                old.role = "AFFECTED"
                db.flush()
        elif row.role == "PRIMARY" and issue.status != "NEW":
            raise HTTPException(409, "Accepted issues require a primary subject")
        row.role = data.role
        for column in SUBJECT_TARGETS:
            setattr(row, column, values.get(column))
        changed(issue)
        db.flush()
        if issue.status != "NEW" and _subject_count(db, issue.id) != 1:
            raise HTTPException(409, "Accepted issues require a primary subject")
        event_for(
            db,
            issue,
            actor,
            "SUBJECT_CHANGED",
            previous=before,
            new={
                "role": data.role,
                "type": data.subject_type,
                "target_id": data.subject_id,
            },
        )
    return subject_read(db, actor, row)


def delete_subject(
    db: Session, actor: User, issue_id: int, subject_id: int, expected: int
) -> None:
    # Removing an accepted issue's only primary would erase its governed focus.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.SUBJECTS)
        check_version(issue, expected)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before changing subjects")
        row = db.get(DataIssueSubject, subject_id)
        if row is None or row.issue_id != issue.id:
            raise HTTPException(404, "Subject not found")
        if row.role == "PRIMARY" and issue.status != "NEW":
            raise HTTPException(409, "Accepted issues require a primary subject")
        before = {"role": row.role, "target": _subject_pair(row)}
        db.delete(row)
        changed(issue)
        event_for(db, issue, actor, "SUBJECT_REMOVED", previous=before)


def _action_read(row: DataIssueAction) -> ActionRead:
    return ActionRead(
        id=row.id,
        issue_id=row.issue_id,
        title=row.title,
        description=row.description,
        assigned_to_id=row.assigned_to_id,
        assigned_team_name=row.assigned_team_name,
        application_domain_id=row.application_domain_id,
        status=row.status,
        target_at=api_time(row.target_at),
        completed_at=api_time(row.completed_at),
        completion_summary=row.completion_summary,
        cancellation_reason=row.cancellation_reason,
        version=row.row_version,
    )


def list_actions(db: Session, actor: User, issue_id: int) -> list[ActionRead]:
    checked_issue(db, actor, issue_id)
    return [
        _action_read(row)
        for row in db.scalars(
            select(DataIssueAction)
            .where(
                DataIssueAction.issue_id == issue_id,
            )
            .order_by(DataIssueAction.id)
        )
    ]


def _action_assignment(db: Session, data: ActionCreate | ActionPatch) -> None:
    # Action assignments can cross Data Domains; their Application Domain stays explicit.
    if data.assigned_to_id is not None and data.assigned_team_name is not None:
        raise HTTPException(422, "Choose either a person or a team for this action")
    if "assigned_to_id" in data.model_fields_set and data.assigned_to_id is not None:
        _owner(db, data.assigned_to_id)
    if (
        "application_domain_id" in data.model_fields_set
        and data.application_domain_id is not None
        and db.get(ApplicationDomain, data.application_domain_id) is None
    ):
        raise HTTPException(404, "Application Domain not found")


def add_action(
    db: Session, actor: User, issue_id: int, data: ActionCreate
) -> ActionRead:
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        _action_assignment(db, data)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before adding actions")
        row = DataIssueAction(
            issue_id=issue.id,
            title=data.title.strip(),
            description=data.description,
            assigned_to_id=data.assigned_to_id,
            assigned_team_name=data.assigned_team_name,
            application_domain_id=data.application_domain_id,
            target_at=db_time(data.target_at),
        )
        db.add(row)
        changed(issue)
        db.flush()
        event_for(
            db,
            issue,
            actor,
            "ACTION_ADDED",
            new={"action_id": row.id, "assigned_to_id": row.assigned_to_id},
        )
    return _action_read(row)


def update_action(
    db: Session, actor: User, issue_id: int, action_id: int, data: ActionPatch
) -> ActionRead:
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        check_version(issue, data.expected_version)
        row = db.get(
            DataIssueAction, action_id, with_for_update=True, populate_existing=True
        )
        if row is None or row.issue_id != issue.id:
            raise HTTPException(404, "Action not found")
        rights = issue_rights(actor, issue, _roles(db, actor, issue.data_domain_id))
        if not rights[IssuePermission.MANAGE] and row.assigned_to_id != actor.id:
            raise HTTPException(403, "You cannot update this action")
        require_resource_contribution(db, actor, issue)
        _action_assignment(db, data)
        if row.row_version != data.action_expected_version:
            raise HTTPException(409, "Action was changed by someone else")
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before changing actions")
        fields = data.model_dump(
            exclude_unset=True, exclude={"expected_version", "action_expected_version"}
        )
        if not rights[IssuePermission.MANAGE] and set(fields) - {
            "status",
            "completion_summary",
            "cancellation_reason",
        }:
            raise HTTPException(403, "Assignees may only update action progress")
        if data.assigned_to_id is not None:
            fields["assigned_team_name"] = None
        elif data.assigned_team_name is not None:
            fields["assigned_to_id"] = None
        before = {name: getattr(row, name) for name in fields}
        for name, value in fields.items():
            setattr(row, name, db_time(value) if name == "target_at" else value)
        if row.status == "DONE":
            if not row.completion_summary or not row.completion_summary.strip():
                raise HTTPException(422, "Completion summary is required")
            row.completed_at = row.completed_at or now_utc()
            row.cancellation_reason = None
        elif row.status == "CANCELLED":
            if not row.cancellation_reason or not row.cancellation_reason.strip():
                raise HTTPException(422, "Cancellation reason is required")
            row.completed_at = None
            row.completion_summary = None
        else:
            row.completed_at = None
            row.completion_summary = None
            row.cancellation_reason = None
        changed(issue)
        event_for(
            db,
            issue,
            actor,
            "ACTION_CHANGED",
            previous={"action_id": row.id, **before},
            new={"action_id": row.id, **fields},
        )
    return _action_read(row)


def _evidence_read(row: DataIssueEvidence) -> EvidenceRead:
    return EvidenceRead(
        id=row.id,
        issue_id=row.issue_id,
        action_id=row.action_id,
        evidence_type=row.evidence_type,
        explanation=row.explanation,
        submitted_by=row.submitted_by,
        external_url=row.external_url,
        business_term_revision_id=row.business_term_revision_id,
        result_id=row.result_id,
        created_at=api_time_required(row.created_at),
        attachment_filename=row.attachment_filename,
        attachment_media_type=row.attachment_media_type,
        attachment_size_bytes=row.attachment_size_bytes,
    )


def list_evidence(db: Session, actor: User, issue_id: int) -> list[EvidenceRead]:
    checked_issue(db, actor, issue_id)
    return [
        _evidence_read(row)
        for row in db.scalars(
            select(DataIssueEvidence)
            .where(
                DataIssueEvidence.issue_id == issue_id,
            )
            .order_by(DataIssueEvidence.id)
        )
    ]


def add_evidence(
    db: Session,
    actor: User | ApplicationPrincipal | IssueAgentPrincipal,
    issue_id: int,
    data: EvidenceCreate,
) -> EvidenceRead:
    # Evidence points to retained sources; raw failed rows and arbitrary file handles stay out.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require_progress(
            db, actor, issue, IssuePermission.MANAGE, "issue_evidence_write"
        )
        check_version(issue, data.expected_version)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before adding evidence")
        if data.action_id is not None:
            action = db.get(DataIssueAction, data.action_id)
            if action is None or action.issue_id != issue.id:
                raise HTTPException(404, "Action not found")
        if data.business_term_revision_id is not None:
            revision = db.get(BusinessTermRevision, data.business_term_revision_id)
            if revision is None:
                raise HTTPException(404, "Business Term revision not found")
            if isinstance(actor, API_ISSUE_ACTORS):
                if (
                    db.scalar(
                        select(BusinessTermRevision.id).where(
                            BusinessTermRevision.id == revision.id,
                            BusinessTermRevision.id.in_(
                                issue_scope.revision_ids(actor)
                            ),
                        )
                    )
                    is None
                ):
                    raise HTTPException(404, "Business Term revision not found")
            else:
                readable_term(db, revision.business_term_id, actor)
            if (
                db.scalar(
                    select(DataIssueSubject.id)
                    .where(
                        DataIssueSubject.issue_id == issue.id,
                        DataIssueSubject.business_term_id == revision.business_term_id,
                    )
                    .limit(1)
                )
                is None
            ):
                raise HTTPException(422, "Evidence Term must be an issue subject")
        if data.result_id is not None:
            result = db.get(DataQualityResult, data.result_id)
            if result is None:
                raise HTTPException(404, "Data Quality result not found")
            if (
                isinstance(actor, API_ISSUE_ACTORS)
                and db.scalar(
                    select(DataQualityResult.id).where(
                        DataQualityResult.id == result.id,
                        DataQualityResult.id.in_(issue_scope.result_ids(actor)),
                    )
                )
                is None
            ):
                raise HTTPException(404, "Data Quality result not found")
            check = db.get(DataQualityCheck, result.check_id)
            if (
                check is None
                or db.scalar(
                    select(DataIssueSubject.id)
                    .where(
                        DataIssueSubject.issue_id == issue.id,
                        DataIssueSubject.asset_id == check.asset_id,
                    )
                    .limit(1)
                )
                is None
            ):
                raise HTTPException(
                    422, "Evidence result must belong to a subject Asset"
                )
            if data.evidence_type == "VERIFICATION" and result.outcome != "pass":
                raise HTTPException(422, "Verification requires a passing result")
        row = DataIssueEvidence(
            issue_id=issue.id,
            action_id=data.action_id,
            evidence_type=data.evidence_type,
            explanation=data.explanation,
            submitted_by=actor.id if isinstance(actor, User) else None,
            external_url=str(data.external_url) if data.external_url else None,
            business_term_revision_id=data.business_term_revision_id,
            result_id=data.result_id,
        )
        db.add(row)
        changed(issue)
        db.flush()
        event_for(
            db,
            issue,
            actor,
            "EVIDENCE_ADDED",
            new={"evidence_id": row.id, "type": row.evidence_type},
        )
    return _evidence_read(row)


def _link_read(row: DataIssueExternalLink) -> ExternalLinkRead:
    return ExternalLinkRead(
        id=row.id,
        issue_id=row.issue_id,
        action_id=row.action_id,
        external_system=row.external_system,
        external_identifier=row.external_identifier,
        url=row.url,
    )


def list_links(db: Session, actor: User, issue_id: int) -> list[ExternalLinkRead]:
    checked_issue(db, actor, issue_id)
    return [
        _link_read(row)
        for row in db.scalars(
            select(DataIssueExternalLink)
            .where(
                DataIssueExternalLink.issue_id == issue_id,
            )
            .order_by(DataIssueExternalLink.id)
        )
    ]


def add_link(
    db: Session, actor: User, issue_id: int, data: ExternalLinkCreate
) -> ExternalLinkRead:
    # Links record external identifiers without synchronizing or trusting ticket status.
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, data.expected_version)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before changing links")
        if data.action_id is not None:
            action = db.get(DataIssueAction, data.action_id)
            if action is None or action.issue_id != issue.id:
                raise HTTPException(404, "Action not found")
        row = DataIssueExternalLink(
            issue_id=issue.id,
            action_id=data.action_id,
            external_system=data.external_system.strip(),
            external_identifier=data.external_identifier.strip(),
            url=str(data.url),
        )
        db.add(row)
        changed(issue)
        db.flush()
        event_for(
            db,
            issue,
            actor,
            "EXTERNAL_LINK_ADDED",
            new={
                "link_id": row.id,
                "system": row.external_system,
                "identifier": row.external_identifier,
            },
        )
    return _link_read(row)


def delete_link(
    db: Session, actor: User, issue_id: int, link_id: int, expected: int
) -> None:
    with write_transaction(db, actor):
        issue = checked_issue(db, actor, issue_id, lock=True)
        require(db, actor, issue, IssuePermission.MANAGE)
        check_version(issue, expected)
        if issue.status == "CLOSED":
            raise HTTPException(409, "Reopen the issue before changing links")
        row = db.get(DataIssueExternalLink, link_id)
        if row is None or row.issue_id != issue.id:
            raise HTTPException(404, "External link not found")
        event_for(
            db,
            issue,
            actor,
            "EXTERNAL_LINK_REMOVED",
            previous={
                "link_id": row.id,
                "system": row.external_system,
                "identifier": row.external_identifier,
            },
        )
        db.delete(row)
        changed(issue)


def list_events(
    db: Session, actor: User, issue_id: int, cursor: int | None, limit: int
) -> EventPage:
    # Event pages follow issue visibility and never embed unbounded history in detail.
    checked_issue(db, actor, issue_id)
    query = select(DataIssueEvent).where(DataIssueEvent.issue_id == issue_id)
    if cursor is not None:
        query = query.where(DataIssueEvent.id < cursor)
    rows = list(db.scalars(query.order_by(DataIssueEvent.id.desc()).limit(limit + 1)))
    items = [
        EventRead(
            id=row.id,
            event_type=row.event_type,
            previous_value=row.previous_value,
            new_value=row.new_value,
            actor_kind=row.actor_kind,
            actor_id=row.actor_id,
            actor_name=row.actor_name,
            occurred_at=api_time_required(row.occurred_at),
            reason=row.reason,
        )
        for row in rows[:limit]
    ]
    return EventPage(
        items=items, next_cursor=items[-1].id if len(rows) > limit else None
    )


def _revision_read(row: DataIssueRevision) -> IssueRevisionRead:
    # A revision label records its actual stage, including repeated visits to triage.
    return IssueRevisionRead(
        id=row.id,
        revision_number=row.revision_number,
        parent_revision_id=row.parent_revision_id,
        status=row.status,
        change_type=row.change_type,
        actor_name=row.actor_name,
        reason=row.reason,
        created_at=api_time_required(row.created_at),
    )


def list_revisions(db: Session, actor: User, issue_id: int) -> list[IssueRevisionRead]:
    checked_issue(db, actor, issue_id)
    rows = db.scalars(
        select(DataIssueRevision)
        .where(DataIssueRevision.issue_id == issue_id)
        .order_by(DataIssueRevision.revision_number.desc())
    )
    return [_revision_read(row) for row in rows]


def compare_revisions(
    db: Session, actor: User, issue_id: int, revision_id: int
) -> IssueRevisionComparison:
    # Compare each complete state with its parent; no old delta must be replayed.
    checked_issue(db, actor, issue_id)
    newer = db.get(DataIssueRevision, revision_id)
    if newer is None or newer.issue_id != issue_id or newer.parent_revision_id is None:
        raise HTTPException(404, "Comparable Data Issue revision not found")
    older = db.get(DataIssueRevision, newer.parent_revision_id)
    if older is None or older.issue_id != issue_id:
        raise HTTPException(404, "Previous Data Issue revision not found")
    before = older.snapshot
    after = newer.snapshot
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise HTTPException(500, "Data Issue revision is invalid")
    ignored = {"updated_at", "created_at"}
    changes = [
        IssueFieldChange(field=key, before=before.get(key), after=after.get(key))
        for key in sorted((before.keys() | after.keys()) - ignored)
        if before.get(key) != after.get(key)
    ]
    return IssueRevisionComparison(
        older=_revision_read(older), newer=_revision_read(newer), changes=changes
    )


@dataclass(frozen=True)
class IssueFilters:
    # One filter contract drives both result pages and aggregate counts.
    status: str | None = None
    scope: str | None = None
    owned_by_me: bool = False
    unassigned: bool = False
    unclassified: bool = False
    data_domain_ids: list[int] | None = None
    categories: list[str] | None = None
    severities: list[str] | None = None
    statuses: list[str] | None = None
    closure_outcome: str | None = None
    category: str | None = None
    severity: str | None = None
    priority: str | None = None
    owner_id: int | None = None
    data_domain_id: int | None = None
    reporter_id: int | None = None
    assigned_to_me: bool = False
    reported_by_me: bool = False
    blocked: bool | None = None
    overdue: bool | None = None
    awaiting_verification: bool = False
    subject_type: str | None = None
    subject_id: int | None = None
    subject_role: str | None = None
    origin: str | None = None
    created_from: datetime | None = None
    created_to: datetime | None = None
    target_from: datetime | None = None
    target_to: datetime | None = None
    updated_from: datetime | None = None
    updated_to: datetime | None = None
    search: str | None = None


def _filtered_query(actor: User, filters: IssueFilters):
    # EXISTS filters avoid multiplying issues when several actions or subjects match.
    query = select(DataIssue).where(visible_issues(actor))
    if filters.scope == "open":
        query = query.where(DataIssue.status != "CLOSED")
    elif filters.scope == "closed":
        query = query.where(DataIssue.status == "CLOSED")
    if filters.owned_by_me:
        query = query.where(DataIssue.owner_id == actor.id)
    if filters.unassigned:
        query = query.where(DataIssue.owner_id.is_(None))
    for column, values in (
        (DataIssue.data_domain_id, filters.data_domain_ids),
        (DataIssue.severity, filters.severities),
        (DataIssue.status, filters.statuses),
    ):
        if values:
            query = query.where(column.in_(values))
    if filters.categories or filters.unclassified:
        category_match = DataIssue.category.in_(filters.categories or [])
        query = query.where(
            or_(category_match, DataIssue.category.is_(None))
            if filters.unclassified
            else category_match
        )
    if filters.closure_outcome:
        query = query.where(DataIssue.closure_outcome == filters.closure_outcome)
    for field in (
        "status",
        "category",
        "severity",
        "priority",
        "owner_id",
        "data_domain_id",
        "reporter_id",
        "origin",
    ):
        value = getattr(filters, field)
        if value is not None:
            query = query.where(getattr(DataIssue, field) == value)
    if filters.assigned_to_me:
        query = query.where(
            exists(
                select(DataIssueAction.id).where(
                    DataIssueAction.issue_id == DataIssue.id,
                    DataIssueAction.assigned_to_id == actor.id,
                )
            )
        )
    if filters.reported_by_me:
        query = query.where(DataIssue.reporter_id == actor.id)
    if filters.blocked is not None:
        query = query.where(
            DataIssue.blocked_reason.is_not(None)
            if filters.blocked
            else DataIssue.blocked_reason.is_(None)
        )
    if filters.overdue is not None:
        overdue = and_(DataIssue.target_at < now_utc(), DataIssue.status != "CLOSED")
        query = query.where(overdue if filters.overdue else ~overdue)
    if filters.awaiting_verification:
        query = query.where(DataIssue.status == "VERIFICATION")
    if filters.subject_type is not None or filters.subject_role is not None:
        subject = select(DataIssueSubject.id).where(
            DataIssueSubject.issue_id == DataIssue.id
        )
        if filters.subject_type is not None:
            if filters.subject_type not in TARGET_MODELS:
                raise HTTPException(422, "Unsupported subject type")
            column = getattr(DataIssueSubject, f"{filters.subject_type}_id")
            subject = subject.where(
                column == filters.subject_id
                if filters.subject_id is not None
                else column.is_not(None)
            )
        elif filters.subject_id is not None:
            raise HTTPException(422, "Subject type is required with subject ID")
        if filters.subject_role is not None:
            subject = subject.where(DataIssueSubject.role == filters.subject_role)
        query = query.where(subject.exists())
    if filters.subject_id is not None and filters.subject_type is None:
        raise HTTPException(422, "Subject type is required with subject ID")
    for column, low, high in (
        (DataIssue.created_at, filters.created_from, filters.created_to),
        (DataIssue.target_at, filters.target_from, filters.target_to),
        (DataIssue.updated_at, filters.updated_from, filters.updated_to),
    ):
        if low is not None and high is not None and low > high:
            raise HTTPException(422, "Date range begins after it ends")
        if low is not None:
            query = query.where(column >= db_time(low))
        if high is not None:
            query = query.where(column <= db_time(high))
    if filters.search:
        search = filters.search.strip()
        if search:
            query = query.where(
                or_(
                    DataIssue.reference.contains(search, autoescape=True),
                    DataIssue.title.contains(search, autoescape=True),
                    exists(
                        select(DataIssueSubject.id)
                        .outerjoin(Asset, Asset.id == DataIssueSubject.asset_id)
                        .outerjoin(
                            DataProduct,
                            DataProduct.id == DataIssueSubject.data_product_id,
                        )
                        .outerjoin(
                            BusinessTerm,
                            BusinessTerm.id == DataIssueSubject.business_term_id,
                        )
                        .outerjoin(
                            Glossary, Glossary.id == DataIssueSubject.glossary_id
                        )
                        .outerjoin(Domain, Domain.id == DataIssueSubject.data_domain_id)
                        .outerjoin(
                            ApplicationDomain,
                            ApplicationDomain.id
                            == DataIssueSubject.application_domain_id,
                        )
                        .outerjoin(
                            SourceSystem,
                            SourceSystem.id == DataIssueSubject.source_system_id,
                        )
                        .outerjoin(UseCase, UseCase.id == DataIssueSubject.use_case_id)
                        .where(
                            DataIssueSubject.issue_id == DataIssue.id,
                            or_(
                                Asset.name.contains(search, autoescape=True),
                                DataProduct.name.contains(search, autoescape=True),
                                BusinessTerm.name.contains(search, autoescape=True),
                                Glossary.name.contains(search, autoescape=True),
                                Domain.name.contains(search, autoescape=True),
                                ApplicationDomain.name.contains(
                                    search, autoescape=True
                                ),
                                SourceSystem.name.contains(search, autoescape=True),
                                UseCase.name.contains(search, autoescape=True),
                            ),
                        )
                    ),
                )
            )
    return query


def _page_items(
    db: Session, actor: User, issues: list[DataIssue]
) -> list[IssueListItem]:
    # Batch identities and current responsibility rows so list size does not grow query count.
    if not issues:
        return []
    user_ids = {
        identifier
        for issue in issues
        for identifier in (issue.owner_id, issue.reporter_id)
        if identifier is not None
    }
    users = (
        {row.id: row for row in db.scalars(select(User).where(User.id.in_(user_ids)))}
        if user_ids
        else {}
    )
    domains = {
        row.id: row
        for row in db.scalars(
            select(Domain).where(
                Domain.id.in_({issue.data_domain_id for issue in issues})
            )
        )
    }
    roles_by_domain: dict[int, set[str]] = {}
    for domain_id, role in db.execute(
        select(UserDomainResponsibility.domain_id, UserDomainResponsibility.role).where(
            UserDomainResponsibility.user_id == actor.id,
            UserDomainResponsibility.domain_id.in_(domains),
        )
    ):
        roles_by_domain.setdefault(domain_id, set()).add(role)
    primaries = {
        issue.id: next((row for row in issue.subjects if row.role == "PRIMARY"), None)
        for issue in issues
    }
    target_ids: dict[str, set[int]] = {}
    for row in primaries.values():
        if row is not None:
            kind, identity = _subject_pair(row)
            target_ids.setdefault(kind, set()).add(identity)
    names: dict[tuple[str, int], str] = {}
    for kind, identifiers in target_ids.items():
        model = TARGET_MODELS[kind]
        if kind == "data_use_contract":
            names.update(
                {
                    (kind, identifier): f"Data Use Contract #{identifier}"
                    for identifier in identifiers
                }
            )
        else:
            names.update(
                {
                    (kind, identifier): name
                    for identifier, name in db.execute(
                        select(model.id, model.name).where(model.id.in_(identifiers))
                    )
                }
            )
    # Batch availability preserves overview counts and avoids querying policy for each row.
    contributing = set(
        db.scalars(
            select(Domain.id).where(
                contributing_domains(
                    ContributionSubject.DATA_ISSUE, Domain.id.expression
                )
            )
        )
    )
    result = []
    for issue in issues:
        owner = users.get(issue.owner_id) if issue.owner_id else None
        domain = domains[issue.data_domain_id]
        primary = primaries[issue.id]
        primary_read = None
        if primary is not None:
            kind, identity = _subject_pair(primary)
            primary_read = SubjectRead(
                id=primary.id,
                role=primary.role,
                subject_type=kind,
                subject_id=identity,
                name=names[(kind, identity)],
            )
        roles = roles_by_domain.get(issue.data_domain_id, set())
        rights = issue_rights(actor, issue, roles)
        if issue.data_domain_id not in contributing:
            rights = dict.fromkeys(rights, False)
        result.append(
            IssueListItem(
                id=issue.id,
                reference=issue.reference,
                title=issue.title,
                category=issue.category,
                status=issue.status,
                closure_outcome=issue.closure_outcome,
                severity=issue.severity,
                priority=issue.priority,
                owner=RefSummary(id=owner.id, name=_person_name(owner))
                if owner
                else None,
                data_domain=RefSummary(id=domain.id, name=domain.name),
                primary_subject=primary_read,
                target_at=api_time(issue.target_at),
                created_at=api_time_required(issue.created_at),
                updated_at=api_time_required(issue.updated_at),
                blocked=issue.blocked_reason is not None,
                overdue=issue.target_at is not None
                and issue.target_at < now_utc()
                and issue.status != "CLOSED",
                version=issue.row_version,
                allowed_actions=allowed_actions(db, actor, issue, rights),
            )
        )
    return result


def list_issues(
    db: Session, actor: User, filters: IssueFilters, offset: int, limit: int, sort: str
) -> IssuePage:
    if actor.is_disabled:
        raise HTTPException(403, "An enabled Marketplace user is required")
    query = _filtered_query(actor, filters)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    order = {
        "newest": (DataIssue.created_at.desc(), DataIssue.id.desc()),
        "oldest": (DataIssue.created_at.asc(), DataIssue.id.asc()),
        "target_soonest": (DataIssue.target_at.asc(), DataIssue.id.asc()),
        "priority": (DataIssue.priority.desc(), DataIssue.id.desc()),
        "due_date": (
            DataIssue.target_at.is_(None),
            DataIssue.target_at.asc(),
            DataIssue.id.asc(),
        ),
        "updated": (DataIssue.updated_at.desc(), DataIssue.id.desc()),
        "severity": (
            case(
                {"critical": 1, "high": 2, "medium": 3, "low": 4},
                value=DataIssue.severity,
                else_=0,
            ),
            DataIssue.id.desc(),
        ),
    }.get(sort)
    if order is None:
        raise HTTPException(422, "Unsupported issue sort")
    rows = list(
        db.scalars(
            query.options(selectinload(DataIssue.subjects))
            .order_by(*order)
            .offset(offset)
            .limit(limit)
        )
    )
    return IssuePage(
        items=_page_items(db, actor, rows), total=total, offset=offset, limit=limit
    )


def issue_summary(db: Session, actor: User, filters: IssueFilters) -> IssueSummary:
    # Aggregates reuse the exact visible, filtered issue IDs from list retrieval.
    if actor.is_disabled:
        raise HTTPException(403, "An enabled Marketplace user is required")
    source = (
        _filtered_query(actor, filters)
        .with_only_columns(
            DataIssue.id,
            DataIssue.status,
            DataIssue.closure_outcome,
            DataIssue.blocked_reason,
            DataIssue.target_at,
            DataIssue.owner_id,
        )
        .subquery()
    )
    by_status = dict(
        db.execute(
            select(source.c.status, func.count()).group_by(source.c.status)
        ).all()
    )
    by_outcome = dict(
        db.execute(
            select(source.c.closure_outcome, func.count())
            .where(
                source.c.closure_outcome.is_not(None),
            )
            .group_by(source.c.closure_outcome)
        ).all()
    )
    total, blocked, overdue, unassigned, awaiting_verification = db.execute(
        select(
            func.count(),
            func.coalesce(
                func.sum(case((source.c.blocked_reason.is_not(None), 1), else_=0)), 0
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                source.c.target_at < now_utc(),
                                source.c.status != "CLOSED",
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(func.sum(case((source.c.owner_id.is_(None), 1), else_=0)), 0),
            func.coalesce(
                func.sum(case((source.c.status == "VERIFICATION", 1), else_=0)), 0
            ),
        )
    ).one()
    return IssueSummary(
        total=total,
        by_status=by_status,
        by_closure_outcome=by_outcome,
        blocked=blocked,
        overdue=overdue,
        unassigned=unassigned,
        awaiting_verification=awaiting_verification,
    )


def issue_filter_options(db: Session, actor: User) -> IssueFilterOptions:
    # Facets are derived from visible issues, so hidden ownership and domain names stay hidden.
    if actor.is_disabled:
        raise HTTPException(403, "An enabled Marketplace user is required")
    visible = select(DataIssue.id).where(visible_issues(actor)).subquery()
    domains = db.execute(
        select(Domain.id, Domain.name)
        .join(DataIssue, DataIssue.data_domain_id == Domain.id)
        .join(visible, visible.c.id == DataIssue.id)
        .distinct()
        .order_by(Domain.name)
    )
    owners = db.execute(
        select(User.id, User.firstname, User.lastname, User.username)
        .join(DataIssue, DataIssue.owner_id == User.id)
        .join(visible, visible.c.id == DataIssue.id)
        .distinct()
        .order_by(User.firstname, User.lastname, User.username)
    )
    return IssueFilterOptions(
        domains=[RefSummary(id=identifier, name=name) for identifier, name in domains],
        owners=[
            RefSummary(
                id=identifier,
                name=" ".join(
                    part for part in (firstname.strip(), lastname.strip()) if part
                )
                or username,
            )
            for identifier, firstname, lastname, username in owners
        ],
    )


def export_issues(db: Session, actor: User, filters: IssueFilters, sort: str) -> str:
    # A bounded complete CSV export uses the exact list visibility and filters.
    if actor.is_disabled:
        raise HTTPException(403, "An enabled Marketplace user is required")
    total = (
        db.scalar(
            select(func.count()).select_from(_filtered_query(actor, filters).subquery())
        )
        or 0
    )
    if total > 10000:
        raise HTTPException(413, "Narrow the filters to export at most 10,000 issues")
    page = list_issues(db, actor, filters, 0, max(total, 1), sort)
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(
        (
            "Reference",
            "Title",
            "Domain",
            "Type",
            "Severity",
            "Status",
            "Owner",
            "Due date",
        )
    )
    for item in page.items:
        values = (
            item.reference,
            item.title,
            item.data_domain.name,
            item.category or "Unclassified",
            item.severity,
            item.status,
            item.owner.name if item.owner else "Unassigned",
            item.target_at.isoformat() if item.target_at else "",
        )
        writer.writerow(
            tuple(
                "'" + value
                if value.lstrip().startswith(("=", "+", "-", "@"))
                else value
                for value in values
            )
        )
    return output.getvalue()


def issue_options(db: Session, actor: User) -> IssueOptions:
    return IssueOptions(
        categories=list(CATEGORIES),
        statuses=list(STATUSES),
        severities=list(SEVERITIES),
        priorities=list(SEVERITIES),
        subject_types=list(TARGET_MODELS),
        can_report=bool(actor.id and not actor.is_disabled)
        and db.scalar(
            select(Domain.id)
            .where(
                contributing_domains(
                    ContributionSubject.DATA_ISSUE, Domain.id.expression
                )
            )
            .limit(1)
        )
        is not None,
    )


def data_domain_assignment_candidates(
    db: Session, domain_id: int
) -> list[AssignmentCandidate]:
    # Both intake and the assignment picker use the active responsibility roster.
    return [
        AssignmentCandidate(
            id=user.id,
            name=_person_name(user),
            role=responsibility.role,
            domain_kind="data_domain",
        )
        for responsibility, user in db.execute(
            select(UserDomainResponsibility, User)
            .join(User, User.id == UserDomainResponsibility.user_id)
            .where(
                UserDomainResponsibility.domain_id == domain_id,
                User.is_disabled.is_(False),
            )
        )
    ]


def assignment_candidates(
    db: Session,
    actor: IssueActor,
    data_domain_id: int | None,
    application_domain_id: int | None,
    data_product_id: int | None = None,
    search: str = "",
    limit: int = 20,
    candidate_id: int | None = None,
) -> list[AssignmentCandidate]:
    # Suggestions follow current responsibility rosters; assignments remain persisted separately.
    if isinstance(actor, User) and actor.is_disabled:
        raise HTTPException(403, "An enabled Marketplace user is required")
    if data_product_id is not None:
        return product_assignment_candidates(
            db, actor, data_product_id, data_domain_id, search, limit, candidate_id
        )
    if data_domain_id is None and application_domain_id is None:
        raise HTTPException(422, "Choose a Data Domain or Application Domain")
    if data_domain_id is not None and db.get(Domain, data_domain_id) is None:
        raise HTTPException(404, "Data Domain not found")
    if (
        application_domain_id is not None
        and db.get(ApplicationDomain, application_domain_id) is None
    ):
        raise HTTPException(404, "Application Domain not found")
    rows: list[AssignmentCandidate] = []
    if data_domain_id is not None:
        rows.extend(data_domain_assignment_candidates(db, data_domain_id))
    if application_domain_id is not None:
        for responsibility, user in db.execute(
            select(UserApplicationDomainResponsibility, User)
            .join(User, User.id == UserApplicationDomainResponsibility.user_id)
            .where(
                UserApplicationDomainResponsibility.application_domain_id
                == application_domain_id,
                UserApplicationDomainResponsibility.role.in_(
                    ("application_domain_owner", "data_custodian")
                ),
                User.is_disabled.is_(False),
            )
        ):
            rows.append(
                AssignmentCandidate(
                    id=user.id,
                    name=_person_name(user),
                    role=responsibility.role,
                    domain_kind="application_domain",
                )
            )
    return rows


def product_assignment_candidates(
    db: Session,
    actor: IssueActor,
    product_id: int,
    domain_id: int | None,
    search: str,
    limit: int,
    candidate_id: int | None,
) -> list[AssignmentCandidate]:
    # Signed-in catalogue access permits product reporting; linked Assets imply no application authority.
    product = target(db, actor, "data_product", product_id)
    assert isinstance(product, DataProduct)
    if domain_id is not None and product.domain_id != domain_id:
        raise HTTPException(422, "Report this product to its own Data Domain")
    domain = db.get(Domain, product.domain_id)
    assert domain is not None
    responsibility = exists(
        select(UserDomainResponsibility.id).where(
            UserDomainResponsibility.user_id == User.id,
            UserDomainResponsibility.domain_id == product.domain_id,
        )
    )
    statement = select(User).where(
        User.is_disabled.is_(False),
        or_(
            User.id == product.data_product_owner_id,
            responsibility,
        ),
    )
    if candidate_id is not None:
        statement = statement.where(User.id == candidate_id)
    labels = {
        "steward": "Data steward",
        "lead_data_steward": "Lead data steward",
        "data_domain_owner": "Data Domain owner",
    }
    query = search.strip().lower()
    if query:
        matched_roles = [
            role for role, label in labels.items() if query in label.lower()
        ]
        role_match = exists(
            select(UserDomainResponsibility.id).where(
                UserDomainResponsibility.user_id == User.id,
                UserDomainResponsibility.domain_id == product.domain_id,
                UserDomainResponsibility.role.in_(matched_roles),
            )
        )
        statement = statement.where(
            or_(
                catalogue_text(
                    func.coalesce(User.display_name, User.username)
                ).contains(query, autoescape=True),
                catalogue_text(
                    func.concat(
                        func.coalesce(User.firstname, ""),
                        " ",
                        func.coalesce(User.lastname, ""),
                    )
                ).contains(query, autoescape=True),
                role_match,
                and_(
                    User.id == product.data_product_owner_id,
                    literal(query in "product owner"),
                ),
            )
        )
    # Limit people before loading their roles, preserving all contexts for each selected person.
    people = list(
        db.scalars(
            statement.order_by(
                case((User.id == product.data_product_owner_id, 0), else_=1),
                User.display_name,
                User.username,
                User.id,
            ).limit(limit)
        )
    )
    roles_by_user: dict[int, list[str]] = {}
    if people:
        for user_id, role in db.execute(
            select(
                UserDomainResponsibility.user_id, UserDomainResponsibility.role
            ).where(
                UserDomainResponsibility.domain_id == product.domain_id,
                UserDomainResponsibility.user_id.in_([person.id for person in people]),
            )
        ):
            roles_by_user.setdefault(user_id, []).append(labels[role])
    result = []
    for person in people:
        roles = roles_by_user.get(person.id, [])
        is_owner = person.id == product.data_product_owner_id
        contexts = ([f"Product owner · {product.name}"] if is_owner else []) + [
            f"{role} · {domain.name}" for role in sorted(roles)
        ]
        result.append(
            AssignmentCandidate(
                id=person.id,
                name=_person_name(person),
                role=", ".join((["Product owner"] if is_owner else []) + sorted(roles)),
                domain_kind="data_product" if is_owner else "data_domain",
                contexts=contexts,
                suggested=is_owner,
            )
        )
    return sorted(
        result,
        key=lambda row: (row.domain_kind != "data_product", row.name.lower(), row.id),
    )


def action_queue(
    db: Session, actor: User, assigned_to_me: bool, offset: int, limit: int
) -> ActionQueuePage:
    # The work queue applies issue visibility before total counts and pagination.
    if actor.is_disabled:
        raise HTTPException(403, "An enabled Marketplace user is required")
    query = (
        select(DataIssueAction)
        .join(DataIssue, DataIssue.id == DataIssueAction.issue_id)
        .where(visible_issues(actor))
    )
    if assigned_to_me:
        query = query.where(DataIssueAction.assigned_to_id == actor.id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(
        db.scalars(
            query.order_by(DataIssueAction.created_at.desc(), DataIssueAction.id.desc())
            .offset(offset)
            .limit(limit)
        )
    )
    return ActionQueuePage(
        items=[_action_read(row) for row in rows],
        total=total,
        offset=offset,
        limit=limit,
    )
