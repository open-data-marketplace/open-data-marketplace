"""Create governed issues through the same checked intake as the Marketplace API."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.authorization.principal import Principal
from app.data_issues.schemas import IssueCreate, IssueDetail
from app.data_issues.service import report_issue
from app.mcp import runtime
from app.mcp.runtime import _HTTP_REQUEST, mcp
from app.mcp.transport import documented_tool


class DataIssueCreateInput(IssueCreate):
    """Use only after explicit creation intent, resolving stable subjects and routing domain."""

    # A caller-owned key and affirmative intent distinguish a retry from a fresh mutation.
    request_key: UUID = Field(
        description="Reuse this UUID only for the same creation request."
    )
    confirmed: Literal[True] = Field(
        description="Caller explicitly authorized creating this persistent issue."
    )


class DataIssueCreateResponse(BaseModel):
    """Persisted issue facts, including server-generated identity and lifecycle values."""

    data_issue_id: int
    issue: IssueDetail
    url: str
    request_key: UUID
    limitations: list[str]


def create_issue(
    db: Session, actor: Principal, data: DataIssueCreateInput
) -> DataIssueCreateResponse:
    # Transport intent and retry controls do not become user-editable issue fields.
    issue = report_issue(
        db,
        actor,
        IssueCreate.model_validate(
            data.model_dump(exclude={"request_key", "confirmed"})
        ),
        request_key=data.request_key,
    )
    return DataIssueCreateResponse(
        data_issue_id=issue.id,
        issue=issue,
        url=f"/#data-issues/{issue.id}",
        request_key=data.request_key,
        limitations=[
            "Intake permits zero or one PRIMARY; planning requires exactly one. Roles are PRIMARY, AFFECTED and ROOT_CAUSE.",
            "suggested_assignee_id suggests an eligible person; accountable owner is assigned later through the existing lifecycle.",
            "Primary Product and Asset routing rules remain authoritative. Source System and Application Domain context may be added automatically.",
            "A saved retry is reauthorized; creation does not grant independent agents issue search, read or lifecycle permissions. Agent replay after a later issue revision returns a conflict without disclosing that revision.",
        ],
    )


@documented_tool(
    mcp,
    annotations={
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    },
)
async def data_issue_create(
    input: DataIssueCreateInput, request: Request = _HTTP_REQUEST
) -> DataIssueCreateResponse:
    """Create one persistent Data Issue only after explicit caller authorization (confirmed=true). Resolve stable IDs first; never guess ambiguous entities. Requires title, description, accountable data_domain_id and UUID request_key. Reuses IssueCreate: category QUALITY/COVERAGE/SEMANTICS/GOVERNANCE/PRODUCT_CONTRACT/ACCESS or unclassified; severity/priority low/medium/high/critical default medium. subjects (maximum 25) use asset, data_product, business_term, glossary, data_domain, application_domain, source_system, use_case or data_use_contract and PRIMARY/AFFECTED/ROOT_CAUSE roles. Existing intake permits zero or one PRIMARY and distinct type/ID/role triples, including the same subject in different roles; planning later requires one PRIMARY. Product and Asset primary routing rules apply; a Domain subject does not replace accountable data_domain_id. Optional suggested_assignee_id must be an enabled responsibility holder and does not assign ownership. Human users retain existing reporting rights; independent agents need data_issue_create, Steward/Lead Data Steward and exact assigned-domain subject visibility. Returns persisted NEW issue, server identity, subjects, history-backed retry key and relative URL. data_issue_id can feed data_issue_get for authorized human sessions. Reuse request_key with identical input after timeout; changed input conflicts and every replay rechecks access. Agent replay after a later revision conflicts without revealing new history. No automatic issue creation from analytical findings. No issue-read or lifecycle grant is implied."""
    # Use the existing authentication, grant, invocation audit and sanitized error boundary.
    return await runtime._execute(
        "data_issue_create", request, lambda db, actor: create_issue(db, actor, input)
    )
