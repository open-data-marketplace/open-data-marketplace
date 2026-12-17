"""Register each Marketplace adapter explicitly before mounting its HTTP transport."""

from app.mcp.runtime import _execute as _execute
from app.mcp.runtime import mcp as mcp

from .business_term_create_draft import (
    business_term_create_draft as business_term_create_draft,
)
from .business_term_get_workspace import (
    business_term_get_workspace as business_term_get_workspace,
)
from .business_term_publish import business_term_publish as business_term_publish
from .business_term_update import business_term_update as business_term_update
from .create_use_case import create_use_case as create_use_case
from .data_asset_delete_lineage import (
    data_asset_delete_lineage as data_asset_delete_lineage,
)
from .data_asset_update_description import (
    data_asset_update_description as data_asset_update_description,
)
from .data_asset_update_lineage import (
    data_asset_update_lineage as data_asset_update_lineage,
)
from .data_asset_update_ownership import (
    data_asset_update_ownership as data_asset_update_ownership,
)
from .data_domain_list_responsibilities import (
    data_domain_list_responsibilities as data_domain_list_responsibilities,
)
from .data_issue_add_comment import data_issue_add_comment as data_issue_add_comment
from .data_issue_add_evidence import data_issue_add_evidence as data_issue_add_evidence
from .data_issue_create import data_issue_create as data_issue_create
from .data_issue_find_similar import (
    data_issue_find_similar as data_issue_find_similar,
)
from .data_issue_get import data_issue_get as data_issue_get
from .data_issue_get_workspace import (
    data_issue_get_workspace as data_issue_get_workspace,
)
from .data_issue_list import data_issue_list as data_issue_list
from .data_issue_list_evidence import (
    data_issue_list_evidence as data_issue_list_evidence,
)
from .data_issue_report import data_issue_report as data_issue_report
from .data_issue_search import data_issue_search as data_issue_search
from .data_issue_update_progress import (
    data_issue_update_progress as data_issue_update_progress,
)
from .data_product_create_publication_draft import (
    data_product_create_publication_draft as data_product_create_publication_draft,
)
from .data_product_get_release import (
    data_product_get_release as data_product_get_release,
)
from .data_product_list_releases import (
    data_product_list_releases as data_product_list_releases,
)
from .data_product_publish import (
    data_product_publish as data_product_publish,
)
from .data_product_validate_publication import (
    data_product_validate_publication as data_product_validate_publication,
)
from .data_quality_create_check import (
    data_quality_create_check as data_quality_create_check,
)
from .data_quality_get_asset import data_quality_get_asset as data_quality_get_asset
from .data_quality_get_check_history import (
    data_quality_get_check_history as data_quality_get_check_history,
)
from .data_quality_list_checks import (
    data_quality_list_checks as data_quality_list_checks,
)
from .explain_maturity_record import explain_maturity_record as explain_maturity_record
from .find_governance_gaps import find_governance_gaps as find_governance_gaps
from .find_overlapping_maturity_gaps import (
    find_overlapping_maturity_gaps as find_overlapping_maturity_gaps,
)
from .find_unused_data_products import (
    find_unused_data_products as find_unused_data_products,
)
from .find_use_cases_without_meaningful_business_value import (
    find_use_cases_without_meaningful_business_value as find_use_cases_without_meaningful_business_value,
)
from .get_access_request_status import (
    get_access_request_status as get_access_request_status,
)
from .get_asset import get_asset as get_asset
from .get_business_term import get_business_term as get_business_term
from .get_cdes_without_quality_checks import (
    get_cdes_without_quality_checks as get_cdes_without_quality_checks,
)
from .get_data_domains_with_inactive_stewards import (
    get_data_domains_with_inactive_stewards as get_data_domains_with_inactive_stewards,
)
from .get_data_product import get_data_product as get_data_product
from .get_data_products_with_low_quality import (
    get_data_products_with_low_quality as get_data_products_with_low_quality,
)
from .get_data_products_without_quality_coverage import (
    get_data_products_without_quality_coverage as get_data_products_without_quality_coverage,
)
from .get_data_sources_with_inactive_asset_owners import (
    get_data_sources_with_inactive_asset_owners as get_data_sources_with_inactive_asset_owners,
)
from .get_glossary_context import get_glossary_context as get_glossary_context
from .get_governance_context import get_governance_context as get_governance_context
from .get_lineage import get_lineage as get_lineage
from .get_maturity_overview import get_maturity_overview as get_maturity_overview
from .get_maturity_responsibility_context import (
    get_maturity_responsibility_context as get_maturity_responsibility_context,
)
from .get_related_entities import get_related_entities as get_related_entities
from .get_shared_metric import get_shared_metric as get_shared_metric
from .get_source_system import get_source_system as get_source_system
from .get_source_systems_without_quality_checks import (
    get_source_systems_without_quality_checks as get_source_systems_without_quality_checks,
)
from .get_use_case import get_use_case as get_use_case
from .get_use_cases_at_quality_risk import (
    get_use_cases_at_quality_risk as get_use_cases_at_quality_risk,
)
from .glossary_create import glossary_create as glossary_create
from .glossary_update import glossary_update as glossary_update
from .list_maturity_indicators import (
    list_maturity_indicators as list_maturity_indicators,
)
from .list_maturity_records import list_maturity_records as list_maturity_records
from .prepare_domain_maturity_briefing import (
    prepare_domain_maturity_briefing as prepare_domain_maturity_briefing,
)
from .request_data_product_access import (
    request_data_product_access as request_data_product_access,
)
from .search_assets import search_assets as search_assets
from .search_business_terms import search_business_terms as search_business_terms
from .search_critical_data_elements import (
    search_critical_data_elements as search_critical_data_elements,
)
from .search_data_products import search_data_products as search_data_products
from .search_marketplace import search_marketplace as search_marketplace
from .search_source_systems import search_source_systems as search_source_systems
from .search_use_cases import search_use_cases as search_use_cases
from .summarize_contract_coverage_gaps import (
    summarize_contract_coverage_gaps as summarize_contract_coverage_gaps,
)
from .summarize_maturity_by_source_system import (
    summarize_maturity_by_source_system as summarize_maturity_by_source_system,
)

# Build transport only after all registered adapters have registered their public contracts.
mcp_app = mcp.http_app(path="/")
