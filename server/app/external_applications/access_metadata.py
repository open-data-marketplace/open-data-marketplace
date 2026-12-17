"""Document caller boundaries without replacing resource authorization in services."""

from collections.abc import Iterator
from typing import Literal

from fastapi.dependencies.models import Dependant
from pydantic import BaseModel, Field

from app.application_domains.responsibility import ASSET_METADATA_ROLES
from app.authorization.domain_scope import PUBLICATION_ROLES
from app.users.roles import MATURITY_ROLES


class CallerAccess(BaseModel):
    # Each alternative describes its own grants; credentials never combine callers' authority.
    caller: Literal["anonymous", "human", "external_agent", "external_application"]
    permissions: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    domain_scope: str
    human_approval: list[str] = Field(default_factory=list)


class OperationAccess(BaseModel):
    # Structured access is consumed by Swagger descriptions, filtered exports and the portal.
    alternatives: list[CallerAccess]


# These bootstrap routes are deliberately reachable before an identity exists.
PRE_SESSION_PATHS = {
    "/developer/mcp-reference",
    "/health",
    "/ready",
    "/config/public",
    "/branding/public",
    "/branding/assets/{identifier}",
    "/auth/providers",
    "/auth/session",
    "/auth/oidc/login",
    "/auth/oidc/callback",
    "/auth/register",
    "/auth/login",
    "/auth/logout",
}


def dependency_names(node: Dependant) -> Iterator[str]:
    # Specialized dependencies can narrow a shared identity resolver, so inspect the complete tree.
    for dependency in node.dependencies:
        if dependency.call is not None:
            yield f"{dependency.call.__module__}.{dependency.call.__name__}"
        yield from dependency_names(dependency)


def caller_access(names: set[str], path: str, method: str) -> OperationAccess:
    # Match the most restrictive identity wrapper before the broader resolver underneath it.
    short = {name.rsplit(".", 1)[-1] for name in names}
    human = "Enabled browser-session User; resource action permissions, ownership and workflow checks apply. Contextual rights are available from /authorization/capabilities."
    scope = "The requested resource's visibility, Data Domain and ownership policy; a browser session does not grant application scope."
    callers: list[CallerAccess] = []
    if short & {"get_application_principal", "get_application_publication_principal"}:
        callers.append(
            CallerAccess(
                caller="external_application",
                domain_scope="The application's exact accountable Data Domain.",
            )
        )
    elif "maintenance_actor" in short:
        callers.extend(
            [
                CallerAccess(
                    caller="human",
                    conditions=[
                        human,
                        "Enabled human sessions can read Manual Sources without an application grant."
                        if method == "GET"
                        else f"Administrator or Application Domain custody ({', '.join(ASSET_METADATA_ROLES)}) for the Source System; contribution availability, active Source state and version guards also apply.",
                    ],
                    domain_scope=scope,
                ),
                CallerAccess(
                    caller="external_application",
                    permissions=["manual_asset_maintenance:{source_system_id}"],
                    conditions=[
                        "An administrator must explicitly enable the per-source Manual Asset maintenance grant; a global API permission does not replace it."
                    ],
                    domain_scope="The Application, Manual Source system and Assets must share the exact Data Domain.",
                ),
            ]
        )
    elif short & {
        "get_current_principal",
        "get_publication_principal",
        "get_maturity_reader",
    }:
        callers.extend(
            [
                CallerAccess(caller="human", conditions=[human], domain_scope=scope),
                CallerAccess(
                    caller="external_agent",
                    conditions=[
                        "Enabled External agent with explicit operation permissions; no browser-session fallback."
                    ],
                    domain_scope="The Agent's effective Data Domain grants and resource visibility.",
                ),
            ]
        )
        if "get_maturity_reader" in short:
            callers[-1].permissions = ["data_management_maturity:read"]
            callers[-1].conditions.append(
                "Enterprise-wide evaluation additionally requires data_management_maturity:enterprise_read."
            )
    elif short & {
        "get_current_user",
        "admin_actor",
        "get_assistant_identity",
        "authenticated_context",
        "authenticated_suggestion_context",
        "authenticated_read_context",
        "authenticated_streaming_context",
    }:
        callers.append(
            CallerAccess(caller="human", conditions=[human], domain_scope=scope)
        )
    else:
        if (
            not short & {"get_catalogue_reader", "get_optional_user"}
            and path not in PRE_SESSION_PATHS
        ):
            raise RuntimeError(f"No documented caller boundary for {method} {path}")
        # Public-safe catalogue projections still require a human session in private deployments.
        conditions = (
            ["Anonymous catalogue access is available only in public access mode."]
            if "get_catalogue_reader" in short
            else [
                "Pre-session endpoint; request-specific authentication and validation still apply."
            ]
        )
        callers.append(
            CallerAccess(
                caller="anonymous",
                conditions=conditions,
                domain_scope="Only the endpoint's public-safe projection; no application or Agent grants.",
            )
        )
        if short & {"get_catalogue_reader", "get_optional_user"}:
            callers.append(
                CallerAccess(caller="human", conditions=[human], domain_scope=scope)
            )
    if path.startswith("/admin/") or "admin_actor" in short:
        for caller in callers:
            caller.permissions.append("admin")
    for caller in callers:
        if (
            caller.caller == "human"
            and path == "/data-quality/executions"
            and method == "POST"
        ):
            caller.permissions = ["admin"]
        if caller.caller == "external_agent" and path.startswith("/data-products/"):
            caller.permissions = ["data_product_get"]
        if caller.caller == "human" and "get_maturity_reader" in short:
            caller.conditions.append(
                f"Required platform role: one of {', '.join(MATURITY_ROLES)}."
            )
        if caller.caller == "human" and path.startswith("/data-product-publication"):
            caller.permissions = ["can_publish_data_product"]
            caller.conditions.append(
                f"Administrator or one of {', '.join(PUBLICATION_ROLES)} in the exact destination Data Domain. Owner nomination is separately limited by ownership transfer authority."
            )
        if (
            caller.caller == "human"
            and path.startswith("/data-products/")
            and method == "GET"
        ):
            caller.conditions.append(
                "Enabled Users can read existing Products and their retained publication evidence without an application or Agent grant."
            )
        if caller.caller == "external_agent" and path == "/data-quality/executions":
            caller.permissions = ["data_quality.ingest"]
        if caller.caller == "external_agent" and path.startswith(
            "/data-product-publication"
        ):
            caller.permissions = [
                "data_product_publish"
                if path != "/data-product-publications/validate"
                else "data_product_validate_publication"
            ]
            if path == "/data-product-publication-drafts":
                caller.permissions = [
                    "data_product_create_publication_draft",
                    "data_product_publish",
                    "data_product_publish.nominate_owner",
                ]
            caller.conditions.append(
                f"Publication also requires an exact-domain Agent responsibility in {', '.join(PUBLICATION_ROLES)}; operation grants do not replace domain authority."
            )
    if path.startswith("/data-use-contracts") and method in {"POST", "PUT", "PATCH"}:
        for caller in callers:
            caller.human_approval.append(
                "Usage requires the responsible Data Product Owners' approval. Only the assigned approver may decide; administrator overrides require a recorded reason. Submission or validation is not approval."
            )
    publication_workflow = path.startswith(
        ("/data-product-publication", "/application/data-products")
    ) or (
        path.startswith("/data-products/")
        and any(
            part in path
            for part in (
                "ui-publication",
                "ui-major-proposals",
                "ownership",
                "acknowledge",
            )
        )
    )
    if publication_workflow and method not in {"GET", "HEAD"}:
        for caller in callers:
            caller.human_approval.append(
                "The assigned human Data Product Owner must acknowledge ownership before publication. Applications and Agents cannot acknowledge for that person; staging or validation is not publication."
            )
    if path == "/application/business-terms" and method == "POST":
        for caller in callers:
            caller.conditions.append(
                "Creates a first draft only. Publication requires an authorized human publisher or a separately granted application publication operation; draft creation grants no publication rights."
            )
    if path.startswith("/application/issues"):
        for caller in callers:
            caller.conditions.extend(
                [
                    "Only exact-domain Issues whose linked subjects satisfy application catalogue visibility are accessible; private Glossaries, unpublished Terms and foreign context are excluded before pagination.",
                    "Writes require current explicit grants, enabled Issue contributions and expected_version; creation instead requires a UUID Idempotency-Key. Applications are recorded as their own timeline and audit actor.",
                ]
            )
            caller.human_approval.append(
                "Owner assignment, plan approval, verification approval, closure, reopening and risk acceptance remain human-only. Progress updates and submission for verification do not approve those decisions."
            )
    return OperationAccess(alternatives=callers)


def access_description(access: OperationAccess) -> str:
    # Standard Markdown makes the same access facts visible in unmodified Swagger UI.
    labels = {
        "anonymous": "Anonymous",
        "human": "Human browser session",
        "external_agent": "External agent",
        "external_application": "External application",
    }
    sections = []
    for caller in access.alternatives:
        grants = (
            ", ".join(f"`{permission}`" for permission in caller.permissions)
            or "No fixed capability code; the conditions below apply."
        )
        approval = (
            " ".join(caller.human_approval)
            or "No separate human approval is documented for this operation; resource and workflow conditions still apply."
        )
        sections.append(
            f"**{labels[caller.caller]}**\n\n- Required permissions: {grants}\n- Data Domain: {caller.domain_scope}\n- Conditions: {' '.join(caller.conditions) or 'Enabled identity and current grants required.'}\n- Human approval: {approval}"
        )
    return "\n\n### Access requirements\n\n" + "\n\n".join(sections)
