"""Versioned business definitions for shared Marketplace measurements."""

from typing import Literal

from pydantic import BaseModel, ConfigDict

MetricId = Literal[
    "data_product.registered_reuse_pct",
    "cde.configured_quality_coverage_pct",
    "use_case.missing_recorded_business_value_pct",
]


class MetricDefinition(BaseModel):
    """State the rule a reader needs to interpret a checked measurement."""

    model_config = ConfigDict(frozen=True)
    metric_id: MetricId
    definition_version: Literal["1.0.0"] = "1.0.0"
    display_name: str
    interpretation: str
    eligible_population: str
    numerator: str
    denominator: str
    relationship_path: str
    lifecycle_filters: str
    domain_attribution: str
    deduplication: str
    missing_data: str
    limitations: list[str]
    breakdowns: list[str]
    acceptance_example: str


DEFINITIONS: tuple[MetricDefinition, ...] = (
    MetricDefinition(
        metric_id="data_product.registered_reuse_pct",
        display_name="Data Product reuse %",
        interpretation="Registered associations, not observed runtime usage or contracted consumption.",
        eligible_population="Published Data Products in the authorized scope, including Products with no associations.",
        numerator="Eligible Products associated with at least two distinct active Use Cases.",
        denominator="All eligible published Products.",
        relationship_path="Direct DataProductUseCase association; a contract alone does not create one.",
        lifecycle_filters="Product published; associated Use Case active.",
        domain_attribution="DataProduct.domain_id; related Use Cases may belong to other domains.",
        deduplication="Distinct Use Case IDs per Product; each Product counted once.",
        missing_data="No association is zero registered consumers, not evidence of zero runtime usage.",
        limitations=["Contracts and runtime telemetry are separate measures."],
        breakdowns=["zero_consumers", "one_consumer", "two_or_more_consumers"],
        acceptance_example="A published Product with two distinct active Use Cases qualifies; an unpublished Product does not.",
    ),
    MetricDefinition(
        metric_id="cde.configured_quality_coverage_pct",
        display_name="CDEs with Data Quality coverage %",
        interpretation="Configured direct checks, independent of execution, freshness and outcome.",
        eligible_population="Approved CDE designations in the authorized scope, including unmapped designations.",
        numerator="Eligible CDEs with at least one explicitly mapped eligible Asset having an active direct check.",
        denominator="All eligible approved CDE designations.",
        relationship_path="CDE → Business Term → explicit BusinessTermAssetMapping → eligible Asset → direct DataQualityCheck.",
        lifecycle_filters="CDE approved; Asset not archived; check active (the supported enabled, non-deleted state).",
        domain_attribution="CDE.data_domain_id; mapped Asset evidence may belong to another domain; null CDE domain is enterprise shared.",
        deduplication="Distinct mapped Asset IDs per CDE; each designation counted once.",
        missing_data="No mapping is unmapped, never confirmed absence of checks; no hidden evidence is converted to zero.",
        limitations=[
            "Existing Product–Term–Asset links are not explicit Term–Asset mappings.",
            "Mappings begin empty; existing Product links are not backfilled.",
        ],
        breakdowns=["unmapped", "no_coverage", "partial_coverage", "full_coverage"],
        acceptance_example="One checked Asset of two mapped Assets is partial and qualifies for the headline numerator.",
    ),
    MetricDefinition(
        metric_id="use_case.missing_recorded_business_value_pct",
        display_name="Active Use Cases missing recorded Business Value %",
        interpretation="Recorded documentation completeness, not realized benefits.",
        eligible_population="Active Use Cases in the authorized scope.",
        numerator="Eligible Use Cases without a structurally valid, informative qualitative or quantitative Business Value.",
        denominator="All eligible active Use Cases.",
        relationship_path="Direct BusinessValue.use_case_id; one qualifying Value is sufficient.",
        lifecycle_filters="Use Case active; Business Value follows stored validation rules.",
        domain_attribution="UseCase.domain_id; benefits inherit the Use Case's scope.",
        deduplication="Existence predicate counts each Use Case once.",
        missing_data="No linked Value or only placeholder Values is a recorded gap.",
        limitations=[
            "Quantitative Values require nonnegative estimate, informative unit and valid recurrence; qualitative Values require null amount/unit and informative name or description."
        ],
        breakdowns=["missing", "recorded"],
        acceptance_example="A qualitative-only Value with informative text satisfies completeness; TBD does not.",
    ),
)

BY_ID = {definition.metric_id: definition for definition in DEFINITIONS}
