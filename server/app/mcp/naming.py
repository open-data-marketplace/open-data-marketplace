"""Public MCP identities for internal tool registrations and guidance."""

import re

from agents import FunctionTool

# Identity mapping only: signatures and business logic remain owned by actual registrations.
TOOL_NAMES = {
    "data_asset_update_lineage": "data_asset_update_lineage",
    "data_asset_delete_lineage": "data_asset_delete_lineage",
    "data_issue_list": "data_issue_list",
    "data_issue_get_workspace": "data_issue_get_workspace",
    "data_issue_list_evidence": "data_issue_list_evidence",
    "data_issue_report": "data_issue_report",
    "data_issue_add_evidence": "data_issue_add_evidence",
    "data_issue_update_progress": "data_issue_update_progress",
    "business_term_get_workspace": "business_term_get_workspace",
    "business_term_update": "business_term_update",
    "business_term_publish": "business_term_publish",
    "glossary_create": "glossary_create",
    "glossary_update": "glossary_update",
    "business_term_create_draft": "business_term_create_draft",
    "data_domain_list_responsibilities": "data_domain_list_responsibilities",
    "data_asset_update_description": "data_asset_update_description",
    "data_asset_update_ownership": "data_asset_update_ownership",
    "create_use_case": "use_case_create",
    "data_issue_get": "data_issue_get",
    "data_issue_search": "data_issue_search",
    "data_quality_get_check_history": "data_quality_get_check_history",
    "data_quality_list_checks": "data_quality_list_checks",
    "data_quality_create_check": "data_quality_create_check",
    "explain_maturity_record": "data_management_analyze_maturity_record",
    "find_governance_gaps": "data_management_list_governance_gaps",
    "find_overlapping_maturity_gaps": "data_management_list_overlapping_gaps",
    "find_unused_data_products": "data_product_list_limited_reuse",
    "find_use_cases_without_meaningful_business_value": "use_case_list_value_gaps",
    "get_access_request_status": "data_product_list_access_requests",
    "get_asset": "data_asset_get",
    "get_business_term": "business_term_get",
    "get_cdes_without_quality_checks": "cde_list_product_quality_gaps",
    "get_data_domains_with_inactive_stewards": "data_domain_list_disabled_stewards",
    "get_data_product": "data_product_get",
    "get_data_products_with_low_quality": "data_product_list_low_quality",
    "get_data_products_without_quality_coverage": "data_product_list_quality_gaps",
    "get_data_sources_with_inactive_asset_owners": "source_system_list_disabled_asset_owners",
    "get_glossary_context": "glossary_get_context",
    "get_governance_context": "data_management_get_governance_context",
    "get_lineage": "data_asset_get_lineage",
    "get_maturity_overview": "data_management_get_maturity",
    "get_maturity_responsibility_context": "data_management_get_responsibilities",
    "get_related_entities": "data_management_list_related_entities",
    "get_shared_metric": "data_management_get_metric",
    "get_source_system": "source_system_get",
    "get_source_systems_without_quality_checks": "source_system_list_quality_gaps",
    "get_use_case": "use_case_get",
    "get_use_cases_at_quality_risk": "use_case_list_quality_risks",
    "list_maturity_indicators": "data_management_list_maturity_indicators",
    "list_maturity_records": "data_management_list_maturity_records",
    "prepare_domain_maturity_briefing": "data_domain_analyze_maturity",
    "request_data_product_access": "data_product_execute_access_request",
    "search_assets": "data_asset_search",
    "search_business_terms": "business_term_search",
    "search_critical_data_elements": "cde_search",
    "search_data_products": "data_product_search",
    "search_marketplace": "data_management_search",
    "search_source_systems": "source_system_search",
    "search_use_cases": "use_case_search",
    "summarize_contract_coverage_gaps": "data_product_analyze_contract_coverage",
    "summarize_maturity_by_source_system": "source_system_analyze_maturity",
}

# Explicitly requested domain wording; no legacy alias or second capability is introduced.
TOOL_ACTION_EXCEPTIONS = {
    "data_issue_report": "create",
    "data_issue_add_evidence": "add",
    "business_term_publish": "publish",
    "data_issue_find_similar": "find",
    "data_issue_add_comment": "add",
    "data_product_publish": "publish",
}

IMPLEMENTATION_NAMES = {new: old for old, new in TOOL_NAMES.items()}
_PREFIXES = {
    "data_product": "Data Products",
    "use_case": "Use Cases",
    "data_quality": "Data Quality",
    "data_domain": "Data Domains",
    "data_asset": "Data Assets",
    "application_domain": "Application Domains",
    "tag": "Tags",
    "classification": "Classifications",
    "data_issue": "Data Issues",
    "source_system": "Source Systems",
    "business_term": "Business Terms",
    "glossary": "Glossaries",
    "cde": "Critical Data Elements",
    "data_management": "Data Management",
}
_PATTERN = re.compile(
    r"\b(" + "|".join(sorted(TOOL_NAMES, key=len, reverse=True)) + r")\b"
)


def canonical_name(name: str) -> str:
    # Unknown names stay unknown and fail the existing registration or authorization checks.
    return TOOL_NAMES.get(name, name)


def canonical_text(value: str) -> str:
    # Guidance may change names; it must never rewrite a persisted historical observation.
    return _PATTERN.sub(lambda match: canonical_name(match[0]), value)


def primary_subject(name: str) -> str:
    # Every current registration has exactly one owning business subject.
    return next(
        subject
        for prefix, subject in _PREFIXES.items()
        if name.startswith(prefix + "_")
    )


def canonical_native_tools(tools: list[FunctionTool]) -> list[FunctionTool]:
    # Equivalent native operations share public identities while retaining their native signatures.
    for tool in tools:
        tool.name = canonical_name(tool.name)
        tool.description = canonical_text(tool.description)
    return tools
