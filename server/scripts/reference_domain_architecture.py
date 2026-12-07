"""Curated operational subjects connecting each demo domain's business and implemented data.

Every binding is scoped to its Object and physical table. These declarations
replace the former generic text projections; they do not infer global name matches.
"""

from dataclasses import dataclass, replace

from app.logical_data_models.model import LogicalMappingType
from scripts.reference_catalog import COUNTRIES
from scripts.reference_unity_domain_catalogs import DOMAIN_PREFIXES, SOURCE_CODE


@dataclass(frozen=True)
class BusinessAttributeBinding:
    """Select the governed characteristic and its exact, context-specific implementation."""

    business_key: str
    logical_code: str
    column_name: str


@dataclass(frozen=True)
class ObjectBlueprint:
    """Place one business subject in a shared or domain-specific semantic model."""

    domain_key: str
    object_key: str
    table_name: str
    model_code: str
    entity_code: str
    mapping_type: LogicalMappingType
    attributes: tuple[BusinessAttributeBinding, ...]


# Published catalog assignments, rather than platform custody, establish each implementation domain.
SOURCE_CODES: dict[str, str] = {key: SOURCE_CODE for key in DOMAIN_PREFIXES}

MODEL_TITLES: dict[str, str] = {
    "WORKFORCE_LDM": "Workforce & Employment Logical Data Model",
    "TECHNOLOGY_LDM": "Technology Portfolio & Service Logical Data Model",
    "REINSURANCE_LDM": "Reinsurance Treaty & Recovery Logical Data Model",
    "RISK_CONTROL_LDM": "Enterprise Risk & Control Logical Data Model",
    "BANKING_LDM": "Banking Accounts, Lending & Payments Logical Data Model",
    "INTERNATIONAL_LDM": "International Organization & Reporting Logical Data Model",
}

OBJECT_BLUEPRINTS = (
    ObjectBlueprint(
        "customer",
        "profile",
        "customer_profile",
        "CUSTOMER_PARTY_LDM",
        "CUSTOMER",
        "EXACT",
        (
            BusinessAttributeBinding(
                "customer_id", "CUSTOMER_ID", "customer_reference"
            ),
            BusinessAttributeBinding(
                "segment", "CUSTOMER_SEGMENT_CODE", "segment_code"
            ),
            BusinessAttributeBinding("legal_name", "LEGAL_NAME", "legal_name"),
        ),
    ),
    ObjectBlueprint(
        "customer",
        "relationship",
        "party_role",
        "CUSTOMER_PARTY_LDM",
        "CUSTOMER_RELATIONSHIP",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "relationship_status", "RELATIONSHIP_STATUS", "lifecycle_status"
            ),
            BusinessAttributeBinding(
                "relationship_start", "START_DATE", "effective_from"
            ),
            BusinessAttributeBinding("status_reason", "STATUS_REASON", "status_reason"),
        ),
    ),
    ObjectBlueprint(
        "customer",
        "consent",
        "consent_record",
        "CUSTOMER_PARTY_LDM",
        "CONSENT",
        "EXACT",
        (
            BusinessAttributeBinding("purpose", "PURPOSE_CODE", "purpose_code"),
            BusinessAttributeBinding(
                "consent_status", "CONSENT_STATUS", "consent_status"
            ),
            BusinessAttributeBinding("captured_at", "CAPTURED_AT", "captured_at"),
        ),
    ),
    ObjectBlueprint(
        "customer",
        "preference",
        "contact_preference",
        "CUSTOMER_PARTY_LDM",
        "CONTACT_PREFERENCE",
        "EXACT",
        (
            BusinessAttributeBinding(
                "channel", "PREFERRED_CHANNEL", "preferred_channel"
            ),
            BusinessAttributeBinding(
                "language", "PREFERRED_LANGUAGE_CODE", "preferred_language_code"
            ),
            BusinessAttributeBinding("is_active", "ACTIVE_INDICATOR", "is_active"),
        ),
    ),
    ObjectBlueprint(
        "customer",
        "interaction",
        "interaction_history",
        "CUSTOMER_PARTY_LDM",
        "INTERACTION",
        "EXACT",
        (
            BusinessAttributeBinding("interaction_time", "OCCURRED_AT", "occurred_at"),
            BusinessAttributeBinding(
                "interaction_channel", "CHANNEL_CODE", "channel_code"
            ),
            BusinessAttributeBinding(
                "interaction_outcome", "OUTCOME_CODE", "outcome_code"
            ),
        ),
    ),
    ObjectBlueprint(
        "customer",
        "household",
        "household_relationship",
        "CUSTOMER_PARTY_LDM",
        "HOUSEHOLD",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "household_id", "HOUSEHOLD_ID", "household_reference"
            ),
            BusinessAttributeBinding(
                "household_type", "HOUSEHOLD_TYPE", "household_type"
            ),
            BusinessAttributeBinding(
                "membership_start", "MEMBERSHIP_START_DATE", "effective_from"
            ),
        ),
    ),
    ObjectBlueprint(
        "finance",
        "account",
        "ledger_account",
        "FINANCE_ACCOUNTING_LDM",
        "GENERAL_LEDGER_ACCOUNT",
        "EXACT",
        (
            BusinessAttributeBinding("account_code", "ACCOUNT_NUMBER", "account_code"),
            BusinessAttributeBinding(
                "account_class", "ACCOUNT_CATEGORY_CODE", "account_type"
            ),
            BusinessAttributeBinding("account_name", "ACCOUNT_NAME", "account_name"),
        ),
    ),
    ObjectBlueprint(
        "finance",
        "journal",
        "journal_entry",
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY",
        "EXACT",
        (
            BusinessAttributeBinding("journal_id", "ENTRY_NUMBER", "journal_number"),
            BusinessAttributeBinding("posting_date", "POSTING_DATE", "posting_date"),
            BusinessAttributeBinding(
                "journal_status", "POSTING_STATUS_CODE", "journal_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "finance",
        "line",
        "journal_line",
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY_LINE",
        "EXACT",
        (
            BusinessAttributeBinding("debit", "DEBIT_AMOUNT", "debit_amount"),
            BusinessAttributeBinding("credit", "CREDIT_AMOUNT", "credit_amount"),
            BusinessAttributeBinding(
                "transaction_currency",
                "TRANSACTION_CURRENCY_CODE",
                "transaction_currency",
            ),
        ),
    ),
    ObjectBlueprint(
        "finance",
        "period",
        "financial_period",
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_PERIOD",
        "EXACT",
        (
            BusinessAttributeBinding("period_end", "PERIOD_END_DATE", "period_end"),
            BusinessAttributeBinding(
                "period_state", "PERIOD_STATUS_CODE", "period_status"
            ),
            BusinessAttributeBinding(
                "period_start", "PERIOD_START_DATE", "period_start"
            ),
        ),
    ),
    ObjectBlueprint(
        "finance",
        "cost_centre",
        "cost_center",
        "FINANCE_ACCOUNTING_LDM",
        "COST_CENTRE",
        "EXACT",
        (
            BusinessAttributeBinding(
                "cost_code", "COST_CENTRE_CODE", "cost_center_code"
            ),
            BusinessAttributeBinding(
                "cost_name", "COST_CENTRE_NAME", "cost_center_name"
            ),
            BusinessAttributeBinding("valid_from", "EFFECTIVE_FROM_DATE", "valid_from"),
        ),
    ),
    ObjectBlueprint(
        "finance",
        "reconciliation",
        "account_reconciliation",
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNT_RECONCILIATION",
        "EXACT",
        (
            BusinessAttributeBinding(
                "difference", "DIFFERENCE_AMOUNT", "difference_amount"
            ),
            BusinessAttributeBinding(
                "reconciliation_status",
                "RECONCILIATION_STATUS",
                "reconciliation_status",
            ),
            BusinessAttributeBinding("reviewed_at", "REVIEWED_AT", "reviewed_at"),
        ),
    ),
    ObjectBlueprint(
        "hr",
        "worker",
        "employee_record",
        "WORKFORCE_LDM",
        "WORKFORCE_PERSON",
        "EXACT",
        (
            BusinessAttributeBinding(
                "worker_id", "WORKER_REFERENCE", "employee_reference"
            ),
            BusinessAttributeBinding(
                "worker_status", "EMPLOYMENT_STATUS", "employment_status"
            ),
            BusinessAttributeBinding("hire_date", "HIRE_DATE", "hire_date"),
        ),
    ),
    ObjectBlueprint(
        "hr",
        "contract",
        "employment_contract",
        "WORKFORCE_LDM",
        "EMPLOYMENT_AGREEMENT",
        "EXACT",
        (
            BusinessAttributeBinding("contract_start", "START_DATE", "start_date"),
            BusinessAttributeBinding("contract_hours", "WEEKLY_HOURS", "weekly_hours"),
            BusinessAttributeBinding("contract_type", "CONTRACT_TYPE", "contract_type"),
        ),
    ),
    ObjectBlueprint(
        "hr",
        "position",
        "position_record",
        "WORKFORCE_LDM",
        "POSITION",
        "EXACT",
        (
            BusinessAttributeBinding("position_code", "POSITION_CODE", "position_code"),
            BusinessAttributeBinding(
                "position_hours", "STANDARD_WEEKLY_HOURS", "standard_weekly_hours"
            ),
            BusinessAttributeBinding("job_family", "JOB_FAMILY", "job_family"),
        ),
    ),
    ObjectBlueprint(
        "hr",
        "assignment",
        "workforce_capacity",
        "WORKFORCE_LDM",
        "WORKFORCE_ASSIGNMENT",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "assignment_hours", "ASSIGNED_WEEKLY_HOURS", "assigned_weekly_hours"
            ),
            BusinessAttributeBinding("fte", "FTE_VALUE", "fte_value"),
            BusinessAttributeBinding(
                "capacity_period", "CAPACITY_PERIOD", "capacity_period"
            ),
        ),
    ),
    ObjectBlueprint(
        "hr",
        "absence",
        "absence_summary",
        "WORKFORCE_LDM",
        "ABSENCE",
        "EXACT",
        (
            BusinessAttributeBinding("absence_days", "WORKING_DAYS", "working_days"),
            BusinessAttributeBinding("absence_start", "START_DATE", "absence_start"),
            BusinessAttributeBinding(
                "absence_status", "ABSENCE_STATUS", "absence_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "hr",
        "skill",
        "skill_profile",
        "WORKFORCE_LDM",
        "SKILL_ASSESSMENT",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "proficiency", "PROFICIENCY_LEVEL", "proficiency_level"
            ),
            BusinessAttributeBinding("skill_code", "SKILL_CODE", "skill_code"),
            BusinessAttributeBinding("assessed_at", "ASSESSED_AT", "assessed_at"),
        ),
    ),
    ObjectBlueprint(
        "it",
        "application",
        "application_register",
        "TECHNOLOGY_LDM",
        "APPLICATION",
        "EXACT",
        (
            BusinessAttributeBinding(
                "application_id", "APPLICATION_CODE", "application_code"
            ),
            BusinessAttributeBinding(
                "application_state", "LIFECYCLE_STATE", "lifecycle_state"
            ),
            BusinessAttributeBinding(
                "business_capability", "BUSINESS_CAPABILITY", "business_capability"
            ),
        ),
    ),
    ObjectBlueprint(
        "it",
        "platform",
        "platform_inventory",
        "TECHNOLOGY_LDM",
        "PLATFORM",
        "EXACT",
        (
            BusinessAttributeBinding("platform_code", "PLATFORM_CODE", "platform_code"),
            BusinessAttributeBinding(
                "support_end", "SUPPORT_END_DATE", "support_end_date"
            ),
            BusinessAttributeBinding(
                "platform_version", "PLATFORM_VERSION", "platform_version"
            ),
        ),
    ),
    ObjectBlueprint(
        "it",
        "component",
        "infrastructure_component",
        "TECHNOLOGY_LDM",
        "CONFIGURATION_ITEM",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "component_id", "COMPONENT_CODE", "component_code"
            ),
            BusinessAttributeBinding(
                "environment", "ENVIRONMENT_CODE", "environment_code"
            ),
            BusinessAttributeBinding(
                "component_type", "COMPONENT_TYPE", "component_type"
            ),
        ),
    ),
    ObjectBlueprint(
        "it",
        "service",
        "service_catalogue",
        "TECHNOLOGY_LDM",
        "TECHNOLOGY_SERVICE",
        "EXACT",
        (
            BusinessAttributeBinding(
                "availability_target", "AVAILABILITY_TARGET", "availability_target"
            ),
            BusinessAttributeBinding(
                "availability_actual",
                "MEASURED_AVAILABILITY",
                "availability_percentage",
            ),
            BusinessAttributeBinding("service_code", "SERVICE_CODE", "service_code"),
        ),
    ),
    ObjectBlueprint(
        "it",
        "change",
        "change_record",
        "TECHNOLOGY_LDM",
        "TECHNOLOGY_CHANGE",
        "EXACT",
        (
            BusinessAttributeBinding("change_risk", "RISK_CLASS", "risk_class"),
            BusinessAttributeBinding(
                "change_reference", "CHANGE_REFERENCE", "change_reference"
            ),
            BusinessAttributeBinding("change_status", "CHANGE_STATUS", "change_status"),
        ),
    ),
    ObjectBlueprint(
        "it",
        "incident",
        "technology_incident",
        "TECHNOLOGY_LDM",
        "TECHNOLOGY_INCIDENT",
        "EXACT",
        (
            BusinessAttributeBinding(
                "restoration_minutes", "RESTORATION_MINUTES", "restoration_minutes"
            ),
            BusinessAttributeBinding(
                "incident_reference", "INCIDENT_REFERENCE", "incident_reference"
            ),
            BusinessAttributeBinding("severity", "SEVERITY_CODE", "severity_code"),
        ),
    ),
    ObjectBlueprint(
        "re",
        "treaty",
        "reinsurance_treaty",
        "REINSURANCE_LDM",
        "REINSURANCE_TREATY",
        "EXACT",
        (
            BusinessAttributeBinding(
                "treaty_id", "TREATY_REFERENCE", "treaty_reference"
            ),
            BusinessAttributeBinding(
                "treaty_start", "INCEPTION_DATE", "inception_date"
            ),
            BusinessAttributeBinding("treaty_status", "TREATY_STATUS", "treaty_status"),
        ),
    ),
    ObjectBlueprint(
        "re",
        "counterparty",
        "treaty_counterparty",
        "REINSURANCE_LDM",
        "REINSURER",
        "SPECIALIZATION",
        (
            BusinessAttributeBinding(
                "counterparty_code", "COUNTERPARTY_CODE", "counterparty_code"
            ),
            BusinessAttributeBinding("rating", "CREDIT_RATING", "credit_rating"),
            BusinessAttributeBinding(
                "domicile", "DOMICILE_COUNTRY", "domicile_country"
            ),
        ),
    ),
    ObjectBlueprint(
        "re",
        "coverage",
        "treaty_exposure",
        "REINSURANCE_LDM",
        "TREATY_LAYER",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "attachment", "ATTACHMENT_AMOUNT", "attachment_point"
            ),
            BusinessAttributeBinding("layer_limit", "LIMIT_AMOUNT", "limit_amount"),
            BusinessAttributeBinding(
                "exposure_currency", "EXPOSURE_CURRENCY", "exposure_currency"
            ),
        ),
    ),
    ObjectBlueprint(
        "re",
        "premium",
        "ceded_premium",
        "REINSURANCE_LDM",
        "CEDED_PREMIUM",
        "EXACT",
        (
            BusinessAttributeBinding(
                "premium_amount", "PREMIUM_AMOUNT", "premium_amount"
            ),
            BusinessAttributeBinding(
                "premium_period", "ACCOUNTING_PERIOD", "accounting_period"
            ),
            BusinessAttributeBinding(
                "premium_currency", "PREMIUM_CURRENCY", "premium_currency"
            ),
        ),
    ),
    ObjectBlueprint(
        "re",
        "claim",
        "ceded_claim",
        "REINSURANCE_LDM",
        "CEDED_CLAIM",
        "EXACT",
        (
            BusinessAttributeBinding("ceded_loss", "CEDED_AMOUNT", "ceded_amount"),
            BusinessAttributeBinding(
                "claim_reference", "CLAIM_REFERENCE", "claim_reference"
            ),
            BusinessAttributeBinding("claim_status", "CLAIM_STATUS", "claim_status"),
        ),
    ),
    ObjectBlueprint(
        "re",
        "recovery",
        "recovery_record",
        "REINSURANCE_LDM",
        "REINSURANCE_RECOVERY",
        "EXACT",
        (
            BusinessAttributeBinding(
                "recovery_amount", "RECOVERY_AMOUNT", "recovery_amount"
            ),
            BusinessAttributeBinding(
                "recovery_status", "RECOVERY_STATUS", "recovery_status"
            ),
            BusinessAttributeBinding(
                "recovery_currency", "RECOVERY_CURRENCY", "recovery_currency"
            ),
        ),
    ),
    ObjectBlueprint(
        "risk",
        "risk",
        "risk_register_entry",
        "RISK_CONTROL_LDM",
        "ENTERPRISE_RISK",
        "EXACT",
        (
            BusinessAttributeBinding("risk_id", "RISK_REFERENCE", "risk_reference"),
            BusinessAttributeBinding("risk_category", "RISK_CATEGORY", "risk_category"),
            BusinessAttributeBinding("risk_status", "RISK_STATUS", "risk_status"),
        ),
    ),
    ObjectBlueprint(
        "risk",
        "assessment",
        "risk_assessment",
        "RISK_CONTROL_LDM",
        "RISK_ASSESSMENT",
        "EXACT",
        (
            BusinessAttributeBinding(
                "likelihood", "LIKELIHOOD_SCORE", "likelihood_score"
            ),
            BusinessAttributeBinding("residual", "RESIDUAL_RATING", "residual_rating"),
            BusinessAttributeBinding(
                "assessment_date", "ASSESSMENT_DATE", "assessment_date"
            ),
        ),
    ),
    ObjectBlueprint(
        "risk",
        "control",
        "control_register",
        "RISK_CONTROL_LDM",
        "RISK_CONTROL",
        "EXACT",
        (
            BusinessAttributeBinding(
                "control_frequency", "CONTROL_FREQUENCY", "control_frequency"
            ),
            BusinessAttributeBinding(
                "control_nature", "CONTROL_NATURE", "control_nature"
            ),
            BusinessAttributeBinding(
                "control_reference", "CONTROL_REFERENCE", "control_reference"
            ),
        ),
    ),
    ObjectBlueprint(
        "risk",
        "test",
        "control_test_result",
        "RISK_CONTROL_LDM",
        "CONTROL_ASSESSMENT",
        "EXACT",
        (
            BusinessAttributeBinding("test_date", "TEST_DATE", "test_date"),
            BusinessAttributeBinding("test_result", "TEST_RESULT", "test_result"),
            BusinessAttributeBinding("sample_size", "SAMPLE_SIZE", "sample_size"),
        ),
    ),
    ObjectBlueprint(
        "risk",
        "incident",
        "operational_risk_incident",
        "RISK_CONTROL_LDM",
        "OPERATIONAL_INCIDENT",
        "EXACT",
        (
            BusinessAttributeBinding("loss", "LOSS_AMOUNT", "loss_amount"),
            BusinessAttributeBinding(
                "incident_category", "INCIDENT_CATEGORY", "incident_category"
            ),
            BusinessAttributeBinding(
                "resolution_status", "RESOLUTION_STATUS", "resolution_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "risk",
        "action",
        "remediation_action",
        "RISK_CONTROL_LDM",
        "REMEDIATION_ACTION",
        "EXACT",
        (
            BusinessAttributeBinding("due_date", "DUE_DATE", "due_date"),
            BusinessAttributeBinding(
                "action_reference", "ACTION_REFERENCE", "action_reference"
            ),
            BusinessAttributeBinding(
                "completion_status", "COMPLETION_STATUS", "completion_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "bank",
        "account",
        "bank_account",
        "BANKING_LDM",
        "BANK_ACCOUNT",
        "EXACT",
        (
            BusinessAttributeBinding(
                "account_ref", "ACCOUNT_REFERENCE", "account_reference"
            ),
            BusinessAttributeBinding(
                "account_currency", "CURRENCY_CODE", "currency_code"
            ),
            BusinessAttributeBinding(
                "account_status", "ACCOUNT_STATUS", "account_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "bank",
        "savings",
        "savings_plan",
        "BANKING_LDM",
        "SAVINGS_ACCOUNT",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "savings_rate", "ANNUAL_INTEREST_RATE", "annual_interest_rate"
            ),
            BusinessAttributeBinding("notice_days", "NOTICE_DAYS", "notice_days"),
            BusinessAttributeBinding(
                "savings_reference", "PLAN_CODE", "savings_plan_code"
            ),
        ),
    ),
    ObjectBlueprint(
        "bank",
        "mortgage",
        "mortgage_contract",
        "BANKING_LDM",
        "MORTGAGE",
        "EXACT",
        (
            BusinessAttributeBinding(
                "principal", "PRINCIPAL_AMOUNT", "principal_amount"
            ),
            BusinessAttributeBinding(
                "collateral_value", "COLLATERAL_VALUE", "collateral_value"
            ),
            BusinessAttributeBinding(
                "ltv", "LOAN_TO_VALUE_PERCENTAGE", "loan_to_value_percentage"
            ),
        ),
    ),
    ObjectBlueprint(
        "bank",
        "loan",
        "loan_account",
        "BANKING_LDM",
        "LOAN_ACCOUNT",
        "EXACT",
        (
            BusinessAttributeBinding(
                "outstanding", "OUTSTANDING_AMOUNT", "outstanding_amount"
            ),
            BusinessAttributeBinding(
                "loan_reference", "LOAN_REFERENCE", "loan_reference"
            ),
            BusinessAttributeBinding(
                "repayment_status", "REPAYMENT_STATUS", "repayment_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "bank",
        "payment",
        "payment_order",
        "BANKING_LDM",
        "PAYMENT_ORDER",
        "EXACT",
        (
            BusinessAttributeBinding(
                "payment_amount", "PAYMENT_AMOUNT", "payment_amount"
            ),
            BusinessAttributeBinding(
                "payment_reference", "PAYMENT_REFERENCE", "payment_reference"
            ),
            BusinessAttributeBinding(
                "payment_status", "PAYMENT_STATUS", "payment_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "bank",
        "transaction",
        "account_transaction",
        "BANKING_LDM",
        "BANK_TRANSACTION",
        "EXACT",
        (
            BusinessAttributeBinding("value_date", "VALUE_DATE", "value_date"),
            BusinessAttributeBinding(
                "transaction_reference",
                "TRANSACTION_REFERENCE",
                "transaction_reference",
            ),
            BusinessAttributeBinding(
                "transaction_amount", "TRANSACTION_AMOUNT", "transaction_amount"
            ),
        ),
    ),
    ObjectBlueprint(
        "life",
        "policy",
        "life_policy",
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "SPECIALIZATION",
        (
            BusinessAttributeBinding(
                "policy_number", "POLICY_NUMBER", "policy_reference"
            ),
            BusinessAttributeBinding(
                "policy_start", "EFFECTIVE_DATE", "inception_date"
            ),
            BusinessAttributeBinding(
                "policy_status", "POLICY_STATUS_CODE", "policy_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "life",
        "participant",
        "policy_participant",
        "POLICY_CONTRACT_LDM",
        "INSURED_PARTY",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "participant_role", "INSURED_ROLE_CODE", "participant_role"
            ),
            BusinessAttributeBinding(
                "participant_start", "EFFECTIVE_FROM_DATE", "effective_from"
            ),
            BusinessAttributeBinding(
                "participant_status", "PARTICIPANT_STATUS", "participant_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "life",
        "coverage",
        "policy_coverage",
        "POLICY_CONTRACT_LDM",
        "LIFE_COVERAGE",
        "EXACT",
        (
            BusinessAttributeBinding("sum_assured", "SUM_ASSURED", "insured_benefit"),
            BusinessAttributeBinding(
                "coverage_end", "EXPIRATION_DATE", "expiration_date"
            ),
            BusinessAttributeBinding(
                "benefit_currency", "BENEFIT_CURRENCY", "benefit_currency"
            ),
        ),
    ),
    ObjectBlueprint(
        "life",
        "premium",
        "premium_schedule",
        "POLICY_CONTRACT_LDM",
        "PREMIUM",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "monthly_premium", "MONTHLY_PREMIUM_AMOUNT", "monthly_amount"
            ),
            BusinessAttributeBinding(
                "annual_premium", "ANNUAL_PREMIUM_AMOUNT", "annualized_amount"
            ),
            BusinessAttributeBinding(
                "premium_frequency", "PAYMENT_FREQUENCY_CODE", "premium_frequency"
            ),
        ),
    ),
    ObjectBlueprint(
        "life",
        "nomination",
        "beneficiary_nomination",
        "POLICY_CONTRACT_LDM",
        "BENEFICIARY_NOMINATION",
        "EXACT",
        (
            BusinessAttributeBinding(
                "share", "ALLOCATION_PERCENTAGE", "allocation_percentage"
            ),
            BusinessAttributeBinding(
                "beneficiary_reference",
                "BENEFICIARY_REFERENCE",
                "beneficiary_reference",
            ),
            BusinessAttributeBinding(
                "nomination_status", "NOMINATION_STATUS", "nomination_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "life",
        "entitlement",
        "benefit_entitlement",
        "POLICY_CONTRACT_LDM",
        "PENSION_ENTITLEMENT",
        "SPECIALIZATION",
        (
            BusinessAttributeBinding(
                "pension_amount", "ANNUAL_PENSION_AMOUNT", "annual_pension_amount"
            ),
            BusinessAttributeBinding(
                "benefit_start", "BENEFIT_START_DATE", "benefit_start"
            ),
            BusinessAttributeBinding(
                "benefit_status", "BENEFIT_STATUS", "benefit_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "nonlife",
        "policy",
        "nonlife_policy",
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "SPECIALIZATION",
        (
            BusinessAttributeBinding(
                "policy_number", "POLICY_NUMBER", "policy_reference"
            ),
            BusinessAttributeBinding("renewal_date", "RENEWAL_DATE", "renewal_date"),
            BusinessAttributeBinding(
                "policy_status", "POLICY_STATUS_CODE", "policy_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "nonlife",
        "insured_object",
        "insured_object",
        "POLICY_CONTRACT_LDM",
        "INSURED_OBJECT",
        "SPECIALIZATION",
        (
            BusinessAttributeBinding(
                "object_ref", "OBJECT_REFERENCE", "object_reference"
            ),
            BusinessAttributeBinding(
                "insured_value", "INSURED_VALUE_AMOUNT", "insured_value"
            ),
            BusinessAttributeBinding("object_status", "OBJECT_STATUS", "object_status"),
        ),
    ),
    ObjectBlueprint(
        "nonlife",
        "coverage",
        "coverage_record",
        "POLICY_CONTRACT_LDM",
        "COVERAGE",
        "SPECIALIZATION",
        (
            BusinessAttributeBinding(
                "limit", "COVERAGE_LIMIT_AMOUNT", "coverage_limit"
            ),
            BusinessAttributeBinding(
                "deductible", "DEDUCTIBLE_AMOUNT", "deductible_amount"
            ),
            BusinessAttributeBinding(
                "coverage_currency", "COVERAGE_CURRENCY_CODE", "coverage_currency"
            ),
        ),
    ),
    ObjectBlueprint(
        "nonlife",
        "claim",
        "claim_record",
        "CLAIMS_LDM",
        "CLAIM",
        "SPECIALIZATION",
        (
            BusinessAttributeBinding("loss_date", "LOSS_DATE", "loss_date"),
            BusinessAttributeBinding(
                "claim_status", "CLAIM_STATUS_CODE", "claim_status"
            ),
            BusinessAttributeBinding(
                "claim_reference", "CLAIM_NUMBER", "claim_reference"
            ),
        ),
    ),
    ObjectBlueprint(
        "nonlife",
        "reserve",
        "claim_reserve",
        "CLAIMS_LDM",
        "CLAIM_RESERVE",
        "PARTIAL",
        (
            BusinessAttributeBinding(
                "outstanding_reserve", "RESERVE_AMOUNT", "case_reserve"
            ),
            BusinessAttributeBinding(
                "expense_reserve", "EXPENSE_RESERVE_AMOUNT", "expense_reserve"
            ),
            BusinessAttributeBinding(
                "reserve_currency", "RESERVE_CURRENCY_CODE", "reserve_currency"
            ),
        ),
    ),
    ObjectBlueprint(
        "nonlife",
        "payment",
        "claim_payment",
        "CLAIMS_LDM",
        "CLAIM_PAYMENT",
        "EXACT",
        (
            BusinessAttributeBinding("paid", "PAYMENT_AMOUNT", "payment_amount"),
            BusinessAttributeBinding("payment_date", "PAYMENT_DATE", "payment_date"),
            BusinessAttributeBinding(
                "payment_status", "PAYMENT_STATUS_CODE", "payment_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "int",
        "unit",
        "business_unit",
        "INTERNATIONAL_LDM",
        "BUSINESS_UNIT",
        "EXACT",
        (
            BusinessAttributeBinding(
                "unit_code", "BUSINESS_UNIT_CODE", "business_unit_code"
            ),
            BusinessAttributeBinding("unit_state", "UNIT_STATUS", "local_status"),
            BusinessAttributeBinding(
                "unit_name", "BUSINESS_UNIT_NAME", "business_unit_name"
            ),
        ),
    ),
    ObjectBlueprint(
        "int",
        "entity",
        "legal_entity_reference",
        "CUSTOMER_PARTY_LDM",
        "LEGAL_ENTITY",
        "SPECIALIZATION",
        (
            BusinessAttributeBinding(
                "entity_ref", "LEGAL_ENTITY_CODE", "legal_entity_code"
            ),
            BusinessAttributeBinding(
                "domicile", "DOMICILE_COUNTRY", "domicile_country"
            ),
            BusinessAttributeBinding(
                "entity_name", "LEGAL_ENTITY_NAME", "legal_entity_name"
            ),
        ),
    ),
    ObjectBlueprint(
        "int",
        "operation",
        "regional_operation",
        "INTERNATIONAL_LDM",
        "COUNTRY_OPERATION",
        "EXACT",
        (
            BusinessAttributeBinding("country", "COUNTRY_CODE", "operating_country"),
            BusinessAttributeBinding(
                "currency", "REPORTING_CURRENCY", "local_reporting_currency"
            ),
            BusinessAttributeBinding(
                "operation_code", "OPERATION_CODE", "operation_code"
            ),
        ),
    ),
    ObjectBlueprint(
        "int",
        "product",
        "regional_product",
        "INTERNATIONAL_LDM",
        "REGIONAL_PRODUCT",
        "EXACT",
        (
            BusinessAttributeBinding(
                "product_code", "PRODUCT_REFERENCE", "local_product_code"
            ),
            BusinessAttributeBinding(
                "product_market", "MARKET_COUNTRY", "market_country"
            ),
            BusinessAttributeBinding(
                "product_status", "PRODUCT_STATUS", "local_product_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "int",
        "requirement",
        "regulatory_requirement",
        "INTERNATIONAL_LDM",
        "REGULATORY_REQUIREMENT",
        "EXACT",
        (
            BusinessAttributeBinding(
                "requirement_date", "EFFECTIVE_FROM_DATE", "effective_from"
            ),
            BusinessAttributeBinding(
                "requirement_code", "REQUIREMENT_CODE", "requirement_code"
            ),
            BusinessAttributeBinding(
                "compliance_status", "COMPLIANCE_STATUS", "compliance_status"
            ),
        ),
    ),
    ObjectBlueprint(
        "int",
        "submission",
        "local_reporting_submission",
        "INTERNATIONAL_LDM",
        "REPORTING_SUBMISSION",
        "EXACT",
        (
            BusinessAttributeBinding(
                "submission_period", "REPORTING_PERIOD", "reporting_period"
            ),
            BusinessAttributeBinding("report_code", "REPORT_CODE", "report_code"),
            BusinessAttributeBinding(
                "submission_status", "SUBMISSION_STATUS", "submission_status"
            ),
        ),
    ),
)

# Meaningful operational enrichments, validated against the technical inventory before any write.
PHYSICAL_ENRICHMENTS: dict[str, list[tuple[str, str]]] = {
    "customer_profile": [
        ("party_reference", "VARCHAR(64)"),
        ("given_name", "VARCHAR(100)"),
        ("family_name", "VARCHAR(100)"),
        ("date_of_birth", "DATE"),
        ("preferred_language_code", "CHAR(2)"),
    ],
    "customer_segment": [("customer_reference", "VARCHAR(64)")],
    "party_role": [
        ("party_reference", "VARCHAR(64)"),
        ("customer_reference", "VARCHAR(64)"),
    ],
    "contact_preference": [
        ("customer_reference", "VARCHAR(64)"),
        ("preferred_channel", "VARCHAR(30)"),
        ("preferred_language_code", "CHAR(2)"),
    ],
    "household_relationship": [
        ("household_reference", "VARCHAR(64)"),
        ("from_party_reference", "VARCHAR(64)"),
        ("to_party_reference", "VARCHAR(64)"),
    ],
    "customer_address": [
        ("party_reference", "VARCHAR(64)"),
        ("valid_from", "DATE"),
        ("valid_to", "DATE"),
    ],
    "legal_entity_reference": [
        ("party_reference", "VARCHAR(64)"),
        ("domicile_country", "CHAR(2)"),
    ],
    "position_record": [("standard_weekly_hours", "DECIMAL(5,2)")],
    "workforce_capacity": [
        ("worker_reference", "VARCHAR(50)"),
        ("position_code", "VARCHAR(40)"),
        ("assigned_weekly_hours", "DECIMAL(7,2)"),
    ],
    "platform_inventory": [("support_end_date", "DATE")],
    "infrastructure_component": [("environment_code", "VARCHAR(20)")],
    "service_level_measure": [("service_code", "VARCHAR(50)")],
    "change_record": [("risk_class", "VARCHAR(30)")],
    "technology_incident": [
        ("restoration_minutes", "INTEGER"),
        ("service_code", "VARCHAR(50)"),
    ],
    "ceded_premium": [("accounting_period", "VARCHAR(20)")],
    "risk_assessment": [
        ("risk_reference", "VARCHAR(60)"),
        ("likelihood_score", "DECIMAL(7,4)"),
    ],
    "control_register": [
        ("risk_reference", "VARCHAR(60)"),
        ("control_nature", "VARCHAR(30)"),
    ],
    "control_test_result": [("control_reference", "VARCHAR(60)")],
    "operational_risk_incident": [
        ("risk_reference", "VARCHAR(60)"),
        ("loss_amount", "DECIMAL(18,2)"),
        ("loss_currency", "CHAR(3)"),
    ],
    "savings_plan": [
        ("account_reference", "VARCHAR(60)"),
        ("annual_interest_rate", "DECIMAL(7,5)"),
        ("notice_days", "INTEGER"),
    ],
    "mortgage_contract": [
        ("collateral_value", "DECIMAL(18,2)"),
        ("loan_to_value_percentage", "DECIMAL(7,3)"),
    ],
    "account_transaction": [
        ("account_reference", "VARCHAR(60)"),
        ("value_date", "DATE"),
    ],
    "life_policy": [("party_reference", "VARCHAR(64)")],
    "nonlife_policy": [("party_reference", "VARCHAR(64)"), ("expiration_date", "DATE")],
    "policy_participant": [("policy_id", "BIGINT")],
    "premium_schedule": [
        ("premium_currency", "CHAR(3)"),
        ("monthly_amount", "DECIMAL(18,2)"),
        ("annualized_amount", "DECIMAL(18,2)"),
    ],
    "benefit_entitlement": [("annual_pension_amount", "DECIMAL(18,2)")],
    "claim_record": [("policy_id", "BIGINT")],
    "claim_payment": [("claim_id", "BIGINT"), ("payment_currency", "CHAR(3)")],
    "journal_entry": [("accounting_period_id", "BIGINT")],
    "journal_line": [
        ("accounting_entry_id", "BIGINT"),
        ("general_ledger_account_id", "BIGINT"),
    ],
    "ledger_account": [("legal_entity_code", "VARCHAR(50)")],
    "regional_operation": [
        ("operating_country", "CHAR(2)"),
        ("local_reporting_currency", "CHAR(3)"),
    ],
    "regional_product": [("market_country", "CHAR(2)")],
    "coverage_record": [("effective_date", "DATE"), ("expiration_date", "DATE")],
    "insured_incident": [("cause_code", "VARCHAR(40)")],
}

# Additional subjects support concrete servicing, lifecycle, claimant and currency use cases.
ADDITIONAL_TABLES: dict[
    str, list[tuple[str, int, str, tuple[tuple[str, str], ...]]]
] = {
    "customer": [
        (
            "contact_point",
            0,
            "A party communication endpoint used by customer servicing, distinct from a preference or "
            "consent.",
            (
                ("party_reference", "VARCHAR(64)"),
                ("channel_code", "VARCHAR(30)"),
                ("contact_value", "VARCHAR(180)"),
                ("verified_at", "DATETIME"),
                ("is_active", "BOOLEAN"),
            ),
        )
    ],
    "life": [
        (
            "policy_status_history",
            0,
            "Recorded policy lifecycle transitions with their effective dates and reasons.",
            (
                ("policy_id", "BIGINT"),
                ("status_code", "VARCHAR(30)"),
                ("status_reason", "VARCHAR(100)"),
                ("effective_at", "DATETIME"),
                ("sequence_number", "INTEGER"),
            ),
        )
    ],
    "nonlife": [
        (
            "claim_party",
            1,
            "Parties in a recorded claimant role on a claim; a policy participant is not assumed to be a "
            "claimant.",
            (
                ("claim_id", "BIGINT"),
                ("party_reference", "VARCHAR(64)"),
                ("claimant_role", "VARCHAR(40)"),
                ("reported_at", "DATETIME"),
                ("claimant_status", "VARCHAR(30)"),
            ),
        ),
        (
            "claim_exposure",
            1,
            "The insured coverage and object to which a reported claim exposure applies.",
            (
                ("claim_id", "BIGINT"),
                ("coverage_id", "BIGINT"),
                ("object_reference", "VARCHAR(80)"),
                ("exposure_amount", "DECIMAL(18,2)"),
                ("exposure_currency", "CHAR(3)"),
            ),
        ),
    ],
    "finance": [
        (
            "currency_reference",
            0,
            "ISO currency reference meanings used by financial reporting and cross-domain monetary "
            "amounts.",
            (
                ("currency_code", "CHAR(3)"),
                ("currency_name", "VARCHAR(80)"),
                ("minor_unit_digits", "INTEGER"),
                ("valid_from", "DATE"),
                ("valid_to", "DATE"),
            ),
        )
    ],
}

# Existing shared semantic identities remain stable; each field has an explicitly scoped implementation.
type PhysicalField = tuple[str, str, str]
type CoreSubject = tuple[
    str, str, str, str, LogicalMappingType, str, tuple[PhysicalField, ...]
]

CORE_SUBJECTS: tuple[CoreSubject, ...] = (
    (
        "CUSTOMER_PARTY_LDM",
        "PARTY",
        "customer",
        "customer_profile",
        "PARTIAL",
        "PARTY_ID",
        (
            ("PARTY_ID", "party_reference", "VARCHAR(64)"),
            ("PARTY_TYPE_CODE", "party_type", "VARCHAR(40)"),
            ("PARTY_STATUS_CODE", "party_status", "VARCHAR(30)"),
            ("LEGAL_NAME", "legal_name", "VARCHAR(180)"),
            ("DISPLAY_NAME", "display_name", "VARCHAR(180)"),
            ("COUNTRY_CODE", "country_code", "CHAR(2)"),
        ),
    ),
    (
        "CUSTOMER_PARTY_LDM",
        "NATURAL_PERSON",
        "customer",
        "customer_profile",
        "SPECIALIZATION",
        "PARTY_ID",
        (
            ("PARTY_ID", "party_reference", "VARCHAR(64)"),
            ("GIVEN_NAME", "given_name", "VARCHAR(100)"),
            ("FAMILY_NAME", "family_name", "VARCHAR(100)"),
            ("DATE_OF_BIRTH", "date_of_birth", "DATE"),
        ),
    ),
    (
        "CUSTOMER_PARTY_LDM",
        "LEGAL_ENTITY",
        "int",
        "legal_entity_reference",
        "SPECIALIZATION",
        "PARTY_ID",
        (
            ("PARTY_ID", "party_reference", "VARCHAR(64)"),
            ("LEGAL_ENTITY_CODE", "legal_entity_code", "VARCHAR(50)"),
            ("LEGAL_ENTITY_NAME", "legal_entity_name", "VARCHAR(140)"),
            ("DOMICILE_COUNTRY", "domicile_country", "CHAR(2)"),
        ),
    ),
    (
        "CUSTOMER_PARTY_LDM",
        "CUSTOMER",
        "customer",
        "customer_profile",
        "EXACT",
        "CUSTOMER_ID",
        (
            ("CUSTOMER_STATUS_CODE", "party_status", "VARCHAR(30)"),
            ("SERVICING_COUNTRY_CODE", "country_code", "CHAR(2)"),
            ("CUSTOMER_ID", "customer_reference", "VARCHAR(64)"),
            ("PARTY_ID", "party_reference", "VARCHAR(64)"),
            ("PREFERRED_LANGUAGE_CODE", "preferred_language_code", "CHAR(2)"),
            ("LEGAL_NAME", "legal_name", "VARCHAR(180)"),
        ),
    ),
    (
        "CUSTOMER_PARTY_LDM",
        "PARTY_IDENTIFIER",
        "customer",
        "customer_identifier",
        "EXACT",
        "PARTY_IDENTIFIER_RECORD_ID",
        (
            ("IDENTIFIER_TYPE_CODE", "identifier_type", "VARCHAR(40)"),
            ("IDENTIFIER_VALUE", "identifier_value", "VARCHAR(100)"),
            ("ISSUER_COUNTRY_CODE", "issuer_code", "VARCHAR(40)"),
            ("VALID_FROM_DATE", "valid_from", "DATE"),
            ("VALID_TO_DATE", "valid_to", "DATE"),
            ("PARTY_IDENTIFIER_RECORD_ID", "customer_identifier_id", "BIGINT"),
        ),
    ),
    (
        "CUSTOMER_PARTY_LDM",
        "CONTACT_POINT",
        "customer",
        "contact_point",
        "EXACT",
        "CONTACT_POINT_ID",
        (
            ("CONTACT_POINT_ID", "contact_point_id", "BIGINT"),
            ("PARTY_ID", "party_reference", "VARCHAR(64)"),
            ("CHANNEL_CODE", "channel_code", "VARCHAR(30)"),
            ("CONTACT_VALUE", "contact_value", "VARCHAR(180)"),
        ),
    ),
    (
        "CUSTOMER_PARTY_LDM",
        "ADDRESS",
        "customer",
        "customer_address",
        "EXACT",
        "ADDRESS_ID",
        (
            ("ADDRESS_TYPE_CODE", "address_type", "VARCHAR(40)"),
            ("ADDRESS_LINE", "address_line", "VARCHAR(240)"),
            ("POSTAL_CODE", "postal_code", "VARCHAR(20)"),
            ("MUNICIPALITY_NAME", "municipality", "VARCHAR(100)"),
            ("COUNTRY_CODE", "country_code", "CHAR(2)"),
            ("ADDRESS_ID", "customer_address_id", "BIGINT"),
            ("PARTY_ID", "party_reference", "VARCHAR(64)"),
            ("VALID_FROM_DATE", "valid_from", "DATE"),
            ("VALID_TO_DATE", "valid_to", "DATE"),
        ),
    ),
    (
        "CUSTOMER_PARTY_LDM",
        "PARTY_RELATIONSHIP",
        "customer",
        "household_relationship",
        "PARTIAL",
        "PARTY_RELATIONSHIP_ID",
        (
            ("PARTY_RELATIONSHIP_ID", "household_relationship_id", "BIGINT"),
            ("FROM_PARTY_ID", "from_party_reference", "VARCHAR(64)"),
            ("TO_PARTY_ID", "to_party_reference", "VARCHAR(64)"),
            ("RELATIONSHIP_TYPE_CODE", "relationship_type", "VARCHAR(40)"),
        ),
    ),
    (
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "life",
        "life_policy",
        "SPECIALIZATION",
        "POLICY_ID",
        (
            ("POLICY_NUMBER", "policy_reference", "VARCHAR(60)"),
            ("POLICY_STATUS_CODE", "policy_status", "VARCHAR(30)"),
            ("EFFECTIVE_DATE", "inception_date", "DATE"),
            ("PRODUCT_OFFERING_CODE", "product_code", "VARCHAR(40)"),
            ("POLICY_ID", "life_policy_id", "BIGINT"),
            ("EXPIRATION_DATE", "maturity_date", "DATE"),
        ),
    ),
    (
        "POLICY_CONTRACT_LDM",
        "POLICYHOLDER",
        "life",
        "policy_participant",
        "PARTIAL",
        "POLICYHOLDER_ROLE_ID",
        (
            ("POLICYHOLDER_ROLE_ID", "policy_participant_id", "BIGINT"),
            ("POLICY_ID", "policy_id", "BIGINT"),
            ("PARTY_ID", "participant_reference", "VARCHAR(80)"),
            ("ROLE_CODE", "participant_role", "VARCHAR(40)"),
        ),
    ),
    (
        "POLICY_CONTRACT_LDM",
        "INSURED_PARTY",
        "life",
        "policy_participant",
        "PARTIAL",
        "INSURED_PARTY_ROLE_ID",
        (
            ("INSURED_PARTY_ROLE_ID", "policy_participant_id", "BIGINT"),
            ("POLICY_ID", "policy_id", "BIGINT"),
            ("PARTY_ID", "participant_reference", "VARCHAR(80)"),
            ("INSURED_ROLE_CODE", "participant_role", "VARCHAR(40)"),
            ("EFFECTIVE_FROM_DATE", "effective_from", "DATE"),
            ("PARTICIPANT_STATUS", "participant_status", "VARCHAR(30)"),
        ),
    ),
    (
        "POLICY_CONTRACT_LDM",
        "COVERAGE",
        "nonlife",
        "coverage_record",
        "SPECIALIZATION",
        "COVERAGE_ID",
        (
            ("COVERAGE_CODE", "coverage_code", "VARCHAR(40)"),
            ("COVERAGE_LIMIT_AMOUNT", "coverage_limit", "DECIMAL(18,2)"),
            ("COVERAGE_CURRENCY_CODE", "coverage_currency", "CHAR(3)"),
            ("COVERAGE_ID", "coverage_record_id", "BIGINT"),
            ("EFFECTIVE_DATE", "effective_date", "DATE"),
            ("EXPIRATION_DATE", "expiration_date", "DATE"),
            ("DEDUCTIBLE_AMOUNT", "deductible_amount", "DECIMAL(18,2)"),
        ),
    ),
    (
        "POLICY_CONTRACT_LDM",
        "INSURED_OBJECT",
        "nonlife",
        "insured_object",
        "SPECIALIZATION",
        "INSURED_OBJECT_ID",
        (
            ("INSURED_OBJECT_ID", "insured_object_id", "BIGINT"),
            ("OBJECT_REFERENCE", "object_reference", "VARCHAR(80)"),
            ("INSURED_VALUE_AMOUNT", "insured_value", "DECIMAL(18,2)"),
            ("OBJECT_STATUS", "object_status", "VARCHAR(30)"),
        ),
    ),
    (
        "POLICY_CONTRACT_LDM",
        "PREMIUM",
        "life",
        "premium_schedule",
        "PARTIAL",
        "PREMIUM_ID",
        (
            ("PREMIUM_AMOUNT", "scheduled_amount", "DECIMAL(18,2)"),
            ("PAYMENT_FREQUENCY_CODE", "premium_frequency", "VARCHAR(30)"),
            ("DUE_DATE", "premium_due_date", "DATE"),
            ("PREMIUM_ID", "premium_schedule_id", "BIGINT"),
            ("PREMIUM_CURRENCY_CODE", "premium_currency", "CHAR(3)"),
            ("MONTHLY_PREMIUM_AMOUNT", "monthly_amount", "DECIMAL(18,2)"),
            ("ANNUAL_PREMIUM_AMOUNT", "annualized_amount", "DECIMAL(18,2)"),
        ),
    ),
    (
        "POLICY_CONTRACT_LDM",
        "POLICY_TRANSACTION",
        "life",
        "policy_event",
        "PARTIAL",
        "POLICY_TRANSACTION_ID",
        (
            ("TRANSACTION_TYPE_CODE", "event_type", "VARCHAR(40)"),
            ("RECEIVED_DATE_TIME", "event_timestamp", "DATETIME"),
            ("PROCESSING_STATUS_CODE", "processing_status", "VARCHAR(30)"),
            ("POLICY_TRANSACTION_ID", "policy_event_id", "BIGINT"),
        ),
    ),
    (
        "POLICY_CONTRACT_LDM",
        "POLICY_STATUS_HISTORY",
        "life",
        "policy_status_history",
        "EXACT",
        "POLICY_STATUS_HISTORY_ID",
        (
            ("POLICY_STATUS_HISTORY_ID", "policy_status_history_id", "BIGINT"),
            ("POLICY_ID", "policy_id", "BIGINT"),
            ("STATUS_CODE", "status_code", "VARCHAR(30)"),
            ("EFFECTIVE_AT", "effective_at", "DATETIME"),
            ("STATUS_REASON", "status_reason", "VARCHAR(100)"),
        ),
    ),
    (
        "CLAIMS_LDM",
        "CLAIM",
        "nonlife",
        "claim_record",
        "SPECIALIZATION",
        "CLAIM_ID",
        (
            ("CLAIM_NUMBER", "claim_reference", "VARCHAR(60)"),
            ("NOTIFICATION_DATE", "reported_date", "DATE"),
            ("CLAIM_STATUS_CODE", "claim_status", "VARCHAR(30)"),
            ("LOSS_DATE", "loss_date", "DATE"),
            ("CLAIM_ID", "claim_record_id", "BIGINT"),
            ("POLICY_ID", "policy_id", "BIGINT"),
        ),
    ),
    (
        "CLAIMS_LDM",
        "CLAIMANT",
        "nonlife",
        "claim_party",
        "PARTIAL",
        "CLAIMANT_ROLE_ID",
        (
            ("CLAIMANT_ROLE_ID", "claim_party_id", "BIGINT"),
            ("CLAIM_ID", "claim_id", "BIGINT"),
            ("PARTY_ID", "party_reference", "VARCHAR(64)"),
            ("CLAIMANT_ROLE_CODE", "claimant_role", "VARCHAR(40)"),
        ),
    ),
    (
        "CLAIMS_LDM",
        "CLAIM_EVENT",
        "nonlife",
        "insured_incident",
        "PARTIAL",
        "CLAIM_EVENT_ID",
        (
            ("EVENT_TYPE_CODE", "incident_type", "VARCHAR(40)"),
            ("OCCURRED_DATE", "incident_date", "DATE"),
            ("LOSS_LOCATION_DESCRIPTION", "incident_location", "VARCHAR(100)"),
            ("CLAIM_EVENT_ID", "insured_incident_id", "BIGINT"),
            ("CAUSE_CODE", "cause_code", "VARCHAR(40)"),
        ),
    ),
    (
        "CLAIMS_LDM",
        "CLAIM_EXPOSURE",
        "nonlife",
        "claim_exposure",
        "EXACT",
        "CLAIM_EXPOSURE_ID",
        (
            ("CLAIM_EXPOSURE_ID", "claim_exposure_id", "BIGINT"),
            ("CLAIM_ID", "claim_id", "BIGINT"),
            ("COVERAGE_ID", "coverage_id", "BIGINT"),
            ("EXPOSURE_AMOUNT", "exposure_amount", "DECIMAL(18,2)"),
        ),
    ),
    (
        "CLAIMS_LDM",
        "CLAIM_ASSESSMENT",
        "nonlife",
        "claim_assessment",
        "EXACT",
        "CLAIM_ASSESSMENT_ID",
        (
            ("ASSESSMENT_TYPE_CODE", "assessment_type", "VARCHAR(40)"),
            ("ASSESSED_VALUE_AMOUNT", "assessed_value", "DECIMAL(18,2)"),
            ("ASSESSED_DATE_TIME", "assessed_at", "DATETIME"),
            ("ASSESSMENT_OUTCOME_CODE", "assessment_outcome", "VARCHAR(30)"),
            ("CLAIM_ASSESSMENT_ID", "claim_assessment_id", "BIGINT"),
        ),
    ),
    (
        "CLAIMS_LDM",
        "CLAIM_PAYMENT",
        "nonlife",
        "claim_payment",
        "EXACT",
        "CLAIM_PAYMENT_ID",
        (
            ("PAYMENT_AMOUNT", "payment_amount", "DECIMAL(18,2)"),
            ("PAYMENT_DATE", "payment_date", "DATE"),
            ("PAYMENT_STATUS_CODE", "payment_status", "VARCHAR(30)"),
            ("CLAIM_PAYMENT_ID", "claim_payment_id", "BIGINT"),
            ("PAYMENT_CURRENCY_CODE", "payment_currency", "CHAR(3)"),
        ),
    ),
    (
        "CLAIMS_LDM",
        "CLAIM_RESERVE",
        "nonlife",
        "claim_reserve",
        "PARTIAL",
        "CLAIM_RESERVE_ID",
        (
            ("RESERVE_TYPE_CODE", "reserve_type", "VARCHAR(40)"),
            ("RESERVE_AMOUNT", "case_reserve", "DECIMAL(18,2)"),
            ("RESERVE_CURRENCY_CODE", "reserve_currency", "CHAR(3)"),
            ("CLAIM_RESERVE_ID", "claim_reserve_id", "BIGINT"),
            ("EXPENSE_RESERVE_AMOUNT", "expense_reserve", "DECIMAL(18,2)"),
        ),
    ),
    (
        "CLAIMS_LDM",
        "CLAIM_STATUS_HISTORY",
        "nonlife",
        "claim_status_history",
        "EXACT",
        "CLAIM_STATUS_HISTORY_ID",
        (
            ("STATUS_CODE", "status_code", "VARCHAR(30)"),
            ("STATUS_EFFECTIVE_DATE_TIME", "status_effective_at", "DATETIME"),
            ("STATUS_CHANGED_BY_REFERENCE", "status_changed_by", "VARCHAR(80)"),
            ("CLAIM_STATUS_HISTORY_ID", "claim_status_history_id", "BIGINT"),
        ),
    ),
    (
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY",
        "finance",
        "journal_entry",
        "EXACT",
        "ACCOUNTING_ENTRY_ID",
        (
            ("ENTRY_NUMBER", "journal_number", "VARCHAR(50)"),
            ("POSTING_DATE", "posting_date", "DATE"),
            ("POSTING_STATUS_CODE", "journal_status", "VARCHAR(30)"),
            ("ACCOUNTING_ENTRY_ID", "journal_entry_id", "BIGINT"),
            ("ACCOUNTING_PERIOD_ID", "accounting_period_id", "BIGINT"),
        ),
    ),
    (
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY_LINE",
        "finance",
        "journal_line",
        "EXACT",
        "ACCOUNTING_ENTRY_LINE_ID",
        (
            ("LINE_NUMBER", "line_number", "INTEGER"),
            ("DEBIT_AMOUNT", "debit_amount", "DECIMAL(18,2)"),
            ("CREDIT_AMOUNT", "credit_amount", "DECIMAL(18,2)"),
            ("TRANSACTION_CURRENCY_CODE", "transaction_currency", "CHAR(3)"),
            ("ACCOUNTING_ENTRY_LINE_ID", "journal_line_id", "BIGINT"),
            ("GENERAL_LEDGER_ACCOUNT_ID", "general_ledger_account_id", "BIGINT"),
        ),
    ),
    (
        "FINANCE_ACCOUNTING_LDM",
        "GENERAL_LEDGER_ACCOUNT",
        "finance",
        "ledger_account",
        "EXACT",
        "GENERAL_LEDGER_ACCOUNT_ID",
        (
            ("ACCOUNT_NUMBER", "account_code", "VARCHAR(40)"),
            ("ACCOUNT_NAME", "account_name", "VARCHAR(160)"),
            ("ACCOUNT_CATEGORY_CODE", "account_type", "VARCHAR(40)"),
            ("ACCOUNT_CURRENCY_CODE", "currency_code", "CHAR(3)"),
            ("GENERAL_LEDGER_ACCOUNT_ID", "ledger_account_id", "BIGINT"),
            ("POSTING_ACCOUNT_INDICATOR", "is_posting_account", "BOOLEAN"),
        ),
    ),
    (
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_PERIOD",
        "finance",
        "financial_period",
        "EXACT",
        "ACCOUNTING_PERIOD_ID",
        (
            ("PERIOD_CODE", "period_code", "VARCHAR(20)"),
            ("FISCAL_YEAR", "fiscal_year", "INTEGER"),
            ("PERIOD_NUMBER", "period_number", "INTEGER"),
            ("PERIOD_START_DATE", "period_start", "DATE"),
            ("PERIOD_END_DATE", "period_end", "DATE"),
            ("PERIOD_STATUS_CODE", "period_status", "VARCHAR(30)"),
            ("ACCOUNTING_PERIOD_ID", "financial_period_id", "BIGINT"),
        ),
    ),
    (
        "FINANCE_ACCOUNTING_LDM",
        "COST_CENTRE",
        "finance",
        "cost_center",
        "EXACT",
        "COST_CENTRE_ID",
        (
            ("COST_CENTRE_CODE", "cost_center_code", "VARCHAR(40)"),
            ("COST_CENTRE_NAME", "cost_center_name", "VARCHAR(120)"),
            ("EFFECTIVE_FROM_DATE", "valid_from", "DATE"),
            ("EFFECTIVE_TO_DATE", "valid_to", "DATE"),
            ("COST_CENTRE_ID", "cost_center_id", "BIGINT"),
        ),
    ),
    (
        "FINANCE_ACCOUNTING_LDM",
        "LEGAL_ENTITY_ACCOUNT",
        "finance",
        "ledger_account",
        "PARTIAL",
        "LEGAL_ENTITY_ACCOUNT_ID",
        (
            ("LEGAL_ENTITY_ACCOUNT_ID", "ledger_account_id", "BIGINT"),
            ("LEGAL_ENTITY_CODE", "legal_entity_code", "VARCHAR(50)"),
            ("ACCOUNT_NUMBER", "account_code", "VARCHAR(40)"),
        ),
    ),
    (
        "FINANCE_ACCOUNTING_LDM",
        "FINANCIAL_BALANCE",
        "finance",
        "trial_balance",
        "EXACT",
        "FINANCIAL_BALANCE_ID",
        (
            ("OPENING_BALANCE_AMOUNT", "opening_balance", "DECIMAL(18,2)"),
            ("CLOSING_BALANCE_AMOUNT", "closing_balance", "DECIMAL(18,2)"),
            ("DEBIT_TOTAL_AMOUNT", "debit_total", "DECIMAL(18,2)"),
            ("CREDIT_TOTAL_AMOUNT", "credit_total", "DECIMAL(18,2)"),
            ("BALANCE_CURRENCY_CODE", "balance_currency", "CHAR(3)"),
            ("FINANCIAL_BALANCE_ID", "trial_balance_id", "BIGINT"),
        ),
    ),
    (
        "FINANCE_ACCOUNTING_LDM",
        "CURRENCY",
        "finance",
        "currency_reference",
        "EXACT",
        "CURRENCY_CODE",
        (
            ("CURRENCY_CODE", "currency_code", "CHAR(3)"),
            ("CURRENCY_NAME", "currency_name", "VARCHAR(80)"),
            ("MINOR_UNIT_DIGITS", "minor_unit_digits", "INTEGER"),
        ),
    ),
)

type SecondarySubject = tuple[
    str, str, str, str, LogicalMappingType, tuple[PhysicalField, ...]
]

SECONDARY_SUBJECTS: tuple[SecondarySubject, ...] = (
    (
        "CUSTOMER_PARTY_LDM",
        "CUSTOMER",
        "customer",
        "customer_segment",
        "PARTIAL",
        (
            ("CUSTOMER_ID", "customer_reference", "VARCHAR(64)"),
            ("CUSTOMER_SEGMENT_CODE", "segment_code", "VARCHAR(40)"),
        ),
    ),
    (
        "POLICY_CONTRACT_LDM",
        "INSURANCE_POLICY",
        "nonlife",
        "nonlife_policy",
        "SPECIALIZATION",
        (
            ("POLICY_ID", "nonlife_policy_id", "BIGINT"),
            ("POLICY_NUMBER", "policy_reference", "VARCHAR(60)"),
            ("EFFECTIVE_DATE", "inception_date", "DATE"),
            ("EXPIRATION_DATE", "expiration_date", "DATE"),
            ("RENEWAL_DATE", "renewal_date", "DATE"),
            ("POLICY_STATUS_CODE", "policy_status", "VARCHAR(30)"),
        ),
    ),
    (
        "TECHNOLOGY_LDM",
        "TECHNOLOGY_SERVICE",
        "it",
        "service_level_measure",
        "PARTIAL",
        (
            ("SERVICE_CODE", "service_code", "VARCHAR(50)"),
            ("MEASURED_AVAILABILITY", "availability_percentage", "DECIMAL(6,3)"),
            ("MEASUREMENT_PERIOD", "measure_period", "VARCHAR(20)"),
        ),
    ),
)

# Physical fields are captured explicitly from the inspected operational definitions, not searched by label.
PHYSICAL_FIELDS: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {
    ("customer", "customer_profile"): (
        ("customer_profile_id", "BIGINT"),
        ("party_type", "VARCHAR(40)"),
        ("legal_name", "VARCHAR(180)"),
        ("display_name", "VARCHAR(180)"),
        ("party_status", "VARCHAR(30)"),
        ("country_code", "CHAR(2)"),
        ("customer_reference", "VARCHAR(64)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("party_reference", "VARCHAR(64)"),
        ("given_name", "VARCHAR(100)"),
        ("family_name", "VARCHAR(100)"),
        ("date_of_birth", "DATE"),
        ("preferred_language_code", "CHAR(2)"),
    ),
    ("customer", "party_role"): (
        ("party_role_id", "BIGINT"),
        ("lifecycle_status", "VARCHAR(30)"),
        ("status_reason", "TEXT"),
        ("effective_at", "DATETIME"),
        ("changed_by", "VARCHAR(100)"),
        ("source_event_id", "VARCHAR(100)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("party_reference", "VARCHAR(64)"),
        ("customer_reference", "VARCHAR(64)"),
    ),
    ("customer", "consent_record"): (
        ("consent_record_id", "BIGINT"),
        ("purpose_code", "VARCHAR(50)"),
        ("consent_status", "VARCHAR(30)"),
        ("captured_at", "DATETIME"),
        ("expires_at", "DATETIME"),
        ("capture_channel", "VARCHAR(30)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
    ),
    ("customer", "contact_preference"): (
        ("contact_preference_id", "BIGINT"),
        ("preference_code", "VARCHAR(40)"),
        ("preference_value", "VARCHAR(100)"),
        ("recorded_at", "DATETIME"),
        ("source_channel", "VARCHAR(30)"),
        ("is_active", "BOOLEAN"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("customer_reference", "VARCHAR(64)"),
        ("preferred_channel", "VARCHAR(30)"),
        ("preferred_language_code", "CHAR(2)"),
    ),
    ("customer", "interaction_history"): (
        ("interaction_history_id", "BIGINT"),
        ("interaction_type", "VARCHAR(40)"),
        ("channel_code", "VARCHAR(30)"),
        ("occurred_at", "DATETIME"),
        ("outcome_code", "VARCHAR(40)"),
        ("reference_number", "VARCHAR(80)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
    ),
    ("customer", "household_relationship"): (
        ("household_relationship_id", "BIGINT"),
        ("household_type", "VARCHAR(40)"),
        ("relationship_type", "VARCHAR(40)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("primary_member", "BOOLEAN"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("household_reference", "VARCHAR(64)"),
        ("from_party_reference", "VARCHAR(64)"),
        ("to_party_reference", "VARCHAR(64)"),
    ),
    ("finance", "ledger_account"): (
        ("ledger_account_id", "BIGINT"),
        ("account_code", "VARCHAR(40)"),
        ("account_name", "VARCHAR(160)"),
        ("account_type", "VARCHAR(40)"),
        ("currency_code", "CHAR(3)"),
        ("is_posting_account", "BOOLEAN"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("legal_entity_code", "VARCHAR(50)"),
    ),
    ("finance", "journal_entry"): (
        ("journal_entry_id", "BIGINT"),
        ("journal_number", "VARCHAR(50)"),
        ("journal_source", "VARCHAR(40)"),
        ("posting_date", "DATE"),
        ("journal_status", "VARCHAR(30)"),
        ("approved_at", "DATETIME"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("accounting_period_id", "BIGINT"),
    ),
    ("finance", "journal_line"): (
        ("journal_line_id", "BIGINT"),
        ("line_number", "INTEGER"),
        ("debit_amount", "DECIMAL(18,2)"),
        ("credit_amount", "DECIMAL(18,2)"),
        ("transaction_currency", "CHAR(3)"),
        ("ledger_account_code", "VARCHAR(40)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("accounting_entry_id", "BIGINT"),
        ("general_ledger_account_id", "BIGINT"),
    ),
    ("finance", "financial_period"): (
        ("financial_period_id", "BIGINT"),
        ("period_code", "VARCHAR(20)"),
        ("fiscal_year", "INTEGER"),
        ("period_number", "INTEGER"),
        ("period_start", "DATE"),
        ("period_end", "DATE"),
        ("period_status", "VARCHAR(30)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
    ),
    ("finance", "cost_center"): (
        ("cost_center_id", "BIGINT"),
        ("cost_center_code", "VARCHAR(40)"),
        ("cost_center_name", "VARCHAR(120)"),
        ("manager_reference", "VARCHAR(80)"),
        ("valid_from", "DATE"),
        ("valid_to", "DATE"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("finance", "account_reconciliation"): (
        ("account_reconciliation_id", "BIGINT"),
        ("reconciliation_status", "VARCHAR(30)"),
        ("source_total", "DECIMAL(18,2)"),
        ("ledger_total", "DECIMAL(18,2)"),
        ("difference_amount", "DECIMAL(18,2)"),
        ("reviewed_at", "DATETIME"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
    ),
    ("hr", "employee_record"): (
        ("employee_record_id", "BIGINT"),
        ("employee_reference", "VARCHAR(50)"),
        ("employment_status", "VARCHAR(30)"),
        ("hire_date", "DATE"),
        ("worker_category", "VARCHAR(40)"),
        ("organization_reference", "VARCHAR(80)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("hr", "employment_contract"): (
        ("employment_contract_id", "BIGINT"),
        ("contract_type", "VARCHAR(40)"),
        ("contract_status", "VARCHAR(30)"),
        ("start_date", "DATE"),
        ("end_date", "DATE"),
        ("weekly_hours", "DECIMAL(5,2)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("hr", "position_record"): (
        ("position_record_id", "BIGINT"),
        ("position_code", "VARCHAR(40)"),
        ("position_title", "VARCHAR(120)"),
        ("job_family", "VARCHAR(60)"),
        ("grade_code", "VARCHAR(20)"),
        ("position_status", "VARCHAR(30)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("standard_weekly_hours", "DECIMAL(5,2)"),
    ),
    ("hr", "workforce_capacity"): (
        ("workforce_capacity_id", "BIGINT"),
        ("capacity_period", "VARCHAR(20)"),
        ("planned_hours", "DECIMAL(7,2)"),
        ("available_hours", "DECIMAL(7,2)"),
        ("allocation_percentage", "DECIMAL(5,2)"),
        ("fte_value", "DECIMAL(5,2)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("worker_reference", "VARCHAR(50)"),
        ("position_code", "VARCHAR(40)"),
        ("assigned_weekly_hours", "DECIMAL(7,2)"),
    ),
    ("hr", "absence_summary"): (
        ("absence_summary_id", "BIGINT"),
        ("absence_category", "VARCHAR(40)"),
        ("absence_start", "DATE"),
        ("absence_end", "DATE"),
        ("working_days", "DECIMAL(5,2)"),
        ("absence_status", "VARCHAR(30)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
    ),
    ("hr", "skill_profile"): (
        ("skill_profile_id", "BIGINT"),
        ("skill_code", "VARCHAR(50)"),
        ("proficiency_level", "VARCHAR(30)"),
        ("assessed_at", "DATE"),
        ("assessment_source", "VARCHAR(40)"),
        ("is_current", "BOOLEAN"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
    ),
    ("it", "application_register"): (
        ("application_register_id", "BIGINT"),
        ("application_code", "VARCHAR(50)"),
        ("application_name", "VARCHAR(140)"),
        ("lifecycle_state", "VARCHAR(30)"),
        ("business_capability", "VARCHAR(100)"),
        ("support_group", "VARCHAR(80)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("it", "platform_inventory"): (
        ("platform_inventory_id", "BIGINT"),
        ("platform_code", "VARCHAR(50)"),
        ("platform_version", "VARCHAR(40)"),
        ("service_tier", "VARCHAR(20)"),
        ("environment_code", "VARCHAR(20)"),
        ("reviewed_at", "DATE"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("support_end_date", "DATE"),
    ),
    ("it", "infrastructure_component"): (
        ("infrastructure_component_id", "BIGINT"),
        ("component_code", "VARCHAR(50)"),
        ("component_type", "VARCHAR(40)"),
        ("hosting_location", "VARCHAR(80)"),
        ("lifecycle_state", "VARCHAR(30)"),
        ("support_team", "VARCHAR(80)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("environment_code", "VARCHAR(20)"),
    ),
    ("it", "service_catalogue"): (
        ("service_catalogue_id", "BIGINT"),
        ("service_code", "VARCHAR(50)"),
        ("service_name", "VARCHAR(140)"),
        ("service_status", "VARCHAR(30)"),
        ("service_owner_group", "VARCHAR(80)"),
        ("availability_target", "DECIMAL(5,2)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("it", "change_record"): (
        ("change_record_id", "BIGINT"),
        ("change_reference", "VARCHAR(60)"),
        ("change_category", "VARCHAR(40)"),
        ("change_status", "VARCHAR(30)"),
        ("scheduled_start", "DATETIME"),
        ("implemented_at", "DATETIME"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("risk_class", "VARCHAR(30)"),
    ),
    ("it", "technology_incident"): (
        ("technology_incident_id", "BIGINT"),
        ("incident_reference", "VARCHAR(60)"),
        ("severity_code", "VARCHAR(20)"),
        ("incident_status", "VARCHAR(30)"),
        ("opened_at", "DATETIME"),
        ("resolved_at", "DATETIME"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("restoration_minutes", "INTEGER"),
        ("service_code", "VARCHAR(50)"),
    ),
    ("re", "reinsurance_treaty"): (
        ("reinsurance_treaty_id", "BIGINT"),
        ("treaty_reference", "VARCHAR(60)"),
        ("treaty_type", "VARCHAR(40)"),
        ("inception_date", "DATE"),
        ("expiry_date", "DATE"),
        ("treaty_status", "VARCHAR(30)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("re", "treaty_counterparty"): (
        ("treaty_counterparty_id", "BIGINT"),
        ("counterparty_code", "VARCHAR(40)"),
        ("counterparty_name", "VARCHAR(160)"),
        ("counterparty_type", "VARCHAR(40)"),
        ("domicile_country", "CHAR(2)"),
        ("credit_rating", "VARCHAR(20)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
    ),
    ("re", "treaty_exposure"): (
        ("treaty_exposure_id", "BIGINT"),
        ("exposure_category", "VARCHAR(40)"),
        ("exposure_amount", "DECIMAL(18,2)"),
        ("exposure_currency", "CHAR(3)"),
        ("attachment_point", "DECIMAL(18,2)"),
        ("limit_amount", "DECIMAL(18,2)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
    ),
    ("re", "ceded_premium"): (
        ("ceded_premium_id", "BIGINT"),
        ("premium_reference", "VARCHAR(60)"),
        ("premium_amount", "DECIMAL(18,2)"),
        ("premium_currency", "CHAR(3)"),
        ("accounting_date", "DATE"),
        ("settlement_status", "VARCHAR(30)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("accounting_period", "VARCHAR(20)"),
    ),
    ("re", "ceded_claim"): (
        ("ceded_claim_id", "BIGINT"),
        ("claim_reference", "VARCHAR(60)"),
        ("loss_date", "DATE"),
        ("reported_at", "DATETIME"),
        ("claim_status", "VARCHAR(30)"),
        ("ceded_amount", "DECIMAL(18,2)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
    ),
    ("re", "recovery_record"): (
        ("recovery_record_id", "BIGINT"),
        ("recovery_reference", "VARCHAR(60)"),
        ("recovery_amount", "DECIMAL(18,2)"),
        ("recovery_currency", "CHAR(3)"),
        ("recovery_status", "VARCHAR(30)"),
        ("received_at", "DATE"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("risk", "risk_register_entry"): (
        ("risk_register_entry_id", "BIGINT"),
        ("risk_reference", "VARCHAR(60)"),
        ("risk_category", "VARCHAR(50)"),
        ("risk_title", "VARCHAR(160)"),
        ("risk_status", "VARCHAR(30)"),
        ("accountable_function", "VARCHAR(80)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("risk", "risk_assessment"): (
        ("risk_assessment_id", "BIGINT"),
        ("assessment_reference", "VARCHAR(60)"),
        ("assessment_date", "DATE"),
        ("inherent_rating", "VARCHAR(20)"),
        ("residual_rating", "VARCHAR(20)"),
        ("assessment_status", "VARCHAR(30)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("risk_reference", "VARCHAR(60)"),
        ("likelihood_score", "DECIMAL(7,4)"),
    ),
    ("risk", "control_register"): (
        ("control_register_id", "BIGINT"),
        ("control_reference", "VARCHAR(60)"),
        ("control_name", "VARCHAR(160)"),
        ("control_frequency", "VARCHAR(30)"),
        ("control_owner_group", "VARCHAR(80)"),
        ("control_status", "VARCHAR(30)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("risk_reference", "VARCHAR(60)"),
        ("control_nature", "VARCHAR(30)"),
    ),
    ("risk", "control_test_result"): (
        ("control_test_result_id", "BIGINT"),
        ("test_reference", "VARCHAR(60)"),
        ("test_date", "DATE"),
        ("test_result", "VARCHAR(30)"),
        ("sample_size", "INTEGER"),
        ("finding_count", "INTEGER"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("control_reference", "VARCHAR(60)"),
    ),
    ("risk", "operational_risk_incident"): (
        ("operational_risk_incident_id", "BIGINT"),
        ("incident_reference", "VARCHAR(60)"),
        ("incident_category", "VARCHAR(40)"),
        ("reported_at", "DATETIME"),
        ("impact_rating", "VARCHAR(20)"),
        ("resolution_status", "VARCHAR(30)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("risk_reference", "VARCHAR(60)"),
        ("loss_amount", "DECIMAL(18,2)"),
        ("loss_currency", "CHAR(3)"),
    ),
    ("risk", "remediation_action"): (
        ("remediation_action_id", "BIGINT"),
        ("action_reference", "VARCHAR(60)"),
        ("action_description", "TEXT"),
        ("action_owner_group", "VARCHAR(80)"),
        ("due_date", "DATE"),
        ("completion_status", "VARCHAR(30)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("bank", "bank_account"): (
        ("bank_account_id", "BIGINT"),
        ("account_reference", "VARCHAR(60)"),
        ("account_type", "VARCHAR(40)"),
        ("account_status", "VARCHAR(30)"),
        ("currency_code", "CHAR(3)"),
        ("opened_at", "DATE"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("bank", "savings_plan"): (
        ("savings_plan_id", "BIGINT"),
        ("savings_plan_code", "VARCHAR(40)"),
        ("deposit_amount", "DECIMAL(18,2)"),
        ("withdrawal_amount", "DECIMAL(18,2)"),
        ("interest_accrued", "DECIMAL(18,2)"),
        ("statement_date", "DATE"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("account_reference", "VARCHAR(60)"),
        ("annual_interest_rate", "DECIMAL(7,5)"),
        ("notice_days", "INTEGER"),
    ),
    ("bank", "mortgage_contract"): (
        ("mortgage_contract_id", "BIGINT"),
        ("mortgage_reference", "VARCHAR(60)"),
        ("property_reference", "VARCHAR(80)"),
        ("principal_amount", "DECIMAL(18,2)"),
        ("interest_rate", "DECIMAL(7,5)"),
        ("maturity_date", "DATE"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("collateral_value", "DECIMAL(18,2)"),
        ("loan_to_value_percentage", "DECIMAL(7,3)"),
    ),
    ("bank", "loan_account"): (
        ("loan_account_id", "BIGINT"),
        ("loan_reference", "VARCHAR(60)"),
        ("loan_type", "VARCHAR(40)"),
        ("approved_amount", "DECIMAL(18,2)"),
        ("outstanding_amount", "DECIMAL(18,2)"),
        ("repayment_status", "VARCHAR(30)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("bank", "payment_order"): (
        ("payment_order_id", "BIGINT"),
        ("payment_reference", "VARCHAR(60)"),
        ("payment_direction", "VARCHAR(20)"),
        ("payment_amount", "DECIMAL(18,2)"),
        ("payment_status", "VARCHAR(30)"),
        ("value_date", "DATE"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
    ),
    ("bank", "account_transaction"): (
        ("account_transaction_id", "BIGINT"),
        ("transaction_reference", "VARCHAR(60)"),
        ("transaction_type", "VARCHAR(40)"),
        ("transaction_amount", "DECIMAL(18,2)"),
        ("booking_timestamp", "DATETIME"),
        ("merchant_category", "VARCHAR(40)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("account_reference", "VARCHAR(60)"),
        ("value_date", "DATE"),
    ),
    ("life", "life_policy"): (
        ("life_policy_id", "BIGINT"),
        ("policy_reference", "VARCHAR(60)"),
        ("policy_status", "VARCHAR(30)"),
        ("inception_date", "DATE"),
        ("maturity_date", "DATE"),
        ("product_code", "VARCHAR(40)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("party_reference", "VARCHAR(64)"),
    ),
    ("life", "policy_participant"): (
        ("policy_participant_id", "BIGINT"),
        ("participant_role", "VARCHAR(40)"),
        ("participant_reference", "VARCHAR(80)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("participant_status", "VARCHAR(30)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("policy_id", "BIGINT"),
    ),
    ("life", "policy_coverage"): (
        ("policy_coverage_id", "BIGINT"),
        ("coverage_code", "VARCHAR(40)"),
        ("insured_benefit", "DECIMAL(18,2)"),
        ("benefit_currency", "CHAR(3)"),
        ("waiting_period_days", "INTEGER"),
        ("coverage_status", "VARCHAR(30)"),
        ("expiration_date", "DATE"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
    ),
    ("life", "premium_schedule"): (
        ("premium_schedule_id", "BIGINT"),
        ("premium_frequency", "VARCHAR(30)"),
        ("scheduled_amount", "DECIMAL(18,2)"),
        ("premium_due_date", "DATE"),
        ("premium_paid_at", "DATE"),
        ("payment_status", "VARCHAR(30)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("premium_currency", "CHAR(3)"),
        ("monthly_amount", "DECIMAL(18,2)"),
        ("annualized_amount", "DECIMAL(18,2)"),
    ),
    ("life", "beneficiary_nomination"): (
        ("beneficiary_nomination_id", "BIGINT"),
        ("beneficiary_reference", "VARCHAR(80)"),
        ("beneficiary_type", "VARCHAR(40)"),
        ("allocation_percentage", "DECIMAL(6,3)"),
        ("nomination_date", "DATE"),
        ("nomination_status", "VARCHAR(30)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("life", "benefit_entitlement"): (
        ("benefit_entitlement_id", "BIGINT"),
        ("benefit_type", "VARCHAR(40)"),
        ("benefit_amount", "DECIMAL(18,2)"),
        ("benefit_currency", "CHAR(3)"),
        ("benefit_start", "DATE"),
        ("benefit_status", "VARCHAR(30)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("annual_pension_amount", "DECIMAL(18,2)"),
    ),
    ("nonlife", "nonlife_policy"): (
        ("nonlife_policy_id", "BIGINT"),
        ("policy_reference", "VARCHAR(60)"),
        ("policy_status", "VARCHAR(30)"),
        ("inception_date", "DATE"),
        ("renewal_date", "DATE"),
        ("product_code", "VARCHAR(40)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("party_reference", "VARCHAR(64)"),
        ("expiration_date", "DATE"),
    ),
    ("nonlife", "insured_object"): (
        ("insured_object_id", "BIGINT"),
        ("object_type", "VARCHAR(40)"),
        ("object_reference", "VARCHAR(80)"),
        ("risk_location_code", "VARCHAR(40)"),
        ("insured_value", "DECIMAL(18,2)"),
        ("object_status", "VARCHAR(30)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
    ),
    ("nonlife", "coverage_record"): (
        ("coverage_record_id", "BIGINT"),
        ("coverage_code", "VARCHAR(40)"),
        ("covered_peril", "VARCHAR(60)"),
        ("coverage_limit", "DECIMAL(18,2)"),
        ("deductible_amount", "DECIMAL(18,2)"),
        ("coverage_currency", "CHAR(3)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("effective_date", "DATE"),
        ("expiration_date", "DATE"),
    ),
    ("nonlife", "claim_record"): (
        ("claim_record_id", "BIGINT"),
        ("claim_reference", "VARCHAR(60)"),
        ("incident_reference", "VARCHAR(80)"),
        ("reported_date", "DATE"),
        ("claim_status", "VARCHAR(30)"),
        ("fraud_review_status", "VARCHAR(30)"),
        ("loss_date", "DATE"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("policy_id", "BIGINT"),
    ),
    ("nonlife", "claim_reserve"): (
        ("claim_reserve_id", "BIGINT"),
        ("reserve_type", "VARCHAR(40)"),
        ("case_reserve", "DECIMAL(18,2)"),
        ("expense_reserve", "DECIMAL(18,2)"),
        ("reserve_currency", "CHAR(3)"),
        ("last_reviewed_at", "DATE"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
    ),
    ("nonlife", "claim_payment"): (
        ("claim_payment_id", "BIGINT"),
        ("payment_reference", "VARCHAR(60)"),
        ("payee_reference", "VARCHAR(80)"),
        ("payment_amount", "DECIMAL(18,2)"),
        ("payment_date", "DATE"),
        ("payment_status", "VARCHAR(30)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("claim_id", "BIGINT"),
        ("payment_currency", "CHAR(3)"),
    ),
    ("int", "business_unit"): (
        ("business_unit_id", "BIGINT"),
        ("business_unit_code", "VARCHAR(40)"),
        ("business_unit_name", "VARCHAR(140)"),
        ("operating_country", "CHAR(2)"),
        ("local_status", "VARCHAR(30)"),
        ("reporting_currency", "CHAR(3)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
    ),
    ("int", "legal_entity_reference"): (
        ("legal_entity_reference_id", "BIGINT"),
        ("legal_entity_code", "VARCHAR(50)"),
        ("legal_entity_name", "VARCHAR(140)"),
        ("registration_country", "CHAR(2)"),
        ("entity_type", "VARCHAR(40)"),
        ("entity_status", "VARCHAR(30)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
        ("party_reference", "VARCHAR(64)"),
        ("domicile_country", "CHAR(2)"),
    ),
    ("int", "regional_operation"): (
        ("regional_operation_id", "BIGINT"),
        ("operation_code", "VARCHAR(50)"),
        ("operation_type", "VARCHAR(40)"),
        ("operation_region", "VARCHAR(50)"),
        ("started_at", "DATETIME"),
        ("operation_status", "VARCHAR(30)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
        ("operating_country", "CHAR(2)"),
        ("local_reporting_currency", "CHAR(3)"),
    ),
    ("int", "regional_product"): (
        ("regional_product_id", "BIGINT"),
        ("local_product_code", "VARCHAR(50)"),
        ("global_product_code", "VARCHAR(50)"),
        ("market_segment", "VARCHAR(40)"),
        ("launch_date", "DATE"),
        ("local_product_status", "VARCHAR(30)"),
        ("created_at", "DATETIME"),
        ("updated_at", "DATETIME"),
        ("market_country", "CHAR(2)"),
    ),
    ("int", "regulatory_requirement"): (
        ("regulatory_requirement_id", "BIGINT"),
        ("requirement_code", "VARCHAR(50)"),
        ("jurisdiction_code", "VARCHAR(30)"),
        ("effective_from", "DATE"),
        ("review_due_date", "DATE"),
        ("compliance_status", "VARCHAR(30)"),
        ("source_record_key", "VARCHAR(100)"),
        ("change_sequence", "INTEGER"),
    ),
    ("int", "local_reporting_submission"): (
        ("local_reporting_submission_id", "BIGINT"),
        ("reporting_period", "VARCHAR(20)"),
        ("report_code", "VARCHAR(40)"),
        ("submission_date", "DATE"),
        ("submission_status", "VARCHAR(30)"),
        ("reporting_unit", "VARCHAR(50)"),
        ("effective_from", "DATE"),
        ("effective_to", "DATE"),
    ),
}

# Foreign references are explicit business evidence for optional many-to-one relationships.
# Each tuple supplies the existing operational subject, source attribute and referenced logical key.
type ForeignReference = tuple[str, str, str, str, str, str, str, str, str, str]
FOREIGN_REFERENCES: tuple[ForeignReference, ...] = (
    (
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY_LINE",
        "finance",
        "journal_line",
        "ACCOUNTING_ENTRY_ID",
        "accounting_entry_id",
        "BIGINT",
        "FINANCE_ACCOUNTING_LDM",
        "ACCOUNTING_ENTRY",
        "ACCOUNTING_ENTRY_ID",
    ),
    (
        "WORKFORCE_LDM",
        "WORKFORCE_ASSIGNMENT",
        "hr",
        "workforce_capacity",
        "WORKER_REFERENCE",
        "worker_reference",
        "VARCHAR(50)",
        "WORKFORCE_LDM",
        "WORKFORCE_PERSON",
        "WORKER_REFERENCE",
    ),
    (
        "WORKFORCE_LDM",
        "WORKFORCE_ASSIGNMENT",
        "hr",
        "workforce_capacity",
        "POSITION_CODE",
        "position_code",
        "VARCHAR(40)",
        "WORKFORCE_LDM",
        "POSITION",
        "POSITION_CODE",
    ),
    (
        "TECHNOLOGY_LDM",
        "CONFIGURATION_ITEM",
        "it",
        "infrastructure_component",
        "PLATFORM_CODE",
        "platform_code",
        "VARCHAR(50)",
        "TECHNOLOGY_LDM",
        "PLATFORM",
        "PLATFORM_CODE",
    ),
    (
        "TECHNOLOGY_LDM",
        "TECHNOLOGY_CHANGE",
        "it",
        "change_record",
        "APPLICATION_CODE",
        "application_code",
        "VARCHAR(50)",
        "TECHNOLOGY_LDM",
        "APPLICATION",
        "APPLICATION_CODE",
    ),
    (
        "TECHNOLOGY_LDM",
        "TECHNOLOGY_INCIDENT",
        "it",
        "technology_incident",
        "SERVICE_CODE",
        "service_code",
        "VARCHAR(50)",
        "TECHNOLOGY_LDM",
        "TECHNOLOGY_SERVICE",
        "SERVICE_CODE",
    ),
    (
        "REINSURANCE_LDM",
        "TREATY_LAYER",
        "re",
        "treaty_exposure",
        "TREATY_REFERENCE",
        "treaty_reference",
        "VARCHAR(60)",
        "REINSURANCE_LDM",
        "REINSURANCE_TREATY",
        "TREATY_REFERENCE",
    ),
    (
        "REINSURANCE_LDM",
        "CEDED_PREMIUM",
        "re",
        "ceded_premium",
        "TREATY_REFERENCE",
        "treaty_reference",
        "VARCHAR(60)",
        "REINSURANCE_LDM",
        "REINSURANCE_TREATY",
        "TREATY_REFERENCE",
    ),
    (
        "REINSURANCE_LDM",
        "CEDED_CLAIM",
        "re",
        "ceded_claim",
        "TREATY_REFERENCE",
        "treaty_reference",
        "VARCHAR(60)",
        "REINSURANCE_LDM",
        "REINSURANCE_TREATY",
        "TREATY_REFERENCE",
    ),
    (
        "REINSURANCE_LDM",
        "REINSURANCE_RECOVERY",
        "re",
        "recovery_record",
        "CLAIM_REFERENCE",
        "claim_reference",
        "VARCHAR(60)",
        "REINSURANCE_LDM",
        "CEDED_CLAIM",
        "CLAIM_REFERENCE",
    ),
    (
        "RISK_CONTROL_LDM",
        "RISK_ASSESSMENT",
        "risk",
        "risk_assessment",
        "RISK_REFERENCE",
        "risk_reference",
        "VARCHAR(60)",
        "RISK_CONTROL_LDM",
        "ENTERPRISE_RISK",
        "RISK_REFERENCE",
    ),
    (
        "RISK_CONTROL_LDM",
        "RISK_CONTROL",
        "risk",
        "control_register",
        "RISK_REFERENCE",
        "risk_reference",
        "VARCHAR(60)",
        "RISK_CONTROL_LDM",
        "ENTERPRISE_RISK",
        "RISK_REFERENCE",
    ),
    (
        "RISK_CONTROL_LDM",
        "CONTROL_ASSESSMENT",
        "risk",
        "control_test_result",
        "CONTROL_REFERENCE",
        "control_reference",
        "VARCHAR(60)",
        "RISK_CONTROL_LDM",
        "RISK_CONTROL",
        "CONTROL_REFERENCE",
    ),
    (
        "BANKING_LDM",
        "SAVINGS_ACCOUNT",
        "bank",
        "savings_plan",
        "ACCOUNT_REFERENCE",
        "account_reference",
        "VARCHAR(60)",
        "BANKING_LDM",
        "BANK_ACCOUNT",
        "ACCOUNT_REFERENCE",
    ),
    (
        "BANKING_LDM",
        "BANK_TRANSACTION",
        "bank",
        "account_transaction",
        "ACCOUNT_REFERENCE",
        "account_reference",
        "VARCHAR(60)",
        "BANKING_LDM",
        "BANK_ACCOUNT",
        "ACCOUNT_REFERENCE",
    ),
    (
        "BANKING_LDM",
        "LOAN_ACCOUNT",
        "bank",
        "loan_account",
        "MORTGAGE_REFERENCE",
        "mortgage_reference",
        "VARCHAR(60)",
        "BANKING_LDM",
        "MORTGAGE",
        "MORTGAGE_REFERENCE",
    ),
    (
        "BANKING_LDM",
        "BANK_ACCOUNT",
        "bank",
        "bank_account",
        "CURRENCY_CODE",
        "currency_code",
        "CHAR(3)",
        "FINANCE_ACCOUNTING_LDM",
        "CURRENCY",
        "CURRENCY_CODE",
    ),
    (
        "INTERNATIONAL_LDM",
        "COUNTRY_OPERATION",
        "int",
        "regional_operation",
        "BUSINESS_UNIT_CODE",
        "business_unit_code",
        "VARCHAR(40)",
        "INTERNATIONAL_LDM",
        "BUSINESS_UNIT",
        "BUSINESS_UNIT_CODE",
    ),
    (
        "INTERNATIONAL_LDM",
        "REGIONAL_PRODUCT",
        "int",
        "regional_product",
        "BUSINESS_UNIT_CODE",
        "business_unit_code",
        "VARCHAR(40)",
        "INTERNATIONAL_LDM",
        "BUSINESS_UNIT",
        "BUSINESS_UNIT_CODE",
    ),
    (
        "INTERNATIONAL_LDM",
        "REPORTING_SUBMISSION",
        "int",
        "local_reporting_submission",
        "REPORTING_UNIT_CODE",
        "reporting_unit",
        "VARCHAR(50)",
        "INTERNATIONAL_LDM",
        "BUSINESS_UNIT",
        "BUSINESS_UNIT_CODE",
    ),
)
# Referenced natural keys retain their own scoped attributes, independent of internal row identifiers.
REFERENCE_KEYS: tuple[tuple[str, str, str, str, str, str, str], ...] = (
    (
        "BANKING_LDM",
        "MORTGAGE",
        "bank",
        "mortgage_contract",
        "MORTGAGE_REFERENCE",
        "mortgage_reference",
        "VARCHAR(60)",
    ),
)
for (
    _model_code,
    _entity_code,
    domain,
    table,
    _code,
    column,
    native,
    *_target,
) in FOREIGN_REFERENCES:
    declared = dict(PHYSICAL_FIELDS[domain, table])
    if column not in declared:
        PHYSICAL_ENRICHMENTS.setdefault(table, []).append((column, native))
        PHYSICAL_FIELDS[domain, table] = (
            *PHYSICAL_FIELDS[domain, table],
            (column, native),
        )

# Country implementations reuse shared semantic subjects, never eight new logical models.
_canonical_blueprints = {(b.domain_key, b.object_key): b for b in OBJECT_BLUEPRINTS}
for country in COUNTRIES:
    SOURCE_CODES[country.key] = SOURCE_CODE
    for template in country.templates:
        blueprint = _canonical_blueprints[template]
        source_fields = dict(
            PHYSICAL_FIELDS[blueprint.domain_key, blueprint.table_name]
        )
        for (
            model_code,
            entity_code,
            domain_key,
            _table,
            _kind,
            fields,
        ) in SECONDARY_SUBJECTS:
            if (model_code, entity_code, domain_key) == (
                blueprint.model_code,
                blueprint.entity_code,
                blueprint.domain_key,
            ):
                source_fields.update(
                    (column, native) for _code, column, native in fields
                )
        primary = f"{blueprint.table_name}_id"
        # Six meaningful fields plus the standard creation/update pair keep portfolios small.
        selected = dict.fromkeys(
            (primary, *(binding.column_name for binding in blueprint.attributes))
        )
        for field in source_fields:
            if len(selected) == 6:
                break
            if field not in {"created_at", "updated_at"}:
                selected.setdefault(field, None)
        PHYSICAL_FIELDS[country.key, blueprint.table_name] = (
            *((field, source_fields[field]) for field in selected),
            ("created_at", "DATETIME"),
            ("updated_at", "DATETIME"),
        )
        OBJECT_BLUEPRINTS += (replace(blueprint, domain_key=country.key),)
