"""Versioned measurement policies exposed by the Data Management Maturity API."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

KpiKey = Literal[
    "use_cases_without_meaningful_business_value",
    "data_products_without_consuming_use_cases",
    "data_assets_without_description",
    "data_assets_without_effective_data_owner",
    "data_products_without_business_terms",
    "approved_cdes",
]

KPI_KEYS: tuple[KpiKey, ...] = (
    "use_cases_without_meaningful_business_value",
    "data_products_without_consuming_use_cases",
    "data_assets_without_description",
    "data_assets_without_effective_data_owner",
    "data_products_without_business_terms",
    "approved_cdes",
)


class KPIDefinition(BaseModel):
    """Public semantic contract for one current-state measurement."""

    model_config = ConfigDict(frozen=True)

    key: KpiKey
    definition_version: str
    label: str
    description: str
    entity_type: str
    classification: Literal["gap", "progress"]
    desired_direction: Literal["lower_is_better", "higher_is_better"]
    numerator_explanation: str
    denominator_explanation: str
    domain_attribution: str
    caveats: list[str]
    drilldown_supported: bool = True


DEFINITIONS: tuple[KPIDefinition, ...] = (
    KPIDefinition(
        key="use_cases_without_meaningful_business_value",
        definition_version="1.0.0",
        label="Active Use Cases without meaningful Business Values",
        description=(
            "Measures deterministic completeness of recorded benefits; it does not "
            "verify that a claimed benefit will be achieved."
        ),
        entity_type="use_case",
        classification="gap",
        desired_direction="lower_is_better",
        numerator_explanation=(
            "Eligible Use Cases with no linked Business Value meeting the recorded "
            "metadata, narrative, measurement, and recurrence rules."
        ),
        denominator_explanation="Readable Use Cases with active status.",
        domain_attribution="Directly attributed by UseCase.domain_id.",
        caveats=[
            "Meaningfulness is a deterministic completeness policy, not semantic or outcome verification.",
            "Informative names or descriptions are accepted; quantitative benefits also require a valid estimate and unit.",
        ],
    ),
    KPIDefinition(
        key="data_products_without_consuming_use_cases",
        definition_version="1.0.0",
        label="Published Data Products without current contracted Use Cases",
        description=(
            "Measures current approved contractual coverage, not observed runtime "
            "usage or discovery associations."
        ),
        entity_type="data_product",
        classification="gap",
        desired_direction="lower_is_better",
        numerator_explanation=(
            "Eligible Data Products with no qualifying approved product association "
            "to a current contract and active consuming Use Case."
        ),
        denominator_explanation="Readable Data Products with published status.",
        domain_attribution="Directly attributed by DataProduct.domain_id.",
        caveats=[
            "Contract dates use the UTC calendar date and inclusive start/end boundaries.",
            "The separate Data Product–Use Case discovery association is not contractual coverage.",
        ],
    ),
    KPIDefinition(
        key="data_assets_without_description",
        definition_version="2.0.0",
        label="Data Assets without a description",
        description="Measures presence of a stored Asset description only.",
        entity_type="data_asset",
        classification="gap",
        desired_direction="lower_is_better",
        numerator_explanation="Eligible Assets whose stored description is blank.",
        denominator_explanation=(
            "Scan-eligible readable Assets in active, deprecated, or missing status; archived Assets are excluded."
        ),
        domain_attribution=(
            "Attributed through the effective Asset Data Domain; explicit overrides and container mappings "
            "precede source defaults, with enterprise shared and unassigned kept distinct."
        ),
        caveats=[
            "Nonblank placeholders and generated descriptions count as present.",
            "Description quality and inherited descriptions are not assessed.",
        ],
    ),
    KPIDefinition(
        key="data_assets_without_effective_data_owner",
        definition_version="2.0.0",
        label="Data Assets without an effective Data Owner",
        description=(
            "Measures Assets with no effective owner because no assignment exists "
            "or nearest inherited assignments conflict."
        ),
        entity_type="data_asset",
        classification="gap",
        desired_direction="lower_is_better",
        numerator_explanation=(
            "Eligible Assets with no assignment in their nearest containing ancestor "
            "level, or with different owners assigned at that level."
        ),
        denominator_explanation=(
            "Scan-eligible readable Assets in active, deprecated, or missing status; archived Assets are excluded."
        ),
        domain_attribution=(
            "Attributed through the effective Asset Data Domain, independently of inherited ownership."
        ),
        caveats=[
            "Direct ownership takes precedence; agreeing nearest owners resolve deterministically.",
            "Disabled assigned Users remain recorded but do not provide effective ownership; no fallback skips a disabled direct assignee.",
        ],
    ),
    KPIDefinition(
        key="data_products_without_business_terms",
        definition_version="1.0.0",
        label="Published Data Products without linked Business Terms",
        description=(
            "Measures effective direct Product–Term links, not indirect associations."
        ),
        entity_type="data_product",
        classification="gap",
        desired_direction="lower_is_better",
        numerator_explanation=(
            "Eligible Products without a published direct link to a current, "
            "non-archived Term with a published revision."
        ),
        denominator_explanation="Readable Data Products with published status.",
        domain_attribution="Directly attributed by DataProduct.domain_id.",
        caveats=[
            "A published link pending retirement remains effective until publication retires it.",
            "Administrators can read and count qualifying Terms in private Glossaries.",
        ],
    ),
    KPIDefinition(
        key="approved_cdes",
        definition_version="1.0.0",
        label="Approved Critical Data Elements",
        description=(
            "Measures approved CDE designations on current, non-archived Business Terms."
        ),
        entity_type="critical_data_element",
        classification="progress",
        desired_direction="higher_is_better",
        numerator_explanation="Eligible CDE designation records with APPROVED status.",
        denominator_explanation=(
            "Readable CDE designations in PROPOSED or APPROVED status whose Term is current and not archived."
        ),
        domain_attribution=(
            "Directly attributed by CDE.data_domain_id; null domain means enterprise shared."
        ),
        caveats=[
            "Counts designation IDs rather than distinct Business Terms.",
            "Draft Terms can have eligible approved designations; CDE approval is an independent lifecycle.",
        ],
    ),
)

DEFINITIONS_BY_KEY = {definition.key: definition for definition in DEFINITIONS}
