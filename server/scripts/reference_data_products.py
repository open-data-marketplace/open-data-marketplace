"""Synthetic product definitions; keys are seed identities, not schema fields."""

from dataclasses import dataclass

DISCLAIMER = (
    "Synthetic demonstration Data Product created for Marketplace development and "
    "testing at a fictional insurance group. It does not represent a "
    "production-approved Data Product."
)


@dataclass(frozen=True)
class ProductDefinition:
    key: str
    name: str
    description: str
    use_cases: tuple[str, ...]
    terms: tuple[str, ...]
    asset_count: int
    keywords: tuple[str, ...]

    @property
    def domain_key(self) -> str:
        return self.key.split(".", 1)[0]


PRODUCTS = (
    ProductDefinition(
        "customer.customer_profile",
        "Customer Profile Data Product",
        "Provides a governed and reusable representation of customers, parties, "
        "identifiers, segmentation and relationship information for customer-oriented "
        "analytics and services.",
        ("Customer 360 View", "Customer Retention Insights", "Next Best Action"),
        (
            "Party",
            "Customer",
            "Customer Identifier",
            "Customer Segment",
            "Customer Status",
            "Customer Relationship",
        ),
        4,
        (
            "customer",
            "client",
            "party",
            "person",
            "account",
            "profile",
            "segment",
            "relation",
        ),
    ),
    ProductDefinition(
        "customer.customer_interactions",
        "Customer Interaction Data Product",
        "Provides customer contact, interaction, request, complaint and "
        "communication-preference information for analysing and improving customer journeys.",
        (
            "Customer 360 View",
            "Customer Retention Insights",
            "Next Best Action",
            "Customer Consent Monitoring",
        ),
        (
            "Customer Interaction",
            "Customer Contact",
            "Customer Request",
            "Customer Complaint",
            "Communication Preference",
            "Customer Consent",
            "Customer Journey",
        ),
        3,
        (
            "customer",
            "contact",
            "interaction",
            "request",
            "complaint",
            "consent",
            "journey",
        ),
    ),
    ProductDefinition(
        "finance.financial_accounting",
        "Financial Accounting Data Product",
        "Provides reusable financial accounting information covering ledger accounts, "
        "journal entries, accounting periods and balances for controlled financial "
        "analysis and reporting.",
        ("Group Financial Reporting", "Financial Close Control"),
        (
            "General Ledger",
            "Ledger Account",
            "Journal Entry",
            "Accounting Period",
            "Account Balance",
            "Chart of Accounts",
        ),
        4,
        (
            "finance",
            "ledger",
            "account",
            "journal",
            "balance",
            "transaction",
            "accounting",
        ),
    ),
    ProductDefinition(
        "finance.financial_planning",
        "Financial Planning Data Product",
        "Provides budget, forecast, cost and financial-result information to support "
        "planning, performance analysis and cost management.",
        ("Financial Forecasting", "Cost Management Insights"),
        ("Budget", "Forecast", "Cost Centre", "Revenue", "Expense", "Financial Result"),
        3,
        ("budget", "forecast", "cost", "revenue", "expense", "financial", "planning"),
    ),
    ProductDefinition(
        "hr.workforce_insights",
        "Workforce Insights Data Product",
        "Provides reusable workforce, organisational, position and skill information "
        "for workforce planning and talent-related insights.",
        (
            "Strategic Workforce Planning",
            "Talent Mobility",
            "Employee Onboarding Insights",
        ),
        (
            "Worker",
            "Employee",
            "Position",
            "Job",
            "Skill",
            "Competency",
            "Organisational Unit",
            "Team",
        ),
        4,
        (
            "workforce",
            "employee",
            "worker",
            "position",
            "job",
            "skill",
            "team",
            "organisation",
        ),
    ),
    ProductDefinition(
        "it.application_portfolio",
        "Application Portfolio Data Product",
        "Provides a governed view of applications, components, functions, ownership "
        "and supported business capabilities for application portfolio management.",
        ("Application Portfolio Optimisation", "Technology Risk Monitoring"),
        (
            "Application",
            "Application Component",
            "Application Function",
            "Application Owner",
            "Business Capability",
            "IT Service",
        ),
        3,
        ("application", "component", "function", "capability", "portfolio", "service"),
    ),
    ProductDefinition(
        "it.service_operations",
        "IT Service Operations Data Product",
        "Provides IT service, incident, problem, change and configuration information "
        "for analysing operational reliability and technology risk.",
        (
            "IT Service Reliability",
            "Technology Risk Monitoring",
            "Cloud Estate Optimisation",
        ),
        (
            "IT Service",
            "IT Incident",
            "IT Problem",
            "IT Change",
            "Configuration Item",
            "Service Availability",
        ),
        2,
        (
            "service",
            "incident",
            "problem",
            "change",
            "configuration",
            "availability",
            "cloud",
        ),
    ),
    ProductDefinition(
        "re.reinsurance_portfolio",
        "Reinsurance Portfolio Data Product",
        "Provides governed information about reinsurance contracts, treaties, "
        "counterparties, exposures, claims and recoveries for portfolio and risk analysis.",
        (
            "Reinsurance Portfolio Optimisation",
            "Reinsurance Recovery Monitoring",
            "Counterparty Exposure Monitoring",
            "Reinsurance Scenario Analysis",
        ),
        (
            "Reinsurance Contract",
            "Reinsurance Treaty",
            "Reinsurance Portfolio",
            "Reinsurer",
            "Reinsurance Exposure",
            "Reinsurance Claim",
            "Reinsurance Recovery",
        ),
        4,
        ("reinsurance", "treaty", "reinsurer", "counterparty", "exposure", "recovery"),
    ),
    ProductDefinition(
        "risk.enterprise_risk",
        "Enterprise Risk Data Product",
        "Provides reusable information about risks, categories, exposures, appetite, "
        "tolerance, measures and indicators for enterprise risk oversight.",
        (
            "Enterprise Risk Monitoring",
            "Predictive Risk Analytics",
            "Risk Appetite Monitoring",
        ),
        (
            "Risk",
            "Risk Category",
            "Risk Exposure",
            "Risk Appetite",
            "Risk Tolerance",
            "Risk Measure",
            "Risk Indicator",
            "Risk Limit",
        ),
        3,
        ("risk", "exposure", "appetite", "tolerance", "indicator", "limit"),
    ),
    ProductDefinition(
        "risk.risk_controls",
        "Risk Controls Data Product",
        "Provides risk-control, assessment, incident and remediation information for "
        "operational-risk and control-effectiveness monitoring.",
        ("Operational Risk Monitoring", "Risk Appetite Monitoring"),
        (
            "Risk Control",
            "Control Objective",
            "Control Assessment",
            "Risk Incident",
            "Remediation Action",
            "Residual Risk",
        ),
        2,
        ("risk", "control", "assessment", "incident", "remediation", "residual"),
    ),
    ProductDefinition(
        "bank.mortgage_portfolio",
        "Mortgage Portfolio Data Product",
        "Provides governed mortgage, borrower, collateral, interest-rate and "
        "repayment information for mortgage insights and credit-risk monitoring.",
        ("Mortgage Customer Insights", "Mortgage Credit Risk Monitoring"),
        (
            "Mortgage Loan",
            "Mortgage Contract",
            "Borrower",
            "Collateral",
            "Interest Rate",
            "Repayment",
            "Credit Assessment",
            "Loan-to-Value Ratio",
        ),
        4,
        (
            "mortgage",
            "loan",
            "borrower",
            "collateral",
            "interest",
            "repayment",
            "credit",
        ),
    ),
    ProductDefinition(
        "life.pension_participants",
        "Pension Participant Data Product",
        "Provides reusable pension-participant, scheme, contribution, entitlement "
        "and benefit information for participant servicing and retirement insights.",
        ("Pension Participant Insights", "Retirement Planning Insights"),
        (
            "Pension Participant",
            "Pension Scheme",
            "Pension Contribution",
            "Pension Entitlement",
            "Pension Benefit",
            "Retirement Date",
        ),
        3,
        (
            "pension",
            "participant",
            "scheme",
            "contribution",
            "entitlement",
            "retirement",
        ),
    ),
    ProductDefinition(
        "life.life_policies",
        "Life Policy Data Product",
        "Provides governed life-insurance policy, policyholder, insured-person, "
        "beneficiary, premium and benefit information for life-policy servicing.",
        ("Life Policy Servicing", "Policy Compliance Monitoring"),
        (
            "Life Insurance Policy",
            "Insurance Policy",
            "Policyholder",
            "Insured Person",
            "Beneficiary",
            "Insurance Premium",
            "Life Insurance Benefit",
        ),
        2,
        (
            "life",
            "policy",
            "policyholder",
            "insured",
            "beneficiary",
            "premium",
            "benefit",
        ),
    ),
    ProductDefinition(
        "nonlife.claims",
        "Non-Life Claims Data Product",
        "Provides governed claim, claimant, event, coverage, amount, status and "
        "settlement information for claims analytics and operational decision-making.",
        (
            "Claims Triage",
            "Claims Fraud Detection",
            "Claims Settlement Optimisation",
            "Coverage Adequacy Monitoring",
        ),
        (
            "Claim",
            "Claimant",
            "Claim Event",
            "Claim Amount",
            "Claim Status",
            "Claim Settlement",
            "Coverage",
            "Loss Date",
        ),
        4,
        ("claim", "loss", "coverage", "settlement", "claimant", "incident"),
    ),
    ProductDefinition(
        "int.business_performance",
        "International Business Performance Data Product",
        "Provides comparable organisational, market, country and reporting "
        "information for analysis across international business units.",
        (
            "International Performance Insights",
            "Country Regulatory Reporting",
            "International Data Governance Monitoring",
        ),
        (
            "International Business Unit",
            "Country Organisation",
            "Country",
            "Market",
            "Reporting Unit",
            "Country Reporting",
            "International Portfolio",
        ),
        2,
        (
            "international",
            "country",
            "market",
            "reporting",
            "organisation",
            "portfolio",
        ),
    ),
)
