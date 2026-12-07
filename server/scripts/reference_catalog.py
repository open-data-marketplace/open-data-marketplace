"""Deterministic insurance business vocabulary; names are scoped natural seed identifiers."""

from dataclasses import dataclass


@dataclass(frozen=True)
class GlossaryDefinition:
    name: str
    description: str
    terms: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class CountryDefinition:
    """Keep fictional country portfolios and their stable governance keys together."""

    key: str
    slug: str
    name: str
    emphasis: str
    people: tuple[tuple[str, str], ...]
    templates: tuple[tuple[str, str], ...]
    anchors: tuple[str, ...]
    product_names: tuple[str, ...]
    use_case_names: tuple[str, ...]
    extra_tables: tuple[str, ...]
    language: str
    local_definition: str


CATALOG: dict[str, tuple[GlossaryDefinition, ...]] = {
    "customer": (
        GlossaryDefinition(
            "Customer & Party",
            "Parties, customer identities and the characteristics of customer relationships.",
            (
                (
                    "Party",
                    "An individual or organisation that has, may have or has had a relationship with the insurer.",
                ),
                (
                    "Customer",
                    "A party that holds or receives an insurance product or related service.",
                ),
                ("Prospect", "A party identified as a potential future customer."),
                ("Person", "An individual human being represented as a party."),
                (
                    "Organisation",
                    "A legal or organisational entity represented as a party.",
                ),
                (
                    "Customer Identifier",
                    "An identifier used to distinguish a customer from other parties.",
                ),
                (
                    "Customer Segment",
                    "A defined grouping of customers with shared characteristics or servicing needs.",
                ),
                (
                    "Customer Status",
                    "The current business state of a customer relationship.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Customer Interaction",
            "Customer contacts, communication choices and servicing experiences.",
            (
                (
                    "Customer Interaction",
                    "An exchange or contact between a customer and the insurer through any channel.",
                ),
                (
                    "Customer Contact",
                    "A recorded instance in which the insurer communicates with or is contacted by a customer.",
                ),
                (
                    "Communication Preference",
                    "A customer's preference for the channel or method through which communications are received.",
                ),
                (
                    "Customer Consent",
                    "A recorded indication that a customer has agreed to a specified use or activity.",
                ),
                (
                    "Customer Complaint",
                    "An expression of dissatisfaction by or on behalf of a customer.",
                ),
                (
                    "Customer Request",
                    "A request from a customer for information, service or an action.",
                ),
                (
                    "Customer Journey",
                    "The sequence of interactions and experiences through which a customer achieves an objective.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Distribution & Relationships",
            "Customer relationships and the intermediaries and channels used to distribute products.",
            (
                (
                    "Customer Relationship",
                    "The business relationship maintained between the insurer and a customer.",
                ),
                (
                    "Intermediary",
                    "A party that acts between the insurer and a customer in the distribution or servicing of products.",
                ),
                (
                    "Broker",
                    "An intermediary that advises customers or arranges products on their behalf.",
                ),
                (
                    "Tied Agent",
                    "An intermediary authorised to distribute products on behalf of a specific provider.",
                ),
                (
                    "Distribution Channel",
                    "A route through which insurance products or related services are offered to customers.",
                ),
            ),
        ),
    ),
    "finance": (
        GlossaryDefinition(
            "Financial Accounting",
            "Accounts, accounting records and the periods in which financial events are recorded.",
            (
                (
                    "Ledger Account",
                    "An accounting record used to classify and record financial transactions.",
                ),
                (
                    "General Ledger",
                    "The principal accounting record containing the organisation's ledger accounts.",
                ),
                (
                    "Journal Entry",
                    "A recorded accounting transaction containing one or more debit and credit entries.",
                ),
                (
                    "Accounting Period",
                    "A defined period for which financial transactions and results are recorded and reported.",
                ),
                (
                    "Chart of Accounts",
                    "The structured list of accounts used to classify financial transactions.",
                ),
                (
                    "Financial Transaction",
                    "A business event that has a measurable financial effect.",
                ),
                (
                    "Account Balance",
                    "The monetary amount recorded for an account at a particular point in time.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Financial Position",
            "Economic resources, obligations and capital used to describe financial position.",
            (
                (
                    "Asset",
                    "A present economic resource controlled by the organisation as a result of past events.",
                ),
                (
                    "Liability",
                    "A present obligation arising from past events that is expected to require an outflow of resources.",
                ),
                (
                    "Equity",
                    "The residual interest in assets after deducting liabilities.",
                ),
                (
                    "Reserve",
                    "An amount recognised or retained for a defined financial purpose or obligation.",
                ),
                (
                    "Investment",
                    "An asset held to generate income, capital appreciation or another economic benefit.",
                ),
                (
                    "Financial Position",
                    "The state of an organisation's assets, liabilities and equity at a specified date.",
                ),
                (
                    "Solvency Ratio",
                    "A measure comparing eligible capital with the capital required to cover risks.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Management Reporting",
            "Financial plans, performance measures and management reporting scopes.",
            (
                ("Revenue", "Income generated from ordinary business activities."),
                (
                    "Expense",
                    "A consumption of economic benefits recognised during a reporting period.",
                ),
                (
                    "Cost Centre",
                    "An organisational unit to which costs are assigned for management purposes.",
                ),
                ("Budget", "An approved financial plan for a defined period."),
                (
                    "Forecast",
                    "An estimate of expected future financial performance or position.",
                ),
                (
                    "Financial Result",
                    "The outcome of financial activities for a specified reporting scope and period.",
                ),
            ),
        ),
    ),
    "hr": (
        GlossaryDefinition(
            "Workforce",
            "Workers, employment arrangements and the administration of work.",
            (
                (
                    "Worker",
                    "A person who performs work for or on behalf of the insurer.",
                ),
                (
                    "Employee",
                    "A worker who has an employment relationship with the insurer.",
                ),
                (
                    "Employment Contract",
                    "An agreement defining the conditions under which an employee works for the insurer.",
                ),
                (
                    "Position",
                    "A defined place in the organisation to which a worker may be assigned.",
                ),
                (
                    "Job",
                    "A standard grouping of work with a defined purpose and responsibilities.",
                ),
                (
                    "Work Assignment",
                    "The assignment of a worker to a position, organisational unit or activity.",
                ),
                (
                    "Work Location",
                    "The organisationally recognised location from which work is performed.",
                ),
                (
                    "Absence",
                    "A period during which a worker is not available for their scheduled work.",
                ),
                (
                    "Reward",
                    "Financial or non-financial compensation provided in return for work.",
                ),
                (
                    "Working Hours",
                    "The agreed or recorded time during which a worker performs work.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Talent & Organisation",
            "Organisational responsibilities, talent development and joining the workforce.",
            (
                (
                    "Organisational Unit",
                    "A recognised component of the organisation with defined responsibilities.",
                ),
                (
                    "Manager",
                    "A worker accountable for directing or supporting the work of other workers.",
                ),
                ("Team", "A group of workers collaborating toward shared objectives."),
                (
                    "Skill",
                    "An ability that enables a person to perform a task or activity.",
                ),
                (
                    "Competency",
                    "A demonstrable combination of knowledge, skills and behaviours.",
                ),
                (
                    "Performance Objective",
                    "An expected outcome against which worker performance may be assessed.",
                ),
                (
                    "Learning Activity",
                    "An activity intended to develop knowledge, skills or competencies.",
                ),
                (
                    "Vacancy",
                    "An approved position for which a suitable worker is being sought.",
                ),
                (
                    "Candidate",
                    "A person being considered for a vacancy or work opportunity.",
                ),
                (
                    "Onboarding",
                    "The process through which a worker joins and becomes operational within the insurance group.",
                ),
            ),
        ),
    ),
    "it": (
        GlossaryDefinition(
            "Applications & Services",
            "Applications, their capabilities and the services delivered to business consumers.",
            (
                (
                    "Application",
                    "A software solution used to support business or operational capabilities.",
                ),
                (
                    "Application Component",
                    "A modular software component that forms part of an application.",
                ),
                (
                    "Application Function",
                    "A capability or behaviour delivered by an application.",
                ),
                (
                    "IT Service",
                    "A service provided through a combination of technology, people and processes.",
                ),
                (
                    "Service Offering",
                    "A defined way in which an IT service is made available to consumers.",
                ),
                (
                    "Business Capability",
                    "An ability required by the organisation to achieve a business outcome.",
                ),
                (
                    "Application Owner",
                    "The role accountable for the lifecycle and appropriate operation of an application.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Infrastructure & Cloud",
            "Computing resources, platforms and connectivity supporting IT services.",
            (
                (
                    "Infrastructure Component",
                    "A physical or virtual technology component supporting applications or services.",
                ),
                (
                    "Server",
                    "A computing resource that provides processing or services to other systems.",
                ),
                (
                    "Cloud Service",
                    "A computing capability delivered through a cloud platform.",
                ),
                (
                    "Cloud Subscription",
                    "An administrative and billing boundary for consuming cloud resources.",
                ),
                (
                    "Technology Platform",
                    "A shared technology foundation on which applications or services operate.",
                ),
                ("Database", "An organised collection of data managed electronically."),
                (
                    "Network",
                    "A set of connected technology components that exchange data.",
                ),
            ),
        ),
        GlossaryDefinition(
            "IT Operations",
            "Operational events, service changes and the management of IT availability.",
            (
                (
                    "IT Incident",
                    "An unplanned interruption or reduction in the quality of an IT service.",
                ),
                (
                    "IT Problem",
                    "A cause or potential cause of one or more IT incidents.",
                ),
                (
                    "IT Change",
                    "A planned modification to an IT service or technology component.",
                ),
                (
                    "Service Request",
                    "A request from a user for information, access or a standard service action.",
                ),
                (
                    "Configuration Item",
                    "A component that must be managed to deliver an IT service.",
                ),
                (
                    "Service Availability",
                    "The extent to which an IT service is operational and accessible when required.",
                ),
            ),
        ),
    ),
    "re": (
        GlossaryDefinition(
            "Reinsurance Contracts",
            "Risk transfer agreements, participating parties and the scope of reinsurance.",
            (
                (
                    "Reinsurance",
                    "The transfer of insurance risk from an insurer to another risk-bearing party.",
                ),
                (
                    "Reinsurance Contract",
                    "An agreement defining the transfer and acceptance of insurance risk.",
                ),
                (
                    "Reinsurance Treaty",
                    "A reinsurance agreement covering a defined portfolio or category of risks.",
                ),
                (
                    "Facultative Reinsurance",
                    "Reinsurance arranged for an individually assessed risk.",
                ),
                ("Ceding Company", "An insurer that transfers risk to a reinsurer."),
                (
                    "Reinsurer",
                    "A party that accepts insurance risk transferred by another insurer.",
                ),
                ("Cession", "The portion of a risk transferred to a reinsurer."),
                ("Retention", "The portion of a risk retained by the ceding company."),
                (
                    "Reinsurance Coverage",
                    "The scope of risk and loss covered by a reinsurance arrangement.",
                ),
                (
                    "Reinsurance Premium",
                    "The amount paid to a reinsurer in return for accepting risk.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Reinsurance Risk & Finance",
            "Reinsurance exposures, recoveries and financial outcomes.",
            (
                (
                    "Reinsurance Claim",
                    "An amount recoverable or requested under a reinsurance arrangement.",
                ),
                (
                    "Reinsurance Recovery",
                    "An amount received or receivable from a reinsurer for a covered loss.",
                ),
                (
                    "Reinsurance Exposure",
                    "The potential loss associated with risk transferred through reinsurance.",
                ),
                (
                    "Reinsurance Portfolio",
                    "A grouping of reinsurance contracts or covered risks.",
                ),
                (
                    "Counterparty",
                    "A party with which the insurer has a contractual financial or risk-transfer relationship.",
                ),
                (
                    "Counterparty Exposure",
                    "The potential loss resulting from a counterparty failing to meet its obligations.",
                ),
                (
                    "Hedging Arrangement",
                    "An arrangement intended to reduce exposure to a specified financial or insurance risk.",
                ),
                (
                    "Loss Event",
                    "An event that causes or may cause a covered financial loss.",
                ),
                (
                    "Reinsurance Reserve",
                    "An amount recognised for obligations relating to reinsurance activities.",
                ),
                (
                    "Reinsurance Result",
                    "The financial outcome arising from reinsurance activities over a defined period.",
                ),
            ),
        ),
    ),
    "risk": (
        GlossaryDefinition(
            "Risk Management",
            "Risk classification, accountability and the boundaries of risk taking.",
            (
                ("Risk", "The effect of uncertainty on objectives."),
                (
                    "Risk Event",
                    "An event that may lead to an adverse or beneficial impact on objectives.",
                ),
                (
                    "Risk Category",
                    "A defined grouping used to classify risks with similar characteristics.",
                ),
                (
                    "Risk Appetite",
                    "The amount and type of risk the insurer is willing to accept in pursuit of its objectives.",
                ),
                (
                    "Risk Tolerance",
                    "An acceptable variation around a risk objective or limit.",
                ),
                ("Risk Owner", "The role accountable for managing a specified risk."),
                (
                    "Risk Control",
                    "A measure designed to prevent, detect or reduce a risk.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Operational Risk & Compliance",
            "Operational and compliance risks, control effectiveness and remediation.",
            (
                (
                    "Operational Risk",
                    "The risk of loss resulting from inadequate or failed processes, people, systems or external events.",
                ),
                (
                    "Compliance Risk",
                    "The risk of legal, regulatory or reputational consequences arising from non-compliance.",
                ),
                (
                    "Fraud Risk",
                    "The risk of intentional deception resulting in loss or improper benefit.",
                ),
                (
                    "Control Objective",
                    "The intended risk-reducing outcome of one or more controls.",
                ),
                (
                    "Control Assessment",
                    "An evaluation of the design or operating effectiveness of a control.",
                ),
                (
                    "Risk Incident",
                    "An event in which a risk has materialised or nearly materialised.",
                ),
                (
                    "Remediation Action",
                    "An action intended to address a risk, control deficiency or incident.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Risk Measurement",
            "Measures, limits and assessments used to understand and monitor exposure.",
            (
                (
                    "Risk Exposure",
                    "The extent to which the insurer is subject to a specified risk.",
                ),
                (
                    "Risk Measure",
                    "A quantitative or qualitative representation of risk.",
                ),
                (
                    "Risk Indicator",
                    "A measure used to monitor changes in risk exposure or control effectiveness.",
                ),
                (
                    "Risk Limit",
                    "A defined boundary for an acceptable level of risk exposure.",
                ),
                (
                    "Risk Assessment",
                    "The systematic identification, analysis and evaluation of risk.",
                ),
                (
                    "Residual Risk",
                    "The risk remaining after controls and mitigating actions have been considered.",
                ),
            ),
        ),
    ),
    "bank": (
        GlossaryDefinition(
            "Mortgages & Lending",
            "Lending agreements, borrower obligations and credit security.",
            (
                (
                    "Loan",
                    "An amount provided to a borrower under an agreement to repay it.",
                ),
                ("Borrower", "A party that receives and is obligated to repay a loan."),
                ("Mortgage Loan", "A loan secured by a mortgage on real property."),
                (
                    "Mortgage Contract",
                    "An agreement defining the conditions of a mortgage loan.",
                ),
                (
                    "Collateral",
                    "An asset pledged to secure repayment of an obligation.",
                ),
                (
                    "Principal Amount",
                    "The amount borrowed or remaining to be repaid, excluding interest and charges.",
                ),
                (
                    "Interest Rate",
                    "The rate used to calculate interest on a financial amount.",
                ),
                (
                    "Repayment",
                    "A payment that reduces an outstanding financial obligation.",
                ),
                (
                    "Credit Assessment",
                    "An evaluation of a party's capacity and willingness to meet credit obligations.",
                ),
                (
                    "Loan-to-Value Ratio",
                    "The ratio between a loan amount and the value of the associated collateral.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Savings & Banking",
            "Bank accounts, account activity and banking products.",
            (
                ("Bank Account", "An account maintained by a bank for a customer."),
                (
                    "Savings Account",
                    "A bank account intended primarily for holding savings.",
                ),
                (
                    "Account Holder",
                    "A party that legally holds or controls a bank account.",
                ),
                (
                    "Banking Transaction",
                    "A movement or recording of value through a banking product or service.",
                ),
                ("Deposit", "An amount placed into a bank account."),
                ("Withdrawal", "An amount removed from a bank account."),
                (
                    "Account Balance",
                    "The monetary amount recorded for a bank account at a specified time.",
                ),
                (
                    "Payment",
                    "A transfer of monetary value from one party or account to another.",
                ),
                (
                    "Payment Instruction",
                    "A direction to execute a payment under specified conditions.",
                ),
                (
                    "Banking Product",
                    "A product offered to meet a customer's banking or financing need.",
                ),
            ),
        ),
    ),
    "life": (
        GlossaryDefinition(
            "Life Insurance",
            "Life insurance products, covered parties and promised benefits.",
            (
                (
                    "Life Insurance Product",
                    "An insurance product providing benefits relating to the life or death of an insured person.",
                ),
                (
                    "Life Insurance Policy",
                    "A contract documenting life insurance coverage.",
                ),
                (
                    "Policyholder",
                    "The party that holds the rights and obligations under an insurance policy.",
                ),
                (
                    "Insured Person",
                    "The person whose life or circumstances are covered by an insurance policy.",
                ),
                (
                    "Beneficiary",
                    "A party entitled to receive a benefit under an insurance or pension arrangement.",
                ),
                (
                    "Life Insurance Benefit",
                    "An amount or service payable under a life insurance policy.",
                ),
                (
                    "Sum Assured",
                    "The defined amount payable when a covered event occurs.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Pensions",
            "Pension arrangements, participation and retirement rights.",
            (
                (
                    "Pension Product",
                    "A product intended to provide income or benefits relating to retirement.",
                ),
                (
                    "Pension Scheme",
                    "An arrangement defining pension rights, contributions and benefits.",
                ),
                (
                    "Pension Participant",
                    "A person who accrues or holds rights in a pension scheme.",
                ),
                ("Pension Contribution", "An amount paid into a pension arrangement."),
                (
                    "Pension Entitlement",
                    "A right to current or future benefits under a pension arrangement.",
                ),
                (
                    "Pension Benefit",
                    "An amount or service payable from a pension arrangement.",
                ),
                (
                    "Retirement Date",
                    "The date on which retirement or payment of retirement benefits is expected to begin.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Policy Administration",
            "Insurance contract coverage, premiums and lifecycle events.",
            (
                (
                    "Insurance Policy",
                    "A contract defining insurance coverage, rights and obligations.",
                ),
                (
                    "Insurance Premium",
                    "The amount payable in return for insurance coverage.",
                ),
                (
                    "Policy Coverage",
                    "The risks, persons, events or benefits included in an insurance policy.",
                ),
                (
                    "Policy Status",
                    "The current lifecycle state of an insurance policy.",
                ),
                (
                    "Policy Amendment",
                    "An approved change to an existing insurance policy.",
                ),
                (
                    "Policy Termination",
                    "The ending of an insurance policy and its coverage.",
                ),
            ),
        ),
    ),
    "nonlife": (
        GlossaryDefinition(
            "Non-Life Products",
            "Non-life insurance products, covered objects and policy parties.",
            (
                (
                    "Non-Life Insurance Product",
                    "An insurance product covering risks other than those primarily relating to life or retirement.",
                ),
                (
                    "Non-Life Policy",
                    "A contract documenting non-life insurance coverage.",
                ),
                (
                    "Property Insurance",
                    "Insurance providing coverage for loss of or damage to property.",
                ),
                (
                    "Motor Insurance",
                    "Insurance providing coverage relating to motor vehicles and their use.",
                ),
                (
                    "Liability Insurance",
                    "Insurance providing coverage for specified legal liabilities.",
                ),
                (
                    "Travel Insurance",
                    "Insurance providing coverage for specified risks associated with travel.",
                ),
                (
                    "Accident Insurance",
                    "Insurance providing benefits following a covered accident.",
                ),
                (
                    "Insured Object",
                    "A physical or non-physical object to which insurance coverage applies.",
                ),
                (
                    "Policyholder",
                    "The party that holds the rights and obligations under a non-life policy.",
                ),
                (
                    "Insurance Premium",
                    "The amount payable in return for non-life insurance coverage.",
                ),
            ),
        ),
        GlossaryDefinition(
            "Claims & Coverage",
            "Coverage boundaries and the events and outcomes of insurance claims.",
            (
                ("Coverage", "The protection provided under an insurance contract."),
                (
                    "Coverage Limit",
                    "The maximum amount or extent of coverage available for a specified risk.",
                ),
                (
                    "Deductible",
                    "The portion of a covered loss borne by the policyholder.",
                ),
                (
                    "Claim",
                    "A request for payment or service under an insurance policy.",
                ),
                (
                    "Claimant",
                    "A party submitting or entitled to submit an insurance claim.",
                ),
                (
                    "Claim Event",
                    "An event that gives rise or may give rise to an insurance claim.",
                ),
                (
                    "Claim Amount",
                    "The monetary amount requested, assessed or paid for an insurance claim.",
                ),
                ("Claim Status", "The current lifecycle state of an insurance claim."),
                (
                    "Claim Settlement",
                    "The resolution of an insurance claim through payment, service, rejection or another outcome.",
                ),
                (
                    "Loss Date",
                    "The date on which the event causing an insured loss occurred.",
                ),
            ),
        ),
    ),
    "int": (
        GlossaryDefinition(
            "International Organisation",
            "Country, legal and organisational scopes used by international businesses.",
            (
                (
                    "International Business Unit",
                    "A business unit of the insurance group operating within a country or international market.",
                ),
                (
                    "Country Organisation",
                    "The organisational representation of the insurance group's activities within a country.",
                ),
                (
                    "Legal Entity",
                    "An organisation recognised by law as having legal rights and obligations.",
                ),
                (
                    "Operating Entity",
                    "A legal or organisational entity through which business activities are performed.",
                ),
                ("Country", "A recognised geographical and jurisdictional territory."),
                (
                    "Market",
                    "A geographical or commercial environment in which products or services are offered.",
                ),
                (
                    "Local Organisation",
                    "An organisational structure operating within a specific country or market.",
                ),
                (
                    "Group Organisation",
                    "An organisational structure operating across or on behalf of the insurance group.",
                ),
                (
                    "Reporting Unit",
                    "An organisational scope for which information is collected and reported.",
                ),
                (
                    "Local Data Domain",
                    "A governed data scope maintained within a country or international business unit.",
                ),
            ),
        ),
        GlossaryDefinition(
            "International Business Operations",
            "Local business concepts and the activities connecting international markets.",
            (
                (
                    "Local Product",
                    "A product offered within a specific country or market.",
                ),
                (
                    "Local Customer",
                    "A customer served by a country organisation or international business unit.",
                ),
                (
                    "Local Policy",
                    "A business policy applicable within a specific country or organisation.",
                ),
                (
                    "Local Regulation",
                    "A legal or regulatory requirement applicable within a particular jurisdiction.",
                ),
                (
                    "Local Currency",
                    "The currency primarily used for business activities within a country.",
                ),
                (
                    "Exchange Rate",
                    "The rate used to convert monetary value between currencies.",
                ),
                (
                    "Cross-Border Activity",
                    "A business activity involving more than one country or jurisdiction.",
                ),
                (
                    "Country Reporting",
                    "Reporting prepared for a specific country, regulator or local management scope.",
                ),
                (
                    "International Portfolio",
                    "A grouping of products, contracts, customers or risks across international businesses.",
                ),
                (
                    "Local Business Process",
                    "A business process performed within a particular country organisation.",
                ),
            ),
        ),
    ),
}

# Canonical Starter Kit directions: subtype -> supertype, part -> whole.
HIERARCHIES: dict[str, tuple[tuple[str, str, str], ...]] = {
    "customer": (
        ("Customer", "is_a", "Party"),
        ("Prospect", "is_a", "Party"),
        ("Person", "is_a", "Party"),
        ("Organisation", "is_a", "Party"),
        ("Customer Contact", "is_a", "Customer Interaction"),
        ("Broker", "is_a", "Intermediary"),
        ("Tied Agent", "is_a", "Intermediary"),
        ("Customer Interaction", "part_of", "Customer Journey"),
    ),
    "finance": (
        ("Ledger Account", "part_of", "General Ledger"),
        ("Journal Entry", "part_of", "General Ledger"),
        ("Ledger Account", "part_of", "Chart of Accounts"),
        ("Asset", "part_of", "Financial Position"),
        ("Liability", "part_of", "Financial Position"),
        ("Equity", "part_of", "Financial Position"),
        ("Investment", "is_a", "Asset"),
    ),
    "hr": (
        ("Employee", "is_a", "Worker"),
        ("Manager", "is_a", "Worker"),
        ("Team", "part_of", "Organisational Unit"),
        ("Position", "part_of", "Organisational Unit"),
        ("Skill", "part_of", "Competency"),
    ),
    "it": (
        ("Application Component", "part_of", "Application"),
        ("Application Function", "part_of", "Application"),
        ("Server", "is_a", "Infrastructure Component"),
        ("Network", "is_a", "Infrastructure Component"),
        ("Cloud Service", "is_a", "IT Service"),
        ("Infrastructure Component", "is_a", "Configuration Item"),
    ),
    "re": (
        ("Reinsurance Treaty", "is_a", "Reinsurance Contract"),
        ("Facultative Reinsurance", "is_a", "Reinsurance"),
        ("Reinsurance Contract", "part_of", "Reinsurance Portfolio"),
        ("Ceding Company", "is_a", "Counterparty"),
        ("Reinsurer", "is_a", "Counterparty"),
    ),
    "risk": (
        ("Operational Risk", "is_a", "Risk"),
        ("Compliance Risk", "is_a", "Risk"),
        ("Fraud Risk", "is_a", "Operational Risk"),
        ("Risk Indicator", "is_a", "Risk Measure"),
        ("Residual Risk", "is_a", "Risk"),
    ),
    "bank": (
        ("Mortgage Loan", "is_a", "Loan"),
        ("Savings Account", "is_a", "Bank Account"),
        ("Deposit", "is_a", "Banking Transaction"),
        ("Withdrawal", "is_a", "Banking Transaction"),
        ("Payment", "is_a", "Banking Transaction"),
        ("Repayment", "is_a", "Payment"),
    ),
    "life": (
        ("Life Insurance Policy", "is_a", "Insurance Policy"),
        ("Policy Coverage", "part_of", "Insurance Policy"),
        ("Pension Contribution", "part_of", "Pension Scheme"),
        ("Pension Entitlement", "part_of", "Pension Scheme"),
        ("Life Insurance Benefit", "part_of", "Life Insurance Policy"),
    ),
    "nonlife": (
        ("Property Insurance", "is_a", "Non-Life Insurance Product"),
        ("Motor Insurance", "is_a", "Non-Life Insurance Product"),
        ("Liability Insurance", "is_a", "Non-Life Insurance Product"),
        ("Travel Insurance", "is_a", "Non-Life Insurance Product"),
        ("Accident Insurance", "is_a", "Non-Life Insurance Product"),
        ("Coverage Limit", "part_of", "Coverage"),
    ),
    "int": (
        ("Country Organisation", "part_of", "Group Organisation"),
        ("International Business Unit", "part_of", "Group Organisation"),
        ("Local Organisation", "part_of", "Country Organisation"),
        ("Operating Entity", "part_of", "Country Organisation"),
        ("Local Data Domain", "part_of", "Local Organisation"),
    ),
}

ASSOCIATIONS: dict[str, tuple[tuple[str, str], ...]] = {
    "customer": (
        ("Customer", "Customer Relationship"),
        ("Customer", "Customer Interaction"),
        ("Customer", "Customer Identifier"),
        ("Customer", "Customer Segment"),
        ("Customer", "Customer Status"),
        ("Customer Consent", "Communication Preference"),
        ("Customer Complaint", "Customer Contact"),
        ("Customer Request", "Customer Interaction"),
        ("Broker", "Distribution Channel"),
        ("Tied Agent", "Distribution Channel"),
        ("Customer Journey", "Distribution Channel"),
    ),
    "finance": (
        ("Journal Entry", "Accounting Period"),
        ("Journal Entry", "Financial Transaction"),
        ("Ledger Account", "Account Balance"),
        ("Budget", "Cost Centre"),
        ("Forecast", "Budget"),
        ("Financial Result", "Accounting Period"),
        ("Solvency Ratio", "Reserve"),
        ("Revenue", "Financial Result"),
        ("Expense", "Financial Result"),
        ("Financial Position", "Financial Result"),
        ("Investment", "Revenue"),
    ),
    "hr": (
        ("Employee", "Employment Contract"),
        ("Employee", "Work Assignment"),
        ("Work Assignment", "Position"),
        ("Position", "Job"),
        ("Employee", "Manager"),
        ("Employee", "Team"),
        ("Employee", "Absence"),
        ("Vacancy", "Candidate"),
        ("Candidate", "Onboarding"),
        ("Skill", "Learning Activity"),
        ("Employee", "Work Location"),
        ("Employee", "Working Hours"),
        ("Employee", "Reward"),
        ("Performance Objective", "Competency"),
    ),
    "it": (
        ("Application", "Application Owner"),
        ("Application", "IT Service"),
        ("Application Function", "Business Capability"),
        ("IT Service", "Service Availability"),
        ("Application", "Database"),
        ("Cloud Service", "Technology Platform"),
        ("Cloud Service", "Cloud Subscription"),
        ("IT Incident", "IT Problem"),
        ("IT Incident", "Configuration Item"),
        ("IT Change", "Configuration Item"),
        ("Service Request", "IT Service"),
        ("Service Offering", "IT Service"),
    ),
    "re": (
        ("Ceding Company", "Reinsurer"),
        ("Reinsurance Contract", "Ceding Company"),
        ("Reinsurance Contract", "Reinsurer"),
        ("Reinsurance Contract", "Reinsurance Premium"),
        ("Reinsurance Claim", "Reinsurance Recovery"),
        ("Reinsurance Exposure", "Counterparty Exposure"),
        ("Reinsurance Portfolio", "Reinsurance Result"),
        ("Reinsurance Reserve", "Reinsurance Claim"),
        ("Hedging Arrangement", "Reinsurance Exposure"),
        ("Reinsurance Claim", "Loss Event"),
        ("Cession", "Reinsurance Coverage"),
        ("Retention", "Reinsurance Coverage"),
        ("Reinsurance Coverage", "Reinsurance Exposure"),
    ),
    "risk": (
        ("Risk", "Risk Owner"),
        ("Risk", "Risk Control"),
        ("Risk", "Risk Appetite"),
        ("Risk Appetite", "Risk Tolerance"),
        ("Risk Exposure", "Risk Measure"),
        ("Risk Indicator", "Risk Limit"),
        ("Risk Incident", "Operational Risk"),
        ("Risk Incident", "Remediation Action"),
        ("Control Assessment", "Risk Control"),
        ("Residual Risk", "Risk Control"),
        ("Risk Event", "Risk Category"),
        ("Control Objective", "Risk Control"),
        ("Risk Assessment", "Risk Exposure"),
    ),
    "bank": (
        ("Loan", "Borrower"),
        ("Mortgage Loan", "Collateral"),
        ("Mortgage Loan", "Loan-to-Value Ratio"),
        ("Mortgage Contract", "Interest Rate"),
        ("Mortgage Contract", "Repayment"),
        ("Borrower", "Credit Assessment"),
        ("Bank Account", "Account Holder"),
        ("Bank Account", "Account Balance"),
        ("Payment", "Payment Instruction"),
        ("Savings Account", "Deposit"),
        ("Loan", "Principal Amount"),
        ("Banking Product", "Loan"),
        ("Banking Product", "Bank Account"),
    ),
    "life": (
        ("Life Insurance Policy", "Policyholder"),
        ("Life Insurance Policy", "Insured Person"),
        ("Life Insurance Policy", "Beneficiary"),
        ("Life Insurance Policy", "Insurance Premium"),
        ("Life Insurance Benefit", "Sum Assured"),
        ("Pension Scheme", "Pension Contribution"),
        ("Pension Participant", "Pension Entitlement"),
        ("Pension Benefit", "Retirement Date"),
        ("Insurance Policy", "Insurance Premium"),
        ("Policy Status", "Policy Amendment"),
        ("Policy Termination", "Policy Status"),
        ("Life Insurance Product", "Life Insurance Policy"),
        ("Pension Product", "Pension Scheme"),
        ("Pension Entitlement", "Pension Benefit"),
    ),
    "nonlife": (
        ("Non-Life Policy", "Policyholder"),
        ("Non-Life Policy", "Coverage"),
        ("Non-Life Policy", "Insured Object"),
        ("Non-Life Policy", "Insurance Premium"),
        ("Claim", "Claimant"),
        ("Claim", "Claim Event"),
        ("Claim Event", "Loss Date"),
        ("Claim Settlement", "Claim Amount"),
        ("Coverage", "Deductible"),
        ("Coverage", "Coverage Limit"),
        ("Claim", "Claim Status"),
        ("Claim", "Claim Settlement"),
        ("Claim", "Non-Life Policy"),
    ),
    "int": (
        ("International Business Unit", "Country"),
        ("Country Organisation", "Country"),
        ("Country", "Local Currency"),
        ("Local Product", "Market"),
        ("Local Customer", "Country Organisation"),
        ("Local Policy", "Local Organisation"),
        ("Local Regulation", "Country"),
        ("Exchange Rate", "Local Currency"),
        ("Cross-Border Activity", "Country"),
        ("Country Reporting", "Reporting Unit"),
        ("Local Business Process", "Country Organisation"),
        ("International Portfolio", "Local Product"),
        ("International Portfolio", "Local Customer"),
        ("Legal Entity", "Operating Entity"),
    ),
}

# These are fictional portfolios and personas, not descriptions of local operations or law.
COUNTRIES = (
    CountryDefinition(
        "be",
        "belgium",
        "Belgium",
        "customer consent and intermediary servicing",
        (
            ("Sophie", "Peeters"),
            ("Thomas", "Janssens"),
            ("Elise", "Maes"),
            ("Lucas", "Willems"),
            ("Anke", "Vermeulen"),
            ("Bram", "De Smet"),
        ),
        tuple(
            ("customer", key)
            for key in (
                "profile",
                "relationship",
                "consent",
                "preference",
                "interaction",
                "household",
            )
        ),
        (
            "Customer",
            "Customer Relationship",
            "Customer Consent",
            "Communication Preference",
            "Customer Interaction",
            "Party",
        ),
        (
            "Customer Consent & Preferences",
            "Intermediary Service Performance",
            "Customer Relationship Profile",
        ),
        (
            "Consent Completeness Monitoring",
            "Intermediary Servicing Analysis",
            "Customer Relationship Review",
            "Service Preference Improvement",
        ),
        (
            "intermediary",
            "service_interaction",
            "customer_contact",
            "servicing_assignment",
        ),
        "NL",
        "Vastgelegd kenmerk van de klant en de dienstverlening.",
    ),
    CountryDefinition(
        "cz",
        "czechia",
        "Czechia",
        "policy servicing and premium collection",
        (
            ("Tereza", "Nováková"),
            ("Jakub", "Svoboda"),
            ("Lucie", "Dvořáková"),
            ("Tomáš", "Černý"),
            ("Petra", "Procházková"),
            ("Martin", "Kučera"),
        ),
        (
            ("life", "policy"),
            ("life", "coverage"),
            ("life", "premium"),
            ("life", "participant"),
            ("customer", "interaction"),
            ("customer", "profile"),
        ),
        (
            "Life Insurance Policy",
            "Policy Coverage",
            "Insurance Premium",
            "Insured Person",
            "Customer Interaction",
            "Customer",
        ),
        (
            "Policy Servicing Overview",
            "Premium Collection Performance",
            "Policyholder Service Events",
        ),
        (
            "Premium Collection Monitoring",
            "Policy Service Turnaround",
            "Policyholder Contact Planning",
            "Servicing Exception Review",
        ),
        (
            "premium_transaction",
            "payment_receipt",
            "service_request",
            "collection_exception",
        ),
        "CS",
        "Evidovaný údaj pro obsluhu pojistné smlouvy a platby pojistného.",
    ),
    CountryDefinition(
        "gr",
        "greece",
        "Greece",
        "policy coverage and reporting submissions",
        (
            ("Eleni", "Papadopoulou"),
            ("Nikos", "Georgiou"),
            ("Maria", "Nikolaou"),
            ("Dimitris", "Konstantinou"),
            ("Sofia", "Antoniou"),
            ("Andreas", "Ioannidis"),
        ),
        (
            ("life", "policy"),
            ("life", "coverage"),
            ("life", "premium"),
            ("finance", "period"),
            ("customer", "profile"),
            ("customer", "interaction"),
        ),
        (
            "Life Insurance Policy",
            "Policy Coverage",
            "Insurance Premium",
            "Accounting Period",
            "Customer",
            "Customer Interaction",
        ),
        (
            "Policy Coverage Portfolio",
            "Reporting Submission Dataset",
            "Coverage and Premium Overview",
        ),
        (
            "Reporting Submission Readiness",
            "Coverage Portfolio Analysis",
            "Premium Reporting Review",
            "Submission Exception Resolution",
        ),
        (
            "reporting_submission",
            "coverage_summary",
            "premium_transaction",
            "submission_exception",
        ),
        "EL",
        "Καταγεγραμμένο στοιχείο για την ασφαλιστική κάλυψη και την αναφορά.",
    ),
    CountryDefinition(
        "hu",
        "hungary",
        "Hungary",
        "premium reconciliation and reporting completeness",
        (
            ("Anna", "Nagy"),
            ("Bence", "Kovács"),
            ("Eszter", "Tóth"),
            ("Gábor", "Szabó"),
            ("Réka", "Horváth"),
            ("Márton", "Varga"),
        ),
        (
            ("finance", "account"),
            ("finance", "journal"),
            ("finance", "line"),
            ("finance", "period"),
            ("finance", "reconciliation"),
            ("life", "premium"),
        ),
        (
            "Ledger Account",
            "Journal Entry",
            "Financial Transaction",
            "Accounting Period",
            "Account Balance",
            "Insurance Premium",
        ),
        (
            "Premium Reconciliation",
            "Reporting Completeness Monitor",
            "Policy Payment Status",
        ),
        (
            "Reconciliation Exception Handling",
            "Reporting Completeness Review",
            "Premium Payment Monitoring",
            "Recovery Evidence Analysis",
        ),
        (
            "premium_transaction",
            "payment_receipt",
            "reporting_submission",
            "reconciliation_exception",
        ),
        "HU",
        "A díjfizetés és az egyeztetés rögzített üzleti adata.",
    ),
    CountryDefinition(
        "pl",
        "poland",
        "Poland",
        "claims intake and reserve monitoring",
        (
            ("Anna", "Kowalska"),
            ("Piotr", "Nowak"),
            ("Katarzyna", "Wiśniewska"),
            ("Michał", "Wójcik"),
            ("Agnieszka", "Kamińska"),
            ("Tomasz", "Lewandowski"),
        ),
        tuple(
            ("nonlife", key)
            for key in (
                "policy",
                "insured_object",
                "coverage",
                "claim",
                "reserve",
                "payment",
            )
        ),
        (
            "Non-Life Policy",
            "Insured Object",
            "Coverage",
            "Claim",
            "Claim Amount",
            "Claim Settlement",
        ),
        ("Claims Intake", "Claims Reserve Monitoring", "Claims Service Performance"),
        (
            "Claim Intake Triage",
            "Reserve Movement Monitoring",
            "Claims Service Review",
            "Settlement Exception Analysis",
        ),
        (
            "claim_intake",
            "claim_status_event",
            "reserve_movement",
            "service_interaction",
        ),
        "PL",
        "Zapisana informacja biznesowa dotycząca szkody i jej obsługi.",
    ),
    CountryDefinition(
        "ro",
        "romania",
        "Romania",
        "renewals and intermediary data quality",
        (
            ("Andrei", "Popescu"),
            ("Elena", "Ionescu"),
            ("Mihai", "Stan"),
            ("Ioana", "Dumitrescu"),
            ("Radu", "Stoica"),
            ("Cristina", "Marinescu"),
        ),
        (
            ("nonlife", "policy"),
            ("customer", "profile"),
            ("customer", "relationship"),
            ("customer", "interaction"),
            ("customer", "consent"),
            ("life", "premium"),
        ),
        (
            "Non-Life Policy",
            "Customer",
            "Customer Relationship",
            "Customer Interaction",
            "Customer Consent",
            "Insurance Premium",
        ),
        ("Policy Renewal Portfolio", "Intermediary Data Quality", "Renewal Propensity"),
        (
            "Renewal Outreach Prioritisation",
            "Intermediary Completeness Review",
            "Renewal Quality Remediation",
            "Renewal Response Analysis",
        ),
        ("renewal_offer", "intermediary", "renewal_response", "quality_exception"),
        "RO",
        "Informație de afaceri înregistrată pentru reînnoire și servicii.",
    ),
    CountryDefinition(
        "sk",
        "slovakia",
        "Slovakia",
        "customer matching and portfolio reporting",
        (
            ("Lucia", "Nováková"),
            ("Martin", "Kováč"),
            ("Zuzana", "Horváthová"),
            ("Peter", "Varga"),
            ("Jana", "Tóthová"),
            ("Michal", "Baláž"),
        ),
        (
            ("customer", "profile"),
            ("customer", "relationship"),
            ("customer", "household"),
            ("life", "policy"),
            ("life", "participant"),
            ("finance", "period"),
        ),
        (
            "Customer",
            "Customer Relationship",
            "Party",
            "Life Insurance Policy",
            "Insured Person",
            "Accounting Period",
        ),
        ("Customer Matching", "Portfolio Reporting", "Customer Policy Relationships"),
        (
            "Customer Duplicate Resolution",
            "Portfolio Reporting Automation",
            "Policy Relationship Review",
            "Customer Match Exception Analysis",
        ),
        (
            "customer_match",
            "portfolio_snapshot",
            "reporting_submission",
            "matching_exception",
        ),
        "SK",
        "Zaznamenaný obchodný údaj pre párovanie klientov a výkazníctvo.",
    ),
    CountryDefinition(
        "es",
        "spain",
        "Spain",
        "retention and service-channel analytics",
        (
            ("Lucía", "García"),
            ("Javier", "Martínez"),
            ("Marta", "López"),
            ("Carlos", "Sánchez"),
            ("Elena", "Fernández"),
            ("Daniel", "Romero"),
        ),
        tuple(
            ("customer", key)
            for key in (
                "profile",
                "relationship",
                "preference",
                "interaction",
                "consent",
                "household",
            )
        ),
        (
            "Customer",
            "Customer Relationship",
            "Communication Preference",
            "Customer Interaction",
            "Customer Consent",
            "Party",
        ),
        (
            "Customer Retention",
            "Service Channel Analytics",
            "Customer Engagement Profile",
        ),
        (
            "Retention Analysis",
            "Service Channel Optimisation",
            "Customer Engagement Review",
            "Channel Ingestion Monitoring",
        ),
        (
            "channel_engagement",
            "retention_signal",
            "service_interaction",
            "channel_ingestion",
        ),
        "ES",
        "Dato de negocio registrado para la atención y la relación con el cliente.",
    ),
)

for country in COUNTRIES:
    # Reuse universal meanings, adding local demo context instead of conflicting definitions.
    vocabulary = {
        name: definition
        for source, _object in country.templates
        for glossary in CATALOG[source]
        for name, definition in glossary.terms
    }
    names = tuple(dict.fromkeys((*country.anchors, *vocabulary)))[:20]
    if len(names) != 20:
        raise ValueError(f"{country.name} requires twenty distinct ordinary Terms.")
    CATALOG[country.key] = tuple(
        GlossaryDefinition(
            f"{country.name} {title}",
            f"Fictional demo vocabulary supporting {country.emphasis}.",
            tuple(
                (
                    name,
                    f"{vocabulary[name]} In this fictional {country.name} portfolio, "
                    f"the concept supports {country.emphasis}.",
                )
                for name in names[start : start + 10]
            ),
        )
        for title, start in (("Core Concepts", 0), ("Service & Reporting", 10))
    )
    sources = tuple(dict.fromkeys(source for source, _object in country.templates))
    HIERARCHIES[country.key] = tuple(
        dict.fromkeys(
            edge
            for source in sources
            for edge in HIERARCHIES[source]
            if {edge[0], edge[2]} <= set(names)
        )
    )
    # Cross-subject associations explain the local portfolio without inventing subtype claims.
    extra_associations = {
        "cz": (("Policy Status", "Life Insurance Policy"),),
        "gr": (("Accounting Period", "Insurance Premium"),),
        "hu": (
            ("Expense", "Financial Transaction"),
            ("Insurance Premium", "Financial Transaction"),
            ("Account Balance", "Accounting Period"),
        ),
        "ro": (("Customer Consent", "Customer"),),
        "sk": (
            ("Accounting Period", "Life Insurance Policy"),
            ("Intermediary", "Customer Relationship"),
        ),
    }
    ASSOCIATIONS[country.key] = tuple(
        dict.fromkeys(
            (
                *(
                    edge
                    for source in sources
                    for edge in ASSOCIATIONS[source]
                    if set(edge) <= set(names)
                ),
                *extra_associations.get(country.key, ()),
            )
        )
    )
