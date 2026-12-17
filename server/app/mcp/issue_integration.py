"""Explicit API-policy Issue workflows, separate from legacy stewardship MCP grants."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.authorization.principal import Principal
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
from app.external_agents.issue_principal import IssueAgentPrincipal
from app.external_agents.service import current_agent
from app.external_applications import issue_service
from app.external_applications.catalog_schemas import ApplicationSearch
from app.external_applications.issue_schemas import (
    ApplicationEvidencePage,
    ApplicationIssueCreate,
    ApplicationIssueFilters,
    ApplicationIssuePage,
)
from app.mcp.asset_maintenance import independent_agent


class IssueIdInput(BaseModel):
    """Use a stable Issue ID without accepting caller or domain selectors."""

    model_config = ConfigDict(extra="forbid")
    data_issue_id: int = Field(gt=0)


class IssueEvidenceListInput(ApplicationSearch):
    """Filter eligible evidence before bounded totals and paging."""

    data_issue_id: int = Field(gt=0)


class IssueReportInput(ApplicationIssueCreate):
    """Report within the registered domain with a stable caller-owned intake key."""

    request_key: UUID
    confirmed: Literal[True]


class IssueEvidenceInput(EvidenceCreate):
    """Retain a source reference with current Issue version and explicit caller intent."""

    data_issue_id: int = Field(gt=0)
    confirmed: Literal[True]


class EditProgress(IssuePatch):
    """Patch narrative fields without changing authority or workflow state."""

    action: Literal["edit"]


class PlanningProgress(PlanningPatch):
    """Change impact and timing without approving a plan."""

    action: Literal["planning"]


class TriageProgress(StartTriageCommand):
    """Begin triage without completing it or assigning ownership."""

    action: Literal["start_triage"]


class ReasonProgress(ReasonCommand):
    """Bound progress to existing non-approval transitions."""

    action: Literal["start", "unblock", "submit_for_verification"]


class BlockProgress(BlockCommand):
    """Record a blocking reason without making an approval decision."""

    action: Literal["block"]


class IssueProgressInput(IssueIdInput):
    """One explicit, version-checked progress operation; human decisions are not part of this union."""

    confirmed: Literal[True]
    update: Annotated[
        EditProgress
        | PlanningProgress
        | TriageProgress
        | ReasonProgress
        | BlockProgress,
        Field(discriminator="action"),
    ]


def integration_actor(
    db: Session, actor: Principal, tool: str, *, write: bool = False
) -> IssueAgentPrincipal:
    # Validate the exact advertised grant as well as the shared read prerequisite before selecting API policy.
    fresh = current_agent(
        db, independent_agent(actor), {tool, "data_issue_get_workspace"}, lock=write
    )
    return IssueAgentPrincipal(
        fresh.agent_id,
        fresh.credential_id,
        fresh.name,
        fresh.domain_id,
        fresh.domain_role,
        fresh.permissions,
    )


def list_issues(
    db: Session, actor: Principal, data: ApplicationIssueFilters
) -> ApplicationIssuePage:
    # SQL visibility and filters precede counts, even when every linked subject has a different type.
    return issue_service.list_issues(
        db, integration_actor(db, actor, "data_issue_list"), data
    )


def read_issue(db: Session, actor: Principal, data: IssueIdInput) -> IssueDetail:
    # The API projection is separate from unchanged human-only search/get tools.
    return service.read_issue(
        db, integration_actor(db, actor, "data_issue_get_workspace"), data.data_issue_id
    )


def report_issue(db: Session, actor: Principal, data: IssueReportInput) -> IssueDetail:
    # Domain routing is server-owned; a replay rechecks current subject visibility and read authority.
    caller = integration_actor(db, actor, "data_issue_report", write=True)
    return service.report_issue(
        db,
        caller,
        IssueCreate(
            **data.model_dump(exclude={"request_key", "confirmed"}),
            data_domain_id=caller.domain_id,
        ),
        request_key=data.request_key,
    )


def list_evidence(
    db: Session, actor: Principal, data: IssueEvidenceListInput
) -> ApplicationEvidencePage:
    # No attachment storage handle or inaccessible revision/result pointer bypasses API evidence visibility.
    return issue_service.list_evidence(
        db,
        integration_actor(db, actor, "data_issue_list_evidence"),
        data.data_issue_id,
        ApplicationSearch(search=data.search, offset=data.offset, limit=data.limit),
    )


def add_evidence(
    db: Session, actor: Principal, data: IssueEvidenceInput
) -> EvidenceRead:
    # A source reference is evidence, not a verification decision or authorization to fetch arbitrary files.
    return service.add_evidence(
        db,
        integration_actor(db, actor, "data_issue_add_evidence", write=True),
        data.data_issue_id,
        EvidenceCreate.model_validate(
            data.model_dump(exclude={"data_issue_id", "confirmed"})
        ),
    )


def update_progress(
    db: Session, actor: Principal, data: IssueProgressInput
) -> IssueDetail:
    # Only the API's bounded progress commands are reachable; unknown actions and authority fields fail validation.
    caller = integration_actor(db, actor, "data_issue_update_progress", write=True)
    values = data.update.model_dump(exclude_unset=True, exclude={"action"})
    action = data.update.action
    if action == "edit":
        patch = IssuePatch.model_validate(values)
        return service.edit_issue(
            db, caller, data.data_issue_id, patch.expected_version, patch
        )
    if action == "planning":
        return service.edit_planning(
            db, caller, data.data_issue_id, PlanningPatch.model_validate(values)
        )
    if action == "start_triage":
        return service.start_triage(
            db, caller, data.data_issue_id, StartTriageCommand.model_validate(values)
        )
    if action == "block":
        return service.block_issue(
            db, caller, data.data_issue_id, BlockCommand.model_validate(values)
        )
    command = ReasonCommand.model_validate(values)
    if action == "start":
        return service.start_issue(db, caller, data.data_issue_id, command)
    if action == "unblock":
        return service.unblock_issue(db, caller, data.data_issue_id, command)
    return service.submit_for_verification(db, caller, data.data_issue_id, command)
