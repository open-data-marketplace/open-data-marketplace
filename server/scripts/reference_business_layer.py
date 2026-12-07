"""Synthetic business models aligned with the ten reference domains and DAP products."""

from dataclasses import dataclass, replace

from scripts.reference_catalog import COUNTRIES


@dataclass(frozen=True)
class ObjectDefinition:
    """Describe a business entity, its operational rules and existing vocabulary anchor."""

    key: str
    name: str
    definition: str
    anchor: str


@dataclass(frozen=True)
class AttributeDefinition:
    """Describe an entity characteristic and a useful, explicitly fictional example."""

    key: str
    name: str
    definition: str
    object_key: str
    example: str


@dataclass(frozen=True)
class DomainModel:
    """Keep each domain's entities, characteristics and meaningful assertions together."""

    domain_key: str
    objects: tuple[ObjectDefinition, ...]
    attributes: tuple[AttributeDefinition, ...]
    object_links: tuple[tuple[str, str, str], ...]
    attribute_link: tuple[str, str, str]


# Each model has six entities and ten characteristics; references use stable local keys.
MODELS = (
    DomainModel(
        "customer",
        (
            ObjectDefinition(
                "profile",
                "Customer Profile",
                "A mastered representation of a customer party used for servicing and analytics. Matching rules reconcile source identities without merging distinct legal persons.",
                "Customer",
            ),
            ObjectDefinition(
                "relationship",
                "Customer Relationship Record",
                "The effective-dated relationship between the insurer and a customer. Activation and closure follow the relationship lifecycle rather than deleting party history.",
                "Customer Relationship",
            ),
            ObjectDefinition(
                "consent",
                "Customer Consent Record",
                "Evidence of a customer's choice for a specific purpose and channel. Processing eligibility considers purpose, effective dates and subsequent withdrawal.",
                "Customer Consent",
            ),
            ObjectDefinition(
                "preference",
                "Contact Preference Record",
                "A customer's preferred servicing channel and language. Preference selection never substitutes for a required consent or legal basis.",
                "Communication Preference",
            ),
            ObjectDefinition(
                "interaction",
                "Customer Interaction Record",
                "A recorded servicing exchange with its channel and occurrence time. Events remain attributable to the relevant customer relationship.",
                "Customer Interaction",
            ),
            ObjectDefinition(
                "household",
                "Customer Household",
                "An effective-dated grouping of customer parties for agreed servicing or analysis. Household membership does not imply joint ownership or shared consent.",
                "Party",
            ),
        ),
        (
            AttributeDefinition(
                "customer_id",
                "Master Customer Identifier",
                "Stable business identifier assigned after identity resolution; it is unique within the customer master and is not a national identifier.",
                "profile",
                "CUST-DEMO-00421",
            ),
            AttributeDefinition(
                "segment",
                "Servicing Segment",
                "The approved servicing segment at the observation date; segment changes retain their effective dates.",
                "profile",
                "Retail individual",
            ),
            AttributeDefinition(
                "relationship_status",
                "Relationship Lifecycle Status",
                "The current relationship state; closure requires completion of outstanding servicing obligations.",
                "relationship",
                "Active",
            ),
            AttributeDefinition(
                "relationship_start",
                "Relationship Start Date",
                "Date on which the customer relationship became effective, distinct from the profile load date.",
                "relationship",
                "2026-01-15",
            ),
            AttributeDefinition(
                "purpose",
                "Consent Purpose Code",
                "Controlled purpose identifier against which the customer's recorded choice is evaluated.",
                "consent",
                "PRODUCT_NEWS",
            ),
            AttributeDefinition(
                "consent_status",
                "Consent Decision Status",
                "Recorded grant or withdrawal for the stated purpose; a withdrawal supersedes earlier grants from its effective time.",
                "consent",
                "Withdrawn",
            ),
            AttributeDefinition(
                "channel",
                "Preferred Contact Channel",
                "The customer's preferred service communication channel, subject to delivery capability and applicable permission.",
                "preference",
                "Secure portal",
            ),
            AttributeDefinition(
                "language",
                "Preferred Communication Language",
                "Language tag used for available customer-facing servicing communications.",
                "preference",
                "nl-NL",
            ),
            AttributeDefinition(
                "interaction_time",
                "Interaction Occurred At",
                "UTC instant when the servicing exchange occurred, rather than when it was ingested.",
                "interaction",
                "2026-10-20T09:30:00Z",
            ),
            AttributeDefinition(
                "household_id",
                "Household Identifier",
                "Stable grouping identifier used with effective-dated household membership; it never replaces individual customer identifiers.",
                "household",
                "HH-DEMO-0081",
            ),
        ),
        (
            ("relationship", "related_to", "profile"),
            ("consent", "related_to", "profile"),
            ("preference", "related_to", "profile"),
            ("interaction", "related_to", "relationship"),
            ("household", "related_to", "profile"),
        ),
        ("relationship_status", "related_to", "relationship_start"),
    ),
    DomainModel(
        "finance",
        (
            ObjectDefinition(
                "account",
                "Ledger Account Record",
                "An account in a governed chart of accounts. Posting eligibility depends on account status, company and accounting period.",
                "Ledger Account",
            ),
            ObjectDefinition(
                "journal",
                "Accounting Journal Entry",
                "A controlled posting document containing balanced debit and credit lines. Posting is permitted only in an open accounting period.",
                "Journal Entry",
            ),
            ObjectDefinition(
                "line",
                "Accounting Journal Line",
                "An individual debit or credit posting within a journal entry. Account, amount and currency are validated before the entry is posted.",
                "Financial Transaction",
            ),
            ObjectDefinition(
                "period",
                "Financial Reporting Period",
                "An accounting time window with open, closing and closed states. Reopening requires an authorized finance decision.",
                "Accounting Period",
            ),
            ObjectDefinition(
                "cost_centre",
                "Cost Centre Record",
                "An effective-dated responsibility unit for cost allocation and management reporting. Closed units cannot receive new allocations.",
                "Cost Centre",
            ),
            ObjectDefinition(
                "reconciliation",
                "Account Reconciliation Record",
                "A comparison of a ledger balance with supporting evidence for a specified period. Unexplained differences prevent completion.",
                "Account Balance",
            ),
        ),
        (
            AttributeDefinition(
                "account_code",
                "Ledger Account Code",
                "Account code unique within its chart of accounts; company-specific posting restrictions are maintained separately.",
                "account",
                "DEMO-610100",
            ),
            AttributeDefinition(
                "account_class",
                "Ledger Account Class",
                "Classification determining how an account contributes to financial position or performance reporting.",
                "account",
                "Operating expense",
            ),
            AttributeDefinition(
                "journal_id",
                "Journal Document Number",
                "Posting document reference unique within company and financial year.",
                "journal",
                "DEMO-JE-2026-00142",
            ),
            AttributeDefinition(
                "posting_date",
                "Accounting Posting Date",
                "Date selecting the accounting period for the entry; it must belong to a period open for that company.",
                "journal",
                "2026-10-20",
            ),
            AttributeDefinition(
                "debit",
                "Journal Debit Amount",
                "Nonnegative debit amount in transaction currency; a journal line cannot also carry a nonzero credit.",
                "line",
                "1250.00 EUR",
            ),
            AttributeDefinition(
                "credit",
                "Journal Credit Amount",
                "Nonnegative credit amount in transaction currency; journal totals must balance in the required reporting currencies.",
                "line",
                "0.00 EUR",
            ),
            AttributeDefinition(
                "period_end",
                "Reporting Period End Date",
                "Final calendar date included in the financial reporting period.",
                "period",
                "2026-10-31",
            ),
            AttributeDefinition(
                "period_state",
                "Accounting Period State",
                "Posting-control state determining whether normal, adjustment-only or no postings are allowed.",
                "period",
                "Open",
            ),
            AttributeDefinition(
                "cost_code",
                "Cost Centre Code",
                "Code identifying an effective-dated cost responsibility unit within the controlling area.",
                "cost_centre",
                "DEMO-CC-042",
            ),
            AttributeDefinition(
                "difference",
                "Unreconciled Difference Amount",
                "Ledger balance less the supported balance for the reconciliation scope and currency; zero does not replace evidence review.",
                "reconciliation",
                "0.00 EUR",
            ),
        ),
        (
            ("line", "part_of", "journal"),
            ("line", "related_to", "account"),
            ("journal", "related_to", "period"),
            ("line", "related_to", "cost_centre"),
            ("reconciliation", "related_to", "account"),
        ),
        ("period_state", "related_to", "period_end"),
    ),
    DomainModel(
        "hr",
        (
            ObjectDefinition(
                "worker",
                "Workforce Person Record",
                "A worker identity used across employment and workforce planning. Multiple contracts retain one person identity without conflating employment periods.",
                "Worker",
            ),
            ObjectDefinition(
                "contract",
                "Employment Agreement Record",
                "An effective-dated agreement governing employment conditions. Amendments preserve previously effective contract terms.",
                "Employment Contract",
            ),
            ObjectDefinition(
                "position",
                "Workforce Position Record",
                "An approved organizational position with budgeted capacity. Occupancy and vacant capacity are tracked separately.",
                "Position",
            ),
            ObjectDefinition(
                "assignment",
                "Workforce Assignment Record",
                "An effective-dated allocation of a worker to a position. Concurrent assignments are checked against the relevant contractual capacity.",
                "Work Assignment",
            ),
            ObjectDefinition(
                "absence",
                "Workforce Absence Record",
                "An approved or recorded absence episode for a worker. Entitlement and capacity calculations respect the work schedule and effective dates.",
                "Absence",
            ),
            ObjectDefinition(
                "skill",
                "Workforce Skill Profile",
                "An evidenced description of a worker's skills and proficiency. Assessment dates distinguish current evidence from historic learning.",
                "Skill",
            ),
        ),
        (
            AttributeDefinition(
                "worker_id",
                "Workforce Person Identifier",
                "Stable HR person reference retained across employment changes; it is distinct from payroll and national identifiers.",
                "worker",
                "WRK-DEMO-031",
            ),
            AttributeDefinition(
                "worker_status",
                "Workforce Participation Status",
                "Current participation state used for workforce reporting without deleting former-worker history.",
                "worker",
                "Active",
            ),
            AttributeDefinition(
                "contract_start",
                "Employment Agreement Start Date",
                "Date the agreement becomes effective; planned start dates remain distinguishable from actual commencement.",
                "contract",
                "2026-02-01",
            ),
            AttributeDefinition(
                "contract_hours",
                "Contracted Weekly Hours",
                "Agreed normal weekly working hours used as the basis for capacity and entitlement calculations.",
                "contract",
                "36 hours/week",
            ),
            AttributeDefinition(
                "position_code",
                "Workforce Position Code",
                "Stable reference to an approved position independent of the person occupying it.",
                "position",
                "POS-DEMO-014",
            ),
            AttributeDefinition(
                "position_hours",
                "Standard Full-Time Weekly Hours",
                "Weekly hours representing one full-time equivalent for this position and applicable organization.",
                "position",
                "40 hours/week",
            ),
            AttributeDefinition(
                "assignment_hours",
                "Assigned Weekly Hours",
                "Normal weekly hours allocated by this work assignment during its effective period.",
                "assignment",
                "32 hours/week",
            ),
            AttributeDefinition(
                "fte",
                "Assignment Full-Time Equivalent",
                "Assigned weekly hours divided by the position's standard full-time weekly hours for the same effective period.",
                "assignment",
                "0.80 FTE",
            ),
            AttributeDefinition(
                "absence_days",
                "Scheduled Absence Days",
                "Work-schedule days covered by the absence; weekends and nonworking days are excluded unless scheduled.",
                "absence",
                "3 working days",
            ),
            AttributeDefinition(
                "proficiency",
                "Assessed Skill Proficiency",
                "Controlled proficiency level supported by dated evidence; course attendance alone does not establish proficiency.",
                "skill",
                "Practitioner",
            ),
        ),
        (
            ("contract", "related_to", "worker"),
            ("assignment", "related_to", "worker"),
            ("assignment", "related_to", "position"),
            ("absence", "related_to", "worker"),
            ("skill", "related_to", "worker"),
        ),
        ("fte", "derived_from", "assignment_hours"),
    ),
    DomainModel(
        "it",
        (
            ObjectDefinition(
                "application",
                "Application Portfolio Record",
                "A governed application identity in the technology portfolio. Lifecycle transitions require accountable ownership and dependency review.",
                "Application",
            ),
            ObjectDefinition(
                "platform",
                "Technology Platform Record",
                "A managed technology platform that hosts application components. Support and lifecycle rules apply to its deployed environments.",
                "Technology Platform",
            ),
            ObjectDefinition(
                "component",
                "Managed Configuration Item",
                "A configuration-managed infrastructure or software component. Identity and dependency history support change and incident analysis.",
                "Configuration Item",
            ),
            ObjectDefinition(
                "service",
                "Technology Service Record",
                "An operational service with an accountable provider and agreed service objectives. Retiring a service requires consumer impact review.",
                "IT Service",
            ),
            ObjectDefinition(
                "change",
                "Technology Change Record",
                "A proposed technology modification with risk, approval and implementation state. Production implementation requires the applicable change authorization.",
                "IT Change",
            ),
            ObjectDefinition(
                "incident",
                "Technology Incident Record",
                "A tracked interruption or degradation of a technology service. Restoration time is measured independently from final root-cause closure.",
                "IT Incident",
            ),
        ),
        (
            AttributeDefinition(
                "application_id",
                "Application Portfolio Identifier",
                "Stable portfolio reference used to reconcile application inventory and operational dependencies.",
                "application",
                "APP-DEMO-017",
            ),
            AttributeDefinition(
                "application_state",
                "Application Lifecycle State",
                "Governed state used to distinguish planned, active and retired applications.",
                "application",
                "Active",
            ),
            AttributeDefinition(
                "platform_code",
                "Technology Platform Code",
                "Managed platform reference shared by its environments and hosted components.",
                "platform",
                "PLT-DEMO-DATA",
            ),
            AttributeDefinition(
                "support_end",
                "Platform Support End Date",
                "Date beyond which the declared platform release lacks standard support; extended agreements must be recorded separately.",
                "platform",
                "2028-12-31",
            ),
            AttributeDefinition(
                "component_id",
                "Configuration Item Reference",
                "Stable configuration-management reference retained through component changes.",
                "component",
                "CI-DEMO-0502",
            ),
            AttributeDefinition(
                "environment",
                "Deployment Environment Class",
                "Controlled designation separating development, test and production deployment contexts.",
                "component",
                "Test",
            ),
            AttributeDefinition(
                "availability_target",
                "Monthly Service Availability Target",
                "Agreed percentage of eligible service time in a calendar month; exclusions must be documented in the service objective.",
                "service",
                "99.90 percent",
            ),
            AttributeDefinition(
                "availability_actual",
                "Measured Monthly Service Availability",
                "Eligible service time less qualifying downtime divided by eligible service time, expressed as a percentage for the same month.",
                "service",
                "99.95 percent",
            ),
            AttributeDefinition(
                "change_risk",
                "Technology Change Risk Class",
                "Assessed implementation risk used to select the required approval path; it is not an approval decision itself.",
                "change",
                "Moderate",
            ),
            AttributeDefinition(
                "restoration_minutes",
                "Service Restoration Duration",
                "Elapsed minutes from recorded service impact to restoration for the incident, excluding later problem investigation.",
                "incident",
                "42 minutes",
            ),
        ),
        (
            ("application", "related_to", "platform"),
            ("component", "part_of", "platform"),
            ("service", "related_to", "application"),
            ("change", "related_to", "component"),
            ("incident", "related_to", "service"),
        ),
        ("availability_actual", "derived_from", "restoration_minutes"),
    ),
    DomainModel(
        "re",
        (
            ObjectDefinition(
                "treaty",
                "Reinsurance Treaty Record",
                "A contractual arrangement defining ceded risks, covered periods and participation. Changes retain effective-dated treaty terms.",
                "Reinsurance Treaty",
            ),
            ObjectDefinition(
                "counterparty",
                "Reinsurance Counterparty Record",
                "The legal reinsurer participating in an arrangement. Credit and contractual eligibility are evaluated independently of participation percentages.",
                "Reinsurer",
            ),
            ObjectDefinition(
                "coverage",
                "Treaty Coverage Layer",
                "A defined layer of treaty protection with attachment, limit and covered risks. Recovery calculations respect the contract's aggregation basis.",
                "Reinsurance Coverage",
            ),
            ObjectDefinition(
                "premium",
                "Ceded Premium Record",
                "A ceded premium obligation allocated to a treaty and accounting period. Adjustments preserve original and corrected accounting evidence.",
                "Reinsurance Premium",
            ),
            ObjectDefinition(
                "claim",
                "Ceded Claim Record",
                "A claim allocation presented under treaty coverage. Eligibility is checked against covered events, dates and contractual conditions.",
                "Reinsurance Claim",
            ),
            ObjectDefinition(
                "recovery",
                "Reinsurance Recovery Record",
                "An amount recoverable or received from a reinsurer for a ceded claim. Settlement never erases the original claim allocation.",
                "Reinsurance Recovery",
            ),
        ),
        (
            AttributeDefinition(
                "treaty_id",
                "Reinsurance Treaty Reference",
                "Contract reference unique within the ceding legal entity and treaty version history.",
                "treaty",
                "TRT-DEMO-2026-08",
            ),
            AttributeDefinition(
                "treaty_start",
                "Treaty Coverage Start Date",
                "First effective date of the treaty coverage period, interpreted with the contract's risk attachment basis.",
                "treaty",
                "2026-01-01",
            ),
            AttributeDefinition(
                "counterparty_code",
                "Reinsurer Party Code",
                "Stable legal-party reference for the participating reinsurer; trading names are not identifiers.",
                "counterparty",
                "RE-DEMO-032",
            ),
            AttributeDefinition(
                "rating",
                "Reinsurer Credit Assessment Grade",
                "Dated internal credit-assessment grade used for the participating reinsurer; it does not assert an external agency rating.",
                "counterparty",
                "Internal grade 2",
            ),
            AttributeDefinition(
                "attachment",
                "Treaty Layer Attachment Amount",
                "Covered loss threshold above which this layer responds, subject to the contractual aggregation and currency basis.",
                "coverage",
                "5000000.00 EUR",
            ),
            AttributeDefinition(
                "layer_limit",
                "Treaty Layer Limit Amount",
                "Maximum recoverable amount for the layer on its stated per-event or aggregate basis.",
                "coverage",
                "10000000.00 EUR per event",
            ),
            AttributeDefinition(
                "premium_amount",
                "Ceded Premium Amount",
                "Premium allocated to treaty protection for the specified period and currency before separately stated adjustments.",
                "premium",
                "125000.00 EUR",
            ),
            AttributeDefinition(
                "premium_period",
                "Ceded Premium Accounting Period",
                "Accounting period in which the ceded premium obligation is recognized.",
                "premium",
                "2026-10",
            ),
            AttributeDefinition(
                "ceded_loss",
                "Eligible Ceded Loss Amount",
                "Loss allocated as eligible for recovery after treaty attachment, coverage and participation rules have been applied.",
                "claim",
                "850000.00 EUR",
            ),
            AttributeDefinition(
                "recovery_amount",
                "Recognized Recovery Amount",
                "Recoverable amount recognized from eligible ceded loss, subject to recoverability assessment and contractual adjustments.",
                "recovery",
                "825000.00 EUR",
            ),
        ),
        (
            ("treaty", "related_to", "counterparty"),
            ("coverage", "part_of", "treaty"),
            ("premium", "related_to", "treaty"),
            ("claim", "related_to", "coverage"),
            ("recovery", "related_to", "claim"),
        ),
        ("recovery_amount", "derived_from", "ceded_loss"),
    ),
    DomainModel(
        "risk",
        (
            ObjectDefinition(
                "risk",
                "Enterprise Risk Register Entry",
                "An identified enterprise risk with accountable ownership and classification. Reassessment preserves earlier exposure and decision history.",
                "Risk",
            ),
            ObjectDefinition(
                "assessment",
                "Risk Assessment Record",
                "A dated evaluation of a risk using an identified methodology and evidence. Inherent and residual assessments remain distinguishable.",
                "Risk Assessment",
            ),
            ObjectDefinition(
                "control",
                "Risk Control Record",
                "A designed control intended to prevent, detect or reduce a risk. Operating effectiveness requires evidence beyond the existence of the control.",
                "Risk Control",
            ),
            ObjectDefinition(
                "test",
                "Control Assessment Record",
                "A time-bounded test of a control against an agreed objective and sample. Failed tests require a recorded follow-up decision.",
                "Control Assessment",
            ),
            ObjectDefinition(
                "incident",
                "Operational Risk Incident Record",
                "A recorded operational loss or near miss. Confirmed losses remain distinguishable from estimates and potential exposure.",
                "Risk Incident",
            ),
            ObjectDefinition(
                "action",
                "Risk Remediation Record",
                "A tracked corrective action with accountable ownership and a target date. Closure requires verification of the stated outcome.",
                "Remediation Action",
            ),
        ),
        (
            AttributeDefinition(
                "risk_id",
                "Enterprise Risk Reference",
                "Stable register reference retained across risk assessments and changes of accountable owner.",
                "risk",
                "RISK-DEMO-021",
            ),
            AttributeDefinition(
                "risk_category",
                "Enterprise Risk Category",
                "Approved taxonomy category used for consistent risk aggregation and oversight.",
                "risk",
                "Operational risk",
            ),
            AttributeDefinition(
                "likelihood",
                "Assessed Risk Likelihood",
                "Likelihood band assigned for the assessment's stated horizon and methodology.",
                "assessment",
                "Possible",
            ),
            AttributeDefinition(
                "residual",
                "Residual Risk Rating",
                "Risk rating after considering evidenced control effectiveness under the stated likelihood-impact method; likelihood alone does not determine it.",
                "assessment",
                "Medium",
            ),
            AttributeDefinition(
                "control_frequency",
                "Control Execution Frequency",
                "Required operating cadence used when evaluating whether control execution evidence is complete.",
                "control",
                "Monthly",
            ),
            AttributeDefinition(
                "control_nature",
                "Control Nature",
                "Whether the control primarily prevents or detects an adverse outcome.",
                "control",
                "Detective",
            ),
            AttributeDefinition(
                "test_date",
                "Control Assessment Date",
                "Date on which the control assessment conclusion applies to its reviewed evidence window.",
                "test",
                "2026-10-15",
            ),
            AttributeDefinition(
                "test_result",
                "Control Effectiveness Conclusion",
                "Evidence-supported assessment outcome; an inconclusive sample cannot be represented as effective.",
                "test",
                "Partially effective",
            ),
            AttributeDefinition(
                "loss",
                "Confirmed Operational Loss Amount",
                "Confirmed monetary loss attributable to the incident in the recorded currency, excluding unconfirmed exposure.",
                "incident",
                "4200.00 EUR",
            ),
            AttributeDefinition(
                "due_date",
                "Risk Remediation Target Date",
                "Agreed date by which corrective work should be ready for outcome verification.",
                "action",
                "2026-12-15",
            ),
        ),
        (
            ("assessment", "related_to", "risk"),
            ("control", "related_to", "risk"),
            ("test", "related_to", "control"),
            ("incident", "related_to", "risk"),
            ("action", "related_to", "incident"),
        ),
        ("residual", "derived_from", "likelihood"),
    ),
    DomainModel(
        "bank",
        (
            ObjectDefinition(
                "account",
                "Banking Account Record",
                "A customer banking account with product terms, holders and booking currency. Posting and closure follow product and account-state rules.",
                "Bank Account",
            ),
            ObjectDefinition(
                "savings",
                "Savings Account Record",
                "A savings specialization of a banking account. Interest accrual and withdrawal conditions follow the effective product agreement.",
                "Savings Account",
            ),
            ObjectDefinition(
                "mortgage",
                "Mortgage Agreement Record",
                "An agreement governing a secured mortgage loan. Amendments preserve repayment, pricing and collateral history.",
                "Mortgage Contract",
            ),
            ObjectDefinition(
                "loan",
                "Loan Account Record",
                "A lending account tracking principal, interest and repayments. Balances are reconciled independently of the contractual original principal.",
                "Loan",
            ),
            ObjectDefinition(
                "payment",
                "Bank Payment Order",
                "An instruction to transfer funds from a banking account. Execution requires authorization, sufficient available funds and applicable screening.",
                "Payment Instruction",
            ),
            ObjectDefinition(
                "transaction",
                "Booked Banking Transaction",
                "A booked debit or credit movement affecting an account. Corrections use reversal or adjustment postings rather than erasing history.",
                "Banking Transaction",
            ),
        ),
        (
            AttributeDefinition(
                "account_ref",
                "Banking Account Reference",
                "Internal banking account reference; the fictional example is deliberately not a usable payment-routing number.",
                "account",
                "ACC-DEMO-0821",
            ),
            AttributeDefinition(
                "account_currency",
                "Banking Account Currency",
                "ISO currency code in which the account is maintained; foreign-currency payments require separate conversion details.",
                "account",
                "EUR",
            ),
            AttributeDefinition(
                "savings_rate",
                "Savings Annual Interest Rate",
                "Annual percentage rate effective for the stated savings balance band and date.",
                "savings",
                "2.10 percent/year",
            ),
            AttributeDefinition(
                "notice_days",
                "Savings Withdrawal Notice Days",
                "Calendar-day notice required before eligible savings withdrawals under the product agreement.",
                "savings",
                "30 days",
            ),
            AttributeDefinition(
                "principal",
                "Original Mortgage Principal",
                "Principal amount advanced at mortgage origination, excluding later repayments and interest.",
                "mortgage",
                "250000.00 EUR",
            ),
            AttributeDefinition(
                "collateral_value",
                "Accepted Mortgage Collateral Value",
                "Property valuation accepted for the lending decision, recorded with its valuation date and basis.",
                "mortgage",
                "325000.00 EUR",
            ),
            AttributeDefinition(
                "outstanding",
                "Outstanding Loan Principal",
                "Principal remaining after booked advances and repayments at the stated observation time, excluding accrued interest.",
                "loan",
                "238000.00 EUR",
            ),
            AttributeDefinition(
                "ltv",
                "Current Mortgage Loan-to-Value Percentage",
                "Outstanding mortgage principal divided by accepted collateral value, multiplied by 100 for the same reporting scope.",
                "loan",
                "73.23 percent",
            ),
            AttributeDefinition(
                "payment_amount",
                "Instructed Payment Amount",
                "Positive amount requested for transfer in the instruction currency, before separately disclosed fees.",
                "payment",
                "145.50 EUR",
            ),
            AttributeDefinition(
                "value_date",
                "Banking Transaction Value Date",
                "Date from which the booked transaction affects interest calculation, which can differ from its booking date.",
                "transaction",
                "2026-10-21",
            ),
        ),
        (
            ("savings", "is_a", "account"),
            ("loan", "related_to", "mortgage"),
            ("payment", "related_to", "account"),
            ("loan", "related_to", "account"),
            ("transaction", "derived_from", "payment"),
        ),
        ("ltv", "derived_from", "outstanding"),
    ),
    DomainModel(
        "life",
        (
            ObjectDefinition(
                "policy",
                "Life Policy Record",
                "An effective-dated life insurance contract representation with participants and insured benefits. Servicing preserves policy version history.",
                "Life Insurance Policy",
            ),
            ObjectDefinition(
                "participant",
                "Life Policy Participant Record",
                "A party's role in a life policy, such as policyholder or insured person. A role does not imply entitlement as a beneficiary.",
                "Insured Person",
            ),
            ObjectDefinition(
                "coverage",
                "Life Policy Coverage Record",
                "An insured benefit under a life policy with effective dates and coverage conditions. Eligibility is evaluated at the insured event date.",
                "Policy Coverage",
            ),
            ObjectDefinition(
                "premium",
                "Life Premium Schedule",
                "The dated payment schedule for a life policy. Changes preserve amounts, frequency and effective periods for reconciliation.",
                "Insurance Premium",
            ),
            ObjectDefinition(
                "nomination",
                "Beneficiary Nomination Record",
                "A dated designation of recipients for an insured benefit. Shares and priority are checked under the policy's nomination rules.",
                "Beneficiary",
            ),
            ObjectDefinition(
                "entitlement",
                "Pension Entitlement Record",
                "A participant's accrued entitlement under a pension arrangement at a valuation date. Future illustrations remain distinct from accrued rights.",
                "Pension Entitlement",
            ),
        ),
        (
            AttributeDefinition(
                "policy_number",
                "Life Policy Reference",
                "Stable policy reference retained across amendments and policy versions.",
                "policy",
                "LIFE-DEMO-0201",
            ),
            AttributeDefinition(
                "policy_start",
                "Life Policy Commencement Date",
                "Date on which the policy becomes effective, subject to the contract's commencement conditions.",
                "policy",
                "2026-03-01",
            ),
            AttributeDefinition(
                "participant_role",
                "Life Participant Role Code",
                "Controlled role identifying a party's contractual relationship to the policy.",
                "participant",
                "Insured person",
            ),
            AttributeDefinition(
                "participant_start",
                "Life Participant Role Start Date",
                "First date the party holds this role on the policy; it can differ from policy commencement.",
                "participant",
                "2026-03-01",
            ),
            AttributeDefinition(
                "sum_assured",
                "Life Coverage Sum Assured",
                "Contractual amount payable for the covered event, subject to coverage conditions and applicable adjustments.",
                "coverage",
                "150000.00 EUR",
            ),
            AttributeDefinition(
                "coverage_end",
                "Life Coverage Expiry Date",
                "Final contractual date of insured protection for the coverage, unless earlier termination applies.",
                "coverage",
                "2046-02-28",
            ),
            AttributeDefinition(
                "monthly_premium",
                "Scheduled Monthly Life Premium",
                "Recurring premium for a monthly schedule, excluding one-off fees and nonrecurring adjustments.",
                "premium",
                "75.00 EUR/month",
            ),
            AttributeDefinition(
                "annual_premium",
                "Annualized Life Premium",
                "Scheduled monthly recurring premium multiplied by twelve; this comparison measure is not a claim that twelve payments were collected.",
                "premium",
                "900.00 EUR/year",
            ),
            AttributeDefinition(
                "share",
                "Beneficiary Allocation Percentage",
                "Share of the covered benefit allocated within the same beneficiary priority group; active shares must total the contractual allocation.",
                "nomination",
                "50 percent",
            ),
            AttributeDefinition(
                "pension_amount",
                "Accrued Annual Pension Amount",
                "Accrued yearly pension entitlement at the valuation date under the scheme basis, excluding projected future accrual.",
                "entitlement",
                "4200.00 EUR/year",
            ),
        ),
        (
            ("participant", "part_of", "policy"),
            ("coverage", "part_of", "policy"),
            ("premium", "part_of", "policy"),
            ("nomination", "related_to", "coverage"),
            ("entitlement", "related_to", "participant"),
        ),
        ("annual_premium", "derived_from", "monthly_premium"),
    ),
    DomainModel(
        "nonlife",
        (
            ObjectDefinition(
                "policy",
                "Non-Life Policy Record",
                "An effective-dated property or casualty insurance contract with covered objects and conditions. Endorsements preserve prior policy versions.",
                "Non-Life Policy",
            ),
            ObjectDefinition(
                "insured_object",
                "Insured Property Record",
                "A property or other insurable item identified under a non-life policy. Changes to risk characteristics take effect through the applicable servicing rules.",
                "Insured Object",
            ),
            ObjectDefinition(
                "coverage",
                "Non-Life Coverage Record",
                "A covered peril or liability under a policy with limits and deductibles. Coverage is evaluated against loss-date conditions.",
                "Coverage",
            ),
            ObjectDefinition(
                "claim",
                "Non-Life Claim Record",
                "A notified loss and its handling state. Assessment distinguishes reported, covered, reserved and settled amounts.",
                "Claim",
            ),
            ObjectDefinition(
                "reserve",
                "Non-Life Claim Reserve",
                "An estimate of the unpaid obligation for a claim at a valuation date. Revisions preserve the earlier reserve position and rationale.",
                "Claim Amount",
            ),
            ObjectDefinition(
                "payment",
                "Non-Life Claim Payment",
                "An authorized settlement disbursement attributable to a claim. Payment execution and reversal retain the original settlement decision.",
                "Claim Settlement",
            ),
        ),
        (
            AttributeDefinition(
                "policy_number",
                "Non-Life Policy Reference",
                "Stable policy reference used with effective policy versions when assessing cover.",
                "policy",
                "NL-DEMO-0091",
            ),
            AttributeDefinition(
                "renewal_date",
                "Non-Life Policy Renewal Date",
                "Next contractual renewal date, subject to notice, underwriting and continuation terms.",
                "policy",
                "2027-01-01",
            ),
            AttributeDefinition(
                "object_ref",
                "Insured Property Reference",
                "Policy-scoped reference to the insured item, retained through changes of description.",
                "insured_object",
                "OBJ-DEMO-0007",
            ),
            AttributeDefinition(
                "insured_value",
                "Declared Insured Property Value",
                "Declared monetary value of the insured property on the recorded valuation basis; it is not automatically the coverage limit.",
                "insured_object",
                "320000.00 EUR",
            ),
            AttributeDefinition(
                "limit",
                "Non-Life Coverage Limit Amount",
                "Maximum covered benefit on the stated event or aggregate basis under this coverage.",
                "coverage",
                "500000.00 EUR per event",
            ),
            AttributeDefinition(
                "deductible",
                "Non-Life Coverage Deductible Amount",
                "Amount borne by the insured for an eligible loss, applied using the contractual deductible basis.",
                "coverage",
                "250.00 EUR per event",
            ),
            AttributeDefinition(
                "loss_date",
                "Reported Claim Loss Date",
                "Date the loss occurred, distinguished from notification and claim registration dates.",
                "claim",
                "2026-10-18",
            ),
            AttributeDefinition(
                "claim_status",
                "Non-Life Claim Handling State",
                "Current handling state under the claims lifecycle; closure does not delete assessment or payment history.",
                "claim",
                "Under assessment",
            ),
            AttributeDefinition(
                "outstanding_reserve",
                "Outstanding Claim Reserve Amount",
                "Latest expected ultimate covered claim cost less booked claim payments for the same scope and currency.",
                "reserve",
                "2750.00 EUR",
            ),
            AttributeDefinition(
                "paid",
                "Booked Claim Payment Amount",
                "Amount of an individual booked claim payment; reversals are represented separately and aggregation considers their signs.",
                "payment",
                "1250.00 EUR",
            ),
        ),
        (
            ("insured_object", "related_to", "policy"),
            ("coverage", "part_of", "policy"),
            ("claim", "related_to", "coverage"),
            ("reserve", "related_to", "claim"),
            ("payment", "related_to", "claim"),
        ),
        ("outstanding_reserve", "derived_from", "paid"),
    ),
    DomainModel(
        "int",
        (
            ObjectDefinition(
                "unit",
                "International Business Unit Record",
                "A governed organizational representation of an international business unit. Reorganizations preserve effective-dated membership and reporting accountability.",
                "International Business Unit",
            ),
            ObjectDefinition(
                "entity",
                "International Legal Entity Record",
                "A legal entity represented for international governance and reporting. Legal identity remains distinct from management reporting structure.",
                "Legal Entity",
            ),
            ObjectDefinition(
                "operation",
                "Country Operation Record",
                "A local operating presence linked to its business unit and legal entity context. Local accountability is retained within group reporting.",
                "Country Organisation",
            ),
            ObjectDefinition(
                "product",
                "Regional Product Record",
                "A locally offered product mapped to an international portfolio. Local eligibility and product conditions are preserved rather than replaced by group labels.",
                "Local Product",
            ),
            ObjectDefinition(
                "requirement",
                "Local Regulatory Requirement Record",
                "An effective-dated local obligation mapped to the responsible operation. Interpretation and approval remain with the relevant local authority.",
                "Local Regulation",
            ),
            ObjectDefinition(
                "submission",
                "Country Reporting Submission",
                "A versioned local reporting package for a specified period and basis. Resubmissions preserve the prior package and approval trail.",
                "Country Reporting",
            ),
        ),
        (
            AttributeDefinition(
                "unit_code",
                "International Business Unit Code",
                "Stable group reference for an international business unit, independent of translated names.",
                "unit",
                "BU-DEMO-WEST",
            ),
            AttributeDefinition(
                "unit_state",
                "International Business Unit State",
                "Effective organizational lifecycle state used when resolving current reporting accountability.",
                "unit",
                "Active",
            ),
            AttributeDefinition(
                "entity_ref",
                "International Legal Entity Reference",
                "Internal legal-entity master reference; the fictional example is deliberately not a registered legal identifier.",
                "entity",
                "LE-DEMO-004",
            ),
            AttributeDefinition(
                "domicile",
                "Legal Entity Domicile Country",
                "ISO country code for the legal entity's recorded domicile, distinct from all countries in which it operates.",
                "entity",
                "NL",
            ),
            AttributeDefinition(
                "country",
                "Operating Country Code",
                "ISO country code identifying this local operational context.",
                "operation",
                "PL",
            ),
            AttributeDefinition(
                "currency",
                "Local Reporting Currency",
                "ISO currency code used for the operation's local reporting basis before group conversion.",
                "operation",
                "PLN",
            ),
            AttributeDefinition(
                "product_code",
                "Regional Product Reference",
                "Locally governed product reference interpreted with its issuing operation and effective version.",
                "product",
                "PROD-DEMO-014",
            ),
            AttributeDefinition(
                "product_market",
                "Regional Product Market Country",
                "ISO country code for the market in which this local product offering is approved for the demo scenario.",
                "product",
                "PL",
            ),
            AttributeDefinition(
                "requirement_date",
                "Local Requirement Effective Date",
                "Date from which the recorded obligation applies; the demo does not assert the content of an actual law.",
                "requirement",
                "2026-01-01",
            ),
            AttributeDefinition(
                "submission_period",
                "Country Submission Reporting Period",
                "Period covered by the local reporting package, distinguished from submission and approval dates.",
                "submission",
                "2026-Q3",
            ),
        ),
        (
            ("entity", "related_to", "unit"),
            ("operation", "part_of", "unit"),
            ("product", "related_to", "operation"),
            ("requirement", "related_to", "operation"),
            ("submission", "related_to", "entity"),
        ),
        ("product_market", "related_to", "country"),
    ),
)


def _operational_characteristics(model: DomainModel) -> DomainModel:
    """Keep governed meanings grounded in explicit operational subjects instead of generic filler."""
    from scripts.reference_domain_architecture import (
        OBJECT_BLUEPRINTS,
        PHYSICAL_FIELDS,
        SECONDARY_SUBJECTS,
    )

    original = {attribute.key: attribute for attribute in model.attributes}
    objects = {obj.key: obj for obj in model.objects}
    attributes: list[AttributeDefinition] = []
    for blueprint in OBJECT_BLUEPRINTS:
        if blueprint.domain_key != model.domain_key:
            continue
        obj = objects[blueprint.object_key]
        fields = dict(PHYSICAL_FIELDS[model.domain_key, blueprint.table_name])
        for _mc, _ec, _dk, _tn, _kind, secondary in SECONDARY_SUBJECTS:
            if (_mc, _ec, _dk) == (
                blueprint.model_code,
                blueprint.entity_code,
                model.domain_key,
            ):
                fields.update({column: native for _code, column, native in secondary})
        for binding in blueprint.attributes:
            if binding.business_key in original:
                attribute = replace(original[binding.business_key], object_key=obj.key)
                if (
                    model.domain_key == "nonlife"
                    and binding.business_key == "outstanding_reserve"
                ):
                    attribute = replace(
                        attribute,
                        name="Outstanding Case Reserve Amount",
                        definition="The outstanding case reserve held for the claim, excluding the separately recorded expense reserve.",
                    )
            else:
                label = binding.logical_code.replace("_", " ").title()
                native = fields[binding.column_name]
                example = (
                    "2026-01-15"
                    if native.startswith("DATE")
                    else "1250.00"
                    if native.startswith("DECIMAL")
                    else "True"
                    if native == "BOOLEAN"
                    else "25"
                    if native in {"BIGINT", "INTEGER"}
                    else "DEMO-00421"
                )
                attribute = AttributeDefinition(
                    binding.business_key,
                    f"{obj.name} {label}",
                    f"The recorded {label.lower()} for {obj.name}, interpreted within the {model.domain_key} operational subject and its effective reporting context.",
                    obj.key,
                    example,
                )
            attributes.append(attribute)
    return replace(model, attributes=tuple(attributes))


# All eighteen characteristics per domain now express reviewed operational meanings.
MODELS = tuple(_operational_characteristics(model) for model in MODELS)

_canonical_models = {model.domain_key: model for model in MODELS}
for country in COUNTRIES:
    # Keep shared business definitions aligned while making country ownership explicit.
    objects = tuple(
        replace(
            next(obj for obj in _canonical_models[source].objects if obj.key == key),
            name=f"{country.name} "
            + next(
                obj.name for obj in _canonical_models[source].objects if obj.key == key
            ),
        )
        for source, key in country.templates
    )
    attributes = tuple(
        replace(attribute, name=f"{country.name} {attribute.name}")
        for source, key in country.templates
        for attribute in _canonical_models[source].attributes
        if attribute.object_key == key
    )
    MODELS += (
        DomainModel(
            country.key,
            objects,
            attributes,
            tuple((obj.key, "related_to", objects[0].key) for obj in objects[1:]),
            (attributes[0].key, "related_to", attributes[1].key),
        ),
    )
