"""The agent settings catalogue describes server-enforced MCP permissions."""

from fastapi import HTTPException

from app.authorization.principal import AgentPrincipal

CALLER_READ_TOOLS = ("data_product_list_access_requests",)

GLOBAL_READ_TOOLS = (
    "data_management_list_governance_gaps",
    "data_management_search",
    "business_term_get",
    "use_case_get",
    "data_asset_get",
    "source_system_get",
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
)

# Integration maintenance uses effective-domain API scope, separately from existing Product-membership reads.
ASSET_WRITE_TOOLS = ("data_asset_update_description", "data_asset_update_ownership")
GLOSSARY_WRITE_TOOLS = (
    "glossary_create",
    "glossary_update",
    "business_term_create_draft",
)
TERM_WORKSPACE_TOOLS = (
    "business_term_get_workspace",
    "business_term_update",
    "business_term_publish",
)
ISSUE_API_READ_TOOLS = (
    "data_issue_list",
    "data_issue_get_workspace",
    "data_issue_list_evidence",
)
ISSUE_API_WRITE_TOOLS = (
    "data_issue_report",
    "data_issue_add_evidence",
    "data_issue_update_progress",
)
ISSUE_API_TOOLS = (*ISSUE_API_READ_TOOLS, *ISSUE_API_WRITE_TOOLS)
LINEAGE_READ_PREREQUISITES = ("data_asset_get", "data_asset_get_lineage")
LINEAGE_WRITE_TOOLS = ("data_asset_update_lineage", "data_asset_delete_lineage")
QUALITY_CHECK_CREATE = "data_quality_create_check"
API_POLICY_TOOLS = (
    QUALITY_CHECK_CREATE,
    *LINEAGE_WRITE_TOOLS,
    *ISSUE_API_TOOLS,
    *TERM_WORKSPACE_TOOLS,
    "data_domain_list_responsibilities",
    *ASSET_WRITE_TOOLS,
    *GLOSSARY_WRITE_TOOLS,
)

READ_TOOLS = (
    *ISSUE_API_READ_TOOLS,
    "business_term_get_workspace",
    "data_domain_list_responsibilities",
    "data_quality_list_checks",
    "data_quality_get_asset",
    "data_quality_get_check_history",
    *GLOBAL_READ_TOOLS,
    *CALLER_READ_TOOLS,
    "data_product_search",
    "data_product_get",
    "data_product_get_release",
    "data_product_list_releases",
    "use_case_search",
    "business_term_search",
    "cde_search",
    "data_management_list_related_entities",
    "glossary_get_context",
    "data_asset_get_lineage",
    "data_asset_search",
    "source_system_search",
    "cde_list_product_quality_gaps",
    "data_product_list_quality_gaps",
    "data_product_list_low_quality",
    "source_system_list_quality_gaps",
    "use_case_list_quality_risks",
)


REQUEST_ACTIONS = (
    "data_product_execute_access_request.prepare",
    "data_product_execute_access_request.submit",
)
WRITE_TOOLS = (
    QUALITY_CHECK_CREATE,
    *LINEAGE_WRITE_TOOLS,
    *ISSUE_API_WRITE_TOOLS,
    "business_term_update",
    "business_term_publish",
    *GLOSSARY_WRITE_TOOLS,
    *ASSET_WRITE_TOOLS,
    "use_case_create",
    "data_issue_create",
    "data_issue_add_comment",
    "data_product_publish",
    "data_product_create_publication_draft",
)
PUBLICATION_TOOLS = ("data_product_validate_publication",)
PUBLICATION_ACTIONS = ("data_product_publish.nominate_owner",)
# The token catalogue and ingestion service must use the same action identifier.
DATA_QUALITY_INGEST_PERMISSION = "data_quality.ingest"

ANALYTICAL_PERMISSIONS = (
    "data_management_maturity:read",
    "data_management_maturity:enterprise_read",
    DATA_QUALITY_INGEST_PERMISSION,
)
SUPPORTED_PERMISSIONS = (
    *READ_TOOLS,
    *WRITE_TOOLS,
    *PUBLICATION_TOOLS,
    *PUBLICATION_ACTIONS,
    *REQUEST_ACTIONS,
    *ANALYTICAL_PERMISSIONS,
)


def granted_tool_names(principal: AgentPrincipal) -> frozenset[str]:
    # An agent sees a tool when it holds the tool itself or at least one of its actions.
    return frozenset(
        permission.partition(".")[0]
        for permission in principal.permissions
        if permission in SUPPORTED_PERMISSIONS
    )


def require_tool(
    principal: AgentPrincipal, tool_name: str | None, action: str | None
) -> None:
    # Explicit grants restrict role authority; unknown tools and unsupported actions fail closed.
    permission = f"{tool_name}.{action}" if action else tool_name or ""
    if (
        permission not in SUPPORTED_PERMISSIONS
        or permission not in principal.permissions
    ):
        raise HTTPException(403, "This agent cannot use this tool or action")
