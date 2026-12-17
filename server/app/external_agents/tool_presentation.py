"""Presentation-only grouping for explicit agent grants; never an authorization policy."""

from collections.abc import Mapping

from fastmcp.tools import Tool

from app.external_agents.access_policy import access_facts
from app.external_agents.permissions import (
    CALLER_READ_TOOLS,
    GLOBAL_READ_TOOLS,
    QUALITY_CHECK_CREATE,
    SUPPORTED_PERMISSIONS,
)
from app.external_agents.schemas import AgentToolOption

# Capability groups differ from business subjects: Product quality belongs in the quality workspace.
QUALITY = frozenset(
    {
        QUALITY_CHECK_CREATE,
        "data_quality_list_checks",
        "data_quality_get_asset",
        "data_quality_get_check_history",
        "cde_list_product_quality_gaps",
        "data_product_list_quality_gaps",
        "data_product_list_low_quality",
        "source_system_list_quality_gaps",
        "use_case_list_quality_risks",
    }
)
DISCOVERY = frozenset(
    {
        "data_management_search",
        "business_term_get",
        "business_term_search",
        "use_case_get",
        "use_case_search",
        "cde_search",
        "glossary_get_context",
        "source_system_search",
        "source_system_get",
    }
)
WORKFLOWS = frozenset(
    {
        "data_issue_list",
        "data_issue_get_workspace",
        "data_issue_list_evidence",
        "data_issue_report",
        "data_issue_add_evidence",
        "data_issue_update_progress",
        "business_term_get_workspace",
        "business_term_update",
        "business_term_publish",
        "glossary_create",
        "glossary_update",
        "business_term_create_draft",
        "use_case_create",
        "data_issue_create",
        "data_issue_add_comment",
        "data_product_execute_access_request",
        "data_product_list_access_requests",
        "data_issue_get",
        "data_issue_search",
        "data_issue_find_similar",
    }
)
PRODUCTS = frozenset(
    {
        "data_asset_update_description",
        "data_asset_update_ownership",
        "data_product_search",
        "data_product_get",
        "data_product_publish",
        "data_product_create_publication_draft",
        "data_product_validate_publication",
        "data_asset_get",
        "data_asset_search",
        "data_asset_get_lineage",
        "data_asset_update_lineage",
        "data_asset_delete_lineage",
        "data_management_list_related_entities",
    }
)


# Human labels are presentation only; all grants continue to use the untouched technical identifier.
DISPLAY_NAMES = {
    "data_domain_list_responsibilities": "List domain responsibilities",
    "data_asset_update_description": "Update Asset description",
    "data_asset_update_ownership": "Update Asset ownership",
    "use_case_create": "Create use case",
    "data_product_create_publication_draft": "Create programmatic Product draft",
    "data_product_publish": "Publish Data Product release",
    "data_product_validate_publication": "Validate Data Product publication",
    "data_product_publish.nominate_owner": "Nominate publication owner",
    "data_issue_add_comment": "Add Data Issue comment",
    "data_issue_create": "Create data issue",
    "data_management_search": "Search marketplace",
    "data_issue_list": "List domain Issues",
    "data_issue_get_workspace": "Read integration Issue",
    "data_issue_list_evidence": "List Issue evidence",
    "data_issue_report": "Report domain Issue",
    "data_issue_add_evidence": "Add Issue evidence",
    "data_issue_update_progress": "Update Issue progress",
    "business_term_get": "Get business term",
    "business_term_get_workspace": "Read Term workspace",
    "business_term_update": "Edit Term content",
    "business_term_publish": "Publish Term content",
    "business_term_search": "Search business terms",
    "use_case_get": "Get use case",
    "use_case_search": "Search use cases",
    "cde_search": "Search critical data elements",
    "glossary_get_context": "Get glossary context",
    "glossary_create": "Create Glossary",
    "glossary_update": "Edit Glossary",
    "business_term_create_draft": "Create draft Business Term",
    "source_system_search": "Search source systems",
    "source_system_get": "Get source system",
    "data_product_search": "Search data products",
    "data_product_get": "Get data product",
    "data_asset_search": "Search assets",
    "data_asset_get": "Get asset",
    "data_asset_get_lineage": "Get asset lineage",
    "data_asset_update_lineage": "Create or update Asset lineage",
    "data_asset_delete_lineage": "Retract agent-owned Asset lineage",
    "data_management_list_related_entities": "Get related entities",
    "data_quality_list_checks": "List asset quality checks",
    QUALITY_CHECK_CREATE: "Create Data Quality Check",
    "data_quality_get_asset": "Get asset quality evidence",
    "data_quality_get_check_history": "Get check execution history",
    "cde_list_product_quality_gaps": "Find CDE product-derived quality gaps",
    "data_product_list_quality_gaps": "Find products without quality coverage",
    "data_product_list_low_quality": "Find low-quality products",
    "source_system_list_quality_gaps": "Find source system quality gaps",
    "use_case_list_quality_risks": "Find use cases at quality risk",
    "data_management_get_metric": "Get shared metric",
    "data_management_list_governance_gaps": "Find governance gaps",
    "data_management_get_maturity": "Get maturity overview",
    "data_management_list_maturity_indicators": "List maturity indicators",
    "data_management_list_maturity_records": "List maturity records",
    "data_management_analyze_maturity_record": "Explain maturity record",
    "data_management_get_governance_context": "Get governance context",
    "data_management_list_overlapping_gaps": "Find overlapping maturity gaps",
    "data_management_get_responsibilities": "Get responsibility context",
    "data_domain_analyze_maturity": "Prepare domain maturity briefing",
    "source_system_analyze_maturity": "Compare maturity by source system",
    "data_product_analyze_contract_coverage": "Explain contractual coverage gaps",
    "data_product_list_limited_reuse": "Find products with limited registered reuse",
    "use_case_list_value_gaps": "Find use cases with value gaps",
    "source_system_list_disabled_asset_owners": "Find source systems with disabled asset owners",
    "data_domain_list_disabled_stewards": "Find domains with disabled stewards",
    "data_product_list_access_requests": "Get access request status",
    "data_issue_search": "Search data issues",
    "data_issue_get": "Get data issue",
    "data_issue_find_similar": "Find similar data issues",
}


def category(name: str, metadata: dict) -> str:
    # Reviewed cross-subject groups are explicit; future unsupported tools fall back safely.
    if name in QUALITY:
        return "quality"
    if name in DISCOVERY:
        return "discovery"
    if name in WORKFLOWS:
        return "workflows"
    if name in PRODUCTS:
        return "products_assets"
    if name in SUPPORTED_PERMISSIONS and metadata.get("primary_subject") in {
        "Data Management",
        "Data Domains",
        "Source Systems",
        "Data Products",
        "Use Cases",
    }:
        return "governance"
    return "other"


def present(
    options: list[AgentToolOption], registry: Mapping[str, Tool]
) -> list[AgentToolOption]:
    # One row is one grant; prepare and submit retain separate identities on their single MCP operation.
    represented = {option.name.partition(".")[0] for option in options}
    for name, tool in sorted(registry.items()):
        if name not in represented:
            options.append(
                AgentToolOption(
                    name=name,
                    label=name.replace("_", " ").capitalize(),
                    description=tool.description or "",
                    available=False,
                )
            )
    # These existing grants are prerequisites, not new tools or automatic grants.
    for permission, label in [
        ("data_management_maturity:read", "Maturity read capability"),
        (
            "data_management_maturity:enterprise_read",
            "Enterprise analytical capability",
        ),
    ]:
        options.append(
            AgentToolOption(
                name=permission,
                label=label,
                description="Additional explicit authority required by enterprise maturity services. This capability does not grant any individual tool.",
            )
        )
    result = []
    for option in options:
        source = option.name.partition(".")[0]
        # A supported grant can outlive a temporarily absent adapter; keep its reference usable.
        purpose = option.description
        tool = registry.get(source)
        metadata = (tool.meta or {}).get("marketplace", {}) if tool else {}
        if tool:
            kind = (
                "read"
                if tool.annotations and tool.annotations.read_only_hint is True
                else "action"
                if tool.annotations and tool.annotations.read_only_hint is False
                else "unclassified"
            )
            group = category(source, metadata)
            scope = (
                "own_requests"
                if source in CALLER_READ_TOOLS
                else "all_domains"
                if source in GLOBAL_READ_TOOLS
                else "assigned_domain"
            )
            # Keep the authoritative business description and the existing settings-specific restrictions.
            purpose = (
                (tool.description or option.description)
                .split("\nWHEN TO USE:", 1)[0]
                .removeprefix("PURPOSE: ")
                .strip()
            )
            restrictions = [option.description, *metadata.get("authorization", [])]
            if option.name not in SUPPORTED_PERMISSIONS:
                scope = "restricted"
                restrictions.append(
                    "Not available to independent external agents. A supported human session or a reviewed grant is required."
                )
            if source == "cde_search":
                scope = "restricted"
                restrictions.append(
                    "Assigned CDE designation domain and readable Business Terms only; no enterprise or cross-domain CDE discovery."
                )
        elif option.name == "data_quality.ingest":
            kind, group, scope = "action", "quality", "assigned_domain"
            restrictions = [option.description]
        elif option.name in {
            "data_management_maturity:read",
            "data_management_maturity:enterprise_read",
        }:
            kind, group, scope = "capability", "governance", "enterprise"
            restrictions = [option.description]
        else:
            kind, group, scope = "unclassified", "other", "unspecified"
            restrictions = []
        result.append(
            AgentToolOption.model_validate(
                {
                    **option.model_dump(),
                    "label": DISPLAY_NAMES.get(source, option.label)
                    if option.name == source
                    else option.label,
                    "description": purpose
                    + " Requires Steward or Lead Data Steward role and an existing human owner."
                    if option.name == "use_case_create"
                    else purpose
                    if tool and option.name == source
                    else option.description + ("\n\n" + purpose if tool else ""),
                    "category": group,
                    "permission_type": kind,
                    "scope": scope,
                    "source_tool": source if tool else None,
                    "restrictions": restrictions,
                    "available": bool(
                        option.available
                        and option.name in SUPPORTED_PERMISSIONS
                        and (
                            tool is not None
                            or option.name
                            in {
                                "data_quality.ingest",
                                "data_management_maturity:read",
                                "data_management_maturity:enterprise_read",
                            }
                        )
                    ),
                    **access_facts(option.name),
                }
            )
        )
    return result
