"""Seed fictional, domain-distributed technical Assets for the declared DAPs.

Run after `scripts.seed_application_domains_and_daps` on a development database:

    uv run python -m scripts.seed_dap_technical_assets \
        --database-name marketplace --confirm
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
from typing import Literal, cast
from urllib.parse import quote, unquote

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.application_domains.model import ApplicationDomain
from app.assets.default_metamodel import (
    CONTAINS_CODE,
    seed_default_metamodel,
)
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.assets.service import _utcnow
from app.assets.source_sync_service import (
    UNSET,
    _Unset,
    find_asset_by_source_identity,
    upsert_asset_attributes,
    upsert_asset_from_source,
    upsert_asset_relationship,
)
from app.audit.context import AuditContext, bind_audit_context
from app.connectors.models import DiscoveredAsset, DiscoveryEnumeration
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_schemas import (
    NAMESPACE_KINDS,
    ContainerInput,
    NamespaceKind,
)
from app.source_systems.scan_service import upsert_discovered_container
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.reference_catalog import COUNTRIES
from scripts.reference_domain_architecture import (
    ADDITIONAL_TABLES,
    OBJECT_BLUEPRINTS,
    PHYSICAL_ENRICHMENTS,
    PHYSICAL_FIELDS,
)
from scripts.reference_unity_domain_catalogs import DOMAIN_PREFIXES
from scripts.seed_application_domains_and_daps import (
    DEFINITIONS as DAP_DEFINITIONS,
)
from scripts.seed_application_domains_and_daps import (
    DEMO_MARKER as DAP_DEMO_MARKER,
)
from scripts.seed_reference_data import DOMAINS

logger = logging.getLogger(__name__)
SEED_KEY = "marketplace_dap_technical_assets"
SEED_VERSION = "1"
SEED_METADATA_KEY = "marketplace_demo_seed"
SEED_DESCRIPTION_KEY = "marketplace_demo_seeded_description"
SEED_OWNER_KEY = "marketplace_demo_seeded_owner_id"


@dataclass(frozen=True)
class ColumnDefinition:
    name: str
    native_type: str
    nullable: bool = True


@dataclass(frozen=True)
class TableDefinition:
    name: str
    schema_index: int
    description: str
    field_group: str


@dataclass(frozen=True)
class DomainAssetDefinition:
    domain_key: str
    catalog_name: str
    schemas: tuple[str, str]
    table_description_indices: tuple[int, ...]
    table_owner_indices: tuple[int, ...]
    column_description_rate: float
    tables: tuple[TableDefinition, ...]


@dataclass(frozen=True)
class DomainSeedSummary:
    domain: str
    source_system_code: str
    table_count: int
    column_count: int
    tables_with_description: int
    tables_with_owner: int
    columns_with_description: int
    table_description_coverage_percent: float
    table_owner_coverage_percent: float
    column_description_coverage_percent: float
    mismatch_categories: dict[str, int]


@dataclass(frozen=True)
class SeedResult:
    assets_created: int = 0
    relationships_created: int = 0
    summaries: tuple[DomainSeedSummary, ...] = ()


def _column_group(*fields: str) -> tuple[ColumnDefinition, ...]:
    """Keep domain-specific technical fields concise while validating their types."""
    definitions = []
    for field in fields:
        name, separator, native_type = field.partition(":")
        if not separator or not name or not native_type:
            raise ValueError(f"Invalid technical column definition {field!r}.")
        nullable = not native_type.endswith("!")
        definitions.append(
            ColumnDefinition(
                name=name,
                native_type=native_type.removesuffix("!"),
                nullable=nullable,
            )
        )
    if len({item.name for item in definitions}) != len(definitions):
        raise ValueError("A technical column group cannot repeat column names.")
    return tuple(definitions)


# Column sets emphasize each table's subject instead of repeating generic demo schemas.
COLUMN_GROUPS: dict[str, tuple[ColumnDefinition, ...]] = {
    "customer_party": _column_group(
        "party_type:VARCHAR(40)",
        "legal_name:VARCHAR(180)",
        "display_name:VARCHAR(180)",
        "party_status:VARCHAR(30)",
        "country_code:CHAR(2)",
    ),
    "customer_address": _column_group(
        "address_type:VARCHAR(40)",
        "address_line:VARCHAR(240)",
        "postal_code:VARCHAR(20)",
        "municipality:VARCHAR(100)",
        "country_code:CHAR(2)",
    ),
    "customer_contact": _column_group(
        "email_address:VARCHAR(180)",
        "telephone_number:VARCHAR(40)",
        "preferred_channel:VARCHAR(30)",
        "language_code:CHAR(2)",
        "verified_at:DATETIME",
    ),
    "customer_consent": _column_group(
        "purpose_code:VARCHAR(50)",
        "consent_status:VARCHAR(30)",
        "captured_at:DATETIME",
        "expires_at:DATETIME",
        "capture_channel:VARCHAR(30)",
    ),
    "customer_segment": _column_group(
        "segment_code:VARCHAR(40)",
        "segment_name:VARCHAR(120)",
        "assigned_at:DATETIME",
        "propensity_score:DECIMAL(8,5)",
        "model_version:VARCHAR(30)",
    ),
    "customer_household": _column_group(
        "household_type:VARCHAR(40)",
        "relationship_type:VARCHAR(40)",
        "effective_from:DATE",
        "effective_to:DATE",
        "primary_member:BOOLEAN",
    ),
    "customer_identifier": _column_group(
        "identifier_type:VARCHAR(40)",
        "identifier_value:VARCHAR(100)",
        "issuer_code:VARCHAR(40)",
        "valid_from:DATE",
        "valid_to:DATE",
    ),
    "customer_interaction": _column_group(
        "interaction_type:VARCHAR(40)",
        "channel_code:VARCHAR(30)",
        "occurred_at:DATETIME",
        "outcome_code:VARCHAR(40)",
        "reference_number:VARCHAR(80)",
    ),
    "customer_lifecycle": _column_group(
        "lifecycle_status:VARCHAR(30)",
        "status_reason:TEXT",
        "effective_at:DATETIME",
        "changed_by:VARCHAR(100)",
        "source_event_id:VARCHAR(100)",
    ),
    "customer_preference": _column_group(
        "preference_code:VARCHAR(40)",
        "preference_value:VARCHAR(100)",
        "recorded_at:DATETIME",
        "source_channel:VARCHAR(30)",
        "is_active:BOOLEAN",
    ),
    "finance_account": _column_group(
        "account_code:VARCHAR(40)",
        "account_name:VARCHAR(160)",
        "account_type:VARCHAR(40)",
        "currency_code:CHAR(3)",
        "is_posting_account:BOOLEAN",
    ),
    "finance_journal": _column_group(
        "journal_number:VARCHAR(50)",
        "journal_source:VARCHAR(40)",
        "posting_date:DATE",
        "journal_status:VARCHAR(30)",
        "approved_at:DATETIME",
    ),
    "finance_journal_line": _column_group(
        "line_number:INTEGER!",
        "debit_amount:DECIMAL(18,2)",
        "credit_amount:DECIMAL(18,2)",
        "transaction_currency:CHAR(3)",
        "ledger_account_code:VARCHAR(40)",
    ),
    "finance_cost_center": _column_group(
        "cost_center_code:VARCHAR(40)",
        "cost_center_name:VARCHAR(120)",
        "manager_reference:VARCHAR(80)",
        "valid_from:DATE",
        "valid_to:DATE",
    ),
    "finance_period": _column_group(
        "period_code:VARCHAR(20)",
        "fiscal_year:INTEGER!",
        "period_number:INTEGER!",
        "period_start:DATE!",
        "period_end:DATE!",
    ),
    "finance_balance": _column_group(
        "opening_balance:DECIMAL(18,2)",
        "closing_balance:DECIMAL(18,2)",
        "debit_total:DECIMAL(18,2)",
        "credit_total:DECIMAL(18,2)",
        "balance_currency:CHAR(3)",
    ),
    "finance_reconciliation": _column_group(
        "reconciliation_status:VARCHAR(30)",
        "source_total:DECIMAL(18,2)",
        "ledger_total:DECIMAL(18,2)",
        "difference_amount:DECIMAL(18,2)",
        "reviewed_at:DATETIME",
    ),
    "finance_invoice": _column_group(
        "invoice_number:VARCHAR(50)",
        "supplier_reference:VARCHAR(80)",
        "invoice_date:DATE",
        "due_date:DATE",
        "gross_amount:DECIMAL(18,2)",
    ),
    "finance_payment": _column_group(
        "instruction_reference:VARCHAR(80)",
        "beneficiary_reference:VARCHAR(80)",
        "payment_amount:DECIMAL(18,2)",
        "payment_currency:CHAR(3)",
        "settlement_date:DATE",
    ),
    "finance_budget": _column_group(
        "budget_version:VARCHAR(30)",
        "budget_amount:DECIMAL(18,2)",
        "forecast_amount:DECIMAL(18,2)",
        "scenario_code:VARCHAR(30)",
        "approved_by:VARCHAR(100)",
    ),
    "finance_reporting": _column_group(
        "reporting_line_code:VARCHAR(40)",
        "measure_code:VARCHAR(40)",
        "measure_value:DECIMAL(18,2)",
        "reporting_currency:CHAR(3)",
        "consolidation_scope:VARCHAR(40)",
    ),
    "finance_profit_center": _column_group(
        "profit_center_code:VARCHAR(40)",
        "profit_center_name:VARCHAR(120)",
        "business_unit_code:VARCHAR(40)",
        "effective_from:DATE",
        "effective_to:DATE",
    ),
    "finance_ledger": _column_group(
        "ledger_code:VARCHAR(30)",
        "ledger_name:VARCHAR(100)",
        "ledger_purpose:VARCHAR(80)",
        "accounting_basis:VARCHAR(40)",
        "ledger_status:VARCHAR(30)",
    ),
    "hr_employee": _column_group(
        "employee_reference:VARCHAR(50)",
        "employment_status:VARCHAR(30)",
        "hire_date:DATE",
        "worker_category:VARCHAR(40)",
        "organization_reference:VARCHAR(80)",
    ),
    "hr_organization": _column_group(
        "unit_code:VARCHAR(40)",
        "unit_name:VARCHAR(120)",
        "parent_unit_code:VARCHAR(40)",
        "country_code:CHAR(2)",
        "effective_from:DATE",
    ),
    "hr_position": _column_group(
        "position_code:VARCHAR(40)",
        "position_title:VARCHAR(120)",
        "job_family:VARCHAR(60)",
        "grade_code:VARCHAR(20)",
        "position_status:VARCHAR(30)",
    ),
    "hr_contract": _column_group(
        "contract_type:VARCHAR(40)",
        "contract_status:VARCHAR(30)",
        "start_date:DATE",
        "end_date:DATE",
        "weekly_hours:DECIMAL(5,2)",
    ),
    "hr_capacity": _column_group(
        "capacity_period:VARCHAR(20)",
        "planned_hours:DECIMAL(7,2)",
        "available_hours:DECIMAL(7,2)",
        "allocation_percentage:DECIMAL(5,2)",
        "fte_value:DECIMAL(5,2)",
    ),
    "hr_absence": _column_group(
        "absence_category:VARCHAR(40)",
        "absence_start:DATE",
        "absence_end:DATE",
        "working_days:DECIMAL(5,2)",
        "absence_status:VARCHAR(30)",
    ),
    "hr_learning": _column_group(
        "learning_item_code:VARCHAR(50)",
        "completion_status:VARCHAR(30)",
        "assigned_at:DATETIME",
        "completed_at:DATETIME",
        "expiry_date:DATE",
    ),
    "hr_skill": _column_group(
        "skill_code:VARCHAR(50)",
        "proficiency_level:VARCHAR(30)",
        "assessed_at:DATE",
        "assessment_source:VARCHAR(40)",
        "is_current:BOOLEAN",
    ),
    "it_application": _column_group(
        "application_code:VARCHAR(50)",
        "application_name:VARCHAR(140)",
        "lifecycle_state:VARCHAR(30)",
        "business_capability:VARCHAR(100)",
        "support_group:VARCHAR(80)",
    ),
    "it_infrastructure": _column_group(
        "component_code:VARCHAR(50)",
        "component_type:VARCHAR(40)",
        "hosting_location:VARCHAR(80)",
        "lifecycle_state:VARCHAR(30)",
        "support_team:VARCHAR(80)",
    ),
    "it_platform": _column_group(
        "platform_code:VARCHAR(50)",
        "platform_version:VARCHAR(40)",
        "service_tier:VARCHAR(20)",
        "environment_code:VARCHAR(20)",
        "reviewed_at:DATE",
    ),
    "it_service": _column_group(
        "service_code:VARCHAR(50)",
        "service_name:VARCHAR(140)",
        "service_status:VARCHAR(30)",
        "service_owner_group:VARCHAR(80)",
        "availability_target:DECIMAL(5,2)",
    ),
    "it_change": _column_group(
        "change_reference:VARCHAR(60)",
        "change_category:VARCHAR(40)",
        "change_status:VARCHAR(30)",
        "scheduled_start:DATETIME",
        "implemented_at:DATETIME",
    ),
    "it_deployment": _column_group(
        "deployment_reference:VARCHAR(60)",
        "release_version:VARCHAR(40)",
        "deployment_status:VARCHAR(30)",
        "deployed_at:DATETIME",
        "rollback_available:BOOLEAN",
    ),
    "it_incident": _column_group(
        "incident_reference:VARCHAR(60)",
        "severity_code:VARCHAR(20)",
        "incident_status:VARCHAR(30)",
        "opened_at:DATETIME",
        "resolved_at:DATETIME",
    ),
    "it_environment": _column_group(
        "environment_code:VARCHAR(20)",
        "environment_name:VARCHAR(60)",
        "region_code:VARCHAR(30)",
        "data_residency:VARCHAR(40)",
        "is_production:BOOLEAN",
    ),
    "it_service_measure": _column_group(
        "measure_period:VARCHAR(20)",
        "availability_percentage:DECIMAL(6,3)",
        "response_time_ms:INTEGER",
        "request_count:BIGINT",
        "measurement_status:VARCHAR(30)",
    ),
    "it_configuration": _column_group(
        "configuration_key:VARCHAR(80)",
        "configuration_value:TEXT",
        "effective_at:DATETIME",
        "managed_by:VARCHAR(80)",
        "configuration_state:VARCHAR(30)",
    ),
    "reinsurance_treaty": _column_group(
        "treaty_reference:VARCHAR(60)",
        "treaty_type:VARCHAR(40)",
        "inception_date:DATE",
        "expiry_date:DATE",
        "treaty_status:VARCHAR(30)",
    ),
    "reinsurance_counterparty": _column_group(
        "counterparty_code:VARCHAR(40)",
        "counterparty_name:VARCHAR(160)",
        "counterparty_type:VARCHAR(40)",
        "domicile_country:CHAR(2)",
        "credit_rating:VARCHAR(20)",
    ),
    "reinsurance_exposure": _column_group(
        "exposure_category:VARCHAR(40)",
        "exposure_amount:DECIMAL(18,2)",
        "exposure_currency:CHAR(3)",
        "attachment_point:DECIMAL(18,2)",
        "limit_amount:DECIMAL(18,2)",
    ),
    "reinsurance_premium": _column_group(
        "premium_reference:VARCHAR(60)",
        "premium_amount:DECIMAL(18,2)",
        "premium_currency:CHAR(3)",
        "accounting_date:DATE",
        "settlement_status:VARCHAR(30)",
    ),
    "reinsurance_claim": _column_group(
        "claim_reference:VARCHAR(60)",
        "loss_date:DATE",
        "reported_at:DATETIME",
        "claim_status:VARCHAR(30)",
        "ceded_amount:DECIMAL(18,2)",
    ),
    "reinsurance_coverage": _column_group(
        "coverage_code:VARCHAR(40)",
        "coverage_description:VARCHAR(160)",
        "covered_peril:VARCHAR(60)",
        "coverage_limit:DECIMAL(18,2)",
        "coverage_currency:CHAR(3)",
    ),
    "reinsurance_recovery": _column_group(
        "recovery_reference:VARCHAR(60)",
        "recovery_amount:DECIMAL(18,2)",
        "recovery_currency:CHAR(3)",
        "recovery_status:VARCHAR(30)",
        "received_at:DATE",
    ),
    "reinsurance_transaction": _column_group(
        "transaction_reference:VARCHAR(60)",
        "transaction_type:VARCHAR(40)",
        "transaction_amount:DECIMAL(18,2)",
        "transaction_date:DATE",
        "booking_status:VARCHAR(30)",
    ),
    "reinsurance_renewal": _column_group(
        "renewal_reference:VARCHAR(60)",
        "renewal_date:DATE",
        "renewal_decision:VARCHAR(30)",
        "proposed_limit:DECIMAL(18,2)",
        "reviewed_by:VARCHAR(100)",
    ),
    "reinsurance_allocation": _column_group(
        "allocation_layer:VARCHAR(30)",
        "participation_percentage:DECIMAL(6,3)",
        "allocated_limit:DECIMAL(18,2)",
        "allocation_currency:CHAR(3)",
        "valid_from:DATE",
    ),
    "risk_register": _column_group(
        "risk_reference:VARCHAR(60)",
        "risk_category:VARCHAR(50)",
        "risk_title:VARCHAR(160)",
        "risk_status:VARCHAR(30)",
        "accountable_function:VARCHAR(80)",
    ),
    "risk_assessment": _column_group(
        "assessment_reference:VARCHAR(60)",
        "assessment_date:DATE",
        "inherent_rating:VARCHAR(20)",
        "residual_rating:VARCHAR(20)",
        "assessment_status:VARCHAR(30)",
    ),
    "risk_exposure": _column_group(
        "exposure_type:VARCHAR(40)",
        "exposure_value:DECIMAL(18,2)",
        "exposure_unit:VARCHAR(30)",
        "impact_horizon:VARCHAR(30)",
        "as_of_date:DATE",
    ),
    "risk_control": _column_group(
        "control_reference:VARCHAR(60)",
        "control_name:VARCHAR(160)",
        "control_frequency:VARCHAR(30)",
        "control_owner_group:VARCHAR(80)",
        "control_status:VARCHAR(30)",
    ),
    "risk_control_test": _column_group(
        "test_reference:VARCHAR(60)",
        "test_date:DATE",
        "test_result:VARCHAR(30)",
        "sample_size:INTEGER",
        "finding_count:INTEGER",
    ),
    "risk_incident": _column_group(
        "incident_reference:VARCHAR(60)",
        "incident_category:VARCHAR(40)",
        "reported_at:DATETIME",
        "impact_rating:VARCHAR(20)",
        "resolution_status:VARCHAR(30)",
    ),
    "risk_indicator": _column_group(
        "indicator_code:VARCHAR(40)",
        "indicator_value:DECIMAL(14,4)",
        "threshold_value:DECIMAL(14,4)",
        "indicator_status:VARCHAR(30)",
        "observed_at:DATETIME",
    ),
    "risk_scenario": _column_group(
        "scenario_code:VARCHAR(40)",
        "scenario_name:VARCHAR(140)",
        "scenario_horizon:VARCHAR(30)",
        "likelihood_score:DECIMAL(7,4)",
        "impact_estimate:DECIMAL(18,2)",
    ),
    "risk_issue": _column_group(
        "issue_reference:VARCHAR(60)",
        "issue_severity:VARCHAR(20)",
        "issue_status:VARCHAR(30)",
        "raised_at:DATE",
        "target_resolution_date:DATE",
    ),
    "risk_remediation": _column_group(
        "action_reference:VARCHAR(60)",
        "action_description:TEXT",
        "action_owner_group:VARCHAR(80)",
        "due_date:DATE",
        "completion_status:VARCHAR(30)",
    ),
    "bank_account": _column_group(
        "account_reference:VARCHAR(60)",
        "account_type:VARCHAR(40)",
        "account_status:VARCHAR(30)",
        "currency_code:CHAR(3)",
        "opened_at:DATE",
    ),
    "bank_product": _column_group(
        "product_code:VARCHAR(40)",
        "product_name:VARCHAR(140)",
        "product_family:VARCHAR(50)",
        "interest_basis:VARCHAR(30)",
        "product_status:VARCHAR(30)",
    ),
    "bank_mortgage": _column_group(
        "mortgage_reference:VARCHAR(60)",
        "property_reference:VARCHAR(80)",
        "principal_amount:DECIMAL(18,2)",
        "interest_rate:DECIMAL(7,5)",
        "maturity_date:DATE",
    ),
    "bank_loan": _column_group(
        "loan_reference:VARCHAR(60)",
        "loan_type:VARCHAR(40)",
        "approved_amount:DECIMAL(18,2)",
        "outstanding_amount:DECIMAL(18,2)",
        "repayment_status:VARCHAR(30)",
    ),
    "bank_savings": _column_group(
        "savings_plan_code:VARCHAR(40)",
        "deposit_amount:DECIMAL(18,2)",
        "withdrawal_amount:DECIMAL(18,2)",
        "interest_accrued:DECIMAL(18,2)",
        "statement_date:DATE",
    ),
    "bank_payment": _column_group(
        "payment_reference:VARCHAR(60)",
        "payment_direction:VARCHAR(20)",
        "payment_amount:DECIMAL(18,2)",
        "payment_status:VARCHAR(30)",
        "value_date:DATE",
    ),
    "bank_transaction": _column_group(
        "transaction_reference:VARCHAR(60)",
        "transaction_type:VARCHAR(40)",
        "transaction_amount:DECIMAL(18,2)",
        "booking_timestamp:DATETIME",
        "merchant_category:VARCHAR(40)",
    ),
    "bank_customer": _column_group(
        "party_reference:VARCHAR(60)",
        "customer_segment:VARCHAR(40)",
        "service_channel:VARCHAR(30)",
        "onboarding_status:VARCHAR(30)",
        "relationship_start:DATE",
    ),
    "life_policy": _column_group(
        "policy_reference:VARCHAR(60)",
        "policy_status:VARCHAR(30)",
        "inception_date:DATE",
        "maturity_date:DATE",
        "product_code:VARCHAR(40)",
    ),
    "life_version": _column_group(
        "version_number:INTEGER!",
        "valid_from:DATE!",
        "valid_to:DATE",
        "change_reason:VARCHAR(80)",
        "approved_at:DATETIME",
    ),
    "life_coverage": _column_group(
        "coverage_code:VARCHAR(40)",
        "insured_benefit:DECIMAL(18,2)",
        "benefit_currency:CHAR(3)",
        "waiting_period_days:INTEGER",
        "coverage_status:VARCHAR(30)",
    ),
    "life_premium": _column_group(
        "premium_frequency:VARCHAR(30)",
        "scheduled_amount:DECIMAL(18,2)",
        "premium_due_date:DATE",
        "premium_paid_at:DATE",
        "payment_status:VARCHAR(30)",
    ),
    "life_participant": _column_group(
        "participant_role:VARCHAR(40)",
        "participant_reference:VARCHAR(80)",
        "effective_from:DATE",
        "effective_to:DATE",
        "participant_status:VARCHAR(30)",
    ),
    "life_benefit": _column_group(
        "benefit_type:VARCHAR(40)",
        "benefit_amount:DECIMAL(18,2)",
        "benefit_currency:CHAR(3)",
        "benefit_start:DATE",
        "benefit_status:VARCHAR(30)",
    ),
    "life_beneficiary": _column_group(
        "beneficiary_reference:VARCHAR(80)",
        "beneficiary_type:VARCHAR(40)",
        "allocation_percentage:DECIMAL(6,3)",
        "nomination_date:DATE",
        "nomination_status:VARCHAR(30)",
    ),
    "life_claim": _column_group(
        "claim_reference:VARCHAR(60)",
        "claim_type:VARCHAR(40)",
        "event_date:DATE",
        "claim_amount:DECIMAL(18,2)",
        "claim_status:VARCHAR(30)",
    ),
    "life_event": _column_group(
        "event_type:VARCHAR(40)",
        "event_timestamp:DATETIME",
        "event_source:VARCHAR(40)",
        "event_reference:VARCHAR(80)",
        "processing_status:VARCHAR(30)",
    ),
    "life_surrender": _column_group(
        "surrender_reference:VARCHAR(60)",
        "request_date:DATE",
        "surrender_value:DECIMAL(18,2)",
        "charge_amount:DECIMAL(18,2)",
        "settlement_status:VARCHAR(30)",
    ),
    "nonlife_policy": _column_group(
        "policy_reference:VARCHAR(60)",
        "policy_status:VARCHAR(30)",
        "inception_date:DATE",
        "renewal_date:DATE",
        "product_code:VARCHAR(40)",
    ),
    "nonlife_object": _column_group(
        "object_type:VARCHAR(40)",
        "object_reference:VARCHAR(80)",
        "risk_location_code:VARCHAR(40)",
        "insured_value:DECIMAL(18,2)",
        "object_status:VARCHAR(30)",
    ),
    "nonlife_coverage": _column_group(
        "coverage_code:VARCHAR(40)",
        "covered_peril:VARCHAR(60)",
        "coverage_limit:DECIMAL(18,2)",
        "deductible_amount:DECIMAL(18,2)",
        "coverage_currency:CHAR(3)",
    ),
    "nonlife_claim": _column_group(
        "claim_reference:VARCHAR(60)",
        "incident_reference:VARCHAR(80)",
        "reported_date:DATE",
        "claim_status:VARCHAR(30)",
        "fraud_review_status:VARCHAR(30)",
    ),
    "nonlife_reserve": _column_group(
        "reserve_type:VARCHAR(40)",
        "case_reserve:DECIMAL(18,2)",
        "expense_reserve:DECIMAL(18,2)",
        "reserve_currency:CHAR(3)",
        "last_reviewed_at:DATE",
    ),
    "nonlife_payment": _column_group(
        "payment_reference:VARCHAR(60)",
        "payee_reference:VARCHAR(80)",
        "payment_amount:DECIMAL(18,2)",
        "payment_date:DATE",
        "payment_status:VARCHAR(30)",
    ),
    "nonlife_recovery": _column_group(
        "recovery_reference:VARCHAR(60)",
        "recovery_type:VARCHAR(40)",
        "recovery_amount:DECIMAL(18,2)",
        "recovery_source:VARCHAR(60)",
        "recovery_status:VARCHAR(30)",
    ),
    "nonlife_incident": _column_group(
        "incident_reference:VARCHAR(60)",
        "incident_type:VARCHAR(40)",
        "incident_date:DATE",
        "incident_location:VARCHAR(100)",
        "severity_code:VARCHAR(20)",
    ),
    "nonlife_assessment": _column_group(
        "assessment_reference:VARCHAR(60)",
        "assessment_type:VARCHAR(40)",
        "assessed_value:DECIMAL(18,2)",
        "assessed_at:DATETIME",
        "assessment_outcome:VARCHAR(30)",
    ),
    "nonlife_status": _column_group(
        "status_code:VARCHAR(30)",
        "status_reason:VARCHAR(100)",
        "status_effective_at:DATETIME",
        "status_changed_by:VARCHAR(80)",
        "status_sequence:INTEGER!",
    ),
    "international_unit": _column_group(
        "business_unit_code:VARCHAR(40)",
        "business_unit_name:VARCHAR(140)",
        "operating_country:CHAR(2)",
        "local_status:VARCHAR(30)",
        "reporting_currency:CHAR(3)",
    ),
    "international_country": _column_group(
        "country_code:CHAR(2)",
        "country_name:VARCHAR(120)",
        "region_code:VARCHAR(30)",
        "valid_from:DATE",
        "valid_to:DATE",
    ),
    "international_organization": _column_group(
        "organization_code:VARCHAR(50)",
        "organization_name:VARCHAR(140)",
        "parent_organization_code:VARCHAR(50)",
        "organization_type:VARCHAR(40)",
        "effective_date:DATE",
    ),
    "international_product": _column_group(
        "local_product_code:VARCHAR(50)",
        "global_product_code:VARCHAR(50)",
        "market_segment:VARCHAR(40)",
        "launch_date:DATE",
        "local_product_status:VARCHAR(30)",
    ),
    "international_report": _column_group(
        "reporting_period:VARCHAR(20)",
        "report_code:VARCHAR(40)",
        "submission_date:DATE",
        "submission_status:VARCHAR(30)",
        "reporting_unit:VARCHAR(50)",
    ),
    "international_regulation": _column_group(
        "requirement_code:VARCHAR(50)",
        "jurisdiction_code:VARCHAR(30)",
        "effective_from:DATE",
        "review_due_date:DATE",
        "compliance_status:VARCHAR(30)",
    ),
    "international_partner": _column_group(
        "partner_code:VARCHAR(50)",
        "partner_type:VARCHAR(40)",
        "partner_country:CHAR(2)",
        "relationship_status:VARCHAR(30)",
        "review_date:DATE",
    ),
    "international_localization": _column_group(
        "locale_code:VARCHAR(15)",
        "language_code:CHAR(2)",
        "localized_label:VARCHAR(180)",
        "translation_status:VARCHAR(30)",
        "reviewed_at:DATE",
    ),
    "international_operation": _column_group(
        "operation_code:VARCHAR(50)",
        "operation_type:VARCHAR(40)",
        "operation_region:VARCHAR(50)",
        "started_at:DATETIME",
        "operation_status:VARCHAR(30)",
    ),
    "international_status": _column_group(
        "status_domain:VARCHAR(50)",
        "status_code:VARCHAR(30)",
        "status_label:VARCHAR(100)",
        "sort_order:INTEGER!",
        "is_current:BOOLEAN",
    ),
    "international_legal_entity": _column_group(
        "legal_entity_code:VARCHAR(50)",
        "legal_entity_name:VARCHAR(140)",
        "registration_country:CHAR(2)",
        "entity_type:VARCHAR(40)",
        "entity_status:VARCHAR(30)",
    ),
    "international_calendar": _column_group(
        "calendar_code:VARCHAR(40)",
        "calendar_date:DATE!",
        "business_day:BOOLEAN!",
        "holiday_name:VARCHAR(100)",
        "market_code:VARCHAR(30)",
    ),
}


def _tables(
    schema_names: tuple[str, str],
    rows: tuple[tuple[str, int, str, str], ...],
) -> tuple[TableDefinition, ...]:
    """Attach each table to a subject schema without imposing a medallion pattern."""
    result = []
    for name, schema_index, description, field_group in rows:
        if schema_index not in (0, 1):
            raise ValueError(f"Invalid schema index for table {name!r}.")
        if field_group not in COLUMN_GROUPS:
            raise ValueError(f"Unknown column group {field_group!r} for {name!r}.")
        result.append(TableDefinition(name, schema_index, description, field_group))
    if len({item.name for item in result}) != len(result):
        raise ValueError("Table names must be unique within a DAP catalog.")
    if any(not schema_names[item.schema_index] for item in result):
        raise ValueError("Every table must belong to a named schema.")
    return tuple(result)


def _columns_for_table(
    table: TableDefinition, index: int
) -> tuple[ColumnDefinition, ...]:
    """Choose a varied audit pair that does not repeat a business column."""
    if table.field_group.startswith("country_"):
        return COLUMN_GROUPS[table.field_group]
    business_columns = (
        ColumnDefinition(f"{table.name}_id", "BIGINT", nullable=False),
        *COLUMN_GROUPS[table.field_group],
        *(
            ColumnDefinition(name, native_type)
            for name, native_type in PHYSICAL_ENRICHMENTS.get(table.name, ())
        ),
        # Explicit legacy fields close the remaining shared-model implementation gaps.
        *{
            "customer_profile": (
                ColumnDefinition("customer_reference", "VARCHAR(64)"),
            ),
            "financial_period": (ColumnDefinition("period_status", "VARCHAR(30)"),),
            "policy_coverage": (ColumnDefinition("expiration_date", "DATE"),),
            "claim_record": (ColumnDefinition("loss_date", "DATE"),),
        }.get(table.name, ()),
    )
    existing_names = {column.name for column in business_columns}
    for offset in range(len(TABLE_AUDIT_COLUMNS)):
        audit = TABLE_AUDIT_COLUMNS[(index + offset) % len(TABLE_AUDIT_COLUMNS)]
        if not existing_names.intersection(column.name for column in audit):
            return (*business_columns, *audit)
    raise RuntimeError(f"No compatible audit fields for {table.name!r}.")


DOMAIN_ASSETS = (
    DomainAssetDefinition(
        "customer",
        "customer_data",
        ("customer_core", "customer_engagement"),
        (0, 2, 4, 5, 6, 7, 8),
        (0, 1, 3, 5, 6, 7, 8),
        0.55,
        _tables(
            ("customer_core", "customer_engagement"),
            (
                (
                    "customer_profile",
                    0,
                    "A consolidated profile of a customer party and its servicing state.",
                    "customer_party",
                ),
                (
                    "party_role",
                    0,
                    "Roles that a party holds in customer and partner relationships.",
                    "customer_lifecycle",
                ),
                (
                    "customer_address",
                    0,
                    "Postal and residential address records associated with customer parties.",
                    "customer_address",
                ),
                (
                    "contact_preference",
                    0,
                    "Customer-selected channels and contact preferences.",
                    "customer_preference",
                ),
                (
                    "consent_record",
                    0,
                    "Purpose-specific consent decisions and their effective periods.",
                    "customer_consent",
                ),
                (
                    "household_relationship",
                    1,
                    "Relationships used to group customers into households.",
                    "customer_household",
                ),
                (
                    "customer_segment",
                    1,
                    "Customer segment assignments and their analytical scores.",
                    "customer_segment",
                ),
                (
                    "interaction_history",
                    1,
                    "Recorded customer interactions across servicing channels.",
                    "customer_interaction",
                ),
                (
                    "customer_identifier",
                    0,
                    "Identifiers used to match customer records across sources.",
                    "customer_identifier",
                ),
                (
                    "customer_lifecycle_status",
                    1,
                    "Customer lifecycle status transitions and their reasons.",
                    "customer_lifecycle",
                ),
            ),
        ),
    ),
    DomainAssetDefinition(
        "finance",
        "finance_ledger",
        ("general_ledger", "financial_planning"),
        tuple(index for index in range(12) if index != 1),
        tuple(index for index in range(12) if index != 2),
        0.82,
        _tables(
            ("general_ledger", "financial_planning"),
            (
                (
                    "ledger_account",
                    0,
                    "Chart-of-account entries used to classify general-ledger postings.",
                    "finance_account",
                ),
                (
                    "journal_entry",
                    0,
                    "Journal headers describing accounting events and their posting state.",
                    "finance_journal",
                ),
                (
                    "journal_line",
                    0,
                    "Debit and credit lines assigned to ledger accounts and currencies.",
                    "finance_journal_line",
                ),
                (
                    "cost_center",
                    0,
                    "Organizational cost centers and their validity periods.",
                    "finance_cost_center",
                ),
                (
                    "profit_center",
                    0,
                    "Profit centers linked to business units and reporting structures.",
                    "finance_profit_center",
                ),
                (
                    "financial_period",
                    0,
                    "Fiscal periods and dates used to control financial reporting.",
                    "finance_period",
                ),
                (
                    "trial_balance",
                    0,
                    "Account balances aggregated for a financial period.",
                    "finance_balance",
                ),
                (
                    "account_reconciliation",
                    0,
                    "Reconciliation totals, variances and review outcomes.",
                    "finance_reconciliation",
                ),
                (
                    "supplier_invoice",
                    0,
                    "Supplier invoice amounts, dates and settlement references.",
                    "finance_invoice",
                ),
                (
                    "payment_instruction",
                    0,
                    "Payment instructions and their settlement details.",
                    "finance_payment",
                ),
                (
                    "budget_plan",
                    1,
                    "Approved budget and forecast amounts by scenario and reporting scope.",
                    "finance_budget",
                ),
                (
                    "management_report_fact",
                    1,
                    "Management reporting measures at period and reporting-line grain.",
                    "finance_reporting",
                ),
            ),
        ),
    ),
    DomainAssetDefinition(
        "hr",
        "workforce_data",
        ("people_records", "workforce_planning"),
        (0, 2, 4),
        (0, 1, 5),
        0.28,
        _tables(
            ("people_records", "workforce_planning"),
            (
                (
                    "employee_record",
                    0,
                    "Employee references and employment state.",
                    "hr_employee",
                ),
                (
                    "organization_unit",
                    0,
                    "Organizational units and their reporting parents.",
                    "hr_organization",
                ),
                (
                    "position_record",
                    0,
                    "Positions, job families and grade references.",
                    "hr_position",
                ),
                (
                    "employment_contract",
                    0,
                    "Employment contract dates, hours and status.",
                    "hr_contract",
                ),
                (
                    "workforce_capacity",
                    1,
                    "Planned and available workforce capacity by planning period.",
                    "hr_capacity",
                ),
                (
                    "absence_summary",
                    1,
                    "Absence periods and summarized working-day impact.",
                    "hr_absence",
                ),
                (
                    "learning_completion",
                    1,
                    "Learning assignments, completion and renewal dates.",
                    "hr_learning",
                ),
                (
                    "skill_profile",
                    1,
                    "Skill assessments and current proficiency indicators.",
                    "hr_skill",
                ),
            ),
        ),
    ),
    DomainAssetDefinition(
        "it",
        "technology_operations",
        ("technology_inventory", "service_operations"),
        (0, 2, 4, 6),
        (0, 1, 5),
        0.30,
        _tables(
            ("technology_inventory", "service_operations"),
            (
                (
                    "application_register",
                    0,
                    "Applications and their lifecycle and support context.",
                    "it_application",
                ),
                (
                    "infrastructure_component",
                    0,
                    "Infrastructure components and their hosting context.",
                    "it_infrastructure",
                ),
                (
                    "platform_inventory",
                    0,
                    "Technology platforms, versions and service tiers.",
                    "it_platform",
                ),
                (
                    "service_catalogue",
                    1,
                    "Technology services and their support ownership groups.",
                    "it_service",
                ),
                (
                    "change_record",
                    1,
                    "Technology changes and planned implementation windows.",
                    "it_change",
                ),
                (
                    "deployment_event",
                    1,
                    "Application releases and deployment outcomes.",
                    "it_deployment",
                ),
                (
                    "technology_incident",
                    1,
                    "Technology incidents and their resolution state.",
                    "it_incident",
                ),
                (
                    "environment_register",
                    0,
                    "Technology environments and regional data-residency labels.",
                    "it_environment",
                ),
                (
                    "service_level_measure",
                    1,
                    "Availability and response measures for technology services.",
                    "it_service_measure",
                ),
                (
                    "configuration_item",
                    0,
                    "Managed configuration values and their current state.",
                    "it_configuration",
                ),
            ),
        ),
    ),
    DomainAssetDefinition(
        "re",
        "reinsurance_data",
        ("treaty_management", "reinsurance_claims"),
        (0, 2, 4, 5, 6, 7, 8),
        (0, 1, 5, 6, 7, 8),
        0.56,
        _tables(
            ("treaty_management", "reinsurance_claims"),
            (
                (
                    "reinsurance_treaty",
                    0,
                    "Treaty terms, dates and lifecycle state.",
                    "reinsurance_treaty",
                ),
                (
                    "treaty_counterparty",
                    0,
                    "Counterparties and their domicile and credit-rating references.",
                    "reinsurance_counterparty",
                ),
                (
                    "treaty_exposure",
                    0,
                    "Exposure amounts, attachment points and treaty limits.",
                    "reinsurance_exposure",
                ),
                (
                    "ceded_premium",
                    0,
                    "Premium amounts and settlement state for reinsurance arrangements.",
                    "reinsurance_premium",
                ),
                (
                    "ceded_claim",
                    1,
                    "Claims reported under reinsurance arrangements.",
                    "reinsurance_claim",
                ),
                (
                    "reinsurance_coverage",
                    0,
                    "Covered perils, limits and currency for treaty coverage.",
                    "reinsurance_coverage",
                ),
                (
                    "recovery_record",
                    1,
                    "Reinsurance recovery amounts and receipt status.",
                    "reinsurance_recovery",
                ),
                (
                    "treaty_transaction",
                    0,
                    "Financial transactions associated with treaty administration.",
                    "reinsurance_transaction",
                ),
                (
                    "treaty_renewal",
                    0,
                    "Renewal proposals, decisions and review dates.",
                    "reinsurance_renewal",
                ),
                (
                    "exposure_allocation",
                    1,
                    "Allocated limits and participation across reinsurance layers.",
                    "reinsurance_allocation",
                ),
            ),
        ),
    ),
    DomainAssetDefinition(
        "risk",
        "risk_analytics",
        ("risk_register", "risk_measurement"),
        (0, 2, 4, 5, 6, 7, 8),
        (0, 1, 3, 5, 6, 7, 8),
        0.62,
        _tables(
            ("risk_register", "risk_measurement"),
            (
                (
                    "risk_register_entry",
                    0,
                    "Risks, categories and accountable business functions.",
                    "risk_register",
                ),
                (
                    "risk_assessment",
                    0,
                    "Inherent and residual ratings from risk assessments.",
                    "risk_assessment",
                ),
                (
                    "risk_exposure",
                    0,
                    "Exposure measurements and their units and horizons.",
                    "risk_exposure",
                ),
                (
                    "control_register",
                    0,
                    "Controls, operating frequency and accountable groups.",
                    "risk_control",
                ),
                (
                    "control_test_result",
                    1,
                    "Control test outcomes, sample sizes and findings.",
                    "risk_control_test",
                ),
                (
                    "operational_risk_incident",
                    1,
                    "Operational incidents and their impact and resolution status.",
                    "risk_incident",
                ),
                (
                    "key_risk_indicator",
                    1,
                    "Indicator values and thresholds observed over time.",
                    "risk_indicator",
                ),
                (
                    "risk_scenario",
                    1,
                    "Risk scenarios, likelihoods and estimated impacts.",
                    "risk_scenario",
                ),
                (
                    "risk_issue",
                    0,
                    "Open risk issues, severity and target resolution dates.",
                    "risk_issue",
                ),
                (
                    "remediation_action",
                    1,
                    "Actions intended to reduce or resolve identified risks.",
                    "risk_remediation",
                ),
            ),
        ),
    ),
    DomainAssetDefinition(
        "bank",
        "banking_data",
        ("banking_products", "customer_accounts"),
        tuple(range(8)),
        (0, 1, 3, 4, 5, 6, 7),
        0.82,
        _tables(
            ("banking_products", "customer_accounts"),
            (
                (
                    "bank_account",
                    1,
                    "Account types, currencies and account opening state.",
                    "bank_account",
                ),
                (
                    "banking_product",
                    0,
                    "Banking product definitions and their status.",
                    "bank_product",
                ),
                (
                    "mortgage_contract",
                    0,
                    "Mortgage principal, interest terms and maturity.",
                    "bank_mortgage",
                ),
                (
                    "loan_account",
                    1,
                    "Loan balances, repayment terms and status.",
                    "bank_loan",
                ),
                (
                    "savings_plan",
                    0,
                    "Savings deposits, withdrawals and accrued interest.",
                    "bank_savings",
                ),
                (
                    "payment_order",
                    1,
                    "Payment direction, amount and settlement state.",
                    "bank_payment",
                ),
                (
                    "account_transaction",
                    1,
                    "Booked transactions and merchant categorization.",
                    "bank_transaction",
                ),
                (
                    "bank_customer_relationship",
                    1,
                    "Customer relationship and onboarding context for banking services.",
                    "bank_customer",
                ),
            ),
        ),
    ),
    DomainAssetDefinition(
        "life",
        "life_pensions",
        ("policy_administration", "benefits_and_claims"),
        tuple(index for index in range(10) if index != 1),
        tuple(index for index in range(10) if index != 2),
        0.80,
        _tables(
            ("policy_administration", "benefits_and_claims"),
            (
                (
                    "life_policy",
                    0,
                    "Life and pension policy terms and lifecycle state.",
                    "life_policy",
                ),
                (
                    "policy_version",
                    0,
                    "Versioned policy terms and approval dates.",
                    "life_version",
                ),
                (
                    "policy_coverage",
                    0,
                    "Insured benefits, waiting periods and coverage status.",
                    "life_coverage",
                ),
                (
                    "premium_schedule",
                    0,
                    "Scheduled premium amounts and payment dates.",
                    "life_premium",
                ),
                (
                    "policy_participant",
                    0,
                    "Policy participant roles and their validity.",
                    "life_participant",
                ),
                (
                    "benefit_entitlement",
                    1,
                    "Benefit amounts and eligibility status.",
                    "life_benefit",
                ),
                (
                    "beneficiary_nomination",
                    1,
                    "Beneficiary allocations and nomination status.",
                    "life_beneficiary",
                ),
                (
                    "life_claim",
                    1,
                    "Claim events, amounts and processing state for life policies.",
                    "life_claim",
                ),
                (
                    "policy_event",
                    0,
                    "Policy events and their processing outcomes.",
                    "life_event",
                ),
                (
                    "surrender_request",
                    1,
                    "Surrender values, charges and settlement status.",
                    "life_surrender",
                ),
            ),
        ),
    ),
    DomainAssetDefinition(
        "nonlife",
        "nonlife_insurance",
        ("policy_and_objects", "claims_and_recovery"),
        tuple(index for index in range(10) if index != 1),
        tuple(index for index in range(10) if index != 2),
        0.78,
        _tables(
            ("policy_and_objects", "claims_and_recovery"),
            (
                (
                    "nonlife_policy",
                    0,
                    "Non-life policy terms, dates and product references.",
                    "nonlife_policy",
                ),
                (
                    "insured_object",
                    0,
                    "Insured objects, locations and insured values.",
                    "nonlife_object",
                ),
                (
                    "coverage_record",
                    0,
                    "Covered perils, limits and deductibles.",
                    "nonlife_coverage",
                ),
                (
                    "claim_record",
                    1,
                    "Reported claims, incident references and review state.",
                    "nonlife_claim",
                ),
                (
                    "claim_reserve",
                    1,
                    "Case and expense reserves by currency.",
                    "nonlife_reserve",
                ),
                (
                    "claim_payment",
                    1,
                    "Claim payments and payee references.",
                    "nonlife_payment",
                ),
                (
                    "recovery_record",
                    1,
                    "Recovery amounts, sources and processing state.",
                    "nonlife_recovery",
                ),
                (
                    "insured_incident",
                    1,
                    "Incidents, locations and severity references.",
                    "nonlife_incident",
                ),
                (
                    "claim_assessment",
                    1,
                    "Claim assessments, values and outcomes.",
                    "nonlife_assessment",
                ),
                (
                    "claim_status_history",
                    1,
                    "Claim status changes and their effective timestamps.",
                    "nonlife_status",
                ),
            ),
        ),
    ),
    DomainAssetDefinition(
        "int",
        "international_reference",
        ("regional_operations", "shared_reference"),
        (0, 2, 4, 6),
        (0, 1, 5, 7),
        0.25,
        _tables(
            ("regional_operations", "shared_reference"),
            (
                (
                    "business_unit",
                    0,
                    "Business units operating across international markets.",
                    "international_unit",
                ),
                (
                    "country_reference",
                    1,
                    "Country codes, names and validity periods.",
                    "international_country",
                ),
                (
                    "organization_hierarchy",
                    0,
                    "Organizational hierarchy identifiers and effective dates.",
                    "international_organization",
                ),
                (
                    "regional_product",
                    0,
                    "Local products mapped to shared product references.",
                    "international_product",
                ),
                (
                    "local_reporting_submission",
                    1,
                    "Regional reporting submissions and their status.",
                    "international_report",
                ),
                (
                    "regulatory_requirement",
                    1,
                    "Jurisdiction-specific requirement dates and compliance state.",
                    "international_regulation",
                ),
                (
                    "business_partner",
                    0,
                    "Partner references, operating countries and review dates.",
                    "international_partner",
                ),
                (
                    "localized_label",
                    1,
                    "Localized labels and translation review status.",
                    "international_localization",
                ),
                (
                    "regional_operation",
                    0,
                    "Regional operations and their current execution state.",
                    "international_operation",
                ),
                (
                    "shared_status_code",
                    1,
                    "Shared status values with labels and stable ordering.",
                    "international_status",
                ),
                (
                    "legal_entity_reference",
                    1,
                    "Legal entity names, registration countries and type.",
                    "international_legal_entity",
                ),
                (
                    "business_calendar",
                    1,
                    "Business-day and holiday reference by market.",
                    "international_calendar",
                ),
            ),
        ),
    ),
)

TABLE_AUDIT_COLUMNS = (
    _column_group("created_at:DATETIME!", "updated_at:DATETIME!"),
    _column_group("effective_from:DATE", "effective_to:DATE"),
    _column_group("source_record_key:VARCHAR(100)", "change_sequence:INTEGER"),
)
TYPE_CODES: dict[str, str] = {
    "BIGINT": "integer",
    "INTEGER": "integer",
    "DECIMAL": "decimal",
    "BOOLEAN": "boolean",
    "DATE": "date",
    "DATETIME": "datetime",
    "TIMESTAMP": "datetime",
    "TEXT": "text",
    "VARCHAR": "string",
    "CHAR": "string",
}


for country in COUNTRIES:
    # Bind the six governed subjects and four smaller operational support tables explicitly.
    country_blueprints = [b for b in OBJECT_BLUEPRINTS if b.domain_key == country.key]
    country_tables: list[TableDefinition] = []
    for blueprint in country_blueprints:
        group = f"country_{country.key}_{blueprint.table_name}"
        COLUMN_GROUPS[group] = tuple(
            ColumnDefinition(name, native, nullable=not name.endswith("_id"))
            for name, native in PHYSICAL_FIELDS[country.key, blueprint.table_name]
        )
        country_tables.append(
            TableDefinition(
                blueprint.table_name,
                len(country_tables) % 2,
                f"Fictional {country.name} {blueprint.table_name.replace('_', ' ')} "
                f"records supporting {country.emphasis}.",
                group,
            )
        )
    for name in country.extra_tables:
        group = f"country_{country.key}_{name}"
        COLUMN_GROUPS[group] = _column_group(
            f"{name}_id:BIGINT!",
            f"{name}_reference:VARCHAR(80)",
            "country_code:CHAR(2)",
            "status_code:VARCHAR(30)",
            "observed_at:DATETIME",
            "source_record_key:VARCHAR(100)",
            "created_at:DATETIME!",
            "updated_at:DATETIME!",
        )
        country_tables.append(
            TableDefinition(
                name,
                len(country_tables) % 2,
                f"Fictional {country.name} {name.replace('_', ' ')} "
                f"records supporting {country.emphasis}.",
                group,
            )
        )
    DOMAIN_ASSETS += (
        DomainAssetDefinition(
            country.key,
            f"{country.key}_{country.slug}_prd",
            (f"{country.key}_core", f"{country.key}_services"),
            tuple(range(9)),
            tuple(range(9)),
            0.85,
            tuple(country_tables),
        ),
    )

# Catalog prefixes are the published domain boundaries, including ISO country prefixes.
DOMAIN_ASSETS = tuple(
    replace(item, catalog_name=f"{DOMAIN_PREFIXES[item.domain_key]}_data")
    for item in DOMAIN_ASSETS
)

BASE_DOMAIN_ASSETS = DOMAIN_ASSETS

# Additional tables implement actual communication, lifecycle, claim and currency subjects.
for domain_key, specifications in ADDITIONAL_TABLES.items():
    for name, _schema, _description, fields in specifications:
        COLUMN_GROUPS[f"operational_{domain_key}_{name}"] = tuple(
            ColumnDefinition(field, native_type) for field, native_type in fields
        )
DOMAIN_ASSETS = tuple(
    replace(
        definition,
        tables=(
            *definition.tables,
            *(
                TableDefinition(
                    name,
                    schema,
                    description,
                    f"operational_{definition.domain_key}_{name}",
                )
                for name, schema, description, _fields in ADDITIONAL_TABLES.get(
                    definition.domain_key, ()
                )
            ),
        ),
    )
    for definition in BASE_DOMAIN_ASSETS
)


def _validate_specifications() -> None:
    """Reject seed-definition mistakes before opening a write transaction."""
    domain_keys = [item.domain_key for item in DOMAIN_ASSETS]
    dap_keys = [item.domain_key for item in DAP_DEFINITIONS]
    if (
        len(domain_keys) != len(DOMAINS)
        or len(set(domain_keys)) != len(DOMAINS)
        or set(domain_keys) != set(dap_keys)
    ):
        raise RuntimeError(
            "Technical Asset definitions must cover each DAP domain exactly once."
        )
    table_count = sum(len(item.tables) for item in DOMAIN_ASSETS)
    if not 6 * len(DOMAINS) <= table_count <= 21 * len(DOMAINS):
        raise RuntimeError(
            f"The technical demo seed must declare {6 * len(DOMAINS)} to "
            f"{21 * len(DOMAINS)} tables across {len(DOMAINS)} Domains; found {table_count}."
        )
    for definition in DOMAIN_ASSETS:
        if definition.domain_key in {country.key for country in COUNTRIES} and (
            len(definition.tables) != 10
            or any(
                len(_columns_for_table(table, index)) != 8
                for index, table in enumerate(definition.tables)
            )
        ):
            raise RuntimeError(
                f"{definition.domain_key} requires ten tables with eight columns each."
            )
        if not definition.tables:
            raise RuntimeError(f"No tables are declared for {definition.domain_key!r}.")
        if len(set(definition.table_description_indices)) != len(
            definition.table_description_indices
        ) or len(set(definition.table_owner_indices)) != len(
            definition.table_owner_indices
        ):
            raise RuntimeError(
                f"Duplicate maturity indices for {definition.domain_key!r}."
            )
        if any(
            index < 0 or index >= len(definition.tables)
            for index in (
                *definition.table_description_indices,
                *definition.table_owner_indices,
            )
        ):
            raise RuntimeError(
                f"Out-of-range maturity index for {definition.domain_key!r}."
            )
        if not 0 <= definition.column_description_rate <= 1:
            raise RuntimeError(
                f"Invalid column description rate for {definition.domain_key!r}."
            )
        for index, table in enumerate(definition.tables):
            fields = _columns_for_table(table, index)
            if len({field.name for field in fields}) != len(fields):
                raise RuntimeError(
                    f"Duplicate generated columns in {definition.domain_key}."
                    f"{table.name}."
                )
            if any(
                field.native_type.split("(", 1)[0].rstrip("!") not in TYPE_CODES
                for field in fields
            ):
                raise RuntimeError(
                    f"Unsupported native type in {definition.domain_key}.{table.name}."
                )


def _qualified_name(source_code: str, *parts: str) -> str:
    """Build a stable, source-scoped identity without database-generated values."""
    return "unity_catalog://" + "/".join(
        quote(part, safe="") for part in (source_code, *parts)
    )


def _external_id(qualified_name: str) -> str:
    # Match the connector's fallback identities when no provider IDs are available.
    depth = len(qualified_name.partition("://")[2].split("/")) - 1
    if depth == 4:
        parent, _, column = qualified_name.rpartition("/")
        token = _external_id(parent) + "\0" + unquote(column)
        return "uc:column:name:" + sha256(token.encode()).hexdigest()
    namespace = {1: "catalog", 2: "schema", 3: "object"}[depth]
    return "uc:" + namespace + ":name:" + sha256(qualified_name.encode()).hexdigest()


def _logical_type(native_type: str) -> tuple[str, int | None, int | None]:
    """Map familiar SQL type declarations to the existing typed column attributes."""
    base_type = native_type.partition("(")[0].upper()
    logical_type = TYPE_CODES.get(base_type)
    if logical_type is None:
        raise RuntimeError(f"Unsupported demo SQL type {native_type!r}.")
    if logical_type != "decimal":
        return logical_type, None, None
    precision_scale = re.search(r"\((\d+)(?:,(\d+))?\)", native_type)
    if precision_scale is None:
        return logical_type, None, None
    precision = int(precision_scale.group(1))
    scale = int(precision_scale.group(2) or 0)
    return logical_type, precision, scale


def _field_description(domain_name: str, table_name: str, field_name: str) -> str:
    """Explain a business field in the context of its technical table."""
    label = field_name.replace("_", " ")
    table_label = table_name.replace("_", " ")
    return f"{label.capitalize()} recorded for {table_label} in the {domain_name} Data Domain."


def _column_description_indices(
    definition: DomainAssetDefinition, total_columns: int
) -> set[int]:
    """Meet each domain's deterministic column-description target while leaving one table sparse."""
    target = round(total_columns * definition.column_description_rate)
    if target == 0:
        return set()
    # Keep one described identifier on the first table and leave its other columns undocumented.
    selected = {0}
    first_table_columns = len(_columns_for_table(definition.tables[0], 0))
    candidates = list(range(first_table_columns, total_columns))
    remaining = target - 1
    if remaining > len(candidates):
        raise RuntimeError(
            f"Column description target cannot preserve a sparse first table "
            f"for {definition.domain_key!r}."
        )
    if remaining == 1:
        selected.add(candidates[len(candidates) // 2])
    elif remaining > 1:
        for index in range(remaining):
            position = round(index * (len(candidates) - 1) / (remaining - 1))
            selected.add(candidates[position])
    return selected


@contextmanager
def retained_inventory(db: Session) -> Iterator[None]:
    """Offline imports must reuse retained identities even after published filters hide them from discovery."""
    previous = db.info.get("include_excluded_assets", False)
    db.info["include_excluded_assets"] = True
    try:
        yield
    finally:
        db.info["include_excluded_assets"] = previous


def _resolve_prerequisites(
    db: Session,
) -> dict[str, tuple[Domain, SourceSystem, list[User]]]:
    """Resolve each canonical domain, DAP and only that domain's existing members."""
    domain_definitions = {item.domain_key: item for item in DAP_DEFINITIONS}
    list(
        db.scalars(
            select(SourceSystem)
            .where(
                SourceSystem.code.in_(
                    [item.source_system_code for item in DAP_DEFINITIONS]
                )
            )
            .order_by(SourceSystem.id)
            .with_for_update(of=SourceSystem)
        )
    )
    resolved: dict[str, tuple[Domain, SourceSystem, list[User]]] = {}
    role_order = {"data_domain_owner": 0, "lead_data_steward": 1, "steward": 2}
    for seed_definition in DOMAIN_ASSETS:
        dap_definition = domain_definitions[seed_definition.domain_key]
        expected_domain_name = next(
            item.name for item in DOMAINS if item.key == seed_definition.domain_key
        )
        domains = list(
            db.scalars(select(Domain).where(Domain.name == expected_domain_name))
        )
        if len(domains) != 1:
            raise RuntimeError(
                f"Expected exactly one existing Data Domain for "
                f"{seed_definition.domain_key!r}; found {len(domains)}. "
                "Run scripts.seed_reference_data and resolve the missing or duplicate domain."
            )
        domain = domains[0]
        dap_matches = list(
            db.scalars(
                select(SourceSystem)
                .where(SourceSystem.code == dap_definition.source_system_code)
                .with_for_update(of=SourceSystem)
            )
        )
        if len(dap_matches) != 1:
            raise RuntimeError(
                f"Expected exactly one DAP Source System "
                f"{dap_definition.source_system_code!r}; found {len(dap_matches)}. "
                "Run scripts.seed_application_domains_and_daps first."
            )
        source = dap_matches[0]
        if (
            source.name != dap_definition.source_system_name
            or source.source_type != "databricks_unity_catalog"
            or source.data_domain_id is not None
            or source.application_domain_id is None
            or (source.description or "").find(DAP_DEMO_MARKER) < 0
        ):
            raise RuntimeError(
                f"DAP Source System {source.code!r} does not match the expected "
                f"demo identity and links for Data Domain {domain.name!r}. "
                "Repair or rerun scripts.seed_application_domains_and_daps."
            )
        application_domain = db.scalar(
            select(ApplicationDomain).where(
                ApplicationDomain.name == dap_definition.application_domain_name
            )
        )
        if (
            application_domain is None
            or application_domain.name != dap_definition.application_domain_name
            or application_domain.application_domain_owner_id
            != domain.functional_owner_id
        ):
            raise RuntimeError(
                f"DAP Source System {source.code!r} has no matching "
                "Application Domain owner."
            )
        all_members = list(
            db.scalars(
                select(User)
                .join(
                    UserDomainResponsibility,
                    UserDomainResponsibility.user_id == User.id,
                )
                .where(
                    UserDomainResponsibility.domain_id == domain.id,
                )
            )
        )
        if domain.functional_owner_id not in {user.id for user in all_members}:
            raise RuntimeError(
                f"DAP Source System {source.code!r} has an application owner who "
                f"is not associated with Data Domain {domain.name!r}."
            )
        members = [user for user in all_members if not user.is_disabled]
        role_by_user = {
            assignment.user_id: assignment.role
            for assignment in db.scalars(
                select(UserDomainResponsibility).where(
                    UserDomainResponsibility.domain_id == domain.id
                )
            )
        }
        members.sort(
            key=lambda user: (
                role_order.get(role_by_user.get(user.id, ""), 9),
                user.username,
                user.id,
            )
        )
        if source.application_owner_id in {user.id for user in members}:
            members.sort(
                key=lambda user: (
                    user.id != source.application_owner_id,
                    role_order.get(role_by_user.get(user.id, ""), 9),
                    user.username,
                    user.id,
                )
            )
        if not members:
            logger.warning(
                "No enabled eligible owners found for Data Domain %s; its Assets will remain unowned.",
                domain.name,
            )
        resolved[seed_definition.domain_key] = (domain, source, members)
    return resolved


def _source_description(
    asset: DiscoveredAsset,
    existing: Asset | None,
    desired_owner_id: int | None,
) -> tuple[str | None | _Unset, int | None, bool]:
    """Preserve descriptions manually changed since this seed last managed them."""
    if existing is None:
        return asset.description, desired_owner_id, False
    previous_metadata = existing.metadata_json or {}
    if previous_metadata.get(SEED_METADATA_KEY) != SEED_VERSION:
        raise RuntimeError(
            f"Technical Asset {asset.external_qualified_name!r} already exists "
            "outside this demo seed; preserving the existing Asset."
        )
    previous_description = previous_metadata.get(SEED_DESCRIPTION_KEY)
    if existing.description != previous_description:
        description: str | None | _Unset = UNSET
    else:
        description = asset.description
    previous_owner_id = previous_metadata.get(SEED_OWNER_KEY)
    if existing.data_owner_id != previous_owner_id:
        desired_owner_id = existing.data_owner_id
        preserve_owner = True
    else:
        preserve_owner = False
    if preserve_owner:
        desired_owner_id = existing.data_owner_id
    return description, desired_owner_id, preserve_owner


def _persist_discovered_asset(
    db: Session,
    source: SourceSystem,
    asset_types: dict[str, AssetType],
    discovered: DiscoveredAsset,
    assets_by_name: dict[str, Asset],
    contains: AssetRelationshipType,
    desired_owner_id: int | None = None,
) -> tuple[Asset, bool, bool]:
    """Persist one declared Asset, its typed attributes and optional eligible owner."""
    existing = find_asset_by_source_identity(
        db,
        source.id,
        external_id=discovered.external_id,
        external_qualified_name=discovered.external_qualified_name,
    )
    description, owner_id, preserve_owner = _source_description(
        discovered, existing, desired_owner_id
    )
    previous_metadata = existing.metadata_json or {} if existing is not None else {}
    seeded_owner_id = (
        previous_metadata.get(SEED_OWNER_KEY) if preserve_owner else desired_owner_id
    )
    metadata = {
        **previous_metadata,
        **(discovered.metadata_json or {}),
        SEED_METADATA_KEY: SEED_VERSION,
        SEED_DESCRIPTION_KEY: discovered.description,
        SEED_OWNER_KEY: seeded_owner_id,
    }
    upsert = upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=asset_types[discovered.asset_type_code],
        name=discovered.name,
        external_id=discovered.external_id,
        external_qualified_name=discovered.external_qualified_name,
        description=description,
        metadata_json=metadata,
    )
    asset = upsert.asset
    # Imported rows inherit the same published decision used by a real connector scan.
    from app.source_systems import filter_group_service, scan_service
    from app.source_systems.scan_evaluator import evaluate

    if source.source_type == "databricks_unity_catalog":
        policy = db.info.get("unity_demo_evaluation")
        if policy is None:
            policy = filter_group_service.evaluation(db, source)
            db.info["unity_demo_evaluation"] = policy
        scan_service.resolve_asset(
            asset,
            evaluate(
                policy,
                scan_service.chain_for_name(
                    source,
                    discovered.external_qualified_name,
                    discovered.asset_type_code,
                ),
                source.data_domain_id,
            ),
            source.active_scan_policy_id,
        )
    if not preserve_owner:
        if owner_id != asset.data_owner_id:
            asset.data_owner_since = _utcnow() if owner_id is not None else None
        asset.data_owner_id = owner_id
    if discovered.attributes:
        upsert_asset_attributes(db, asset, discovered.attributes)
    assets_by_name[discovered.external_qualified_name] = asset
    relationship_created = False
    if discovered.parent_external_qualified_name is not None:
        parent = assets_by_name.get(discovered.parent_external_qualified_name)
        if parent is None:
            raise RuntimeError(
                f"Technical parent {discovered.parent_external_qualified_name!r} "
                "must be seeded before its child."
            )
        if (
            discovered.parent_relationship_type_code != contains.code
            or not contains.is_active
        ):
            raise RuntimeError(
                f"Required Asset relationship type "
                f"{discovered.parent_relationship_type_code!r} is unavailable."
            )
        relationship = upsert_asset_relationship(
            db,
            relationship_type=contains,
            source=parent,
            target=asset,
        )
        relationship_created = relationship.created
    return asset, upsert.created, relationship_created


def _table_columns(
    domain_name: str,
    table: TableDefinition,
    index: int,
    description_indices: set[int],
    global_column_offset: int,
) -> tuple[tuple[ColumnDefinition, str | None, int], ...]:
    """Build stable column definitions with deterministic documentation gaps."""
    fields = _columns_for_table(table, index)
    result = []
    for position, field in enumerate(fields, start=1):
        global_index = global_column_offset + position - 1
        description = (
            _field_description(domain_name, table.name, field.name)
            if global_index in description_indices
            else None
        )
        country = next((c for c in COUNTRIES if c.name == domain_name), None)
        if description is not None and country is not None and global_index % 4 == 0:
            description += (
                f"\nLocal definition ({country.language}): {country.local_definition}"
            )
        result.append((field, description, position))
    return tuple(result)


def _discovered_asset(
    source: SourceSystem,
    asset_type_code: str,
    parts: tuple[str, ...],
    *,
    name: str,
    description: str | None,
    parent: tuple[str, ...] | None = None,
    attributes: dict[str, JsonValue] | None = None,
    metadata: dict[str, JsonValue] | None = None,
) -> DiscoveredAsset:
    """Create connector-shaped metadata using the same stable identity for every rerun."""
    qualified_name = _qualified_name(source.code, *parts)
    parent_name = _qualified_name(source.code, *parent) if parent is not None else None
    return DiscoveredAsset(
        asset_type_code=asset_type_code,
        external_id=_external_id(qualified_name),
        external_qualified_name=qualified_name,
        name=name,
        description=description,
        parent_external_qualified_name=parent_name,
        attributes=attributes or {},
        metadata_json=metadata or {},
    )


def _column_asset(
    source: SourceSystem,
    domain_name: str,
    catalog_name: str,
    schema_name: str,
    table: TableDefinition,
    column: ColumnDefinition,
    description: str | None,
    position: int,
) -> DiscoveredAsset:
    """Represent a typed technical field with the existing column metamodel."""
    data_type, precision, scale = _logical_type(column.native_type)
    attributes: dict[str, JsonValue] = {
        "data_type": data_type,
        "native_type": column.native_type,
        "nullable": column.nullable,
    }
    if precision is not None:
        attributes["precision"] = precision
    if scale is not None:
        attributes["scale"] = scale
    return _discovered_asset(
        source,
        "column",
        (catalog_name, schema_name, table.name, column.name),
        name=column.name,
        description=description,
        parent=(catalog_name, schema_name, table.name),
        attributes=attributes,
        metadata={
            "position": position,
            "primary_key": column.name == f"{table.name}_id",
        },
    )


def _inventory_chain(
    item: DiscoveredAsset, chains: dict[str, list[ContainerInput]]
) -> list[ContainerInput]:
    """Follow declared containment, not an unregistered synthetic URI's assumed namespaces."""
    parent_name = item.parent_external_qualified_name
    if parent_name is not None and parent_name not in chains:
        raise RuntimeError(
            "Synthetic inventory must declare each parent before its child."
        )
    chain = list(chains[parent_name]) if parent_name is not None else []
    if item.asset_type_code in NAMESPACE_KINDS:
        chain.append(
            ContainerInput(
                kind=cast(NamespaceKind, item.asset_type_code),
                name=item.name,
                canonical_identity=item.external_qualified_name,
                parent_identity=chain[-1].canonical_identity if chain else None,
            )
        )
    return chain


def _record_declared_inventory(
    db: Session,
    source: SourceSystem,
    catalog_identity: str,
    observations: list[tuple[DiscoveredAsset, Asset]],
    assets_by_name: dict[str, Asset],
    contains: AssetRelationshipType,
    *,
    publication_evidence: bool = True,
) -> None:
    """Record a fully validated local demo declaration, never claim a remote discovery ran."""
    from app.data_products.publication_schemas import OutputElement
    from app.data_products.publication_service import schema_snapshot

    tables = {
        item.external_qualified_name: asset
        for item, asset in observations
        if item.asset_type_code in {"table", "view"}
    }
    if not tables:
        return
    # A retained, unexpected child cannot be silently included in a declaration of complete coverage.
    expected: dict[int, set[int]] = {asset.id: set() for asset in tables.values()}
    for item, asset in observations:
        if item.asset_type_code == "column":
            parent = tables.get(item.parent_external_qualified_name or "")
            if parent is None:
                raise RuntimeError(
                    "Every synthetic column must belong to a declared table."
                )
            expected[parent.id].add(asset.id)
    actual: dict[int, set[int]] = {identifier: set() for identifier in expected}
    for parent_id, child_id in db.execute(
        select(AssetRelationship.source_asset_id, Asset.id)
        .join(Asset, Asset.id == AssetRelationship.target_asset_id)
        .where(
            AssetRelationship.relationship_type_id == contains.id,
            AssetRelationship.source_asset_id.in_(expected),
            Asset.status.not_in(("archived", "missing")),
        )
        .execution_options(include_excluded_assets=True)
    ):
        actual[parent_id].add(child_id)
    if actual != expected:
        raise RuntimeError(
            "Synthetic table column population differs from its full declaration; "
            "preserving existing Assets and requiring review."
        )

    # Reuse the same local declaration identity on reruns, independently of genuine source scans.
    db.scalar(
        select(SourceSystem.id).where(SourceSystem.id == source.id).with_for_update()
    )
    runs = list(
        db.scalars(
            select(SourceSystemSyncRun)
            .where(
                SourceSystemSyncRun.source_system_id == source.id,
                SourceSystemSyncRun.scope_json["seed_provenance"]["key"].as_string()
                == SEED_KEY,
                SourceSystemSyncRun.scope_json["seed_provenance"][
                    "catalog_identity"
                ].as_string()
                == catalog_identity,
            )
            .limit(2)
            .with_for_update()
        )
    )
    if len(runs) > 1:
        raise RuntimeError("Synthetic inventory has ambiguous declaration evidence.")
    observed_at = _utcnow()
    run = (
        runs[0]
        if runs
        else SourceSystemSyncRun(source_system_id=source.id, trigger_type="manual")
    )
    db.add(run)
    run.job_kind = "sync"
    run.status = "running"
    run.started_at = observed_at
    run.completed_at = None
    enumerations = [
        DiscoveryEnumeration(
            container_identity=name, asset_type_codes=("column",), status="complete"
        )
        for name in tables
    ]
    run.scope_json = {
        "requested": {"include_tables": True, "include_columns": True},
        "effective": {"include_tables": True, "include_columns": True},
        "seed_provenance": {
            "key": SEED_KEY,
            "version": SEED_VERSION,
            "catalog_identity": catalog_identity,
            "observation_kind": "declared_synthetic_metadata",
            "remote_scan": False,
        },
        "enumerations": [item.model_dump(mode="json") for item in enumerations],
    }
    db.flush()
    chains: dict[str, list[ContainerInput]] = {}
    table_receipts = []
    for item, asset in observations:
        chain = _inventory_chain(item, chains)
        chains[item.external_qualified_name] = chain
        receipt = upsert_discovered_container(
            db,
            source.id,
            run.id,
            observed_at,
            item,
            chain,
            asset=asset,
            parent=assets_by_name.get(item.parent_external_qualified_name or ""),
        )
        if item.asset_type_code in {"table", "view"}:
            table_receipts.append(receipt)
    # Only the complete persisted population may establish publication evidence; all work rolls back together.
    for receipt in table_receipts:
        receipt.enumeration_complete = True
    run.status = "succeeded"
    run.completed_at = _utcnow()
    run.assets_discovered = len(observations)
    run.tables_discovered = sum(
        item.asset_type_code == "table" for item, _ in observations
    )
    run.views_discovered = sum(
        item.asset_type_code == "view" for item, _ in observations
    )
    run.columns_discovered = sum(len(columns) for columns in expected.values())
    db.flush()
    # Retained exclusion fixtures declare inventory, but cannot establish a Product publication baseline.
    if publication_evidence:
        # Reuse publication's actual type/nullability, containment and population checks before committing receipts.
        schema_snapshot(
            db,
            {
                str(asset.id): (
                    OutputElement(
                        logical_name=asset.name,
                        kind=cast(Literal["table", "view"], asset.asset_type.code),
                        qualified_name=name,
                    ),
                    asset,
                )
                for name, asset in tables.items()
            },
            {},
        )


def _seed_domain(
    db: Session,
    definition: DomainAssetDefinition,
    domain: Domain,
    source: SourceSystem,
    eligible_owners: list[User],
    asset_types: dict[str, AssetType],
    contains: AssetRelationshipType,
) -> tuple[int, int]:
    """Import one domain catalog, its Schemas, Tables and Columns in connector order."""
    assets_by_name: dict[str, Asset] = {}
    observations: list[tuple[DiscoveredAsset, Asset]] = []
    created_count = relationship_count = 0
    catalog = _discovered_asset(
        source,
        "catalog",
        (definition.catalog_name,),
        name=definition.catalog_name,
        description=(
            f"Representative technical catalog for the {domain.name} Data Domain. "
            "All Assets are synthetic demo metadata."
        ),
        metadata={"catalog_type": "DAP demo catalog"},
    )
    asset, created, relation_created = _persist_discovered_asset(
        db, source, asset_types, catalog, assets_by_name, contains
    )
    observations.append((catalog, asset))
    created_count += int(created)
    relationship_count += int(relation_created)
    for schema_index, schema_name in enumerate(definition.schemas):
        schema_description = (
            f"Subject-area namespace for {domain.name} data, organized for "
            f"{'core records' if schema_index == 0 else 'measures and supporting records'}."
        )
        schema = _discovered_asset(
            source,
            "schema",
            (definition.catalog_name, schema_name),
            name=schema_name,
            description=schema_description,
            parent=(definition.catalog_name,),
        )
        schema_asset, created, relation_created = _persist_discovered_asset(
            db, source, asset_types, schema, assets_by_name, contains
        )
        observations.append((schema, schema_asset))
        created_count += int(created)
        relationship_count += int(relation_created)

    column_offset = 0
    column_descriptions = _column_description_indices(
        definition,
        sum(
            len(_columns_for_table(table, index))
            for index, table in enumerate(definition.tables)
        ),
    )
    assigned_owner_count = 0
    for index, table_definition in enumerate(definition.tables):
        has_description = index in definition.table_description_indices
        description = table_definition.description if has_description else None
        owner_id = None
        if index in definition.table_owner_indices and eligible_owners:
            owner_id = eligible_owners[assigned_owner_count % len(eligible_owners)].id
            assigned_owner_count += 1
        table_asset = _discovered_asset(
            source,
            "table",
            (
                definition.catalog_name,
                definition.schemas[table_definition.schema_index],
                table_definition.name,
            ),
            name=table_definition.name,
            description=description,
            parent=(
                definition.catalog_name,
                definition.schemas[table_definition.schema_index],
            ),
            attributes={"table_type": "MANAGED"},
            # Demo tables declare no keys or constraints, so releases can prove compatibility.
            metadata={
                "synthetic_demo_asset": True,
                "primary_key": None,
                "foreign_keys": [],
                "indexes": [],
                "constraints": [],
            },
        )
        persisted_table, created, relation_created = _persist_discovered_asset(
            db,
            source,
            asset_types,
            table_asset,
            assets_by_name,
            contains,
            desired_owner_id=owner_id,
        )
        observations.append((table_asset, persisted_table))
        created_count += int(created)
        relationship_count += int(relation_created)
        for column, column_description, position in _table_columns(
            domain.name,
            table_definition,
            index,
            column_descriptions,
            column_offset,
        ):
            discovered_column = _column_asset(
                source,
                domain.name,
                definition.catalog_name,
                definition.schemas[table_definition.schema_index],
                table_definition,
                column,
                column_description,
                position,
            )
            column_asset, created, relation_created = _persist_discovered_asset(
                db,
                source,
                asset_types,
                discovered_column,
                assets_by_name,
                contains,
            )
            observations.append((discovered_column, column_asset))
            created_count += int(created)
            relationship_count += int(relation_created)
        column_offset += len(_columns_for_table(table_definition, index))
        if persisted_table.data_owner_id is not None:
            eligible_ids = {owner.id for owner in eligible_owners}
            if persisted_table.data_owner_id not in eligible_ids:
                raise RuntimeError(
                    f"Seeded Asset {persisted_table.name!r} has an owner who is "
                    f"not associated with Data Domain {domain.name!r}; "
                    "the seed preserved the assignment and stopped for review."
                )
    _record_declared_inventory(
        db,
        source,
        catalog.external_qualified_name,
        observations,
        assets_by_name,
        contains,
    )
    return created_count, relationship_count


def _summaries(
    db: Session,
    resolved: dict[str, tuple[Domain, SourceSystem, list[User]]],
) -> tuple[DomainSeedSummary, ...]:
    """Calculate observed coverage and mismatch counts from the persisted demo Assets."""
    result = []
    for definition in DOMAIN_ASSETS:
        domain, source, _ = resolved[definition.domain_key]
        assets = [
            asset
            for asset in db.scalars(
                select(Asset)
                .join(AssetType, AssetType.id == Asset.asset_type_id)
                .where(Asset.source_system_id == source.id)
            )
            if (asset.metadata_json or {}).get(SEED_METADATA_KEY) == SEED_VERSION
            # Coverage for this declared inventory excludes separate reference-Product catalogues.
            and (asset.external_qualified_name or "").startswith(
                _qualified_name(source.code, definition.catalog_name) + "/"
            )
        ]
        tables = [asset for asset in assets if asset.asset_type.code == "table"]
        columns = [asset for asset in assets if asset.asset_type.code == "column"]
        described_tables = sum(
            bool((asset.description or "").strip()) for asset in tables
        )
        owned_tables = sum(asset.data_owner_id is not None for asset in tables)
        described_columns = sum(
            bool((asset.description or "").strip()) for asset in columns
        )
        categories = {
            "owner_and_description": 0,
            "owner_without_description": 0,
            "description_without_owner": 0,
            "neither_owner_nor_description": 0,
        }
        for table in tables:
            has_owner = table.data_owner_id is not None
            has_description = bool((table.description or "").strip())
            category = (
                "owner_and_description"
                if has_owner and has_description
                else "owner_without_description"
                if has_owner
                else "description_without_owner"
                if has_description
                else "neither_owner_nor_description"
            )
            categories[category] += 1
        result.append(
            DomainSeedSummary(
                domain=domain.name,
                source_system_code=source.code,
                table_count=len(tables),
                column_count=len(columns),
                tables_with_description=described_tables,
                tables_with_owner=owned_tables,
                columns_with_description=described_columns,
                table_description_coverage_percent=round(
                    described_tables * 100 / len(tables), 1
                )
                if tables
                else 0,
                table_owner_coverage_percent=round(owned_tables * 100 / len(tables), 1)
                if tables
                else 0,
                column_description_coverage_percent=round(
                    described_columns * 100 / len(columns), 1
                )
                if columns
                else 0,
                mismatch_categories=categories,
            )
        )
    return tuple(result)


def seed(db: Session) -> SeedResult:
    """Create or safely refresh all declared DAP technical metadata atomically."""
    _validate_specifications()
    assets_created = relationships_created = 0
    with db.begin(), retained_inventory(db):
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        resolved = _resolve_prerequisites(db)
        seed_default_metamodel(db.connection())
        asset_types = {
            asset_type.code: asset_type
            for asset_type in db.scalars(
                select(AssetType).where(
                    AssetType.code.in_(("catalog", "schema", "table", "column"))
                )
            )
        }
        contains = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == CONTAINS_CODE
            )
        )
        if (
            set(asset_types) != {"catalog", "schema", "table", "column"}
            or contains is None
        ):
            raise RuntimeError(
                "The default technical metadata metamodel is incomplete."
            )
        if (
            any(not item.is_active for item in asset_types.values())
            or not contains.is_active
        ):
            raise RuntimeError(
                "Required technical Asset types and Contains must be active."
            )

        for definition in DOMAIN_ASSETS:
            domain, source, eligible_owners = resolved[definition.domain_key]
            domain_assets_created, domain_relationships_created = _seed_domain(
                db,
                definition,
                domain,
                source,
                eligible_owners,
                asset_types,
                contains,
            )
            assets_created += domain_assets_created
            relationships_created += domain_relationships_created
        db.flush()
        summaries = _summaries(db, resolved)
        from app.assets.history_service import finalize_history_unit

        finalize_history_unit(db)
    # Delegations are published only after their retained inventory exists.
    from scripts.seed_unity_domain_groups import seed as seed_groups

    seed_groups(db)
    return SeedResult(
        assets_created=assets_created,
        relationships_created=relationships_created,
        summaries=summaries,
    )


def main() -> None:
    """Require explicit development-database acknowledgement before writing demo data."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-name",
        required=True,
        help="acknowledge the exact configured database",
    )
    parser.add_argument("--confirm", action="store_true", help="write the seed data")
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("DAP technical Asset demo seeds cannot run in production.")
    database_name = engine.url.database
    if not database_name or args.database_name != database_name:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {database_name!r}. Re-run with --confirm.")
    with SessionLocal() as db:
        result = seed(db)
    print(
        json.dumps(
            {
                "assets_created": result.assets_created,
                "relationships_created": result.relationships_created,
                "domains": [asdict(summary) for summary in result.summaries],
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
