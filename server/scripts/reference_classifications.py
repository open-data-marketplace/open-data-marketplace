"""Confidentiality decisions for existing source-declared demonstration metadata."""

from dataclasses import dataclass

from app.classifications.definitions import CLASSIFICATIONS
from app.classifications.definitions import ClassificationTargetType as Kind
from scripts.reference_cdes import designations
from scripts.reference_data_products import PRODUCTS
from scripts.reference_tags import TAGS
from scripts.seed_unity_catalog_demo import SCHEMAS


@dataclass(frozen=True)
class Decision:
    # Natural keys identify existing metadata; the reason explains the business decision, not new entity content.
    kind: Kind
    scope: tuple[str, ...]
    name: str
    code: str
    reason: str


def decisions() -> tuple[Decision, ...]:
    # Technical decisions deliberately leave most columns inherited, and the untagged campaign dimension unclassified.
    assets = (
        ("bronze_crm", "customers", "INTERNAL"),
        ("bronze_crm", "contacts", "CONFIDENTIAL"),
        ("bronze_crm", "accounts", "INTERNAL"),
        ("bronze_crm", "leads", "CONFIDENTIAL"),
        ("bronze_crm", "activities", "INTERNAL"),
        ("bronze_crm", "campaigns", "INTERNAL"),
        ("silver_crm", "customers", "CONFIDENTIAL"),
        ("silver_crm", "contacts", "CONFIDENTIAL"),
        ("silver_crm", "accounts", "INTERNAL"),
        ("silver_crm", "leads", "CONFIDENTIAL"),
        ("silver_crm", "activities", "INTERNAL"),
        ("silver_crm", "customer_addresses", "CONFIDENTIAL"),
        ("silver_crm", "customer_preferences", "CONFIDENTIAL"),
        ("gold_marketing", "dim_customer", "CONFIDENTIAL"),
        ("gold_marketing", "dim_date", "PUBLIC"),
        ("gold_marketing", "dim_channel", "PUBLIC"),
        ("gold_marketing", "fact_campaign_interaction", "INTERNAL"),
    )
    result = [
        Decision(
            Kind.DATA_ASSET,
            (schema,),
            table,
            code,
            "Customer-level records require confidentiality; shared calendars and channel codes can be public, while operational activity stays internal.",
        )
        for schema, table, code in assets
    ]
    for schema, table, column in (
        ("bronze_crm", "customers", "email_address"),
        ("bronze_crm", "customers", "date_of_birth"),
        ("silver_crm", "customers", "birth_date"),
        ("silver_crm", "customer_addresses", "address_line1"),
        ("silver_crm", "contacts", "email_address"),
    ):
        result.append(
            Decision(
                Kind.DATA_ASSET,
                (schema, table),
                column,
                "HIGHLY_CONFIDENTIAL",
                "Identifying contact, birth and residential details require stricter handling than the surrounding customer table.",
            )
        )
    # Business criticality is independent: service availability and interest-rate definitions remain Internal/Public.
    cdes = (
        ("customer", "Customer Identifier", "HIGHLY_CONFIDENTIAL"),
        ("customer", "Customer Consent", "CONFIDENTIAL"),
        ("finance", "Account Balance", "CONFIDENTIAL"),
        ("hr", "Employment Contract", "HIGHLY_CONFIDENTIAL"),
        ("it", "IT Service", "INTERNAL"),
        ("it", "Service Availability", "INTERNAL"),
        ("re", "Reinsurance Contract", "CONFIDENTIAL"),
        ("risk", "Risk Exposure", "INTERNAL"),
        ("bank", "Interest Rate", "PUBLIC"),
        ("life", "Pension Entitlement", "CONFIDENTIAL"),
        ("nonlife", "Claim Amount", "CONFIDENTIAL"),
        ("int", "Legal Entity", "INTERNAL"),
    )
    declared = {(d.domain, d.term): d for d in designations() if not d.enterprise}
    for domain, term, code in cdes:
        result.append(
            Decision(
                Kind.CRITICAL_DATA_ELEMENT,
                (domain, declared[(domain, term)].glossary),
                term,
                code,
                "Confidentiality reflects the governed business information rather than the designation's criticality.",
            )
        )
    products = {
        "customer.customer_profile": "CONFIDENTIAL",
        "finance.financial_accounting": "CONFIDENTIAL",
        "hr.workforce_insights": "CONFIDENTIAL",
        "it.application_portfolio": "INTERNAL",
        "re.reinsurance_portfolio": "CONFIDENTIAL",
        "risk.enterprise_risk": "INTERNAL",
        "bank.mortgage_portfolio": "CONFIDENTIAL",
        "life.pension_participants": "CONFIDENTIAL",
        "nonlife.claims": "CONFIDENTIAL",
        "int.business_performance": "INTERNAL",
    }
    for product in PRODUCTS:
        if product.key in products:
            result.append(
                Decision(
                    Kind.DATA_PRODUCT,
                    (product.domain_key,),
                    product.name,
                    products[product.key],
                    "Customer, workforce and financial records need restricted handling; portfolio and operational summaries remain internal.",
                )
            )
    for slug, code in (
        ("personal-data", "CONFIDENTIAL"),
        ("sensitive-data", "HIGHLY_CONFIDENTIAL"),
        ("reference-data", "PUBLIC"),
        ("regulatory-reporting", "INTERNAL"),
        ("data-quality", "INTERNAL"),
        ("operational-reporting", "INTERNAL"),
    ):
        result.append(
            Decision(
                Kind.TAG,
                (),
                slug,
                code,
                "The reusable metadata label carries the handling level appropriate to its existing linked content; GDPR is deliberately not treated as a secrecy level.",
            )
        )
    return tuple(result)


def validate_definitions() -> None:
    # Fail stale source selections before any runtime lookup or assignment write.
    plan = decisions()
    keys = {(d.kind, d.scope, d.name) for d in plan}
    assets = {((s.name,), t.name) for s in SCHEMAS for t in s.tables} | {
        ((s.name, t.name), c.name) for s in SCHEMAS for t in s.tables for c in t.columns
    }
    cdes = {
        ((d.domain, d.glossary), d.term)
        for d in designations()
        if not d.enterprise and d.status != "RETIRED"
    }
    products = {((p.domain_key,), p.name) for p in PRODUCTS}
    tags = {((), t.slug) for t in TAGS}
    sources = {
        Kind.DATA_ASSET: assets,
        Kind.CRITICAL_DATA_ELEMENT: cdes,
        Kind.DATA_PRODUCT: products,
        Kind.TAG: tags,
    }
    if len(keys) != len(plan):
        raise ValueError("Duplicate demo classification target")
    for item in plan:
        if (item.scope, item.name) not in sources[item.kind] or item.code not in {
            c.code for c in CLASSIFICATIONS
        }:
            raise ValueError(f"Unknown demo classification source: {item}")
