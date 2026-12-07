"""Business needs and relevant terms in the insurance demonstration catalog."""

from dataclasses import dataclass
from typing import Literal

from app.use_cases.strategic_definitions import StrategicDriverCode as Driver
from app.use_cases.strategic_definitions import StrategicImportance as Importance
from scripts.reference_catalog import CATALOG, COUNTRIES


@dataclass(frozen=True)
class UseCaseDefinition:
    name: str
    type: Literal["offensive", "defensive"]
    description: str
    business_objective: str
    expected_value: str
    terms: tuple[str, ...]
    # Illustrative business assessments stay separate from expected benefits and lifecycle.
    strategic_importance: Importance | None = None
    strategic_drivers: tuple[Driver, ...] = ()
    strategic_justification: str | None = None


def _country_cases() -> dict[str, tuple[UseCaseDefinition, ...]]:
    """Make country-specific benefits explicit while sharing governed vocabulary."""
    return {
        country.key: tuple(
            UseCaseDefinition(
                f"{country.name} {name}",
                "offensive" if index % 2 else "defensive",
                f"Fictional {country.name} scenario supporting {country.emphasis}: "
                f"{name.lower()} uses the country's own governed products and terms.",
                f"Improve {name.lower()} through traceable country data.",
                f"Reduce manual investigation and improve decisions for {country.emphasis}.",
                tuple(
                    term
                    for glossary in CATALOG[country.key]
                    for term, _ in glossary.terms
                )[index * 3 : index * 3 + 4],
                strategic_importance=Importance.HIGH
                if index < 2
                else Importance.MEDIUM,
                strategic_drivers=(Driver.CUSTOMER_EXPERIENCE,)
                if index % 2
                else (Driver.FINANCIAL_PERFORMANCE,),
                strategic_justification=f"Illustrative improvement of {country.emphasis}; "
                "this is a fictional demo assessment, not an approved country priority. "
                "Local ownership and review remain necessary before using these examples "
                "to guide a real decision.",
            )
            for index, name in enumerate(country.use_case_names)
        )
        for country in COUNTRIES
    }


# These fictional scenarios illustrate how an insurer might use governed data.
# Reinsurance Scenario Analysis and Cross-Border Customer Insights deliberately await assessment.
# The supplied types intentionally total 23 offensive and 17 defensive.
USE_CASES: dict[str, tuple[UseCaseDefinition, ...]] = {
    "customer": (
        UseCaseDefinition(
            "Customer 360 View",
            "offensive",
            "Create a consistent and comprehensive view of a customer across products, interactions and channels to improve servicing and decision-making.",
            "Give servicing teams a consistent understanding of customer context.",
            "More relevant service and less time reconciling customer information.",
            (
                "Customer",
                "Party",
                "Customer Identifier",
                "Customer Relationship",
                "Customer Interaction",
                "Customer Segment",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.CUSTOMER_EXPERIENCE,
                Driver.STRATEGIC_TRANSFORMATION,
            ),
            strategic_justification=(
                "Service colleagues need a consistent view of a customer when a conversation moves "
                "between products or channels. Fragmented records lead to repeated questions and missed "
                "service needs, so this supports the wider customer service transformation."
            ),
        ),
        UseCaseDefinition(
            "Customer Retention Insights",
            "offensive",
            "Identify customers with an increased likelihood of leaving or reducing their relationship with the insurer and support timely retention actions.",
            "Identify customer relationships that would benefit from timely retention actions.",
            "Improved retention and better targeted customer support.",
            (
                "Customer",
                "Customer Relationship",
                "Customer Interaction",
                "Customer Segment",
                "Customer Status",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.CUSTOMER_EXPERIENCE,
                Driver.FINANCIAL_PERFORMANCE,
            ),
            strategic_justification=(
                "Retention teams need to understand why customers leave and decide where a useful "
                "conversation could make a difference. This supports the customer relationship "
                "strategy; any outreach must still respect consent and be reviewed by the servicing "
                "team."
            ),
        ),
        UseCaseDefinition(
            "Next Best Action",
            "offensive",
            "Determine a relevant next interaction, service or proposition for a customer based on customer context, needs and previous interactions.",
            "Choose customer interactions appropriate to current needs and preferences.",
            "More relevant propositions and improved customer experiences.",
            (
                "Customer",
                "Customer Interaction",
                "Customer Journey",
                "Customer Segment",
                "Communication Preference",
            ),
            strategic_importance=Importance.MEDIUM,
            strategic_drivers=(
                Driver.CUSTOMER_EXPERIENCE,
                Driver.COMPETITIVE_ADVANTAGE,
            ),
            strategic_justification=(
                "Customer teams use these insights to choose a relevant next conversation rather than "
                "send the same message to everyone. It improves everyday service decisions, but "
                "colleagues can continue servicing customers when a recommendation is unavailable."
            ),
        ),
        UseCaseDefinition(
            "Customer Consent Monitoring",
            "defensive",
            "Monitor whether customer data and communications are used consistently with recorded customer consent and communication preferences.",
            "Detect uses of customer data or communications inconsistent with recorded choices.",
            "Reduced consent breaches and clearer evidence of compliant communication.",
            (
                "Customer",
                "Customer Consent",
                "Communication Preference",
                "Customer Contact",
            ),
            strategic_importance=Importance.CRITICAL,
            strategic_drivers=(
                Driver.REGULATORY_COMPLIANCE,
                Driver.RISK_MANAGEMENT,
                Driver.CUSTOMER_EXPERIENCE,
            ),
            strategic_justification=(
                "Privacy and customer communication teams need evidence that contact preferences and "
                "consent decisions are respected. A missed withdrawal can result in unwanted contact or "
                "inappropriate data use, with serious consequences for customer trust and compliance."
            ),
        ),
    ),
    "finance": (
        UseCaseDefinition(
            "Group Financial Reporting",
            "defensive",
            "Provide consistent and controlled financial information to support consolidated financial reporting across the insurance group.",
            "Prepare consistent financial information for group consolidation.",
            "More reliable reporting and fewer reconciliation exceptions.",
            (
                "General Ledger",
                "Ledger Account",
                "Journal Entry",
                "Accounting Period",
                "Financial Result",
            ),
            strategic_importance=Importance.CRITICAL,
            strategic_drivers=(
                Driver.REGULATORY_COMPLIANCE,
                Driver.FINANCIAL_PERFORMANCE,
            ),
            strategic_justification=(
                "Group Finance relies on reconciled information from business units to prepare "
                "consolidated financial statements. Missing or inconsistent figures can delay reporting "
                "and undermine the reliability of information provided to management and external "
                "stakeholders."
            ),
        ),
        UseCaseDefinition(
            "Financial Forecasting",
            "offensive",
            "Use historical and current financial information to improve forecasting of future financial performance.",
            "Improve estimates of future revenue, expense and financial outcomes.",
            "Better informed planning and earlier response to performance changes.",
            ("Forecast", "Budget", "Revenue", "Expense", "Financial Result"),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.FINANCIAL_PERFORMANCE,
                Driver.STRATEGIC_TRANSFORMATION,
            ),
            strategic_justification=(
                "Finance business partners use current results and planning assumptions to discuss "
                "likely performance with leadership. Reliable forecasts help teams adjust spending and "
                "capacity early; forecast assumptions remain estimates that need regular review."
            ),
        ),
        UseCaseDefinition(
            "Cost Management Insights",
            "offensive",
            "Provide insight into costs across organisational units and activities to identify opportunities for improved cost efficiency.",
            "Identify actionable differences between planned and actual costs.",
            "Better cost allocation and prioritised efficiency opportunities.",
            ("Expense", "Cost Centre", "Budget", "Financial Result"),
            strategic_importance=Importance.MEDIUM,
            strategic_drivers=(Driver.FINANCIAL_PERFORMANCE,),
            strategic_justification=(
                "Budget owners need to see which costs are changing and what sits behind a variance "
                "before deciding on action. This supports informed local spending decisions without "
                "treating every difference from plan as an avoidable cost."
            ),
        ),
        UseCaseDefinition(
            "Financial Close Control",
            "defensive",
            "Monitor the completeness, consistency and readiness of financial information used during the financial close process.",
            "Identify incomplete or inconsistent accounting information before close.",
            "Fewer close exceptions and stronger financial reporting controls.",
            (
                "General Ledger",
                "Journal Entry",
                "Account Balance",
                "Accounting Period",
                "Chart of Accounts",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.OPERATIONAL_RESILIENCE,
                Driver.REGULATORY_COMPLIANCE,
            ),
            strategic_justification=(
                "Financial control teams need to find missing journals, unreconciled balances and "
                "incomplete submissions before the close deadline. Early escalation reduces late "
                "corrections and gives the reporting team a clear record of unresolved exceptions."
            ),
        ),
    ),
    "hr": (
        UseCaseDefinition(
            "Strategic Workforce Planning",
            "offensive",
            "Improve workforce planning by providing insight into workforce capacity, organisational demand and required skills.",
            "Align workforce capacity and skills with future organisational needs.",
            "Better staffing decisions and earlier identification of skill gaps.",
            ("Worker", "Employee", "Position", "Job", "Skill", "Organisational Unit"),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.STRATEGIC_TRANSFORMATION,
                Driver.OPERATIONAL_RESILIENCE,
            ),
            strategic_justification=(
                "HR and business leaders need to compare future work with available skills and "
                "capacity. Identifying gaps early supports recruitment, learning and succession "
                "decisions for important business capabilities rather than reacting only when a vacancy "
                "becomes urgent."
            ),
        ),
        UseCaseDefinition(
            "Talent Mobility",
            "offensive",
            "Identify opportunities for employees to move between roles based on available positions, skills and competencies.",
            "Match employees with suitable internal opportunities.",
            "Improved internal mobility and better use of existing skills.",
            ("Employee", "Position", "Job", "Skill", "Competency", "Vacancy"),
            strategic_importance=Importance.MEDIUM,
            strategic_drivers=(
                Driver.STRATEGIC_TRANSFORMATION,
                Driver.OPERATIONAL_RESILIENCE,
            ),
            strategic_justification=(
                "Employees and hiring managers benefit from a clearer view of internal opportunities "
                "and transferable skills. The use case supports career conversations and mobility "
                "decisions; it does not automatically rank people or replace a fair selection process."
            ),
        ),
        UseCaseDefinition(
            "Employee Onboarding Insights",
            "offensive",
            "Improve the onboarding process by understanding how new employees progress through joining and organisational onboarding activities.",
            "Identify delays and support needs in the employee joining experience.",
            "Faster onboarding and more effective support for new colleagues.",
            ("Employee", "Onboarding", "Position", "Manager", "Team"),
            strategic_importance=Importance.LOW,
            strategic_drivers=(Driver.OPERATIONAL_RESILIENCE,),
            strategic_justification=(
                "HR operations teams use the information to spot practical joining delays, such as "
                "incomplete handovers or outstanding setup tasks. This is a local process improvement; "
                "individual onboarding cases can still be managed directly with the employee and "
                "manager."
            ),
        ),
        UseCaseDefinition(
            "Workforce Compliance Monitoring",
            "defensive",
            "Monitor workforce information needed to support internal controls and applicable workforce-related obligations.",
            "Identify workforce records that require compliance or control attention.",
            "More complete workforce evidence and fewer administrative control gaps.",
            (
                "Employee",
                "Employment Contract",
                "Work Assignment",
                "Working Hours",
                "Absence",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.REGULATORY_COMPLIANCE,
                Driver.RISK_MANAGEMENT,
            ),
            strategic_justification=(
                "HR control teams need to identify incomplete employment records and follow up with the "
                "responsible colleagues. Reliable evidence supports workforce obligations while access "
                "to personal employment information remains restricted to the appropriate teams."
            ),
        ),
    ),
    "it": (
        UseCaseDefinition(
            "Application Portfolio Optimisation",
            "offensive",
            "Provide insight into the application landscape to identify simplification, consolidation and rationalisation opportunities.",
            "Find overlapping applications and opportunities to simplify the portfolio.",
            "Lower complexity and better aligned technology investment.",
            (
                "Application",
                "Application Component",
                "Application Function",
                "Business Capability",
                "Application Owner",
            ),
            strategic_importance=Importance.MEDIUM,
            strategic_drivers=(
                Driver.FINANCIAL_PERFORMANCE,
                Driver.STRATEGIC_TRANSFORMATION,
            ),
            strategic_justification=(
                "Application owners and enterprise architects compare business capabilities, ownership "
                "and overlapping systems before proposing consolidation. This improves investment "
                "discussions; retiring an application still requires dependency checks and a separate "
                "business decision."
            ),
        ),
        UseCaseDefinition(
            "IT Service Reliability",
            "offensive",
            "Improve IT service reliability by analysing service availability, incidents, problems and technology dependencies.",
            "Identify service reliability patterns and prioritise improvements.",
            "Fewer interruptions and more dependable service delivery.",
            (
                "IT Service",
                "Service Availability",
                "IT Incident",
                "IT Problem",
                "Configuration Item",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.OPERATIONAL_RESILIENCE,
                Driver.CUSTOMER_EXPERIENCE,
            ),
            strategic_justification=(
                "Service owners need to connect recurring incidents with the applications and "
                "infrastructure customers and colleagues depend on. This helps prioritise reliability "
                "work and prepare recovery plans rather than judging a service from incident totals "
                "alone."
            ),
        ),
        UseCaseDefinition(
            "Technology Risk Monitoring",
            "defensive",
            "Identify and monitor technology components and services that may create increased operational risk.",
            "Detect technology conditions requiring risk mitigation.",
            "Earlier risk intervention and improved operational resilience.",
            (
                "Application",
                "IT Service",
                "Infrastructure Component",
                "IT Incident",
                "IT Problem",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.RISK_MANAGEMENT,
                Driver.OPERATIONAL_RESILIENCE,
            ),
            strategic_justification=(
                "Technology risk teams need to identify services with unresolved weaknesses or fragile "
                "dependencies and agree mitigation with accountable owners. Delayed action can leave "
                "important business services exposed even when they appear available today."
            ),
        ),
        UseCaseDefinition(
            "Cloud Estate Optimisation",
            "offensive",
            "Improve visibility of the cloud estate to support better utilisation, rationalisation and technology decision-making.",
            "Identify inefficient or overlapping cloud resource usage.",
            "Better utilisation and more deliberate cloud investment.",
            (
                "Cloud Service",
                "Cloud Subscription",
                "Technology Platform",
                "Infrastructure Component",
                "IT Service",
            ),
            strategic_importance=Importance.MEDIUM,
            strategic_drivers=(
                Driver.FINANCIAL_PERFORMANCE,
                Driver.OPERATIONAL_RESILIENCE,
            ),
            strategic_justification=(
                "Cloud service owners need to understand unused capacity, duplicated services and "
                "ownership gaps before changing resources. The aim is more deliberate spending and a "
                "manageable estate, with reliability and retention needs checked before anything is "
                "removed."
            ),
        ),
    ),
    "re": (
        UseCaseDefinition(
            "Reinsurance Portfolio Optimisation",
            "offensive",
            "Analyse reinsurance arrangements and exposures to support optimisation of the reinsurance portfolio.",
            "Assess portfolio arrangements against exposure and retention needs.",
            "Better balanced risk transfer and more informed reinsurance decisions.",
            (
                "Reinsurance Portfolio",
                "Reinsurance Contract",
                "Reinsurance Exposure",
                "Reinsurance Premium",
                "Retention",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.RISK_MANAGEMENT,
                Driver.FINANCIAL_PERFORMANCE,
            ),
            strategic_justification=(
                "Reinsurance teams compare cover, exclusions and retained exposure before renewal "
                "decisions. This supports an appropriate balance between protection and cost, with "
                "assumptions and scenarios reviewed by specialists rather than treated as guaranteed "
                "outcomes."
            ),
        ),
        UseCaseDefinition(
            "Reinsurance Recovery Monitoring",
            "defensive",
            "Monitor expected and realised recoveries from reinsurers for covered insurance losses.",
            "Identify overdue or inconsistent recovery amounts.",
            "Stronger recovery controls and clearer outstanding obligations.",
            ("Reinsurance Claim", "Reinsurance Recovery", "Reinsurer", "Loss Event"),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.FINANCIAL_PERFORMANCE,
                Driver.OPERATIONAL_RESILIENCE,
            ),
            strategic_justification=(
                "Claims recovery and finance teams need to track amounts due from reinsurers and "
                "investigate overdue or disputed recoveries. Clear follow-up protects cash flow and "
                "keeps outstanding recovery positions understandable during financial reporting."
            ),
        ),
        UseCaseDefinition(
            "Counterparty Exposure Monitoring",
            "defensive",
            "Monitor exposure to reinsurance counterparties and support management of counterparty concentration and risk.",
            "Identify concentrated or elevated counterparty exposures.",
            "Earlier management action on counterparty risk.",
            (
                "Counterparty",
                "Counterparty Exposure",
                "Reinsurer",
                "Reinsurance Exposure",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.RISK_MANAGEMENT,
                Driver.REGULATORY_COMPLIANCE,
            ),
            strategic_justification=(
                "Risk teams need to understand how much exposure is concentrated with individual "
                "reinsurers and counterparty groups. Timely escalation supports decisions about limits "
                "and risk transfer before a deterioration in counterparty strength creates a larger "
                "problem."
            ),
        ),
        UseCaseDefinition(
            "Reinsurance Scenario Analysis",
            "offensive",
            "Assess how alternative loss and exposure scenarios may affect reinsurance outcomes and retained risk.",
            "Compare reinsurance outcomes under alternative loss scenarios.",
            "Better informed choices about retention and risk transfer.",
            (
                "Reinsurance Exposure",
                "Retention",
                "Cession",
                "Loss Event",
                "Reinsurance Result",
            ),
        ),
    ),
    "risk": (
        UseCaseDefinition(
            "Enterprise Risk Monitoring",
            "defensive",
            "Provide an integrated view of material risks, exposures and indicators to support enterprise risk oversight.",
            "Make material exposures and limit exceptions visible to risk oversight.",
            "Earlier escalation and consistent enterprise risk understanding.",
            ("Risk", "Risk Category", "Risk Exposure", "Risk Indicator", "Risk Limit"),
            strategic_importance=Importance.CRITICAL,
            strategic_drivers=(
                Driver.RISK_MANAGEMENT,
                Driver.REGULATORY_COMPLIANCE,
            ),
            strategic_justification=(
                "Risk leadership needs a consistent view of material exposures, agreed limits and "
                "outstanding actions across the business. Missing a significant change can prevent "
                "timely escalation and weaken the evidence used for enterprise risk decisions and "
                "oversight."
            ),
        ),
        UseCaseDefinition(
            "Operational Risk Monitoring",
            "defensive",
            "Monitor operational risks, incidents and controls to identify areas requiring management attention.",
            "Identify operational incidents and control weaknesses needing action.",
            "More timely remediation and stronger operational controls.",
            (
                "Operational Risk",
                "Risk Incident",
                "Risk Control",
                "Control Assessment",
                "Remediation Action",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.OPERATIONAL_RESILIENCE,
                Driver.RISK_MANAGEMENT,
            ),
            strategic_justification=(
                "Operational risk teams combine incidents, control findings and actions to identify "
                "recurring weaknesses. This helps accountable managers address the causes of disruption "
                "instead of repeatedly closing individual incidents without reducing the underlying "
                "exposure."
            ),
        ),
        UseCaseDefinition(
            "Predictive Risk Analytics",
            "offensive",
            "Use data and analytical techniques to identify emerging risk patterns before they materialise into significant events.",
            "Identify early signals of emerging risk.",
            "More proactive decisions and earlier mitigation opportunities.",
            ("Risk", "Risk Event", "Risk Indicator", "Risk Exposure", "Risk Measure"),
            strategic_importance=Importance.MEDIUM,
            strategic_drivers=(
                Driver.RISK_MANAGEMENT,
                Driver.STRATEGIC_TRANSFORMATION,
            ),
            strategic_justification=(
                "Risk analysts explore whether emerging patterns can provide earlier warning of "
                "changing exposures. Predictions support investigation and must be checked against "
                "assumptions and observed outcomes; they do not replace established controls or "
                "specialist judgement."
            ),
        ),
        UseCaseDefinition(
            "Risk Appetite Monitoring",
            "defensive",
            "Monitor risk exposure against defined appetite, tolerance and limits to support timely risk management actions.",
            "Detect exposures outside agreed appetite and tolerance.",
            "Clearer limit oversight and more timely management action.",
            (
                "Risk Appetite",
                "Risk Tolerance",
                "Risk Exposure",
                "Risk Limit",
                "Residual Risk",
            ),
            strategic_importance=Importance.CRITICAL,
            strategic_drivers=(
                Driver.RISK_MANAGEMENT,
                Driver.REGULATORY_COMPLIANCE,
            ),
            strategic_justification=(
                "Risk owners and leadership need to know when an agreed appetite or tolerance is "
                "breached and who is responding. Incomplete or late indicators can leave material "
                "exposures outside agreed limits without the necessary management attention."
            ),
        ),
    ),
    "bank": (
        UseCaseDefinition(
            "Mortgage Customer Insights",
            "offensive",
            "Create better insight into mortgage customers and products to improve servicing and decision-making.",
            "Understand borrower and mortgage needs to improve servicing.",
            "Better informed customer conversations and mortgage decisions.",
            (
                "Mortgage Loan",
                "Mortgage Contract",
                "Borrower",
                "Interest Rate",
                "Repayment",
            ),
            strategic_importance=Importance.MEDIUM,
            strategic_drivers=(
                Driver.CUSTOMER_EXPERIENCE,
                Driver.FINANCIAL_PERFORMANCE,
            ),
            strategic_justification=(
                "Mortgage servicing teams use customer and loan context to identify useful support "
                "conversations at different stages of the mortgage journey. The insights improve "
                "service planning and do not constitute a lending decision or a personal financial "
                "recommendation."
            ),
        ),
        UseCaseDefinition(
            "Mortgage Credit Risk Monitoring",
            "defensive",
            "Monitor mortgage lending characteristics and credit risk indicators to support responsible portfolio management.",
            "Identify mortgage credit exposures requiring review.",
            "Stronger lending oversight and earlier credit risk intervention.",
            (
                "Mortgage Loan",
                "Borrower",
                "Collateral",
                "Credit Assessment",
                "Loan-to-Value Ratio",
            ),
            strategic_importance=Importance.CRITICAL,
            strategic_drivers=(
                Driver.RISK_MANAGEMENT,
                Driver.REGULATORY_COMPLIANCE,
            ),
            strategic_justification=(
                "Credit risk teams need timely evidence of changes in arrears, collateral and borrower "
                "exposure. Missing a material deterioration can delay risk action and impair the "
                "reliability of the mortgage portfolio view used for oversight."
            ),
        ),
        UseCaseDefinition(
            "Savings Personalisation",
            "offensive",
            "Use customer and savings behaviour to improve the relevance of savings propositions and customer experiences.",
            "Identify savings propositions relevant to customer behaviour and needs.",
            "More useful savings experiences and better targeted propositions.",
            (
                "Savings Account",
                "Account Holder",
                "Account Balance",
                "Deposit",
                "Banking Product",
            ),
            strategic_importance=Importance.LOW,
            strategic_drivers=(
                Driver.CUSTOMER_EXPERIENCE,
                Driver.COMPETITIVE_ADVANTAGE,
            ),
            strategic_justification=(
                "The savings team explores clearer, more relevant service messages for a limited "
                "customer journey. This is a local improvement to communication; customers retain the "
                "ordinary servicing channels and recorded communication preferences continue to apply."
            ),
        ),
        UseCaseDefinition(
            "Payment Monitoring",
            "defensive",
            "Monitor banking payments and transactions to identify exceptions and support controlled payment processing.",
            "Identify payment processing exceptions for investigation.",
            "Fewer unresolved payment issues and stronger processing controls.",
            (
                "Payment",
                "Payment Instruction",
                "Banking Transaction",
                "Bank Account",
                "Account Holder",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.OPERATIONAL_RESILIENCE,
                Driver.RISK_MANAGEMENT,
            ),
            strategic_justification=(
                "Payment operations teams need to investigate unusual patterns, incomplete processing "
                "and exceptions before they affect more customers. Monitoring supports timely review "
                "and escalation; a flagged pattern is not proof of wrongdoing or a failed payment."
            ),
        ),
    ),
    "life": (
        UseCaseDefinition(
            "Pension Participant Insights",
            "offensive",
            "Improve understanding of pension participants and their pension position to support better participant services.",
            "Give service teams a consistent understanding of participant pension positions.",
            "Clearer participant support and more relevant pension services.",
            (
                "Pension Participant",
                "Pension Scheme",
                "Pension Entitlement",
                "Pension Benefit",
                "Retirement Date",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.CUSTOMER_EXPERIENCE,
                Driver.STRATEGIC_TRANSFORMATION,
            ),
            strategic_justification=(
                "Pension servicing teams need an understandable view of participants, entitlements and "
                "life events to improve communication and case handling. Incorrect context can confuse "
                "participants about their position, so information must be traceable and reviewed "
                "before use."
            ),
        ),
        UseCaseDefinition(
            "Retirement Planning Insights",
            "offensive",
            "Provide insight that helps understand expected retirement outcomes and future pension benefits.",
            "Understand the effect of contributions and entitlements on retirement outcomes.",
            "Better informed retirement planning conversations.",
            (
                "Pension Participant",
                "Pension Contribution",
                "Pension Entitlement",
                "Pension Benefit",
                "Retirement Date",
            ),
            strategic_importance=Importance.MEDIUM,
            strategic_drivers=(Driver.CUSTOMER_EXPERIENCE,),
            strategic_justification=(
                "Customer teams use these insights to understand common retirement information needs "
                "and improve planning conversations. Illustrations depend on assumptions and are not "
                "guaranteed outcomes or a substitute for appropriate individual advice."
            ),
        ),
        UseCaseDefinition(
            "Life Policy Servicing",
            "offensive",
            "Improve servicing of life insurance customers by providing consistent information about policies, parties and benefits.",
            "Provide coherent life policy information for servicing decisions.",
            "Faster and more accurate responses to policyholder needs.",
            (
                "Life Insurance Policy",
                "Policyholder",
                "Insured Person",
                "Beneficiary",
                "Life Insurance Benefit",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.CUSTOMER_EXPERIENCE,
                Driver.OPERATIONAL_RESILIENCE,
            ),
            strategic_justification=(
                "Policy servicing colleagues need reliable policy, beneficiary and change information "
                "to handle customer requests consistently. Incomplete records can delay important "
                "changes or lead to an incorrect explanation of a policyholder's position."
            ),
        ),
        UseCaseDefinition(
            "Policy Compliance Monitoring",
            "defensive",
            "Monitor life and pension policy information for completeness and consistency with applicable business rules and obligations.",
            "Identify policy information that does not meet business or compliance requirements.",
            "Fewer policy control gaps and more consistent administration.",
            (
                "Insurance Policy",
                "Policy Status",
                "Policy Coverage",
                "Insurance Premium",
                "Policy Amendment",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.REGULATORY_COMPLIANCE,
                Driver.RISK_MANAGEMENT,
            ),
            strategic_justification=(
                "Policy administration and compliance teams need to identify records that do not meet "
                "agreed policy rules or evidence requirements. Exceptions need a named owner and "
                "review, rather than being silently treated as compliant or automatically changing a "
                "policy."
            ),
        ),
    ),
    "nonlife": (
        UseCaseDefinition(
            "Claims Triage",
            "offensive",
            "Use claim information to support faster and more effective routing and handling of insurance claims.",
            "Route claims to appropriate handlers based on their characteristics.",
            "Faster claim handling and better allocation of specialist capacity.",
            ("Claim", "Claimant", "Claim Event", "Claim Amount", "Claim Status"),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.CUSTOMER_EXPERIENCE,
                Driver.OPERATIONAL_RESILIENCE,
            ),
            strategic_justification=(
                "Claims handlers need enough reliable information to route a new claim to the right "
                "team and identify urgent support needs. This improves the first response during a "
                "difficult customer experience; coverage and settlement decisions remain with "
                "authorised handlers."
            ),
        ),
        UseCaseDefinition(
            "Claims Fraud Detection",
            "defensive",
            "Identify potentially unusual or suspicious claim patterns for further assessment.",
            "Flag unusual claim patterns for appropriate human assessment.",
            "Earlier investigation of potential fraud and reduced improper payouts.",
            ("Claim", "Claimant", "Claim Event", "Claim Amount", "Loss Date"),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.RISK_MANAGEMENT,
                Driver.FINANCIAL_PERFORMANCE,
            ),
            strategic_justification=(
                "Specialist claims teams use unusual patterns to decide which claims need closer "
                "investigation. This supports fair claims handling and loss prevention, but a model "
                "signal or data match must never be treated as proof of fraud."
            ),
        ),
        UseCaseDefinition(
            "Claims Settlement Optimisation",
            "offensive",
            "Improve the efficiency and quality of claims settlement by analysing claim characteristics and settlement outcomes.",
            "Identify opportunities to improve claim settlement decisions and processes.",
            "More efficient settlement and more consistent customer outcomes.",
            ("Claim", "Claim Amount", "Claim Status", "Claim Settlement", "Coverage"),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.CUSTOMER_EXPERIENCE,
                Driver.OPERATIONAL_RESILIENCE,
            ),
            strategic_justification=(
                "Claims managers need to understand handover delays and recurring exceptions so valid "
                "claims can progress with fewer avoidable waits. Faster handling must still respect "
                "policy cover, evidence requirements and the claimant's circumstances."
            ),
        ),
        UseCaseDefinition(
            "Coverage Adequacy Monitoring",
            "defensive",
            "Identify situations where policy coverage, limits and deductibles require attention or review.",
            "Identify coverage boundaries that warrant review.",
            "Better coverage oversight and fewer unresolved coverage concerns.",
            (
                "Non-Life Policy",
                "Coverage",
                "Coverage Limit",
                "Deductible",
                "Insured Object",
            ),
            strategic_importance=Importance.MEDIUM,
            strategic_drivers=(
                Driver.RISK_MANAGEMENT,
                Driver.CUSTOMER_EXPERIENCE,
            ),
            strategic_justification=(
                "Product and servicing teams look for patterns that may indicate gaps between recorded "
                "needs and cover. Findings prompt a reviewed customer conversation; they do not "
                "establish suitability or automatically amend an insurance policy."
            ),
        ),
    ),
    "int": (
        UseCaseDefinition(
            "International Performance Insights",
            "offensive",
            "Provide comparable insights across international businesses to support management decision-making.",
            "Compare business performance across international organisational scopes.",
            "Better informed management decisions across countries and markets.",
            (
                "International Business Unit",
                "Country Organisation",
                "Market",
                "Reporting Unit",
                "International Portfolio",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.FINANCIAL_PERFORMANCE,
                Driver.STRATEGIC_TRANSFORMATION,
            ),
            strategic_justification=(
                "Group and country management need comparable performance information to discuss "
                "priorities and investment across markets. Differences in local definitions, currency "
                "and reporting periods must be explained before figures are compared or combined."
            ),
        ),
        UseCaseDefinition(
            "Cross-Border Customer Insights",
            "offensive",
            "Improve understanding of customer and business activities that span multiple countries or markets.",
            "Understand customer activity that crosses country and market boundaries.",
            "More coherent customer understanding across international businesses.",
            (
                "Local Customer",
                "Country",
                "Market",
                "Cross-Border Activity",
                "International Portfolio",
            ),
        ),
        UseCaseDefinition(
            "Country Regulatory Reporting",
            "defensive",
            "Support consistent preparation and governance of information required for country-specific regulatory reporting.",
            "Prepare controlled reporting information for local regulatory obligations.",
            "More consistent regulatory reporting and clearer reporting accountability.",
            (
                "Country",
                "Country Reporting",
                "Local Regulation",
                "Reporting Unit",
                "Legal Entity",
            ),
            strategic_importance=Importance.CRITICAL,
            strategic_drivers=(
                Driver.REGULATORY_COMPLIANCE,
                Driver.RISK_MANAGEMENT,
            ),
            strategic_justification=(
                "Country reporting teams need complete, traceable information to prepare submissions "
                "within local reporting deadlines. Missing evidence or inconsistent definitions can "
                "lead to incorrect submissions, late corrections and serious regulatory consequences."
            ),
        ),
        UseCaseDefinition(
            "International Data Governance Monitoring",
            "defensive",
            "Provide visibility into locally governed data and organisational responsibilities across international businesses.",
            "Identify local data scopes and the organisational responsibilities governing them.",
            "Clearer accountability and better coordinated international data governance.",
            (
                "Local Data Domain",
                "International Business Unit",
                "Country Organisation",
                "Local Organisation",
                "Local Policy",
            ),
            strategic_importance=Importance.HIGH,
            strategic_drivers=(
                Driver.REGULATORY_COMPLIANCE,
                Driver.STRATEGIC_TRANSFORMATION,
            ),
            strategic_justification=(
                "Country and group data governance teams need visibility of ownership gaps, unresolved "
                "definitions and overdue governance actions. This supports a consistent approach across "
                "markets while retaining local accountability and applicable country requirements."
            ),
        ),
    ),
}

USE_CASES.update(_country_cases())
