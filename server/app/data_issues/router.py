"""Authenticated Data Issue commands and visibility-scoped read APIs."""

import logging
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Path,
    Query,
    Response,
    UploadFile,
)
from fastapi.responses import FileResponse
from pydantic import Json

from app.core.dependencies import CurrentUser, DatabaseSession
from app.core.http_errors import HttpErrorResponse
from app.core.request_body import AuthenticatedUploadRoute
from app.data_issues import history, service
from app.data_issues.attachments import MAX_TOTAL_BYTES, download_file
from app.data_issues.context_suggestions import validate_context
from app.data_issues.model import DataIssueEvidence
from app.data_issues.remediation_suggestions import suggest_remediation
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
    EvidenceCreate,
    EvidenceRead,
    ExternalLinkCreate,
    ExternalLinkRead,
    IssueContextDraft,
    IssueContextRequest,
    IssueCreate,
    IssueDetail,
    IssueFilterOptions,
    IssueFilterParams,
    IssueHistoryDetails,
    IssueOptions,
    IssuePage,
    IssuePatch,
    IssueRevisionComparison,
    IssueRevisionRead,
    IssueStatus,
    IssueSummary,
    LifecycleStageDetails,
    PlanCommand,
    PlanningPatch,
    ReasonCommand,
    RemediationSuggestionsDraft,
    ReopenCommand,
    RiskCommand,
    StartTriageCommand,
    SubjectRead,
    SubjectWrite,
    TriageCommand,
    Versioned,
)

logger = logging.getLogger(__name__)


class BoundedEvidenceRoute(AuthenticatedUploadRoute):
    max_upload_bytes = MAX_TOTAL_BYTES + 65536
    upload_limit_message = "Evidence uploads exceed the 20 MB total limit"
    upload_paths = ("/complete-triage", "/complete-verification")


router = APIRouter(
    route_class=BoundedEvidenceRoute,
    prefix="/data-issues",
    tags=["Data Issues"],
    responses={
        code: {"model": HttpErrorResponse} for code in (403, 404, 409, 413, 422)
    },
)
Identity = Annotated[int, Path(gt=0, le=9223372036854775807)]
Offset = Annotated[int, Query(ge=0)]
Limit = Annotated[int, Query(ge=1, le=100)]
ExpectedVersion = Annotated[int, Query(gt=0)]


def issue_filters(
    base: Annotated[IssueFilterParams, Depends()],
    data_domain_ids: Annotated[list[int] | None, Query()] = None,
    categories: Annotated[list[str] | None, Query()] = None,
    severities: Annotated[list[str] | None, Query()] = None,
    statuses: Annotated[list[str] | None, Query()] = None,
) -> service.IssueFilters:
    # Repeated query keys let multi-select filters share one checked list specification.
    return service.IssueFilters(
        **base.model_dump(),
        data_domain_ids=data_domain_ids,
        categories=categories,
        severities=severities,
        statuses=statuses,
    )


Filters = Annotated[service.IssueFilters, Depends(issue_filters)]


@router.post("/validate-context", response_model=IssueContextDraft)
def validate_issue_context(
    data: IssueContextRequest, db: DatabaseSession, actor: CurrentUser
) -> IssueContextDraft:
    # Validation prepares a reviewable draft; the reporter submits it separately.
    return validate_context(db, data, actor)


@router.post("", response_model=IssueDetail, status_code=201)
def report(data: IssueCreate, db: DatabaseSession, actor: CurrentUser) -> IssueDetail:
    # Intake attributes the reporter to the session rather than accepting a client identity.
    return service.report_issue(db, actor, data)


@router.post("/{issue_id}/suggest-actions", response_model=RemediationSuggestionsDraft)
def suggest_issue_actions(
    issue_id: Identity,
    data: Versioned,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
) -> RemediationSuggestionsDraft:
    # Generation returns a private draft; the existing planning command remains the only save.
    response.headers["Cache-Control"] = "no-store"
    return suggest_remediation(db, actor, issue_id, data)


@router.get("", response_model=IssuePage)
def list_issues(
    db: DatabaseSession,
    actor: CurrentUser,
    filters: Filters,
    offset: Offset = 0,
    limit: Limit = 25,
    sort: Literal[
        "newest",
        "oldest",
        "target_soonest",
        "priority",
        "due_date",
        "updated",
        "severity",
    ] = "newest",
) -> IssuePage:
    return service.list_issues(db, actor, filters, offset, limit, sort)


@router.get("/options", response_model=IssueOptions)
def options(db: DatabaseSession, actor: CurrentUser) -> IssueOptions:
    return service.issue_options(db, actor)


@router.get("/summary", response_model=IssueSummary)
def summary(db: DatabaseSession, actor: CurrentUser, filters: Filters) -> IssueSummary:
    return service.issue_summary(db, actor, filters)


@router.get("/filter-options", response_model=IssueFilterOptions)
def filter_options(db: DatabaseSession, actor: CurrentUser) -> IssueFilterOptions:
    return service.issue_filter_options(db, actor)


@router.get("/export", response_class=Response)
def export(
    db: DatabaseSession,
    actor: CurrentUser,
    filters: Filters,
    sort: Literal[
        "newest",
        "oldest",
        "target_soonest",
        "priority",
        "due_date",
        "updated",
        "severity",
    ] = "newest",
) -> Response:
    csv_content = service.export_issues(db, actor, filters, sort)
    return Response(
        csv_content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="data-issues.csv"'},
    )


@router.get("/assignment-candidates", response_model=list[AssignmentCandidate])
def assignment_candidates(
    db: DatabaseSession,
    actor: CurrentUser,
    data_domain_id: Annotated[int | None, Query(gt=0)] = None,
    application_domain_id: Annotated[int | None, Query(gt=0)] = None,
    data_product_id: Annotated[int | None, Query(gt=0)] = None,
    search: Annotated[str, Query(max_length=100)] = "",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> list[AssignmentCandidate]:
    return service.assignment_candidates(
        db, actor, data_domain_id, application_domain_id, data_product_id, search, limit
    )


@router.get("/actions", response_model=ActionQueuePage)
def action_queue(
    db: DatabaseSession,
    actor: CurrentUser,
    assigned_to_me: bool = False,
    offset: Offset = 0,
    limit: Limit = 25,
) -> ActionQueuePage:
    return service.action_queue(db, actor, assigned_to_me, offset, limit)


@router.get("/{issue_id}", response_model=IssueDetail)
def detail(issue_id: Identity, db: DatabaseSession, actor: CurrentUser) -> IssueDetail:
    return service.read_issue(db, actor, issue_id)


@router.get("/{issue_id}/revisions", response_model=list[IssueRevisionRead])
def revisions(
    issue_id: Identity, db: DatabaseSession, actor: CurrentUser
) -> list[IssueRevisionRead]:
    return service.list_revisions(db, actor, issue_id)


@router.get(
    "/{issue_id}/revisions/{revision_id}/compare",
    response_model=IssueRevisionComparison,
)
def compare_revisions(
    issue_id: Identity, revision_id: Identity, db: DatabaseSession, actor: CurrentUser
) -> IssueRevisionComparison:
    return service.compare_revisions(db, actor, issue_id, revision_id)


@router.patch("/{issue_id}", response_model=IssueDetail)
def edit(
    issue_id: Identity, data: IssuePatch, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.edit_issue(db, actor, issue_id, data.expected_version, data)


@router.post("/{issue_id}/triage", response_model=IssueDetail)
def triage(
    issue_id: Identity, data: TriageCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.triage_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/start-triage", response_model=IssueDetail)
def start_triage(
    issue_id: Identity,
    data: StartTriageCommand,
    db: DatabaseSession,
    actor: CurrentUser,
) -> IssueDetail:
    return service.start_triage(db, actor, issue_id, data)


@router.post("/{issue_id}/complete-triage", response_model=IssueDetail)
def complete_triage(
    issue_id: Identity,
    data: Annotated[Json[CompleteTriageCommand], Form()],
    db: DatabaseSession,
    actor: CurrentUser,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> IssueDetail:
    # Form values and supporting files share one version-checked completion command.
    try:
        return service.complete_triage(db, actor, issue_id, data, files or [])
    except OSError as error:
        logger.exception("Could not retain Data Issue supporting evidence")
        raise HTTPException(
            503, "Supporting evidence could not be stored; no triage changes were saved"
        ) from error
    finally:
        for upload in files or []:
            upload.file.close()


@router.get("/{issue_id}/evidence/{evidence_id}/file", response_class=FileResponse)
def evidence_file(
    issue_id: Identity, evidence_id: Identity, db: DatabaseSession, actor: CurrentUser
) -> Response:
    # Evidence is downloadable only through the same visibility check as its Data Issue.
    service.checked_issue(db, actor, issue_id)
    evidence = db.get(DataIssueEvidence, evidence_id)
    if (
        evidence is None
        or evidence.issue_id != issue_id
        or evidence.attachment_ref is None
    ):
        raise HTTPException(404, "Evidence file not found")
    return download_file(
        evidence.attachment_ref,
        evidence.attachment_filename,
        evidence.attachment_media_type,
    )


@router.patch("/{issue_id}/planning", response_model=IssueDetail)
def edit_planning(
    issue_id: Identity, data: PlanningPatch, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.edit_planning(db, actor, issue_id, data)


@router.post("/{issue_id}/assign", response_model=IssueDetail)
def assign(
    issue_id: Identity, data: AssignCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.assign_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/complete-planning", response_model=IssueDetail)
def complete_planning(
    issue_id: Identity,
    data: CompletePlanningCommand,
    db: DatabaseSession,
    actor: CurrentUser,
) -> IssueDetail:
    # Completion saves all plan fields and work in one version-checked operation.
    return service.complete_planning(db, actor, issue_id, data)


@router.post("/{issue_id}/plan", response_model=IssueDetail)
def plan(
    issue_id: Identity, data: PlanCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.plan_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/start", response_model=IssueDetail)
def start(
    issue_id: Identity, data: ReasonCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.start_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/block", response_model=IssueDetail)
def block(
    issue_id: Identity, data: BlockCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.block_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/unblock", response_model=IssueDetail)
def unblock(
    issue_id: Identity, data: ReasonCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.unblock_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/submit-for-verification", response_model=IssueDetail)
def submit_for_verification(
    issue_id: Identity, data: ReasonCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.submit_for_verification(db, actor, issue_id, data)


@router.post("/{issue_id}/reject-verification", response_model=IssueDetail)
def reject_verification(
    issue_id: Identity, data: ReasonCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.reject_verification(db, actor, issue_id, data)


@router.post("/{issue_id}/verify-and-close", response_model=IssueDetail)
def verify_and_close(
    issue_id: Identity,
    data: CompleteVerificationCommand,
    db: DatabaseSession,
    actor: CurrentUser,
) -> IssueDetail:
    return service.verify_and_close(db, actor, issue_id, data)


@router.post("/{issue_id}/complete-verification", response_model=IssueDetail)
def complete_verification(
    issue_id: Identity,
    data: Annotated[Json[CompleteVerificationCommand], Form()],
    db: DatabaseSession,
    actor: CurrentUser,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> IssueDetail:
    # One reviewed outcome retains optional files and its immutable revision atomically.
    try:
        return service.complete_verification(db, actor, issue_id, data, files or [])
    except OSError as error:
        logger.exception("Could not retain Data Issue verification evidence")
        raise HTTPException(
            503,
            "Verification evidence could not be stored; no verification changes were saved",
        ) from error
    finally:
        for upload in files or []:
            upload.file.close()


@router.post("/{issue_id}/close", response_model=IssueDetail)
def close(
    issue_id: Identity, data: CloseCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.close_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/accept-risk", response_model=IssueDetail)
def accept_risk(
    issue_id: Identity, data: RiskCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.accept_risk(db, actor, issue_id, data)


@router.post("/{issue_id}/reopen", response_model=IssueDetail)
def reopen(
    issue_id: Identity, data: ReopenCommand, db: DatabaseSession, actor: CurrentUser
) -> IssueDetail:
    return service.reopen_issue(db, actor, issue_id, data)


@router.get("/{issue_id}/subjects", response_model=list[SubjectRead])
def subjects(
    issue_id: Identity, db: DatabaseSession, actor: CurrentUser
) -> list[SubjectRead]:
    return service.list_subjects(db, actor, issue_id)


@router.post("/{issue_id}/subjects", response_model=SubjectRead, status_code=201)
def add_subject(
    issue_id: Identity,
    data: SubjectWrite,
    db: DatabaseSession,
    actor: CurrentUser,
    expected_version: ExpectedVersion,
) -> SubjectRead:
    return service.add_subject(db, actor, issue_id, expected_version, data)


@router.patch("/{issue_id}/subjects/{subject_id}", response_model=SubjectRead)
def update_subject(
    issue_id: Identity,
    subject_id: Identity,
    data: SubjectWrite,
    db: DatabaseSession,
    actor: CurrentUser,
    expected_version: ExpectedVersion,
) -> SubjectRead:
    return service.update_subject(
        db, actor, issue_id, subject_id, expected_version, data
    )


@router.delete("/{issue_id}/subjects/{subject_id}", status_code=204)
def delete_subject(
    issue_id: Identity,
    subject_id: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    expected_version: ExpectedVersion,
) -> Response:
    service.delete_subject(db, actor, issue_id, subject_id, expected_version)
    return Response(status_code=204)


@router.get("/{issue_id}/actions", response_model=list[ActionRead])
def actions(
    issue_id: Identity, db: DatabaseSession, actor: CurrentUser
) -> list[ActionRead]:
    return service.list_actions(db, actor, issue_id)


@router.post("/{issue_id}/actions", response_model=ActionRead, status_code=201)
def add_action(
    issue_id: Identity, data: ActionCreate, db: DatabaseSession, actor: CurrentUser
) -> ActionRead:
    return service.add_action(db, actor, issue_id, data)


@router.patch("/{issue_id}/actions/{action_id}", response_model=ActionRead)
def update_action(
    issue_id: Identity,
    action_id: Identity,
    data: ActionPatch,
    db: DatabaseSession,
    actor: CurrentUser,
) -> ActionRead:
    return service.update_action(db, actor, issue_id, action_id, data)


@router.get("/{issue_id}/evidence", response_model=list[EvidenceRead])
def evidence(
    issue_id: Identity, db: DatabaseSession, actor: CurrentUser
) -> list[EvidenceRead]:
    return service.list_evidence(db, actor, issue_id)


@router.post("/{issue_id}/evidence", response_model=EvidenceRead, status_code=201)
def add_evidence(
    issue_id: Identity, data: EvidenceCreate, db: DatabaseSession, actor: CurrentUser
) -> EvidenceRead:
    return service.add_evidence(db, actor, issue_id, data)


@router.get("/{issue_id}/external-links", response_model=list[ExternalLinkRead])
def external_links(
    issue_id: Identity, db: DatabaseSession, actor: CurrentUser
) -> list[ExternalLinkRead]:
    return service.list_links(db, actor, issue_id)


@router.post(
    "/{issue_id}/external-links", response_model=ExternalLinkRead, status_code=201
)
def add_external_link(
    issue_id: Identity,
    data: ExternalLinkCreate,
    db: DatabaseSession,
    actor: CurrentUser,
) -> ExternalLinkRead:
    return service.add_link(db, actor, issue_id, data)


@router.delete("/{issue_id}/external-links/{link_id}", status_code=204)
def delete_external_link(
    issue_id: Identity,
    link_id: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    expected_version: ExpectedVersion,
) -> Response:
    service.delete_link(db, actor, issue_id, link_id, expected_version)
    return Response(status_code=204)


@router.get("/{issue_id}/events", response_model=EventPage)
def events(
    issue_id: Identity,
    db: DatabaseSession,
    actor: CurrentUser,
    cursor: Annotated[int | None, Query(gt=0)] = None,
    limit: Limit = 25,
) -> EventPage:
    return service.list_events(db, actor, issue_id, cursor, limit)


@router.get("/{issue_id}/events/{event_id}", response_model=IssueHistoryDetails)
def history_event(
    issue_id: Identity, event_id: Identity, db: DatabaseSession, actor: CurrentUser
):
    # Read the selected event's own snapshot, not the current issue.
    return history.details(db, actor, issue_id, event_id)


@router.get("/{issue_id}/lifecycle/{stage}", response_model=LifecycleStageDetails)
def lifecycle_stage(
    issue_id: Identity, stage: IssueStatus, db: DatabaseSession, actor: CurrentUser
) -> LifecycleStageDetails:
    # One read-only endpoint resolves all earlier stages through the existing revision history.
    return history.lifecycle_stage(db, actor, issue_id, stage)


@router.get("/{issue_id}/revisions/{revision_id}", response_model=IssueHistoryDetails)
def history_revision(
    issue_id: Identity, revision_id: Identity, db: DatabaseSession, actor: CurrentUser
):
    # Baseline snapshots are available even when no original event was linked.
    return history.details(db, actor, issue_id, revision_id, revision=True)
