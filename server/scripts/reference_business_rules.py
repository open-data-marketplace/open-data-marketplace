"""Illustrative governance portfolios grounded in the reference business scopes."""

from dataclasses import dataclass
from typing import get_args

from app.business_rules.model import BusinessRuleSeverity, BusinessRuleType
from scripts.reference_catalog import COUNTRIES
from scripts.reference_domain_architecture import OBJECT_BLUEPRINTS

EntityKey = tuple[str, str]
AttributeKey = tuple[str, str, str]
CheckKey = tuple[str, str]

C = "CUSTOMER_PARTY_LDM"
P = "POLICY_CONTRACT_LDM"
L = "CLAIMS_LDM"
F = "FINANCE_ACCOUNTING_LDM"
DISCLAIMER = "Illustrative requirement for a fictional insurer."
PREFIX = "BR-DEMO-"


@dataclass(frozen=True)
class RuleDefinition:
    key: str
    name: str
    rule_type: BusinessRuleType
    severity: BusinessRuleSeverity
    requirement: str
    entities: tuple[EntityKey, ...] = ()
    attributes: tuple[AttributeKey, ...] = ()
    checks: tuple[CheckKey, ...] = ()


# Requirements are portable natural-language predicates, not executable provider rules.
PORTFOLIOS: dict[str, tuple[RuleDefinition, ...]] = {
    "customer": (
        RuleDefinition(
            "PROFILE-ID-PRESENT",
            "Customer master records retain an identity",
            "VALIDATION",
            "critical",
            "Every customer master record must carry its customer-profile identifier before being used for servicing; unresolved records remain quarantined.",
            ((C, "CUSTOMER"),),
            checks=(("customer_profile", "identifier_present"),),
        ),
        RuleDefinition(
            "PROFILE-ID-UNIQUE",
            "Customer master identities distinguish records",
            "CONSTRAINT",
            "critical",
            "A customer-profile identifier identifies only one mastered record; source duplicates must be resolved without merging different legal persons.",
            ((C, "CUSTOMER"),),
            checks=(("customer_profile", "identifier_unique"),),
        ),
        RuleDefinition(
            "IDENTIFIER-VALUE",
            "Party identifiers retain their issued value",
            "VALIDATION",
            "high",
            "Each recorded customer identifier must include its issued value and type so matching can distinguish scheme-specific identities.",
            ((C, "PARTY_IDENTIFIER"),),
            (
                (C, "PARTY_IDENTIFIER", "IDENTIFIER_VALUE"),
                (C, "PARTY_IDENTIFIER", "IDENTIFIER_TYPE_CODE"),
            ),
            (
                ("customer_identifier", "identifier_value_present"),
                ("customer_identifier", "identifier_type_present"),
            ),
        ),
        RuleDefinition(
            "CONSENT-PURPOSE",
            "Consent evidence names its processing purpose",
            "VALIDATION",
            "critical",
            "Each consent decision must record the specific processing purpose; a choice for one purpose must not authorize an unrelated use.",
            checks=(("consent_record", "purpose_code_present"),),
        ),
        RuleDefinition(
            "CUSTOMER-PARTY",
            "Customer relationships resolve to one Party",
            "RELATIONSHIP",
            "critical",
            "Every customer relationship resolves to one existing Party; multiple product relationships may share that Party without creating duplicate identities.",
            ((C, "CUSTOMER"), (C, "PARTY")),
            ((C, "CUSTOMER", "PARTY_ID"), (C, "PARTY", "PARTY_ID")),
        ),
        RuleDefinition(
            "BIRTH-DATE",
            "Birth dates cannot describe future births",
            "VALIDATION",
            "high",
            "A recorded natural person's birth date must not be later than the current business date; unknown dates remain unknown rather than fabricated.",
            attributes=((C, "NATURAL_PERSON", "DATE_OF_BIRTH"),),
        ),
        RuleDefinition(
            "NAME-EXCEPTION",
            "Natural persons have an explainable legal name",
            "CONSTRAINT",
            "high",
            "Given and family names are required for natural-person servicing unless a documented legal-name exception supports a single-name identity.",
            attributes=(
                (C, "NATURAL_PERSON", "GIVEN_NAME"),
                (C, "NATURAL_PERSON", "FAMILY_NAME"),
            ),
        ),
        RuleDefinition(
            "CONTACT-PREFERENCE",
            "Outbound contact respects the current preference",
            "ELIGIBILITY",
            "high",
            "An outbound contact is eligible only when its channel is permitted by the customer's current preference and the applicable processing basis; preference alone is not consent.",
            ((C, "CONTACT_POINT"),),
            ((C, "CONTACT_POINT", "CHANNEL_CODE"),),
        ),
        RuleDefinition(
            "SEGMENT-AS-OF",
            "Customer segmentation uses effective classifications",
            "CLASSIFICATION",
            "medium",
            "Assign a customer segment using the approved classification effective on the assessment date; retain the prior classification for historical reporting.",
            attributes=((C, "CUSTOMER", "CUSTOMER_SEGMENT_CODE"),),
        ),
        RuleDefinition(
            "ADDRESS-PERIOD",
            "Address validity intervals are ordered",
            "CONSTRAINT",
            "medium",
            "An address end date must not precede its start date; an absent end date means open-ended validity, not a missing start.",
            attributes=(
                (C, "ADDRESS", "VALID_FROM_DATE"),
                (C, "ADDRESS", "VALID_TO_DATE"),
            ),
        ),
        RuleDefinition(
            "GOLDEN-RECORD",
            "Mastered customers reconcile to source identities",
            "RECONCILIATION",
            "high",
            "Every accepted source customer identity reconciles to its governed master mapping; unmatched or conflicting identities are reported for review, not silently discarded.",
            ((C, "CUSTOMER"), (C, "PARTY_IDENTIFIER")),
        ),
        RuleDefinition(
            "LANGUAGE-NORMALIZE",
            "Servicing language preserves the customer's choice",
            "TRANSFORMATION",
            "medium",
            "Normalize source language values to the approved servicing code list while retaining the original value; unknown values require review rather than defaulting to another language.",
            attributes=((C, "CUSTOMER", "PREFERRED_LANGUAGE_CODE"),),
        ),
    ),
    "finance": (
        RuleDefinition(
            "JOURNAL-ID-PRESENT",
            "Accounting journals retain an auditable identity",
            "VALIDATION",
            "critical",
            "Every journal header must carry its journal-entry identifier before posting or financial-close reporting; incomplete imports remain outside the posted ledger.",
            ((F, "ACCOUNTING_ENTRY"),),
            checks=(("journal_entry", "identifier_present"),),
        ),
        RuleDefinition(
            "JOURNAL-ID-UNIQUE",
            "Journal identities do not collide",
            "CONSTRAINT",
            "critical",
            "A journal-entry identifier may not identify multiple journal headers; corrections use traceable adjustments rather than reusing another entry's identity.",
            ((F, "ACCOUNTING_ENTRY"),),
            checks=(("journal_entry", "identifier_unique"),),
        ),
        RuleDefinition(
            "POSTING-DATE-PRESENT",
            "Posted journals retain their posting date",
            "VALIDATION",
            "high",
            "Every monitored journal header records its posting date so period assignment can be verified separately from its original document date.",
            attributes=((F, "ACCOUNTING_ENTRY", "POSTING_DATE"),),
            checks=(("journal_entry", "posting_date_present"),),
        ),
        RuleDefinition(
            "LINE-AMOUNTS-PRESENT",
            "Journal lines record both debit and credit measures",
            "VALIDATION",
            "critical",
            "Every journal line explicitly records debit and credit amounts, including zero on the unused side; null must not be interpreted as an unrecorded zero.",
            attributes=(
                (F, "ACCOUNTING_ENTRY_LINE", "DEBIT_AMOUNT"),
                (F, "ACCOUNTING_ENTRY_LINE", "CREDIT_AMOUNT"),
            ),
            checks=(
                ("journal_line", "debit_amount_present"),
                ("journal_line", "credit_amount_present"),
            ),
        ),
        RuleDefinition(
            "BALANCED-JOURNAL",
            "Journal debits equal credits by currency",
            "RECONCILIATION",
            "critical",
            "For every journal and transaction currency, total debits must equal total credits before posting; an imbalance requires correction or an explicitly controlled suspense entry.",
            ((F, "ACCOUNTING_ENTRY"), (F, "ACCOUNTING_ENTRY_LINE")),
            (
                (F, "ACCOUNTING_ENTRY_LINE", "DEBIT_AMOUNT"),
                (F, "ACCOUNTING_ENTRY_LINE", "CREDIT_AMOUNT"),
                (F, "ACCOUNTING_ENTRY_LINE", "TRANSACTION_CURRENCY_CODE"),
            ),
        ),
        RuleDefinition(
            "OPEN-PERIOD",
            "Ordinary posting uses an open accounting period",
            "ELIGIBILITY",
            "critical",
            "Ordinary journals may post only to an open accounting period; a closed-period adjustment requires separately approved reopening or adjustment authority.",
            ((F, "ACCOUNTING_ENTRY"), (F, "ACCOUNTING_PERIOD")),
            (
                (F, "ACCOUNTING_ENTRY", "ACCOUNTING_PERIOD_ID"),
                (F, "ACCOUNTING_PERIOD", "PERIOD_STATUS_CODE"),
            ),
        ),
        RuleDefinition(
            "POSTING-WINDOW",
            "Posting dates fall inside the assigned period",
            "CONSTRAINT",
            "high",
            "A journal posting date lies between the assigned accounting period's inclusive start and end dates; document dates do not override period boundaries.",
            attributes=(
                (F, "ACCOUNTING_ENTRY", "POSTING_DATE"),
                (F, "ACCOUNTING_PERIOD", "PERIOD_START_DATE"),
                (F, "ACCOUNTING_PERIOD", "PERIOD_END_DATE"),
            ),
        ),
        RuleDefinition(
            "LEDGER-REFERENCE",
            "Journal lines reference posting ledger accounts",
            "RELATIONSHIP",
            "high",
            "Each journal line references an existing ledger account eligible for posting on that date; summary accounts cannot receive ordinary transaction lines.",
            ((F, "GENERAL_LEDGER_ACCOUNT"), (F, "ACCOUNTING_ENTRY_LINE")),
            (
                (F, "ACCOUNTING_ENTRY_LINE", "GENERAL_LEDGER_ACCOUNT_ID"),
                (F, "GENERAL_LEDGER_ACCOUNT", "POSTING_ACCOUNT_INDICATOR"),
            ),
        ),
        RuleDefinition(
            "NONNEGATIVE-SIDES",
            "Debit and credit sides are non-negative",
            "CONSTRAINT",
            "high",
            "Debit and credit amounts must each be non-negative; reversals swap accounting sides and preserve the original journal reference rather than introducing negative sides.",
            attributes=(
                (F, "ACCOUNTING_ENTRY_LINE", "DEBIT_AMOUNT"),
                (F, "ACCOUNTING_ENTRY_LINE", "CREDIT_AMOUNT"),
            ),
        ),
        RuleDefinition(
            "CLOSING-BALANCE",
            "Closing balances follow the accounting movement",
            "CALCULATION",
            "critical",
            "For each account, period and balance currency, closing balance equals opening balance plus debit total minus credit total under the ledger's documented sign convention.",
            attributes=(
                (F, "FINANCIAL_BALANCE", "OPENING_BALANCE_AMOUNT"),
                (F, "FINANCIAL_BALANCE", "DEBIT_TOTAL_AMOUNT"),
                (F, "FINANCIAL_BALANCE", "CREDIT_TOTAL_AMOUNT"),
                (F, "FINANCIAL_BALANCE", "CLOSING_BALANCE_AMOUNT"),
            ),
        ),
        RuleDefinition(
            "ACCOUNT-CATEGORY",
            "Ledger categories follow the effective chart",
            "CLASSIFICATION",
            "medium",
            "Classify each ledger account using the chart-of-accounts category effective for the reporting period; retain prior categories for comparable historical statements.",
            attributes=((F, "GENERAL_LEDGER_ACCOUNT", "ACCOUNT_CATEGORY_CODE"),),
        ),
        RuleDefinition(
            "REPORTING-FX",
            "Reporting currency conversion uses the approved rate",
            "TRANSFORMATION",
            "high",
            "Translate transaction amounts with the approved currency rate and valuation date for that report; record the applied rate and rounding difference for reconciliation.",
            ((F, "CURRENCY"),),
        ),
    ),
    "hr": (
        RuleDefinition(
            "EMPLOYEE-ID-PRESENT",
            "Workforce records retain employee identity",
            "VALIDATION",
            "high",
            "Every workforce person record carries its employee-record identifier before joining capacity or employment reporting; agency workers retain an explicitly identified worker class.",
            checks=(("employee_record", "identifier_present"),),
        ),
        RuleDefinition(
            "EMPLOYEE-ID-UNIQUE",
            "Workforce record identities are unique",
            "CONSTRAINT",
            "high",
            "An employee-record identifier distinguishes one workforce person record; rehire history is effective-dated rather than assigned to another person's identity.",
            checks=(("employee_record", "identifier_unique"),),
        ),
        RuleDefinition(
            "EMPLOYEE-REFERENCE",
            "Employee records retain the personnel reference",
            "VALIDATION",
            "high",
            "Every monitored employee record includes its personnel reference so HR administration can trace the workforce record to the authoritative personnel system.",
            checks=(("employee_record", "employee_reference_present"),),
        ),
        RuleDefinition(
            "CAPACITY-ID",
            "Capacity observations retain their own identity",
            "VALIDATION",
            "medium",
            "Each workforce-capacity observation must carry its capacity-record identifier, enabling corrections without overwriting another planning observation.",
            checks=(("workforce_capacity", "identifier_present"),),
        ),
        RuleDefinition(
            "CONTRACT-DATES",
            "Employment periods end no earlier than they start",
            "CONSTRAINT",
            "high",
            "An employment agreement's end date cannot precede its effective start date; an absent end date denotes an ongoing agreement.",
        ),
        RuleDefinition(
            "ASSIGNED-POSITION",
            "Workforce assignments resolve to valid positions",
            "RELATIONSHIP",
            "high",
            "Each active workforce assignment references an existing position and workforce person for its effective interval; organizational moves preserve the earlier assignment.",
        ),
        RuleDefinition(
            "POSITION-UNIT",
            "Positions belong to an effective organization unit",
            "RELATIONSHIP",
            "medium",
            "Every position resolves to an organization unit effective during its occupied period; dissolved units cannot receive new assignments without an approved transition.",
        ),
        RuleDefinition(
            "WORKING-HOURS",
            "Contracted hours remain within the agreed schedule",
            "CONSTRAINT",
            "high",
            "Contracted working hours are non-negative and do not exceed the applicable full-time schedule unless a documented employment arrangement permits the exception.",
        ),
        RuleDefinition(
            "FTE",
            "Capacity derives from contracted working hours",
            "CALCULATION",
            "medium",
            "Workforce FTE equals contracted hours divided by the applicable full-time weekly hours; use the schedule effective on the reporting date and report unavailable denominators.",
        ),
        RuleDefinition(
            "WORKER-CLASS",
            "Worker classification follows the legal arrangement",
            "CLASSIFICATION",
            "high",
            "Classify workforce persons as employee, contingent worker or other approved class from the effective legal agreement, not from the system in which they first appear.",
        ),
        RuleDefinition(
            "PAYROLL-ROSTER",
            "Payroll participants reconcile to active agreements",
            "RECONCILIATION",
            "critical",
            "Each payroll-period participant reconciles to an eligible employment agreement or approved final payment; unexplained payments and omitted eligible workers require review.",
        ),
        RuleDefinition(
            "ABSENCE-ELIGIBILITY",
            "Absence approval respects contract and entitlement",
            "ELIGIBILITY",
            "medium",
            "Approve absence only within an applicable employment interval and available leave entitlement; emergency exceptions require a recorded authorization.",
        ),
    ),
    "it": (
        RuleDefinition(
            "APPLICATION-ID",
            "Applications retain portfolio identity",
            "VALIDATION",
            "high",
            "Every application portfolio record carries its application-register identifier before service dependencies are published; retired applications retain their historical identity.",
            checks=(("application_register", "identifier_present"),),
        ),
        RuleDefinition(
            "APPLICATION-ID-UNIQUE",
            "Application portfolio identities do not collide",
            "CONSTRAINT",
            "high",
            "An application-register identifier identifies one application record; migration aliases must point to that record rather than reuse another application's identity.",
            checks=(("application_register", "identifier_unique"),),
        ),
        RuleDefinition(
            "APPLICATION-CODE",
            "Application records include the assigned code",
            "VALIDATION",
            "medium",
            "Every monitored application registration includes its assigned application code so portfolio and service catalogues can resolve a stable business reference.",
            checks=(("application_register", "application_code_present"),),
        ),
        RuleDefinition(
            "SERVICE-ID",
            "Technology services retain catalogue identity",
            "VALIDATION",
            "high",
            "Each technology service catalogue record carries its service identifier before incident or service-level reporting can use it.",
            checks=(("service_catalogue", "identifier_present"),),
        ),
        RuleDefinition(
            "SERVICE-OWNER",
            "Active technology services have accountable ownership",
            "CONSTRAINT",
            "high",
            "An active technology service has an accountable service owner and support route; ownership gaps must be escalated before onboarding a new consumer.",
        ),
        RuleDefinition(
            "CONFIGURATION-SERVICE",
            "Managed configuration items resolve to supported services",
            "RELATIONSHIP",
            "high",
            "Each production configuration item resolves to an existing supported service or approved shared-platform scope; orphaned items remain visible for remediation.",
        ),
        RuleDefinition(
            "CHANGE-DEPLOYMENT",
            "Production deployments reference approved changes",
            "RELATIONSHIP",
            "critical",
            "Each production deployment references an approved change covering its application and environment; emergency deployment authority must be recorded retrospectively.",
        ),
        RuleDefinition(
            "INCIDENT-TIMES",
            "Incident resolution cannot precede detection",
            "CONSTRAINT",
            "medium",
            "A resolved technology incident's resolution time cannot precede its detection time; reopened incidents preserve previous resolution intervals.",
        ),
        RuleDefinition(
            "AVAILABILITY",
            "Service availability excludes only agreed downtime",
            "CALCULATION",
            "high",
            "Availability equals agreed service minutes minus unplanned unavailable minutes divided by agreed service minutes; planned exclusions must be contractually documented.",
        ),
        RuleDefinition(
            "SERVICE-CRITICALITY",
            "Service criticality follows business impact",
            "CLASSIFICATION",
            "high",
            "Classify technology service criticality from approved business-impact assessments, including dependencies and recovery objectives, rather than infrastructure size alone.",
        ),
        RuleDefinition(
            "INVENTORY-RECONCILE",
            "Discovered production components reconcile to inventory",
            "RECONCILIATION",
            "high",
            "Production-discovered components reconcile to the managed configuration inventory; unexplained additions and missing components require custody review.",
        ),
        RuleDefinition(
            "RELEASE-READINESS",
            "Production release requires recovery readiness",
            "ELIGIBILITY",
            "critical",
            "A production release is eligible only with tested recovery instructions, monitoring coverage and the required change approval; exceptions require accountable risk acceptance.",
        ),
    ),
    "re": (
        RuleDefinition(
            "TREATY-ID",
            "Reinsurance treaties retain contract identity",
            "VALIDATION",
            "critical",
            "Every reinsurance treaty record carries its treaty identifier before exposure allocation or recovery calculation uses the arrangement.",
            checks=(("reinsurance_treaty", "identifier_present"),),
        ),
        RuleDefinition(
            "TREATY-ID-UNIQUE",
            "Treaty record identities distinguish arrangements",
            "CONSTRAINT",
            "critical",
            "A treaty identifier identifies one arrangement record; renewals and amendments retain traceable succession rather than colliding with unrelated contracts.",
            checks=(("reinsurance_treaty", "identifier_unique"),),
        ),
        RuleDefinition(
            "TREATY-REFERENCE",
            "Treaties retain the signed contract reference",
            "VALIDATION",
            "high",
            "Every monitored treaty includes its signed contract reference, permitting allocated exposure and ceded transactions to trace back to agreed protection.",
            checks=(("reinsurance_treaty", "treaty_reference_present"),),
        ),
        RuleDefinition(
            "EXPOSURE-CURRENCY",
            "Treaty exposures state their valuation currency",
            "VALIDATION",
            "high",
            "Each treaty exposure amount records its valuation currency; mixed-currency exposures must not be summed before an approved conversion.",
            checks=(("treaty_exposure", "exposure_currency_present"),),
        ),
        RuleDefinition(
            "TREATY-PERIOD",
            "Treaty expiry follows inception",
            "CONSTRAINT",
            "high",
            "A treaty expiry date must be later than its inception date; runoff handling follows the signed contract terms rather than extending the coverage period.",
        ),
        RuleDefinition(
            "COUNTERPARTY",
            "Treaties identify approved counterparties",
            "RELATIONSHIP",
            "critical",
            "Each participating reinsurer resolves to an existing approved counterparty valid at placement, with participation shares traceable to the signed arrangement.",
        ),
        RuleDefinition(
            "COVERAGE-LAYER",
            "Coverage allocations identify the treaty layer",
            "RELATIONSHIP",
            "high",
            "Every exposure allocation references an existing treaty coverage layer applicable to its risk and effective date; unmatched allocations cannot create inferred protection.",
        ),
        RuleDefinition(
            "PARTICIPATION",
            "Layer participation stays within contracted capacity",
            "CONSTRAINT",
            "critical",
            "Participating shares on each placed treaty layer must not exceed 100 percent; unplaced capacity remains explicitly unprotected rather than allocated implicitly.",
        ),
        RuleDefinition(
            "CEDED-PREMIUM",
            "Ceded premiums follow the agreed participation",
            "CALCULATION",
            "high",
            "Calculate ceded premium from eligible original premium and contractual participation, applying the agreed commissions and adjustments for that reporting period.",
        ),
        RuleDefinition(
            "TREATY-CLASS",
            "Treaty classification follows the signed structure",
            "CLASSIFICATION",
            "medium",
            "Classify an arrangement as proportional or non-proportional using its signed settlement structure; mixed structures require separately identified layers.",
        ),
        RuleDefinition(
            "RECOVERY-BALANCE",
            "Recovery receivables reconcile to ceded claims",
            "RECONCILIATION",
            "critical",
            "Recovery receivables reconcile to approved ceded claims minus settled recoveries and agreed adjustments by treaty and currency; discrepancies require investigation.",
        ),
        RuleDefinition(
            "RECOVERABILITY",
            "Recoveries require covered and collectible losses",
            "ELIGIBILITY",
            "high",
            "Recognize a recoverable loss only when the treaty covers the event, attachment conditions are met and counterparty collectibility is assessed; retain disputed amounts separately.",
        ),
    ),
    "risk": (
        RuleDefinition(
            "RISK-ID",
            "Registered risks retain assessment identity",
            "VALIDATION",
            "high",
            "Every enterprise risk register entry carries its risk identifier before exposure or control reporting; merged risks retain links to their former identities.",
            checks=(("risk_register_entry", "identifier_present"),),
        ),
        RuleDefinition(
            "RISK-ID-UNIQUE",
            "Risk register identities distinguish assessments",
            "CONSTRAINT",
            "high",
            "A risk register identifier identifies only one registered risk record; separate risks must not share an identity merely because their titles match.",
            checks=(("risk_register_entry", "identifier_unique"),),
        ),
        RuleDefinition(
            "RISK-CATEGORY",
            "Registered risks record their category",
            "VALIDATION",
            "high",
            "Each monitored risk register entry records its risk category to support accountable routing and aggregation; unknown categories require explicit classification review.",
            checks=(("risk_register_entry", "risk_category_present"),),
        ),
        RuleDefinition(
            "EXPOSURE-UNIT",
            "Risk exposures state their measurement unit",
            "VALIDATION",
            "high",
            "Each risk exposure value records its measurement unit so amounts, ratios and event counts are not combined as equivalent observations.",
            checks=(("risk_exposure", "exposure_unit_present"),),
        ),
        RuleDefinition(
            "CONTROL-RISK",
            "Risk controls identify the risks they mitigate",
            "RELATIONSHIP",
            "high",
            "Every active risk control references a registered risk or approved control objective; a successful unrelated control test cannot imply mitigation of another risk.",
        ),
        RuleDefinition(
            "TEST-CONTROL",
            "Control assessments reference a defined control",
            "RELATIONSHIP",
            "high",
            "Every control assessment references the existing control and assessment scope effective on the test date; results must retain the tested control definition.",
        ),
        RuleDefinition(
            "LIMIT-BREACH",
            "Risk limit breaches require escalation",
            "CONSTRAINT",
            "critical",
            "An exposure exceeding its approved risk limit requires a recorded escalation and accountable response; a missing limit must not be interpreted as unlimited appetite.",
        ),
        RuleDefinition(
            "REMEDIATION-DATES",
            "Remediation deadlines follow accountable assignment",
            "CONSTRAINT",
            "medium",
            "A remediation target date must not precede action assignment; overdue work retains its original target and an explicit revised commitment.",
        ),
        RuleDefinition(
            "RESIDUAL-RISK",
            "Residual risk reflects demonstrated mitigation",
            "DERIVATION",
            "high",
            "Derive residual risk from assessed inherent risk and evidenced control effectiveness using the approved methodology; untested controls do not receive full mitigation credit.",
        ),
        RuleDefinition(
            "RISK-BAND",
            "Risk bands use the approved assessment matrix",
            "CLASSIFICATION",
            "high",
            "Classify assessed risk using the likelihood and impact matrix approved for that assessment date; preserve the method version for historical comparability.",
        ),
        RuleDefinition(
            "EXPOSURE-RECONCILE",
            "Aggregated risk reconciles to scoped exposures",
            "RECONCILIATION",
            "critical",
            "Reported aggregate risk reconciles to the included exposures and approved aggregation adjustments; exclusions and diversification effects must remain explainable.",
        ),
        RuleDefinition(
            "ACCEPTANCE-AUTHORITY",
            "Risk acceptance stays within delegated authority",
            "ELIGIBILITY",
            "critical",
            "Accept a residual risk only with an accountable approver within the applicable delegation and a review date; exceeded delegations require escalation.",
        ),
    ),
    "bank": (
        RuleDefinition(
            "ACCOUNT-ID",
            "Bank accounts retain servicing identity",
            "VALIDATION",
            "critical",
            "Every banking account record carries its bank-account identifier before balance, transaction or customer servicing processes use it.",
            checks=(("bank_account", "identifier_present"),),
        ),
        RuleDefinition(
            "ACCOUNT-ID-UNIQUE",
            "Bank account identities do not collide",
            "CONSTRAINT",
            "critical",
            "A bank-account identifier identifies one account record; merged source systems must reconcile aliases rather than overwrite another account's identity.",
            checks=(("bank_account", "identifier_unique"),),
        ),
        RuleDefinition(
            "ACCOUNT-CURRENCY",
            "Bank accounts state their denomination currency",
            "VALIDATION",
            "high",
            "Each monitored bank account records its denomination currency before balances or charges are interpreted; currency conversion does not change account denomination.",
            checks=(("bank_account", "currency_code_present"),),
        ),
        RuleDefinition(
            "MORTGAGE-PRINCIPAL",
            "Mortgage agreements record their principal",
            "VALIDATION",
            "high",
            "Each monitored mortgage contract explicitly records principal amount, including agreed zero where applicable; missing principal cannot be treated as zero exposure.",
            checks=(("mortgage_contract", "principal_amount_present"),),
        ),
        RuleDefinition(
            "ACCOUNT-HOLDER",
            "Bank accounts resolve to authorized customer relationships",
            "RELATIONSHIP",
            "critical",
            "Every active account resolves to existing authorized customer relationships, including joint-holder roles; a contact record alone does not establish account authority.",
        ),
        RuleDefinition(
            "PAYMENT-ACCOUNT",
            "Payment orders reference an eligible debit account",
            "RELATIONSHIP",
            "high",
            "Every outgoing payment order references an existing eligible debit account and beneficiary instruction; closed or blocked accounts cannot be inferred from free-text references.",
        ),
        RuleDefinition(
            "MATURITY",
            "Loan maturity follows contractual inception",
            "CONSTRAINT",
            "high",
            "A loan or mortgage maturity date follows its contractual inception date; restructuring retains the prior schedule and an approved successor agreement.",
        ),
        RuleDefinition(
            "PAYMENT-AMOUNT",
            "Payment orders respect authorized amounts",
            "CONSTRAINT",
            "high",
            "Payment amounts must be positive and within available funds or approved overdraft authority; exceptions require explicit authorization rather than negative payment values.",
        ),
        RuleDefinition(
            "INTEREST",
            "Accrued interest follows the contractual day-count basis",
            "CALCULATION",
            "high",
            "Calculate accrued interest from eligible balance, effective contractual rate and agreed day-count basis, retaining rate changes and rounding adjustments.",
        ),
        RuleDefinition(
            "PRODUCT-FAMILY",
            "Banking products use effective product classifications",
            "CLASSIFICATION",
            "medium",
            "Classify accounts and agreements with the approved banking product family effective on origination; later taxonomy changes must not rewrite historical origination classifications.",
        ),
        RuleDefinition(
            "ACCOUNT-MOVEMENT",
            "Closing bank balances reconcile to booked movements",
            "RECONCILIATION",
            "critical",
            "Closing account balance equals opening balance plus signed booked transactions and approved adjustments in account currency; pending payments remain separately identified.",
        ),
        RuleDefinition(
            "ONBOARDING",
            "Account activation requires completed onboarding",
            "ELIGIBILITY",
            "critical",
            "Activate a customer account only after required identity verification, product eligibility and onboarding approvals; exceptions require recorded compliance authority.",
        ),
    ),
    "life": (
        RuleDefinition(
            "POLICY-ID",
            "Life policies retain contract identity",
            "VALIDATION",
            "critical",
            "Every life policy record carries its life-policy identifier before premium, participant or benefit administration uses the contract.",
            ((P, "INSURANCE_POLICY"),),
            checks=(("life_policy", "identifier_present"),),
        ),
        RuleDefinition(
            "POLICY-ID-UNIQUE",
            "Life policy record identities distinguish contracts",
            "CONSTRAINT",
            "critical",
            "A life-policy identifier identifies one administered policy record; contract amendments retain their lineage rather than colliding with another contract.",
            ((P, "INSURANCE_POLICY"),),
            checks=(("life_policy", "identifier_unique"),),
        ),
        RuleDefinition(
            "PREMIUM-FREQUENCY",
            "Premium schedules state the agreed payment frequency",
            "VALIDATION",
            "high",
            "Each monitored premium schedule records its payment frequency so due installments can be derived from the agreed billing arrangement.",
            attributes=((P, "PREMIUM", "PAYMENT_FREQUENCY_CODE"),),
            checks=(("premium_schedule", "premium_frequency_present"),),
        ),
        RuleDefinition(
            "BENEFICIARY-REFERENCE",
            "Beneficiary nominations identify the nominated party",
            "VALIDATION",
            "critical",
            "Each monitored beneficiary nomination records its beneficiary reference; incomplete nominations require servicing follow-up rather than an invented beneficiary.",
            checks=(("beneficiary_nomination", "beneficiary_reference_present"),),
        ),
        RuleDefinition(
            "PARTICIPANT-PARTY",
            "Insured life participants resolve to existing Parties",
            "RELATIONSHIP",
            "critical",
            "Every insured life participant resolves to an existing Party with an effective insured role for the policy; a policyholder and insured person may legitimately differ.",
            ((P, "INSURED_PARTY"), (C, "PARTY")),
            ((P, "INSURED_PARTY", "PARTY_ID"), (C, "PARTY", "PARTY_ID")),
        ),
        RuleDefinition(
            "POLICY-PERIOD",
            "Life policy periods have ordered boundaries",
            "CONSTRAINT",
            "high",
            "An expiring life policy ends after its effective date; open-ended contracts keep an absent expiration rather than a fabricated maturity date.",
            attributes=(
                (P, "INSURANCE_POLICY", "EFFECTIVE_DATE"),
                (P, "INSURANCE_POLICY", "EXPIRATION_DATE"),
            ),
        ),
        RuleDefinition(
            "PREMIUM-NONNEGATIVE",
            "Scheduled life premiums are non-negative",
            "CONSTRAINT",
            "high",
            "Scheduled premium amounts are non-negative in the agreed premium currency; refunds and reversals are separate traceable transactions.",
            attributes=(
                (P, "PREMIUM", "PREMIUM_AMOUNT"),
                (P, "PREMIUM", "PREMIUM_CURRENCY_CODE"),
            ),
        ),
        RuleDefinition(
            "ALLOCATION-TOTAL",
            "Percentage beneficiary allocations total one hundred percent",
            "CONSTRAINT",
            "critical",
            "For a policy using percentage beneficiary nominations, effective allocations total 100 percent within each priority tier; incomplete allocations require clarification.",
        ),
        RuleDefinition(
            "ENTITLEMENT",
            "Pension entitlement uses eligible service and scheme terms",
            "CALCULATION",
            "high",
            "Calculate pension entitlement using eligible service, pensionable earnings and scheme terms effective for the accrual period; record transferred rights separately.",
        ),
        RuleDefinition(
            "BENEFIT-CLASS",
            "Life benefits follow the contractual benefit class",
            "CLASSIFICATION",
            "medium",
            "Classify covered life benefits as death, survival, disability or an approved pension benefit from the effective contract terms, not merely the claim intake label.",
        ),
        RuleDefinition(
            "PREMIUM-RECONCILE",
            "Life premium receivables reconcile to schedules",
            "RECONCILIATION",
            "critical",
            "Premium receivables reconcile to effective scheduled installments minus settled amounts and approved adjustments by policy and currency.",
            ((P, "INSURANCE_POLICY"), (P, "PREMIUM")),
        ),
        RuleDefinition(
            "SURRENDER-ELIGIBILITY",
            "Surrender decisions respect contractual eligibility",
            "ELIGIBILITY",
            "high",
            "Approve surrender only when the contract permits it and required identity, vesting and beneficiary restrictions have been reviewed; retain the calculation date and applicable charges.",
        ),
    ),
    "nonlife": (
        RuleDefinition(
            "POLICY-ID",
            "Non-Life policies retain contract identity",
            "VALIDATION",
            "critical",
            "Every Non-Life policy record carries its policy identifier before coverage, insured-object or claims processing uses the contract.",
            ((P, "INSURANCE_POLICY"),),
            checks=(("nonlife_policy", "identifier_present"),),
        ),
        RuleDefinition(
            "POLICY-ID-UNIQUE",
            "Non-Life policy record identities distinguish contracts",
            "CONSTRAINT",
            "critical",
            "A Non-Life policy identifier identifies one administered contract record; renewal lineage cannot reuse another contract's identity.",
            ((P, "INSURANCE_POLICY"),),
            checks=(("nonlife_policy", "identifier_unique"),),
        ),
        RuleDefinition(
            "CLAIM-REFERENCE",
            "Claims retain the notified claim reference",
            "VALIDATION",
            "high",
            "Every monitored claim record includes its claim reference so notifications, assessments, reserves and settlement communications can resolve the same claim.",
            attributes=((L, "CLAIM", "CLAIM_NUMBER"),),
            checks=(("claim_record", "claim_reference_present"),),
        ),
        RuleDefinition(
            "RESERVE-AMOUNT",
            "Claim reserves explicitly record the reserved amount",
            "VALIDATION",
            "high",
            "Every monitored case reserve records its amount, including an approved zero reserve; absence must not silently remove a claim from financial exposure reporting.",
            attributes=((L, "CLAIM_RESERVE", "RESERVE_AMOUNT"),),
            checks=(("claim_reserve", "case_reserve_present"),),
        ),
        RuleDefinition(
            "CLAIM-POLICY",
            "Claims reference an existing Insurance Policy",
            "RELATIONSHIP",
            "critical",
            "Each claim resolves to an existing insurance policy or an explicitly investigated unmatched-policy exception; a free-text policy number is not evidence of coverage.",
            ((L, "CLAIM"), (P, "INSURANCE_POLICY")),
            ((L, "CLAIM", "POLICY_ID"), (P, "INSURANCE_POLICY", "POLICY_ID")),
        ),
        RuleDefinition(
            "NOTIFICATION-DATE",
            "Claim notification does not precede the loss",
            "CONSTRAINT",
            "high",
            "The claim notification date must not precede its loss date; corrections retain the original notification event for audit and late-reporting review.",
            attributes=((L, "CLAIM", "NOTIFICATION_DATE"), (L, "CLAIM", "LOSS_DATE")),
        ),
        RuleDefinition(
            "COVERAGE-PERIOD",
            "Coverage periods lie within the policy period",
            "CONSTRAINT",
            "high",
            "Coverage start and end dates lie within the policy period unless a documented extension applies; open-ended boundaries follow the specific coverage terms.",
            attributes=(
                (P, "COVERAGE", "EFFECTIVE_DATE"),
                (P, "COVERAGE", "EXPIRATION_DATE"),
                (P, "INSURANCE_POLICY", "EFFECTIVE_DATE"),
                (P, "INSURANCE_POLICY", "EXPIRATION_DATE"),
            ),
        ),
        RuleDefinition(
            "EXPOSURE-COVERAGE",
            "Claim exposures identify the affected coverage",
            "RELATIONSHIP",
            "high",
            "Each claim exposure references an existing claim and coverage applicable to the insured event; multiple exposures remain separately attributable.",
            ((L, "CLAIM_EXPOSURE"), (P, "COVERAGE")),
            ((L, "CLAIM_EXPOSURE", "CLAIM_ID"), (L, "CLAIM_EXPOSURE", "COVERAGE_ID")),
        ),
        RuleDefinition(
            "INCURRED-LOSS",
            "Incurred claims reconcile to paid and outstanding amounts",
            "RECONCILIATION",
            "critical",
            "Incurred loss equals cumulative paid claims plus outstanding case reserves with explicitly recorded recoveries and adjustments, grouped by claim and valuation currency.",
            ((L, "CLAIM_PAYMENT"), (L, "CLAIM_RESERVE")),
            (
                (L, "CLAIM_PAYMENT", "PAYMENT_AMOUNT"),
                (L, "CLAIM_PAYMENT", "PAYMENT_CURRENCY_CODE"),
                (L, "CLAIM_RESERVE", "RESERVE_AMOUNT"),
                (L, "CLAIM_RESERVE", "RESERVE_CURRENCY_CODE"),
            ),
        ),
        RuleDefinition(
            "NET-PAYABLE",
            "Claim payable respects deductible and limit",
            "CALCULATION",
            "high",
            "Calculate payable claim value from approved covered loss after the contractual deductible, capped by the applicable limit; exceptions require a documented settlement authority.",
            attributes=(
                (P, "COVERAGE", "DEDUCTIBLE_AMOUNT"),
                (P, "COVERAGE", "COVERAGE_LIMIT_AMOUNT"),
                (L, "CLAIM_ASSESSMENT", "ASSESSED_VALUE_AMOUNT"),
            ),
        ),
        RuleDefinition(
            "LOSS-CLASS",
            "Insured losses use approved event classifications",
            "CLASSIFICATION",
            "medium",
            "Classify insured losses using the approved event and cause taxonomy effective for reporting; suspected fraud indicators route for review without declaring fraud as fact.",
            attributes=(
                (L, "CLAIM_EVENT", "EVENT_TYPE_CODE"),
                (L, "CLAIM_EVENT", "CAUSE_CODE"),
            ),
        ),
        RuleDefinition(
            "PAYMENT-APPROVAL",
            "Claim payments require an approved decision",
            "ELIGIBILITY",
            "critical",
            "Release a claim payment only for an approved claim decision, verified payee and available settlement authority; retain overrides and escalation evidence.",
            ((L, "CLAIM_PAYMENT"), (L, "CLAIM_ASSESSMENT")),
        ),
    ),
    "int": (
        RuleDefinition(
            "UNIT-ID",
            "International business units retain governance identity",
            "VALIDATION",
            "high",
            "Every international business-unit record carries its unit identifier before local Products or submissions are assigned to that governance scope.",
            checks=(("business_unit", "identifier_present"),),
        ),
        RuleDefinition(
            "UNIT-ID-UNIQUE",
            "International unit identities distinguish local scopes",
            "CONSTRAINT",
            "high",
            "A business-unit identifier identifies one unit record; organizational reorganizations preserve predecessor scope rather than reuse an unrelated unit identity.",
            checks=(("business_unit", "identifier_unique"),),
        ),
        RuleDefinition(
            "UNIT-CODE",
            "International units include the governed unit code",
            "VALIDATION",
            "high",
            "Every monitored international unit records its governed business-unit code so country and group reporting can resolve a stable scope reference.",
            checks=(("business_unit", "business_unit_code_present"),),
        ),
        RuleDefinition(
            "SUBMISSION-ID",
            "Country submissions retain a traceable submission identity",
            "VALIDATION",
            "high",
            "Every local reporting submission carries its submission identifier; corrected submissions remain distinguishable from the earlier submitted generation.",
            checks=(("local_reporting_submission", "identifier_present"),),
        ),
        RuleDefinition(
            "UNIT-ENTITY",
            "Business units reference an effective legal entity",
            "RELATIONSHIP",
            "high",
            "Each international business unit resolves to its governing legal entity for the effective reporting period; changes preserve the historical responsibility scope.",
        ),
        RuleDefinition(
            "SUBMISSION-SCOPE",
            "Country submissions identify their reporting unit and period",
            "RELATIONSHIP",
            "critical",
            "Each country reporting submission references an existing reporting unit and reporting period; a country label alone cannot establish accountable reporting scope.",
        ),
        RuleDefinition(
            "LOCAL-DEADLINE",
            "Submission deadlines use the applicable business calendar",
            "CONSTRAINT",
            "high",
            "A local submission deadline is evaluated against the jurisdiction's approved business calendar and timezone; holiday adjustments follow the specified reporting obligation.",
        ),
        RuleDefinition(
            "REGULATORY-PERIOD",
            "Local regulatory obligations have ordered validity dates",
            "CONSTRAINT",
            "high",
            "A local regulatory requirement's end date cannot precede its effective date; superseded requirements remain available to explain earlier submissions.",
        ),
        RuleDefinition(
            "GROUP-FX",
            "Group reporting translates local measures consistently",
            "TRANSFORMATION",
            "high",
            "Translate local-currency reporting measures with the group-approved rate and valuation date, retaining original amount, currency and rounding adjustments.",
        ),
        RuleDefinition(
            "COUNTRY-CLASS",
            "Country operations use effective jurisdiction classifications",
            "CLASSIFICATION",
            "medium",
            "Classify country operations using the approved jurisdiction and reporting region effective in the reporting period; historical regional changes must remain explainable.",
        ),
        RuleDefinition(
            "GROUP-RECONCILE",
            "Group totals reconcile to accepted country submissions",
            "RECONCILIATION",
            "critical",
            "Group reporting totals reconcile to accepted country submissions plus approved consolidation adjustments; rejected or superseded submissions are excluded explicitly.",
        ),
        RuleDefinition(
            "LOCAL-PRODUCT-ELIGIBILITY",
            "Regional products require local authorization",
            "ELIGIBILITY",
            "critical",
            "Offer a regional product in a country only when its local authorization and required regulatory conditions are effective; group approval alone does not authorize local distribution.",
        ),
    ),
}

# Reuse the exact shared logical identities implemented by the six country subjects.
_COUNTRY_REQUIREMENTS: tuple[tuple[BusinessRuleType, str, str], ...] = (
    (
        "CONSTRAINT",
        "identity uniqueness",
        "Retain one unambiguous record for each source identifier; duplicate technical identities must be resolved without merging unrelated business records",
    ),
    (
        "CLASSIFICATION",
        "exception classification",
        "Classify a record as requiring review whenever any of its governed characteristics is absent or invalid; retain the observed values rather than inventing replacements",
    ),
    (
        "RECONCILIATION",
        "source reconciliation",
        "Reconcile the governed characteristics with their originating record before reporting; duplicate source identifiers must not count twice and differences require an explainable exception",
    ),
    (
        "TRANSFORMATION",
        "controlled transformation",
        "Transform governed characteristics only through an agreed mapping that preserves their original meaning; retain source values when a mapping cannot be resolved",
    ),
    (
        "DERIVATION",
        "readiness derivation",
        "Derive reporting readiness from the presence and validity of all governed characteristics; an unresolved characteristic must leave the record in the exception population",
    ),
    (
        "ELIGIBILITY",
        "reporting eligibility",
        "Include a record in the trusted reporting population only after its governed characteristics have passed review; incomplete records remain available for remediation",
    ),
)
_BLUEPRINTS = {(item.domain_key, item.object_key): item for item in OBJECT_BLUEPRINTS}
for country in COUNTRIES:
    rules: list[RuleDefinition] = []
    for index, template in enumerate(country.templates):
        blueprint = _BLUEPRINTS[template]
        entity = (blueprint.model_code, blueprint.entity_code)
        attributes = tuple(
            (*entity, binding.logical_code) for binding in blueprint.attributes
        )
        field_names = ", ".join(binding.column_name for binding in blueprint.attributes)
        rule_type, purpose, requirement = _COUNTRY_REQUIREMENTS[index]
        for variant in range(2):
            rules.append(
                RuleDefinition(
                    f"{blueprint.object_key.upper()}-{'COMPLETE' if variant == 0 else 'CONTROL'}",
                    f"{country.name} {country.anchors[index]} {'completeness' if variant == 0 else purpose}",
                    "VALIDATION" if variant == 0 else rule_type,
                    "high" if variant == 0 else "medium",
                    f"For fictional {country.name} {country.emphasis}, "
                    + (
                        f"each {blueprint.table_name} record requires its technical identifier and governed characteristics ({field_names}) before trusted reporting; missing values remain explicit remediation exceptions."
                        if variant == 0
                        else f"{requirement}. This control applies to {blueprint.table_name} characteristics ({field_names}) in the country portfolio."
                    ),
                    (entity,),
                    attributes,
                    (
                        (
                            (
                                blueprint.table_name,
                                "identifier_present"
                                if variant == 0
                                else "identifier_unique",
                            ),
                        )
                        if index in {0, 2}
                        else ()
                    ),
                )
            )
    PORTFOLIOS[country.key] = tuple(rules)


def rule_key(domain: str, definition: RuleDefinition) -> str:
    return f"{PREFIX}{domain.upper()}-{definition.key}"


def validate_definitions() -> None:
    """Verify volume, stable references and real controlled values before any write."""
    from scripts.reference_logical_data_models import MODELS
    from scripts.seed_reference_data import DOMAINS

    if set(PORTFOLIOS) != {domain.key for domain in DOMAINS}:
        raise ValueError(
            "Business Rule portfolios must cover every reference Data Domain."
        )
    entity_keys = {
        (model.code, entity.code) for model in MODELS for entity in model.entities
    }
    attribute_keys = {
        (model.code, entity.code, attribute.code)
        for model in MODELS
        for entity in model.entities
        for attribute in entity.attributes
    }
    for domain, rules in PORTFOLIOS.items():
        if not 10 <= len(rules) <= 15:
            raise ValueError(f"Business Rule count outside 10–15 for {domain}.")
        for field in ("key", "name", "requirement"):
            if len({getattr(rule, field) for rule in rules}) != len(rules):
                raise ValueError(f"Duplicate Business Rule {field} for {domain}.")
        if (
            len({rule.rule_type for rule in rules}) < 5
            or len({rule.severity for rule in rules}) < 2
        ):
            raise ValueError(f"Business Rule portfolio lacks variety for {domain}.")
        for rule in rules:
            if (
                not rule.key
                or len(rule_key(domain, rule)) > 100
                or not rule.name.strip()
                or len(rule.name) > 255
                or len(rule.requirement) < 80
                or rule.rule_type not in get_args(BusinessRuleType)
                or rule.severity not in get_args(BusinessRuleSeverity)
                or not set(rule.entities) <= entity_keys
                or not set(rule.attributes) <= attribute_keys
                or any(
                    len(values) != len(set(values))
                    for values in (rule.entities, rule.attributes, rule.checks)
                )
            ):
                raise ValueError(
                    f"Invalid Business Rule definition {domain}/{rule.key}."
                )
