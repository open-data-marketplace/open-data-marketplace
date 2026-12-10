"""Application-only Issue intake, evidence and non-approval progress operations."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Response
from fastapi.responses import FileResponse

from app.core.dependencies import DatabaseSession
from app.data_issues import service
from app.data_issues.schemas import (
    BlockCommand,
    EvidenceCreate,
    EvidenceRead,
    IssueCreate,
    IssueDetail,
    IssuePatch,
    PlanningPatch,
    ReasonCommand,
    StartTriageCommand,
)
from app.external_applications import issue_service
from app.external_applications.authentication import CurrentApplicationPrincipal
from app.external_applications.catalog_schemas import ApplicationSearch
from app.external_applications.issue_schemas import (
    ApplicationEvidencePage,
    ApplicationIssueCreate,
    ApplicationIssueFilters,
    ApplicationIssuePage,
)

router = APIRouter(
    prefix="/application/issues",
    tags=["Application Issues"],
    responses={
        401: {"description": "Inactive application credential"},
        403: {
            "description": "Required grant missing, contributions paused or human decision required"
        },
        404: {
            "description": "Issue or linked context missing or outside supported domain visibility"
        },
        409: {
            "description": "Stale expected_version, conflicting retry or invalid lifecycle transition"
        },
    },
)
IssueId = Annotated[int, Path(gt=0)]


@router.get("", response_model=ApplicationIssuePage)
def list_issues(
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationIssueFilters, Query()],
):
    # Application discovery never adopts a human's personal work-queue rights.
    response.headers["Cache-Control"] = "no-store"
    return issue_service.list_issues(db, actor, filters)


@router.get("/{issue_id}", response_model=IssueDetail)
def read_issue(
    issue_id: IssueId,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Every linked subject retains public and exact-domain visibility.
    response.headers["Cache-Control"] = "no-store"
    return service.read_issue(db, actor, issue_id)


@router.post("", response_model=IssueDetail, status_code=201)
def create_issue(
    data: ApplicationIssueCreate,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    request_key: Annotated[UUID, Header(alias="Idempotency-Key")],
):
    # The immutable intake receipt makes an identical retry safe across credentials for the same application.
    response.headers["Cache-Control"] = "no-store"
    return service.report_issue(
        db,
        actor,
        IssueCreate(**data.model_dump(), data_domain_id=actor.domain_id),
        request_key=request_key,
    )


@router.patch("/{issue_id}", response_model=IssueDetail)
def edit_issue(
    issue_id: IssueId,
    data: IssuePatch,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Narrative edits cannot assign an owner or directly change lifecycle state.
    response.headers["Cache-Control"] = "no-store"
    return service.edit_issue(db, actor, issue_id, data.expected_version, data)


@router.patch("/{issue_id}/planning", response_model=IssueDetail)
def edit_planning(
    issue_id: IssueId,
    data: PlanningPatch,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Priority, severity and target date updates do not approve a remediation plan.
    response.headers["Cache-Control"] = "no-store"
    return service.edit_planning(db, actor, issue_id, data)


@router.get("/{issue_id}/evidence", response_model=ApplicationEvidencePage)
def list_evidence(
    issue_id: IssueId,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    filters: Annotated[ApplicationSearch, Query()],
):
    # Published revision and quality-result pointers are scoped before totals.
    response.headers["Cache-Control"] = "no-store"
    return issue_service.list_evidence(db, actor, issue_id, filters)


@router.post("/{issue_id}/evidence", response_model=EvidenceRead, status_code=201)
def add_evidence(
    issue_id: IssueId,
    data: EvidenceCreate,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Evidence records the application actor without creating a human submitter identity.
    response.headers["Cache-Control"] = "no-store"
    return service.add_evidence(db, actor, issue_id, data)


@router.get(
    "/{issue_id}/evidence/{evidence_id}/attachment",
    response_class=FileResponse,
    responses={
        200: {
            "description": "Retained evidence attachment",
            "content": {
                "application/octet-stream": {
                    "schema": {"type": "string", "format": "binary"}
                }
            },
        }
    },
)
def download_attachment(
    issue_id: IssueId,
    evidence_id: Annotated[int, Path(gt=0)],
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
):
    # Private file storage is accessible only through a checked Issue and evidence record.
    response = issue_service.attachment(db, actor, issue_id, evidence_id)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/{issue_id}/start-triage", response_model=IssueDetail)
def start_triage(
    issue_id: IssueId,
    data: StartTriageCommand,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Starting review never confirms accountable ownership.
    response.headers["Cache-Control"] = "no-store"
    return service.start_triage(db, actor, issue_id, data)


@router.post("/{issue_id}/start", response_model=IssueDetail)
def start_issue(
    issue_id: IssueId,
    data: ReasonCommand,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Work starts only after the existing human planning prerequisites are satisfied.
    response.headers["Cache-Control"] = "no-store"
    return service.start_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/block", response_model=IssueDetail)
def block_issue(
    issue_id: IssueId,
    data: BlockCommand,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Blocking retains a reason without changing the lifecycle status.
    response.headers["Cache-Control"] = "no-store"
    return service.block_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/unblock", response_model=IssueDetail)
def unblock_issue(
    issue_id: IssueId,
    data: ReasonCommand,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Resuming work preserves the same optimistic version guard as human commands.
    response.headers["Cache-Control"] = "no-store"
    return service.unblock_issue(db, actor, issue_id, data)


@router.post("/{issue_id}/submit-for-verification", response_model=IssueDetail)
def submit_for_verification(
    issue_id: IssueId,
    data: ReasonCommand,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
):
    # Submission requests independent human review and never approves or closes an Issue.
    response.headers["Cache-Control"] = "no-store"
    return service.submit_for_verification(db, actor, issue_id, data)
