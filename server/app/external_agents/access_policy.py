"""Reviewed access facts shared by MCP discovery, Settings and developer documentation.

These facts describe existing service checks. They never add grants, infer permission
from an annotation, or replace resource-specific authorization.
"""

from app.external_agents.permissions import (
    API_POLICY_TOOLS,
    ASSET_WRITE_TOOLS,
    CALLER_READ_TOOLS,
    GLOBAL_READ_TOOLS,
    GLOSSARY_WRITE_TOOLS,
    ISSUE_API_TOOLS,
    ISSUE_API_WRITE_TOOLS,
    LINEAGE_READ_PREREQUISITES,
    LINEAGE_WRITE_TOOLS,
    QUALITY_CHECK_CREATE,
    SUPPORTED_PERMISSIONS,
    TERM_WORKSPACE_TOOLS,
    WRITE_TOOLS,
)
from app.mcp.naming import primary_subject

PUBLICATION = frozenset(
    {"data_product_publish", "data_quality.ingest", "business_term_publish"}
)
PUBLISHING_TOOLS = frozenset(
    {
        "data_product_publish",
        "data_product_validate_publication",
        "data_product_create_publication_draft",
    }
)
ENTERPRISE_TOOLS = frozenset(
    {
        "data_management_list_maturity_indicators",
        "data_management_get_metric",
        "data_management_get_maturity",
        "data_management_list_maturity_records",
        "data_management_analyze_maturity_record",
        "data_management_get_governance_context",
        "data_management_list_overlapping_gaps",
        "source_system_analyze_maturity",
        "data_product_analyze_contract_coverage",
        "data_management_get_responsibilities",
        "data_domain_analyze_maturity",
        "source_system_list_disabled_asset_owners",
        "data_domain_list_disabled_stewards",
        "data_product_list_limited_reuse",
        "use_case_list_value_gaps",
        "cde_list_product_quality_gaps",
        "data_product_list_quality_gaps",
        "data_product_list_low_quality",
        "source_system_list_quality_gaps",
        "use_case_list_quality_risks",
    }
)


def access_facts(permission: str) -> dict[str, object]:
    # Preserve the exact existing grant vocabulary and distinguish prerequisites from the grant itself.
    source = permission.partition(".")[0]
    capability = permission.startswith("data_management_maturity:")
    required = [permission] if permission in SUPPORTED_PERMISSIONS else []
    if source in ENTERPRISE_TOOLS:
        required += [
            "data_management_maturity:read",
            "data_management_maturity:enterprise_read",
        ]
    if permission in PUBLISHING_TOOLS:
        required += ["data_product_publish.nominate_owner"]
    if permission == "data_product_create_publication_draft":
        required += ["data_product_publish"]
    if permission in ASSET_WRITE_TOOLS:
        required += ["data_asset_get"]
    if permission in GLOSSARY_WRITE_TOOLS:
        required += ["glossary_get_context"]
    if permission in TERM_WORKSPACE_TOOLS:
        required += ["glossary_get_context", "business_term_get_workspace"]
    if permission in ISSUE_API_TOOLS:
        required += ["data_issue_get_workspace"]
    if permission in LINEAGE_WRITE_TOOLS:
        required += LINEAGE_READ_PREREQUISITES
    roles = (
        ["Lead Data Steward"]
        if source in PUBLISHING_TOOLS
        else ["Steward", "Lead Data Steward"]
        if source in {"use_case_create", "data_issue_create", "data_issue_add_comment"}
        else []
    )
    action = (
        "publish"
        if permission in PUBLICATION
        else "write"
        if (
            permission in WRITE_TOOLS
            or "." in permission
            and permission != "data_quality.ingest"
            or permission == "data_product_validate_publication"
        )
        else "read"
    )
    scope = (
        "Only this agent's own submitted requests; no issuer or other agent history."
        if source in CALLER_READ_TOOLS
        else "Explicit global metadata read, including permitted private metadata; assigned domain does not narrow this grant. Resource projections and related evidence retain their own checks."
        if source in GLOBAL_READ_TOOLS
        else "Exact assigned Data Domain. Asset/Source discovery follows Product membership and contains descendants; a foreign Product link stops inheritance. Per-resource visibility and contribution settings still apply."
    )
    if source in ENTERPRISE_TOOLS or capability:
        scope += " Enterprise analytical grants are additional; root selection, readable evidence and metric populations remain distinct."
    if source == "cde_search":
        scope = "Assigned CDE designation domain and readable Business Terms only; no enterprise/shared CDE discovery."
    if source in PUBLISHING_TOOLS:
        scope = "Exact assigned Data Domain and Lead Data Steward role; referenced Assets require the publication service's active Source/domain checks."
    if permission == "data_quality.ingest":
        scope = "HTTP execution ingestion for Assets in the assigned Data Domain; no MCP tool is registered for this grant."
    if permission not in SUPPORTED_PERMISSIONS:
        scope = "Unavailable to independent agents. Human callers require the tool's resource-specific authorization."
    if source in API_POLICY_TOOLS:
        scope = (
            "Independent agents only; exact assigned domain responsibility roster, without child-domain inheritance. A roster entry grants no assignment eligibility."
            if source == "data_domain_list_responsibilities"
            else "Independent agents only; API write policy: exact effective Asset Data Domain, scan eligibility, enabled Asset contributions and separate data_asset_get prerequisite. No Product-membership or owner-domain fallback. Any configured role may use explicitly granted writes; existing human-owner validation and inheritance are unchanged."
        )
    if source in GLOSSARY_WRITE_TOOLS:
        scope = "Independent agents only; API authoring policy: exact assigned Data Domain, ordinary public Glossaries, enabled Glossary/Term contributions, existing human-owner validation and live grants. Requires glossary_get_context; any configured role may use explicit grants. Edits replace only Glossary name/description; Terms are first drafts only. Existing reads and publication rights are unchanged."
    if source in TERM_WORKSPACE_TOOLS:
        scope = "Independent agents only; API Term workspace policy: exact assigned Data Domain, ordinary public Glossary, current active native Business Term and native content revision. Explicit workspace/context grants are required; any configured role may use explicit grants. Writes require current row_version and confirmation; publication also requires the exact working revision, enabled contributions and no pending relationship/Product-link proposals. Owner, hierarchy, kind, privacy and existing metadata reads remain unchanged."
    if source in ISSUE_API_TOOLS:
        scope = "Independent agents only; Issue API policy: exact assigned Data Domain and visibility of every linked subject, public eligible catalogue context and scoped evidence pointers. Requires data_issue_get_workspace; any configured role may use explicit grants. New grants are separate from legacy Issue creation/comment stewardship and human-only search/get. No human ownership, approval, verification decision, closure, reopening or risk acceptance authority."
    if source in LINEAGE_WRITE_TOOLS:
        scope = "Independent agents only; both Assets must satisfy API lineage scope: scan eligibility, exact effective Data Domain or an eligible effective Data Owner for unassigned Assets. Foreign assignments always block. Any configured role can use explicit grants. Saves require active technical types and an allowed Data Flow pair. Only this agent's own edges may be maintained; provider evidence blocks retraction. Contribution settings apply. Existing read scope is unchanged."
    if source == QUALITY_CHECK_CREATE:
        scope = "Independent agents only. Register an agent-owned Check on an active or deprecated Asset in the exact effective Data Domain. The producer identity is assigned by the server. A matching retry recovers only this agent's Check. History requires its own grant."
    if source == "data_quality_get_check_history":
        scope += " An agent can also read its own Check on an active or deprecated Asset in its exact effective Data Domain."
    approvals = []
    if source in ISSUE_API_WRITE_TOOLS:
        approvals = [
            "Humans retain owner assignment, completed triage/planning approval, verification decisions, closure/reopening and risk acceptance. Progress can start work only after human planning prerequisites; submission requests human verification."
        ]
    if source == "business_term_publish":
        approvals = [
            "Pending relationship or Product-link proposals require the existing human workflow; the agent cannot approve or activate them. The explicit publish grant is sufficient approval for eligible Term content."
        ]
    if source in PUBLISHING_TOOLS:
        approvals = [
            "Nominated human Product Owner must acknowledge ownership; the agent cannot acknowledge on their behalf."
        ]
    if permission == "data_product_execute_access_request.submit":
        approvals = [
            "Product owners approve the submitted Contract; submission never provisions access."
        ]
    confirmation = (
        "Explicit caller intent and confirmed=true; current service workflow/revision checks still apply."
        if source
        in {
            *ASSET_WRITE_TOOLS,
            *GLOSSARY_WRITE_TOOLS,
            *ISSUE_API_WRITE_TOOLS,
            *LINEAGE_WRITE_TOOLS,
            QUALITY_CHECK_CREATE,
            "business_term_update",
            "business_term_publish",
            "data_product_publish",
            "data_product_create_publication_draft",
            "data_issue_create",
            "data_issue_add_comment",
        }
        or permission == "data_product_execute_access_request.submit"
        else "Explicit caller creation intent; reuse request_id for retry recovery."
        if permission == "use_case_create"
        else "No mutation confirmation required."
    )
    try:
        area = (
            "Data Quality"
            if permission == "data_quality.ingest"
            else "Data Management"
            if capability
            else primary_subject(source)
        )
    except StopIteration:
        area = "Other"
        action = "unclassified"
    return {
        "business_area": area,
        "action": action,
        "transport": "capability"
        if capability
        else "http"
        if permission == "data_quality.ingest"
        else "mcp",
        "required_permissions": list(dict.fromkeys(required)),
        "required_roles": roles,
        "scope_policy": scope,
        "human_approval": approvals,
        "confirmation": confirmation,
    }


def supported_callers(name: str, available: bool) -> list[str]:
    # Integration-only adapters never turn a human MCP session into an application-policy write bypass.
    return (
        ["external_agent"]
        if name in API_POLICY_TOOLS
        else ["human", "external_agent"]
        if available
        else ["human"]
    )
