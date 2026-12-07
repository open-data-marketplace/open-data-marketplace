"""Synthetic domain-aligned products for the ten canonical Data Domains."""

from dataclasses import dataclass, replace
from typing import Literal

from scripts.reference_catalog import COUNTRIES

SEED_MARKER = "[Marketplace domain-aligned data product demo seed]"


@dataclass(frozen=True)
class DomainProductDefinition:
    key: str
    name: str
    description: str
    technical_tables: tuple[str, ...]
    update_frequency: Literal["real-time", "hourly", "daily", "weekly", "monthly"]
    initial_status: Literal["build", "design"] = "build"

    @property
    def domain_key(self) -> str:
        return self.key.split(".", 1)[0]


PRODUCTS = (
    DomainProductDefinition(
        "customer.profile",
        "Customer 360 Profile",
        "A reusable customer view combining party roles, addresses, household "
        "relationships and segments to support customer servicing and analytics.",
        (
            "customer_profile",
            "party_role",
            "customer_address",
            "household_relationship",
            "customer_segment",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "customer.consent",
        "Customer Consent & Preferences",
        "Consent decisions, communication choices, identifiers and interaction "
        "history support permission-aware engagement and preference management.",
        (
            "contact_preference",
            "consent_record",
            "interaction_history",
            "customer_identifier",
            "customer_lifecycle_status",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "finance.performance",
        "Financial Performance & Planning",
        "Period, centre, budget and reported result data supports financial "
        "performance monitoring, forecasting and management reporting.",
        (
            "cost_center",
            "profit_center",
            "financial_period",
            "trial_balance",
            "budget_plan",
            "management_report_fact",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "finance.ledger",
        "General Ledger & Reconciliation",
        "Ledger accounts, journals, supplier invoices, payments and reconciliation "
        "records support controlled accounting and financial close.",
        (
            "ledger_account",
            "journal_entry",
            "journal_line",
            "account_reconciliation",
            "supplier_invoice",
            "payment_instruction",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "hr.workforce",
        "Workforce Overview",
        "Employee, organization, position and employment records provide a "
        "consistent workforce view for organizational planning and reporting.",
        (
            "employee_record",
            "organization_unit",
            "position_record",
            "employment_contract",
        ),
        "weekly",
    ),
    DomainProductDefinition(
        "hr.capacity",
        "Workforce Capacity & Skills",
        "Capacity, absence, learning and skill information supports workforce "
        "availability planning and capability development.",
        (
            "workforce_capacity",
            "absence_summary",
            "learning_completion",
            "skill_profile",
        ),
        "weekly",
    ),
    DomainProductDefinition(
        "it.portfolio",
        "Application & Platform Portfolio",
        "Application, infrastructure, platform, environment and configuration "
        "records support technology inventory and lifecycle decisions.",
        (
            "application_register",
            "infrastructure_component",
            "platform_inventory",
            "environment_register",
            "configuration_item",
        ),
        "weekly",
    ),
    DomainProductDefinition(
        "it.operations",
        "Technology Service Operations",
        "Service catalogue, change, deployment, incident and service-level data "
        "support reliability monitoring and operational improvement.",
        (
            "service_catalogue",
            "change_record",
            "deployment_event",
            "technology_incident",
            "service_level_measure",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "re.treaty_portfolio",
        "Reinsurance Treaty Portfolio & Exposure",
        "Treaty, counterparty, coverage and exposure allocation records provide "
        "a governed view of reinsurance protection and portfolio concentration.",
        (
            "reinsurance_treaty",
            "treaty_counterparty",
            "treaty_exposure",
            "reinsurance_coverage",
            "exposure_allocation",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "re.premiums_recoveries",
        "Reinsurance Premiums & Recoveries",
        "Ceded premium, claim, recovery, transaction and renewal records support "
        "reinsurance financial control and recovery monitoring.",
        (
            "ceded_premium",
            "ceded_claim",
            "recovery_record",
            "treaty_transaction",
            "treaty_renewal",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "risk.exposure",
        "Enterprise Risk Exposure",
        "Risk register, assessment, exposure, indicator and scenario information "
        "supports enterprise risk oversight and appetite monitoring.",
        (
            "risk_register_entry",
            "risk_assessment",
            "risk_exposure",
            "key_risk_indicator",
            "risk_scenario",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "risk.controls",
        "Risk Controls & Incidents",
        "Control registers, test results, operational incidents, issues and "
        "remediation actions support control effectiveness and resolution tracking.",
        (
            "control_register",
            "control_test_result",
            "operational_risk_incident",
            "risk_issue",
            "remediation_action",
        ),
        "weekly",
    ),
    DomainProductDefinition(
        "bank.accounts",
        "Banking Accounts & Products",
        "Banking products, accounts, savings plans and customer relationships "
        "support account servicing and product portfolio analysis.",
        (
            "bank_account",
            "banking_product",
            "savings_plan",
            "bank_customer_relationship",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "bank.lending_payments",
        "Mortgage, Lending & Payments",
        "Mortgage, loan, payment and account transaction records support lending "
        "oversight, repayment monitoring and payment operations.",
        ("mortgage_contract", "loan_account", "payment_order", "account_transaction"),
        "daily",
    ),
    DomainProductDefinition(
        "life.portfolio",
        "Life & Pensions Portfolio",
        "Life policy versions, coverage, premiums and participant records support "
        "policy administration and portfolio servicing.",
        (
            "life_policy",
            "policy_version",
            "policy_coverage",
            "premium_schedule",
            "policy_participant",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "life.benefits",
        "Life Benefits & Policy Servicing",
        "Benefit entitlements, beneficiary nominations, claims, policy events and "
        "surrender requests support life-policy servicing and benefit operations.",
        (
            "benefit_entitlement",
            "beneficiary_nomination",
            "life_claim",
            "policy_event",
            "surrender_request",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "nonlife.coverage",
        "Non-Life Policy & Coverage",
        "Non-Life policies, insured objects, coverage, incidents and assessments "
        "support policy servicing and coverage analysis.",
        (
            "nonlife_policy",
            "insured_object",
            "coverage_record",
            "insured_incident",
            "claim_assessment",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "nonlife.claims",
        "Non-Life Claims Payments & Reserves",
        "Claim records, reserves, payments, recoveries and status history support "
        "claims performance monitoring and settlement control.",
        (
            "claim_record",
            "claim_reserve",
            "claim_payment",
            "recovery_record",
            "claim_status_history",
        ),
        "daily",
    ),
    DomainProductDefinition(
        "int.enterprise_reference",
        "Enterprise Reference Data",
        "Country, status, localized label, business calendar, regulatory and "
        "regional product records provide shared reference context for reporting.",
        (
            "country_reference",
            "shared_status_code",
            "localized_label",
            "business_calendar",
            "regulatory_requirement",
            "regional_product",
        ),
        "monthly",
    ),
    DomainProductDefinition(
        "int.organization_legal",
        "Organizational & Legal Entity Reference",
        "Business unit, hierarchy, legal entity, partner, regional operation and "
        "reporting records support organizational and cross-market alignment.",
        (
            "business_unit",
            "organization_hierarchy",
            "legal_entity_reference",
            "business_partner",
            "regional_operation",
            "local_reporting_submission",
        ),
        "monthly",
    ),
)

# Together with six reference publications, these examples give fresh seeds 23 Published Products.
PUBLISHED_PRODUCT_KEYS = frozenset(product.key for product in PRODUCTS[:17])


# Operational subject additions belong to Products whose declared purpose covers them.
_EXTRA_PRODUCT_TABLES = {
    "customer.consent": ("contact_point",),
    "finance.performance": ("currency_reference",),
    "life.portfolio": ("policy_status_history",),
    "nonlife.claims": ("claim_party", "claim_exposure"),
}
PRODUCTS = tuple(
    replace(
        product,
        technical_tables=(
            *product.technical_tables,
            *_EXTRA_PRODUCT_TABLES.get(product.key, ()),
        ),
    )
    for product in PRODUCTS
)

# Consumption is an explicit business association, independent of physical containment.
PRODUCT_USE_CASES = {
    "customer.profile": ("Customer 360 View", "Customer Retention Insights"),
    "customer.consent": ("Customer Consent Monitoring", "Next Best Action"),
    "finance.performance": (
        "Group Financial Reporting",
        "Financial Forecasting",
        "Cost Management Insights",
    ),
    "finance.ledger": ("Financial Close Control", "Group Financial Reporting"),
    "hr.workforce": (
        "Strategic Workforce Planning",
        "Employee Onboarding Insights",
        "Workforce Compliance Monitoring",
    ),
    "hr.capacity": ("Strategic Workforce Planning", "Talent Mobility"),
    "it.portfolio": ("Application Portfolio Optimisation", "Cloud Estate Optimisation"),
    "it.operations": ("IT Service Reliability", "Technology Risk Monitoring"),
    "re.treaty_portfolio": (
        "Reinsurance Portfolio Optimisation",
        "Counterparty Exposure Monitoring",
        "Reinsurance Scenario Analysis",
    ),
    "re.premiums_recoveries": ("Reinsurance Recovery Monitoring",),
    "risk.exposure": (
        "Enterprise Risk Monitoring",
        "Predictive Risk Analytics",
        "Risk Appetite Monitoring",
    ),
    "risk.controls": ("Operational Risk Monitoring", "Risk Appetite Monitoring"),
    "bank.accounts": ("Savings Personalisation", "Payment Monitoring"),
    "bank.lending_payments": (
        "Mortgage Customer Insights",
        "Mortgage Credit Risk Monitoring",
        "Payment Monitoring",
    ),
    "life.portfolio": ("Life Policy Servicing", "Policy Compliance Monitoring"),
    "life.benefits": (
        "Pension Participant Insights",
        "Retirement Planning Insights",
        "Life Policy Servicing",
    ),
    "nonlife.coverage": ("Coverage Adequacy Monitoring",),
    "nonlife.claims": (
        "Claims Triage",
        "Claims Fraud Detection",
        "Claims Settlement Optimisation",
    ),
    "int.enterprise_reference": (
        "International Data Governance Monitoring",
        "Cross-Border Customer Insights",
    ),
    "int.organization_legal": (
        "International Performance Insights",
        "Country Regulatory Reporting",
    ),
}

COUNTRY_PRODUCT_TABLES = {
    "be": (
        ("consent_record", "contact_preference", "customer_contact"),
        ("intermediary", "service_interaction", "interaction_history"),
        (
            "customer_profile",
            "party_role",
            "household_relationship",
            "servicing_assignment",
        ),
    ),
    "cz": (
        ("life_policy", "policy_coverage", "policy_participant", "service_request"),
        ("premium_schedule", "premium_transaction", "payment_receipt"),
        ("interaction_history", "customer_profile", "collection_exception"),
    ),
    "gr": (
        ("life_policy", "policy_coverage", "customer_profile"),
        ("financial_period", "reporting_submission", "submission_exception"),
        (
            "premium_schedule",
            "interaction_history",
            "coverage_summary",
            "premium_transaction",
        ),
    ),
    "hu": (
        (
            "account_reconciliation",
            "premium_schedule",
            "premium_transaction",
            "ledger_account",
        ),
        ("financial_period", "journal_entry", "reporting_submission"),
        ("journal_line", "payment_receipt", "reconciliation_exception"),
    ),
    "pl": (
        ("claim_record", "claim_intake", "insured_object", "nonlife_policy"),
        ("claim_reserve", "reserve_movement", "coverage_record"),
        ("claim_payment", "claim_status_event", "service_interaction"),
    ),
    "ro": (
        ("nonlife_policy", "renewal_offer", "renewal_response"),
        ("customer_profile", "party_role", "intermediary", "quality_exception"),
        ("interaction_history", "consent_record", "premium_schedule"),
    ),
    "sk": (
        (
            "customer_profile",
            "household_relationship",
            "customer_match",
            "matching_exception",
        ),
        ("financial_period", "portfolio_snapshot", "reporting_submission"),
        ("party_role", "life_policy", "policy_participant"),
    ),
    "es": (
        (
            "customer_profile",
            "party_role",
            "retention_signal",
            "household_relationship",
        ),
        ("interaction_history", "channel_engagement", "channel_ingestion"),
        ("contact_preference", "consent_record", "service_interaction"),
    ),
}

for country in COUNTRIES:
    for index, tables in enumerate(COUNTRY_PRODUCT_TABLES[country.key]):
        key = f"{country.key}.portfolio_{index + 1}"
        PRODUCTS += (
            DomainProductDefinition(
                key,
                f"{country.name} {country.product_names[index]}",
                f"Fictional {country.name} product supporting {country.emphasis}: "
                f"{country.product_names[index].lower()} with traceable local inputs.",
                tables,
                "daily" if index < 2 else "weekly",
                initial_status="design" if index == 2 else "build",
            ),
        )
        PRODUCT_USE_CASES[key] = tuple(
            f"{country.name} {name}"
            for name in (
                country.use_case_names[index],
                country.use_case_names[(index + 1) % 4],
            )
        )
        if index == 0:
            PUBLISHED_PRODUCT_KEYS |= {key}
