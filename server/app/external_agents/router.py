"""Session-authenticated server settings for external agents."""

from fastapi import APIRouter, Response
from sqlalchemy import select

from app.core.dependencies import CurrentUser, DatabaseSession
from app.external_agents import service
from app.external_agents.model import AgentInvocation
from app.external_agents.permissions import GLOBAL_READ_TOOLS, READ_TOOLS
from app.external_agents.schemas import (
    AgentConfiguration,
    AgentInvocationRead,
    AgentToolOption,
    ExternalAgentTokenCreate,
    ExternalAgentTokenCreated,
    ExternalAgentTokenExpiryUpdate,
    ExternalAgentTokenRead,
)

router = APIRouter(prefix="/admin/external-agent-tokens", tags=["Server settings"])


@router.get("/tools", response_model=list[AgentToolOption])
def list_tools(actor: CurrentUser) -> list[AgentToolOption]:
    # Administrators configure grants using a server-owned catalogue, never caller-supplied tool names.
    service.require_admin(actor)
    options = [
        AgentToolOption(
            name=name,
            label=name.replace("_", " ").capitalize(),
            description=(
                "Read only this caller’s own submitted access requests and approvals. Issuer requests are never included."
                if name == "data_product_list_access_requests"
                else "Find missing descriptions/definitions and missing Asset/Application ownership across all domains. Read only; no automatic fixes."
                if name == "data_management_list_governance_gaps"
                else "Read-only CDE search within the assigned designation domain, respecting Business Term visibility. Enterprise and cross-domain CDEs are excluded; no lifecycle or edit access."
                if name == "cde_search"
                else "Read-only catalogue discovery across all domains, except CDEs remain limited to the assigned designation domain and readable Business Terms. Credentials and source connections are excluded."
                if name == "data_management_search"
                else "Read-only enterprise Data Management Maturity analysis with deterministic current-state definitions and bounded evidence. Requires data_management_maturity:read, data_management_maturity:enterprise_read and explicit tool grant; contractual coverage is not runtime usage."
                if name
                in {
                    "data_management_list_maturity_indicators",
                    "data_management_get_maturity",
                    "data_management_list_maturity_records",
                    "data_management_analyze_maturity_record",
                    "data_management_get_governance_context",
                    "data_management_list_overlapping_gaps",
                    "source_system_analyze_maturity",
                    "data_product_analyze_contract_coverage",
                    "data_management_get_responsibilities",
                    "data_domain_analyze_maturity",
                    "cde_list_product_quality_gaps",
                    "data_product_list_quality_gaps",
                    "data_product_list_low_quality",
                    "source_system_list_quality_gaps",
                    "use_case_list_quality_risks",
                }
                else "Read-only metadata across all domains, independent of the assigned domain. Credentials and source connections are excluded."
                if name in GLOBAL_READ_TOOLS
                and name
                not in {
                    "data_management_list_maturity_indicators",
                    "data_management_get_maturity",
                    "data_management_list_maturity_records",
                    "data_management_analyze_maturity_record",
                    "data_management_get_governance_context",
                    "data_management_list_overlapping_gaps",
                    "source_system_analyze_maturity",
                    "data_product_analyze_contract_coverage",
                    "data_management_get_responsibilities",
                    "data_domain_analyze_maturity",
                    "cde_list_product_quality_gaps",
                    "data_product_list_quality_gaps",
                    "data_product_list_low_quality",
                    "source_system_list_quality_gaps",
                    "use_case_list_quality_risks",
                }
                else "Read recorded metadata within the assigned domain."
            ),
        )
        for name in READ_TOOLS
    ] + [
        AgentToolOption(
            name="data_product_create_publication_draft",
            label="Create programmatic Product draft",
            description="Create an unpublished programmatic Product and a human ownership task. Requires explicit draft, publish and owner-nomination grants plus exact-domain Lead Data Steward.",
        ),
        AgentToolOption(
            name="data_product_publish",
            label="Publish Data Product",
            description="Publish a confirmed immutable release; requires exact-domain Lead Data Steward and separately granted owner nomination. No access provisioning.",
        ),
        AgentToolOption(
            name="data_product_validate_publication",
            label="Validate publication",
            description="Validate a declaration without saving; requires exact-domain Lead Data Steward and explicit human owner nomination.",
        ),
        AgentToolOption(
            name="data_product_publish.nominate_owner",
            label="Nominate publication owner",
            description="Nominate one enabled human owner for a publication; this cannot acknowledge ownership on their behalf.",
        ),
        AgentToolOption(
            name="data_issue_add_comment",
            label="Add Data Issue comment",
            description="Post a comment as this independent agent, only after explicit intent. Requires assigned-domain Steward/Lead Data Steward and readable issue subjects; grants no editing, issue-read or lifecycle permissions.",
        ),
        AgentToolOption(
            name="data_issue_create",
            label="Create data issue",
            description="Create a persistent Data Issue only after explicit intent; exact assigned-domain Steward or Lead Data Steward authority and readable subjects required. Suggested assignment does not assign accountable ownership.",
        ),
        AgentToolOption(
            name="use_case_create",
            label="Create use case",
            description="Create a Use Case in the assigned domain with an existing human owner. Requires Steward or Lead Data Steward role; does not submit contracts or grant data access.",
        ),
        AgentToolOption(
            name="data_product_execute_access_request.prepare",
            label="Prepare access request",
            description="Prepare an immutable access request within the assigned domain, attributed to this agent. Does not submit or grant access.",
        ),
        AgentToolOption(
            name="data_product_execute_access_request.submit",
            label="Submit access request",
            description="Submit this agent’s prepared request after explicit confirmation. Product owners must approve; no access is provisioned.",
        ),
        AgentToolOption(
            name="data_quality.ingest",
            label="Ingest Data Quality results",
            description="Submit Data Quality execution results only for Assets in the agent's assigned Data Domain. Requires explicit administrator grant.",
        ),
    ]

    # Enrich the existing grant catalog from actual registration; execution policy stays elsewhere.
    import asyncio

    from app.external_agents.tool_presentation import present
    from app.mcp.tools import mcp

    return present(options, asyncio.run(mcp.get_tools()))


@router.get("/audit", response_model=list[AgentInvocationRead])
def read_audit(
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    agent_id: int | None = None,
):
    # A bounded audit feed makes tool decisions attributable without exposing metadata contents.
    service.require_admin(actor)
    response.headers["Cache-Control"] = "no-store"
    query = (
        select(AgentInvocation)
        .where(AgentInvocation.caller_kind == "agent")
        .order_by(AgentInvocation.id.desc())
        .limit(100)
    )
    if agent_id is not None:
        query = query.where(AgentInvocation.agent_id == agent_id)
    return list(db.scalars(query))


@router.put("/{token_id}/configuration", response_model=ExternalAgentTokenRead)
def configure_agent(
    token_id: int,
    data: AgentConfiguration,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Saving configuration never changes or reveals a credential secret.
    response.headers["Cache-Control"] = "no-store"
    return service.configure_agent(db, actor, token_id, data)


@router.post("/{token_id}/rotate", response_model=ExternalAgentTokenCreated)
def rotate_token(
    token_id: int, db: DatabaseSession, actor: CurrentUser, response: Response
):
    # Administrators receive a replacement secret once; the previous credential stops immediately.
    response.headers["Cache-Control"] = "no-store"
    record, token = service.rotate_token(db, actor, token_id)
    return ExternalAgentTokenCreated(
        **ExternalAgentTokenRead.model_validate(record).model_dump(), token=token
    )


@router.get("", response_model=list[ExternalAgentTokenRead])
def list_tokens(db: DatabaseSession, actor: CurrentUser, response: Response):
    # Credential metadata should not be cached by shared intermediaries.
    response.headers["Cache-Control"] = "no-store"
    return service.list_tokens(db, actor)


@router.post("", response_model=ExternalAgentTokenCreated, status_code=201)
def create_token(
    data: ExternalAgentTokenCreate,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Deliver the new secret only to the administrator who created it.
    response.headers["Cache-Control"] = "no-store"
    record, token = service.create_token(db, actor, data)
    return ExternalAgentTokenCreated(
        **ExternalAgentTokenRead.model_validate(record).model_dump(), token=token
    )


@router.delete("/inactive", response_model=list[ExternalAgentTokenRead])
def cleanup_tokens(db: DatabaseSession, actor: CurrentUser, response: Response):
    # Return the remaining inventory so the browser reflects the server's cleanup result.
    response.headers["Cache-Control"] = "no-store"
    return service.cleanup_tokens(db, actor)


@router.patch("/{token_id}", response_model=ExternalAgentTokenRead)
def change_expiry(
    token_id: int,
    data: ExternalAgentTokenExpiryUpdate,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
):
    # Extend or shorten an active token's lifetime without revealing its secret again.
    response.headers["Cache-Control"] = "no-store"
    return service.change_expiry(db, actor, token_id, data)


@router.post("/{token_id}/expire", response_model=ExternalAgentTokenRead)
def expire_token(
    token_id: int, db: DatabaseSession, actor: CurrentUser, response: Response
):
    # Let administrators stop a token immediately while retaining its inventory entry.
    response.headers["Cache-Control"] = "no-store"
    return service.expire_token(db, actor, token_id)


@router.delete("/{token_id}/entry", status_code=204)
def delete_token(token_id: int, db: DatabaseSession, actor: CurrentUser):
    # Permanent removal requires its own explicit browser confirmation.
    service.delete_token(db, actor, token_id)


@router.delete("/{token_id}", status_code=204)
def revoke_token(token_id: int, db: DatabaseSession, actor: CurrentUser):
    # Keep the inventory record while permanently disabling its credential.
    service.revoke_token(db, actor, token_id)
