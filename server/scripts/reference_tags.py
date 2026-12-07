"""Global demo vocabulary and semantic mappings, derived only from declared seed content."""

from dataclasses import dataclass

from app.tags.entity_types import TagEntityType
from app.tags.schemas import TagCreate
from app.tags.validation import normalize_slug
from scripts.reference_catalog import CATALOG, COUNTRIES
from scripts.reference_data_products import PRODUCTS
from scripts.reference_use_cases import USE_CASES
from scripts.seed_unity_catalog_demo import SCHEMAS


@dataclass(frozen=True)
class TagDefinition:
    # A single global slug connects business vocabulary, products and technical metadata.
    name: str
    description: str
    color: str

    @property
    def slug(self) -> str:
        # Use the same canonical identity as persisted and API-authored Tags.
        return normalize_slug(self.name)


TAGS = (
    TagDefinition(
        "GDPR",
        "Data protection, consent and the responsible use of personal information.",
        "#dce1ff",
    ),
    TagDefinition(
        "Personal Data",
        "Information relating to an identifiable customer, employee or other person.",
        "#dceee3",
    ),
    TagDefinition(
        "Sensitive Data",
        "Information requiring extra care, including workforce and financial circumstances.",
        "#f6dce5",
    ),
    TagDefinition(
        "Critical Data",
        "Information central to financial control, risk oversight or essential operations.",
        "#fadbd9",
    ),
    TagDefinition(
        "AI Ready",
        "Curated analytical inputs and scenarios suitable for evaluating AI use.",
        "#e9dcfa",
    ),
    TagDefinition(
        "Machine Learning",
        "Predictive modelling, pattern detection and model-driven decision support.",
        "#e0dcf7",
    ),
    TagDefinition(
        "Customer Analytics",
        "Customer understanding, interactions, preferences and engagement insights.",
        "#d2eee7",
    ),
    TagDefinition(
        "Regulatory Reporting",
        "Information supporting regulatory obligations and compliance reporting.",
        "#f4e6cb",
    ),
    TagDefinition(
        "Data Quality",
        "Validation, standardisation and evidence supporting reliable data.",
        "#cdeef4",
    ),
    TagDefinition(
        "Master Data",
        "Core identities and records reused across business processes.",
        "#d9e5f4",
    ),
    TagDefinition(
        "Reference Data",
        "Shared codes, classifications, calendars and other common lookup values.",
        "#ece8e2",
    ),
    TagDefinition(
        "Finance",
        "Accounting, financial position, planning and financial performance.",
        "#fff0c2",
    ),
    TagDefinition(
        "Risk Management",
        "Risk exposure, controls, assessment and risk-informed decisions.",
        "#f0dfce",
    ),
    TagDefinition(
        "Operational Reporting",
        "Monitoring business activity, service performance and operational outcomes.",
        "#dbe9d0",
    ),
    TagDefinition(
        "Real-Time",
        "Time-sensitive operational information with an explicitly established freshness requirement.",
        "#d4edef",
    ),
    TagDefinition(
        "Legacy",
        "Metadata explicitly identified as belonging to a retained legacy solution.",
        "#e3e3ea",
    ),
    TagDefinition(
        "Under Review",
        "Metadata awaiting a governance review or classification decision.",
        "#f8e5cc",
    ),
    TagDefinition(
        "Data Integration",
        "Movement, transformation and integration of information between systems.",
        "#dae9f2",
    ),
)

# Leave six product definitions entirely untagged; selected products span coherent business uses.
PRODUCT_TAGS = {
    "customer.customer_profile": (
        "customer-analytics",
        "personal-data",
        "master-data",
        "ai-ready",
    ),
    "customer.customer_interactions": ("customer-analytics", "personal-data", "gdpr"),
    "finance.financial_accounting": (
        "finance",
        "regulatory-reporting",
        "critical-data",
    ),
    "hr.workforce_insights": ("personal-data", "sensitive-data"),
    "re.reinsurance_portfolio": ("risk-management", "finance"),
    "risk.enterprise_risk": ("risk-management", "critical-data"),
    "bank.mortgage_portfolio": ("personal-data", "risk-management"),
    "life.pension_participants": ("personal-data", "sensitive-data"),
    "nonlife.claims": ("personal-data", "risk-management"),
}

# Select two named scenarios in each domain; lifecycle or array position never chooses a Tag.
CASE_TAGS = {
    "Customer 360 View": ("customer-analytics", "personal-data", "master-data"),
    "Customer Consent Monitoring": ("gdpr", "personal-data"),
    "Group Financial Reporting": ("finance", "regulatory-reporting", "critical-data"),
    "Financial Close Control": ("finance", "data-quality"),
    "Strategic Workforce Planning": ("personal-data", "operational-reporting"),
    "Workforce Compliance Monitoring": (
        "personal-data",
        "sensitive-data",
        "regulatory-reporting",
    ),
    "IT Service Reliability": ("operational-reporting", "critical-data"),
    "Technology Risk Monitoring": ("risk-management",),
    "Reinsurance Recovery Monitoring": ("finance", "operational-reporting"),
    "Counterparty Exposure Monitoring": ("risk-management",),
    "Enterprise Risk Monitoring": ("risk-management", "operational-reporting"),
    "Predictive Risk Analytics": ("risk-management", "machine-learning", "ai-ready"),
    "Mortgage Credit Risk Monitoring": ("personal-data", "risk-management"),
    "Payment Monitoring": ("finance", "operational-reporting"),
    "Pension Participant Insights": ("personal-data", "sensitive-data"),
    "Policy Compliance Monitoring": ("regulatory-reporting",),
    "Claims Triage": ("operational-reporting", "personal-data"),
    "Claims Fraud Detection": ("risk-management", "machine-learning", "ai-ready"),
    "Country Regulatory Reporting": ("regulatory-reporting", "finance"),
    "International Data Governance Monitoring": ("data-quality", "data-integration"),
}

GLOSSARY_TAGS = {
    "Customer Interaction": ("customer-analytics", "gdpr", "personal-data"),
    "Financial Accounting": ("finance", "regulatory-reporting"),
    "Workforce": ("personal-data", "sensitive-data"),
    "IT Operations": ("operational-reporting",),
    "Reinsurance Risk & Finance": ("risk-management", "finance"),
    "Risk Management": ("risk-management",),
    "Mortgages & Lending": ("finance", "risk-management"),
    "Pensions": ("personal-data",),
    "Claims & Coverage": ("risk-management", "operational-reporting"),
    "International Business Operations": ("regulatory-reporting", "data-integration"),
}

# Nine deliberately named concepts per domain retain a substantial unclassified vocabulary.
TERM_GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "customer": (
        "personal-data",
        (
            "Customer",
            "Person",
            "Customer Identifier",
            "Customer Contact",
            "Communication Preference",
            "Customer Consent",
            "Customer Segment",
            "Customer Interaction",
            "Customer Complaint",
        ),
    ),
    "finance": (
        "finance",
        (
            "Ledger Account",
            "General Ledger",
            "Journal Entry",
            "Chart of Accounts",
            "Financial Transaction",
            "Account Balance",
            "Accounting Period",
            "Financial Result",
            "Solvency Ratio",
        ),
    ),
    "hr": (
        "personal-data",
        (
            "Worker",
            "Employee",
            "Employment Contract",
            "Candidate",
            "Absence",
            "Reward",
            "Performance Objective",
            "Working Hours",
            "Work Assignment",
        ),
    ),
    "it": (
        "operational-reporting",
        (
            "Application",
            "IT Service",
            "Service Offering",
            "Server",
            "Cloud Service",
            "IT Incident",
            "Service Availability",
            "Configuration Item",
            "IT Problem",
        ),
    ),
    "re": (
        "risk-management",
        (
            "Reinsurance Treaty",
            "Reinsurance Coverage",
            "Reinsurance Claim",
            "Reinsurance Recovery",
            "Reinsurance Exposure",
            "Counterparty",
            "Counterparty Exposure",
            "Loss Event",
            "Reinsurance Reserve",
        ),
    ),
    "risk": (
        "risk-management",
        (
            "Risk",
            "Risk Event",
            "Risk Appetite",
            "Risk Control",
            "Compliance Risk",
            "Fraud Risk",
            "Risk Exposure",
            "Risk Indicator",
            "Risk Assessment",
        ),
    ),
    "bank": (
        "finance",
        (
            "Loan",
            "Borrower",
            "Mortgage Loan",
            "Credit Assessment",
            "Loan-to-Value Ratio",
            "Bank Account",
            "Account Holder",
            "Banking Transaction",
            "Payment",
        ),
    ),
    "life": (
        "personal-data",
        (
            "Policyholder",
            "Insured Person",
            "Beneficiary",
            "Pension Participant",
            "Pension Contribution",
            "Pension Entitlement",
            "Pension Benefit",
            "Retirement Date",
            "Life Insurance Benefit",
        ),
    ),
    "nonlife": (
        "risk-management",
        (
            "Policyholder",
            "Insured Object",
            "Claim",
            "Claimant",
            "Claim Event",
            "Claim Amount",
            "Claim Status",
            "Claim Settlement",
            "Coverage Limit",
        ),
    ),
    "int": (
        "data-integration",
        (
            "Country",
            "Legal Entity",
            "Reporting Unit",
            "Local Data Domain",
            "Local Customer",
            "Local Regulation",
            "Local Currency",
            "Exchange Rate",
            "Country Reporting",
        ),
    ),
}
# Country portfolios leave optional Tags unassigned; preserve the original curated discovery examples.
TERM_GROUPS.update({country.key: ("data-quality", ()) for country in COUNTRIES})

TERM_EXTRAS = {
    ("customer", "Customer Consent"): ("gdpr",),
    ("customer", "Communication Preference"): ("gdpr",),
    ("customer", "Customer Identifier"): ("gdpr", "master-data"),
    ("customer", "Customer Segment"): ("customer-analytics",),
    ("finance", "Solvency Ratio"): ("regulatory-reporting", "critical-data"),
    ("finance", "General Ledger"): ("regulatory-reporting",),
    ("finance", "Chart of Accounts"): ("reference-data",),
    ("hr", "Absence"): ("sensitive-data",),
    ("hr", "Reward"): ("sensitive-data",),
    ("it", "Service Availability"): ("critical-data",),
    ("re", "Reinsurance Recovery"): ("finance",),
    ("bank", "Borrower"): ("personal-data",),
    ("bank", "Account Holder"): ("personal-data",),
    ("bank", "Credit Assessment"): ("risk-management",),
    ("nonlife", "Policyholder"): ("personal-data",),
    ("nonlife", "Claimant"): ("personal-data",),
    ("int", "Local Customer"): ("personal-data",),
    ("int", "Country"): ("reference-data",),
    ("int", "Local Currency"): ("reference-data",),
    ("int", "Country Reporting"): ("regulatory-reporting",),
}

# Only these declared Unity Catalog tables and their columns are classified, never scanned external data.
ASSET_TABLE_TAGS = {
    ("bronze_crm", "customers"): ("customer-analytics", "personal-data", "gdpr"),
    ("bronze_crm", "contacts"): ("customer-analytics", "personal-data"),
    ("silver_crm", "customers"): (
        "customer-analytics",
        "personal-data",
        "gdpr",
        "master-data",
        "data-quality",
    ),
    ("silver_crm", "customer_addresses"): ("personal-data", "gdpr", "data-quality"),
    ("silver_crm", "customer_preferences"): (
        "gdpr",
        "personal-data",
        "customer-analytics",
    ),
    ("gold_marketing", "dim_customer"): (
        "customer-analytics",
        "personal-data",
        "master-data",
    ),
    ("gold_marketing", "dim_date"): ("reference-data",),
    ("gold_marketing", "fact_campaign_interaction"): (
        "customer-analytics",
        "operational-reporting",
    ),
}
PERSONAL_COLUMNS = frozenset(
    {
        "customer_id",
        "customer_key",
        "customer_number",
        "external_customer_id",
        "source_customer_id",
        "customer_address_id",
        "first_name",
        "middle_name",
        "last_name",
        "full_name",
        "email_address",
        "phone_number",
        "mobile_number",
        "date_of_birth",
        "birth_date",
        "address_line1",
        "address_line2",
        "city",
        "postal_code",
    }
)


# Two active domain designations per domain demonstrate direct CDE discovery without inherited tags.
CDE_TAGS = {
    ("customer", "Customer Identifier"): ("personal-data", "gdpr", "master-data"),
    ("customer", "Customer Consent"): ("gdpr", "personal-data"),
    ("finance", "Account Balance"): ("finance", "critical-data", "data-quality"),
    ("finance", "Ledger Account"): ("finance", "regulatory-reporting"),
    ("hr", "Employment Contract"): ("personal-data", "sensitive-data"),
    ("hr", "Employee"): ("personal-data", "master-data"),
    ("it", "IT Service"): ("critical-data", "operational-reporting"),
    ("it", "Service Availability"): ("critical-data", "data-quality"),
    ("re", "Reinsurance Contract"): ("risk-management", "finance"),
    ("re", "Reinsurance Recovery"): ("finance", "data-quality"),
    ("risk", "Risk Exposure"): ("risk-management", "critical-data"),
    ("risk", "Risk Control"): ("risk-management", "regulatory-reporting"),
    ("bank", "Account Balance"): ("finance", "sensitive-data", "data-quality"),
    ("bank", "Interest Rate"): ("finance", "reference-data"),
    ("life", "Sum Assured"): ("risk-management", "sensitive-data"),
    ("life", "Pension Entitlement"): ("personal-data", "sensitive-data"),
    ("nonlife", "Claim Amount"): ("finance", "risk-management"),
    ("nonlife", "Coverage Limit"): ("risk-management", "critical-data"),
    ("int", "Legal Entity"): ("master-data", "regulatory-reporting"),
    ("int", "Country Reporting"): ("regulatory-reporting", "data-quality"),
}


@dataclass(frozen=True)
class AssignmentDefinition:
    # Scope identifies the existing Domain for business entities, or schema/table for technical Assets.
    entity_type: TagEntityType
    scope: tuple[str, ...]
    name: str
    tags: tuple[str, ...]


def assignments() -> tuple[AssignmentDefinition, ...]:
    # Build identities only from the checked-in catalogues; no database inventory influences selection.
    result = []
    for product in PRODUCTS:
        if product.key in PRODUCT_TAGS:
            result.append(
                AssignmentDefinition(
                    TagEntityType.DATA_PRODUCT,
                    (product.domain_key,),
                    product.name,
                    PRODUCT_TAGS[product.key],
                )
            )
    for key, cases in USE_CASES.items():
        for case in cases:
            if case.name in CASE_TAGS:
                result.append(
                    AssignmentDefinition(
                        TagEntityType.USE_CASE, (key,), case.name, CASE_TAGS[case.name]
                    )
                )
    for key, glossaries in CATALOG.items():
        primary, selected = TERM_GROUPS[key]
        for glossary in glossaries:
            if glossary.name in GLOSSARY_TAGS:
                result.append(
                    AssignmentDefinition(
                        TagEntityType.GLOSSARY,
                        (key,),
                        glossary.name,
                        GLOSSARY_TAGS[glossary.name],
                    )
                )
            for name, _ in glossary.terms:
                if name in selected:
                    result.append(
                        AssignmentDefinition(
                            TagEntityType.BUSINESS_TERM,
                            (key, glossary.name),
                            name,
                            (primary, *TERM_EXTRAS.get((key, name), ())),
                        )
                    )
    # Resolve the exact glossary and domain scope from the authoritative CDE seed plan.
    from scripts.reference_cdes import designations

    for designation in designations():
        key = (designation.domain, designation.term)
        if not designation.enterprise and key in CDE_TAGS:
            result.append(
                AssignmentDefinition(
                    TagEntityType.CRITICAL_DATA_ELEMENT,
                    (designation.domain, designation.glossary),
                    designation.term,
                    CDE_TAGS[key],
                )
            )
    for schema in SCHEMAS:
        for table in schema.tables:
            table_tags = ASSET_TABLE_TAGS.get((schema.name, table.name))
            if table_tags is None:
                continue
            result.append(
                AssignmentDefinition(
                    TagEntityType.DATA_ASSET, (schema.name,), table.name, table_tags
                )
            )
            for column in table.columns:
                # Calendar fields are shared reference values; CRM fields retain their analytical context.
                tags = [
                    "reference-data"
                    if table.name == "dim_date"
                    else "customer-analytics"
                ]
                if column.name in PERSONAL_COLUMNS or "consent" in column.name:
                    tags.append("personal-data")
                if "consent" in column.name:
                    tags.append("gdpr")
                result.append(
                    AssignmentDefinition(
                        TagEntityType.DATA_ASSET,
                        (schema.name, table.name),
                        column.name,
                        tuple(tags),
                    )
                )
    return tuple(result)


def _require(condition: bool, detail: str) -> None:
    # Definition mistakes must remain visible even when Python assertions are disabled.
    if not condition:
        raise ValueError(f"Invalid demo Tag mapping: {detail}")


def validate_definitions() -> None:
    # Refuse stale mapping names before a transaction can silently skip a broken seed reference.
    slugs = {tag.slug for tag in TAGS}
    for tag in TAGS:
        TagCreate(
            name=tag.name, slug=tag.slug, description=tag.description, color=tag.color
        )
    _require(
        len(slugs) == len(TAGS) == len({tag.name.casefold() for tag in TAGS}),
        "duplicate global Tag identity",
    )
    _require(
        set(PRODUCT_TAGS) <= {product.key for product in PRODUCTS},
        "unknown seeded Data Product key",
    )
    _require(
        set(CASE_TAGS) <= {case.name for cases in USE_CASES.values() for case in cases},
        "unknown seeded Use Case",
    )
    _require(
        set(GLOSSARY_TAGS) <= {g.name for gs in CATALOG.values() for g in gs},
        "unknown seeded Glossary",
    )
    _require(
        set(TERM_GROUPS) == set(CATALOG),
        "Business Term domains differ from the reference catalogue",
    )
    for key, (_, terms) in TERM_GROUPS.items():
        _require(
            len(set(terms)) == len(terms)
            and set(terms) <= {name for g in CATALOG[key] for name, _ in g.terms},
            f"unknown or repeated seeded Business Term in {key}",
        )
    _require(
        set(TERM_EXTRAS)
        <= {(key, name) for key, (_, terms) in TERM_GROUPS.items() for name in terms},
        "extra Tags refer to an unselected Business Term",
    )
    _require(
        set(ASSET_TABLE_TAGS) <= {(s.name, t.name) for s in SCHEMAS for t in s.tables},
        "unknown seeded Asset table",
    )
    from scripts.reference_cdes import designations

    _require(
        set(CDE_TAGS)
        <= {
            (item.domain, item.term)
            for item in designations()
            if not item.enterprise and item.status != "RETIRED"
        },
        "unknown or retired seeded CDE",
    )
    for item in assignments():
        _require(
            bool(item.tags)
            and len(item.tags) == len(set(item.tags))
            and set(item.tags) <= slugs,
            f"invalid Tags for {item}",
        )
