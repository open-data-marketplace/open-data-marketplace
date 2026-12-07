"""Seed a fictional Unity Catalog metadata hierarchy for demo and test use.

Usage:

    uv run python -m scripts.seed_unity_catalog_demo \
        --database-name marketplace --confirm
"""

import argparse
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.default_metamodel import seed_default_metamodel
from app.assets.model import (
    Asset,
    AssetRelationshipType,
    AssetType,
)
from app.assets.source_sync_service import (
    UNSET,
    UpsertResult,
    find_asset_by_source_identity,
    upsert_asset_attributes,
    upsert_asset_from_source,
    upsert_asset_relationship,
)
from app.audit.context import AuditContext, bind_audit_context
from app.connectors.models import DiscoveredAsset
from app.core.config import application_environment
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.source_systems.model import SourceSystem
from app.source_systems.service import apply_source_default_assignments
from app.unity_catalog.connector.mapping import (
    ColumnInfo,
    catalog_asset,
    column_asset,
    schema_asset,
    table_asset,
)
from scripts.reference_asset_descriptions import description

SOURCE_CODE = "databricks_customer_analytics"
SOURCE_NAME = "Customer Analytics Unity Catalog"
SOURCE_TYPE = "databricks_unity_catalog"
CATALOG_NAME = "customer_analytics"
CATALOG_DESCRIPTION = (
    "Customer analytics catalog containing CRM ingestion, standardized "
    "customer data and curated marketing analytics datasets."
)
CONTAINS_CODE = "contains"


@dataclass(frozen=True)
class ColumnDefinition:
    name: str
    type_text: str
    nullable: bool = True


@dataclass(frozen=True)
class TableDefinition:
    name: str
    description: str
    columns: tuple[ColumnDefinition, ...]


@dataclass(frozen=True)
class SchemaDefinition:
    name: str
    description: str
    tables: tuple[TableDefinition, ...]


@dataclass(frozen=True)
class SeedResult:
    source_systems: int = 0
    assets: int = 0
    relationships: int = 0
    tags: int = 0
    tag_assignments: int = 0
    descriptions_filled: int = 0
    descriptions_preserved: int = 0
    source_comment_conflicts: int = 0


def _column(name: str, type_text: str, nullable: bool = True) -> ColumnDefinition:
    """Describe a field with the same native type text Unity Catalog reports."""
    return ColumnDefinition(name, type_text, nullable)


def _table(name: str, description: str, *columns: ColumnDefinition) -> TableDefinition:
    """Group source fields into a discoverable technical table."""
    return TableDefinition(name, description, tuple(columns))


BRONZE = SchemaDefinition(
    "bronze_crm",
    "Raw CRM metadata representing source-oriented customer, account, lead, opportunity, campaign and interaction structures.",
    (
        _table(
            "customers",
            "Raw customer records originating from the CRM source.",
            _column("customer_id", "BIGINT", False),
            _column("external_customer_id", "STRING"),
            _column("first_name", "STRING"),
            _column("middle_name", "STRING"),
            _column("last_name", "STRING"),
            _column("email_address", "STRING"),
            _column("phone_number", "STRING"),
            _column("mobile_number", "STRING"),
            _column("date_of_birth", "DATE"),
            _column("customer_status", "STRING"),
            _column("customer_type", "STRING"),
            _column("preferred_language", "STRING"),
            _column("country_code", "STRING"),
            _column("created_at", "TIMESTAMP"),
            _column("updated_at", "TIMESTAMP"),
            _column("source_system", "STRING"),
        ),
        _table(
            "contacts",
            "Operational CRM contacts associated with customers and accounts.",
            _column("contact_id", "BIGINT", False),
            _column("customer_id", "BIGINT"),
            _column("account_id", "BIGINT"),
            _column("first_name", "STRING"),
            _column("last_name", "STRING"),
            _column("job_title", "STRING"),
            _column("department", "STRING"),
            _column("email_address", "STRING"),
            _column("phone_number", "STRING"),
            _column("mobile_number", "STRING"),
            _column("contact_status", "STRING"),
            _column("preferred_contact_method", "STRING"),
            _column("created_at", "TIMESTAMP"),
            _column("updated_at", "TIMESTAMP"),
        ),
        _table(
            "accounts",
            "Operational organization and billing records from the CRM.",
            _column("account_id", "BIGINT", False),
            _column("account_number", "STRING"),
            _column("account_name", "STRING"),
            _column("account_type", "STRING"),
            _column("industry", "STRING"),
            _column("website", "STRING"),
            _column("phone_number", "STRING"),
            _column("billing_address_line1", "STRING"),
            _column("billing_address_line2", "STRING"),
            _column("billing_city", "STRING"),
            _column("billing_postal_code", "STRING"),
            _column("billing_country_code", "STRING"),
            _column("account_status", "STRING"),
            _column("created_at", "TIMESTAMP"),
            _column("updated_at", "TIMESTAMP"),
        ),
        _table(
            "leads",
            "Unstandardized CRM prospect records and their acquisition status.",
            _column("lead_id", "BIGINT", False),
            _column("campaign_id", "BIGINT"),
            _column("first_name", "STRING"),
            _column("last_name", "STRING"),
            _column("company_name", "STRING"),
            _column("job_title", "STRING"),
            _column("email_address", "STRING"),
            _column("phone_number", "STRING"),
            _column("lead_source", "STRING"),
            _column("lead_status", "STRING"),
            _column("lead_score", "INT"),
            _column("country_code", "STRING"),
            _column("created_at", "TIMESTAMP"),
            _column("converted_at", "TIMESTAMP"),
            _column("updated_at", "TIMESTAMP"),
        ),
        _table(
            "opportunities",
            "Sales opportunities with operational stage and forecast values.",
            _column("opportunity_id", "BIGINT", False),
            _column("account_id", "BIGINT"),
            _column("contact_id", "BIGINT"),
            _column("opportunity_name", "STRING"),
            _column("opportunity_stage", "STRING"),
            _column("opportunity_type", "STRING"),
            _column("lead_source", "STRING"),
            _column("currency_code", "STRING"),
            _column("estimated_value", "DECIMAL(18,2)"),
            _column("probability_percentage", "DECIMAL(5,2)"),
            _column("expected_close_date", "DATE"),
            _column("actual_close_date", "DATE"),
            _column("created_at", "TIMESTAMP"),
            _column("updated_at", "TIMESTAMP"),
        ),
        _table(
            "activities",
            "CRM calls, meetings and other interactions tied to customer records.",
            _column("activity_id", "BIGINT", False),
            _column("customer_id", "BIGINT"),
            _column("contact_id", "BIGINT"),
            _column("account_id", "BIGINT"),
            _column("opportunity_id", "BIGINT"),
            _column("activity_type", "STRING"),
            _column("activity_subject", "STRING"),
            _column("activity_date", "TIMESTAMP"),
            _column("activity_status", "STRING"),
            _column("channel", "STRING"),
            _column("campaign_id", "BIGINT"),
            _column("created_by", "STRING"),
            _column("created_at", "TIMESTAMP"),
            _column("updated_at", "TIMESTAMP"),
        ),
        _table(
            "campaigns",
            "Operational campaign definitions, channels and planned budgets.",
            _column("campaign_id", "BIGINT", False),
            _column("campaign_name", "STRING"),
            _column("campaign_type", "STRING"),
            _column("campaign_status", "STRING"),
            _column("channel", "STRING"),
            _column("start_date", "DATE"),
            _column("end_date", "DATE"),
            _column("target_segment", "STRING"),
            _column("budget_amount", "DECIMAL(18,2)"),
            _column("currency_code", "STRING"),
            _column("created_at", "TIMESTAMP"),
            _column("updated_at", "TIMESTAMP"),
        ),
    ),
)

SILVER = SchemaDefinition(
    "silver_crm",
    "Standardized and consolidated CRM structures prepared for reusable customer-oriented consumption.",
    (
        _table(
            "customers",
            "Standardized customer records prepared for reusable downstream consumption.",
            _column("customer_id", "BIGINT", False),
            _column("source_customer_id", "STRING"),
            _column("customer_number", "STRING"),
            _column("full_name", "STRING"),
            _column("first_name", "STRING"),
            _column("last_name", "STRING"),
            _column("birth_date", "DATE"),
            _column("customer_type", "STRING"),
            _column("customer_status", "STRING"),
            _column("preferred_language_code", "STRING"),
            _column("country_code", "STRING"),
            _column("email_address", "STRING"),
            _column("phone_number", "STRING"),
            _column("is_active", "BOOLEAN"),
            _column("source_system_code", "STRING"),
            _column("source_created_at", "TIMESTAMP"),
            _column("source_updated_at", "TIMESTAMP"),
            _column("processed_at", "TIMESTAMP"),
        ),
        _table(
            "contacts",
            "Consolidated contact records with normalized communication details.",
            _column("contact_id", "BIGINT", False),
            _column("source_contact_id", "STRING"),
            _column("customer_id", "BIGINT"),
            _column("account_id", "BIGINT"),
            _column("full_name", "STRING"),
            _column("job_title", "STRING"),
            _column("department", "STRING"),
            _column("email_address", "STRING"),
            _column("phone_number", "STRING"),
            _column("preferred_contact_method", "STRING"),
            _column("contact_status", "STRING"),
            _column("is_active", "BOOLEAN"),
            _column("source_created_at", "TIMESTAMP"),
            _column("source_updated_at", "TIMESTAMP"),
            _column("processed_at", "TIMESTAMP"),
        ),
        _table(
            "accounts",
            "Standardized organization records with normalized industry and web fields.",
            _column("account_id", "BIGINT", False),
            _column("source_account_id", "STRING"),
            _column("account_number", "STRING"),
            _column("account_name", "STRING"),
            _column("account_type", "STRING"),
            _column("industry_code", "STRING"),
            _column("website_url", "STRING"),
            _column("country_code", "STRING"),
            _column("account_status", "STRING"),
            _column("is_active", "BOOLEAN"),
            _column("source_created_at", "TIMESTAMP"),
            _column("source_updated_at", "TIMESTAMP"),
            _column("processed_at", "TIMESTAMP"),
        ),
        _table(
            "leads",
            "Cleaned prospect records with explicit conversion indicators and dates.",
            _column("lead_id", "BIGINT", False),
            _column("source_lead_id", "STRING"),
            _column("campaign_id", "BIGINT"),
            _column("customer_id", "BIGINT"),
            _column("lead_source", "STRING"),
            _column("lead_status", "STRING"),
            _column("lead_score", "INT"),
            _column("email_address", "STRING"),
            _column("country_code", "STRING"),
            _column("created_date", "DATE"),
            _column("converted_date", "DATE"),
            _column("is_converted", "BOOLEAN"),
            _column("processed_at", "TIMESTAMP"),
        ),
        _table(
            "opportunities",
            "Standardized opportunity forecasts with calculated weighted values.",
            _column("opportunity_id", "BIGINT", False),
            _column("source_opportunity_id", "STRING"),
            _column("account_id", "BIGINT"),
            _column("primary_contact_id", "BIGINT"),
            _column("opportunity_name", "STRING"),
            _column("opportunity_stage", "STRING"),
            _column("opportunity_type", "STRING"),
            _column("currency_code", "STRING"),
            _column("estimated_value", "DECIMAL(18,2)"),
            _column("weighted_value", "DECIMAL(18,2)"),
            _column("probability_percentage", "DECIMAL(5,2)"),
            _column("expected_close_date", "DATE"),
            _column("actual_close_date", "DATE"),
            _column("is_closed", "BOOLEAN"),
            _column("is_won", "BOOLEAN"),
            _column("processed_at", "TIMESTAMP"),
        ),
        _table(
            "activities",
            "Normalized customer interactions with a consistent activity timestamp and channel.",
            _column("activity_id", "BIGINT", False),
            _column("source_activity_id", "STRING"),
            _column("customer_id", "BIGINT"),
            _column("contact_id", "BIGINT"),
            _column("account_id", "BIGINT"),
            _column("opportunity_id", "BIGINT"),
            _column("campaign_id", "BIGINT"),
            _column("activity_type", "STRING"),
            _column("activity_channel", "STRING"),
            _column("activity_timestamp", "TIMESTAMP"),
            _column("activity_status", "STRING"),
            _column("processed_at", "TIMESTAMP"),
        ),
        _table(
            "campaigns",
            "Standardized campaign definitions with normalized channel codes.",
            _column("campaign_id", "BIGINT", False),
            _column("source_campaign_id", "STRING"),
            _column("campaign_name", "STRING"),
            _column("campaign_type", "STRING"),
            _column("campaign_status", "STRING"),
            _column("channel_code", "STRING"),
            _column("target_segment", "STRING"),
            _column("start_date", "DATE"),
            _column("end_date", "DATE"),
            _column("budget_amount", "DECIMAL(18,2)"),
            _column("currency_code", "STRING"),
            _column("is_active", "BOOLEAN"),
            _column("processed_at", "TIMESTAMP"),
        ),
        _table(
            "customer_addresses",
            "Normalized customer addresses with validity periods and primary-address flags.",
            _column("customer_address_id", "BIGINT", False),
            _column("customer_id", "BIGINT"),
            _column("address_type", "STRING"),
            _column("address_line1", "STRING"),
            _column("address_line2", "STRING"),
            _column("city", "STRING"),
            _column("postal_code", "STRING"),
            _column("country_code", "STRING"),
            _column("is_primary", "BOOLEAN"),
            _column("valid_from", "DATE"),
            _column("valid_to", "DATE"),
            _column("processed_at", "TIMESTAMP"),
        ),
        _table(
            "customer_preferences",
            "Consolidated customer language, channel and marketing consent preferences.",
            _column("customer_id", "BIGINT", False),
            _column("preferred_language_code", "STRING"),
            _column("preferred_channel", "STRING"),
            _column("email_marketing_consent", "BOOLEAN"),
            _column("sms_marketing_consent", "BOOLEAN"),
            _column("phone_marketing_consent", "BOOLEAN"),
            _column("personalization_consent", "BOOLEAN"),
            _column("consent_updated_at", "TIMESTAMP"),
            _column("processed_at", "TIMESTAMP"),
        ),
    ),
)

GOLD = SchemaDefinition(
    "gold_marketing",
    "Curated dimensional structures for marketing, campaign, engagement and conversion analytics.",
    (
        _table(
            "dim_customer",
            "Customer dimension used by curated marketing analytics datasets.",
            _column("customer_key", "BIGINT", False),
            _column("customer_id", "BIGINT"),
            _column("customer_number", "STRING"),
            _column("full_name", "STRING"),
            _column("customer_type", "STRING"),
            _column("customer_status", "STRING"),
            _column("age_group", "STRING"),
            _column("preferred_language_code", "STRING"),
            _column("country_code", "STRING"),
            _column("country_name", "STRING"),
            _column("customer_segment", "STRING"),
            _column("marketing_consent", "BOOLEAN"),
            _column("valid_from", "TIMESTAMP"),
            _column("valid_to", "TIMESTAMP"),
            _column("is_current", "BOOLEAN"),
        ),
        _table(
            "dim_account",
            "Account dimension describing organizations for marketing analysis.",
            _column("account_key", "BIGINT", False),
            _column("account_id", "BIGINT"),
            _column("account_number", "STRING"),
            _column("account_name", "STRING"),
            _column("account_type", "STRING"),
            _column("industry", "STRING"),
            _column("country_code", "STRING"),
            _column("country_name", "STRING"),
            _column("account_segment", "STRING"),
            _column("is_active", "BOOLEAN"),
            _column("valid_from", "TIMESTAMP"),
            _column("valid_to", "TIMESTAMP"),
            _column("is_current", "BOOLEAN"),
        ),
        _table(
            "dim_campaign",
            "Campaign dimension linking campaign attributes to its marketing channel.",
            _column("campaign_key", "BIGINT", False),
            _column("campaign_id", "BIGINT"),
            _column("campaign_name", "STRING"),
            _column("campaign_type", "STRING"),
            _column("campaign_status", "STRING"),
            _column("channel_key", "BIGINT"),
            _column("target_segment", "STRING"),
            _column("start_date", "DATE"),
            _column("end_date", "DATE"),
            _column("budget_amount", "DECIMAL(18,2)"),
            _column("currency_code", "STRING"),
        ),
        _table(
            "dim_channel",
            "Marketing channel dimension with digital and channel-group classifications.",
            _column("channel_key", "BIGINT", False),
            _column("channel_code", "STRING"),
            _column("channel_name", "STRING"),
            _column("channel_group", "STRING"),
            _column("is_digital", "BOOLEAN"),
        ),
        _table(
            "dim_date",
            "Calendar dimension supporting consistent daily and seasonal reporting.",
            _column("date_key", "INT", False),
            _column("calendar_date", "DATE"),
            _column("day_of_week", "INT"),
            _column("day_name", "STRING"),
            _column("week_number", "INT"),
            _column("month_number", "INT"),
            _column("month_name", "STRING"),
            _column("quarter_number", "INT"),
            _column("year_number", "INT"),
            _column("is_weekend", "BOOLEAN"),
        ),
        _table(
            "fact_campaign_interaction",
            "Campaign interaction measurements by customer, date and channel.",
            _column("campaign_interaction_key", "BIGINT", False),
            _column("date_key", "INT"),
            _column("customer_key", "BIGINT"),
            _column("campaign_key", "BIGINT"),
            _column("channel_key", "BIGINT"),
            _column("interaction_type", "STRING"),
            _column("interaction_count", "BIGINT"),
            _column("clicked_ind", "BOOLEAN"),
            _column("opened_ind", "BOOLEAN"),
            _column("responded_ind", "BOOLEAN"),
            _column("converted_ind", "BOOLEAN"),
            _column("interaction_timestamp", "TIMESTAMP"),
        ),
        _table(
            "fact_lead_conversion",
            "Lead conversion outcomes and values attributed to marketing dimensions.",
            _column("lead_conversion_key", "BIGINT", False),
            _column("date_key", "INT"),
            _column("customer_key", "BIGINT"),
            _column("account_key", "BIGINT"),
            _column("campaign_key", "BIGINT"),
            _column("channel_key", "BIGINT"),
            _column("lead_id", "BIGINT"),
            _column("lead_score", "INT"),
            _column("days_to_conversion", "INT"),
            _column("converted_ind", "BOOLEAN"),
            _column("conversion_value", "DECIMAL(18,2)"),
            _column("currency_code", "STRING"),
        ),
        _table(
            "fact_marketing_engagement",
            "Customer marketing engagement measurements by date, campaign and channel.",
            _column("marketing_engagement_key", "BIGINT", False),
            _column("date_key", "INT"),
            _column("customer_key", "BIGINT"),
            _column("campaign_key", "BIGINT"),
            _column("channel_key", "BIGINT"),
            _column("impression_count", "BIGINT"),
            _column("open_count", "BIGINT"),
            _column("click_count", "BIGINT"),
            _column("response_count", "BIGINT"),
            _column("conversion_count", "BIGINT"),
            _column("engagement_score", "DECIMAL(10,4)"),
        ),
        _table(
            "fact_opportunity",
            "Opportunity pipeline and realized value linked to customer and campaign dimensions.",
            _column("opportunity_key", "BIGINT", False),
            _column("date_key", "INT"),
            _column("customer_key", "BIGINT"),
            _column("account_key", "BIGINT"),
            _column("campaign_key", "BIGINT"),
            _column("opportunity_id", "BIGINT"),
            _column("opportunity_stage", "STRING"),
            _column("estimated_value", "DECIMAL(18,2)"),
            _column("weighted_value", "DECIMAL(18,2)"),
            _column("actual_value", "DECIMAL(18,2)"),
            _column("currency_code", "STRING"),
            _column("probability_percentage", "DECIMAL(5,2)"),
            _column("won_ind", "BOOLEAN"),
            _column("closed_ind", "BOOLEAN"),
        ),
    ),
)

SCHEMAS = (BRONZE, SILVER, GOLD)


def _column_type_details(type_text: str) -> tuple[str, int | None, int | None]:
    """Split precision-bearing native types into connector metadata fields."""
    decimal = re.fullmatch(r"DECIMAL\((\d+),(\d+)\)", type_text)
    if decimal is None:
        return type_text, None, None
    return "DECIMAL", int(decimal.group(1)), int(decimal.group(2))


def _get_source_system(db: Session) -> tuple[SourceSystem, bool]:
    """Reuse the demo source identity without creating live connection settings."""
    source = db.scalar(
        select(SourceSystem)
        .where(SourceSystem.code == SOURCE_CODE)
        .with_for_update(of=SourceSystem)
    )
    if source is not None:
        if source.name != SOURCE_NAME or source.source_type != SOURCE_TYPE:
            raise RuntimeError(
                f"Source system {SOURCE_CODE!r} exists with conflicting demo metadata."
            )
        return source, False

    name_conflict = db.scalar(
        select(SourceSystem.id).where(SourceSystem.name == SOURCE_NAME)
    )
    if name_conflict is not None:
        raise RuntimeError(
            f"Source system name {SOURCE_NAME!r} is already used by another record."
        )

    source = SourceSystem(
        code=SOURCE_CODE,
        name=SOURCE_NAME,
        source_type=SOURCE_TYPE,
        description=(
            "Customer and marketing analytics platform containing CRM data organized "
            "using a medallion architecture."
        ),
        environment="demo",
        is_active=True,
    )
    db.add(source)
    db.flush()
    return source, True


def _upsert_discovered_asset(
    db: Session,
    source: SourceSystem,
    types: dict[str, AssetType],
    discovered: DiscoveredAsset,
    description_counts: dict[str, int] | None = None,
) -> UpsertResult:
    """Persist one connector-shaped object and its technical attributes."""
    existing = find_asset_by_source_identity(
        db,
        source.id,
        external_id=discovered.external_id,
        external_qualified_name=discovered.external_qualified_name,
    )
    fill_description = existing is None or not (existing.description or "").strip()
    if description_counts is not None:
        key = "filled" if fill_description else "preserved"
        description_counts[key] = description_counts.get(key, 0) + 1
    result = upsert_asset_from_source(
        db,
        source_system=source,
        asset_type=types[discovered.asset_type_code],
        name=discovered.name,
        external_id=discovered.external_id,
        external_qualified_name=discovered.external_qualified_name,
        display_name=discovered.display_name,
        description=discovered.description if fill_description else UNSET,
        external_url=discovered.external_url,
        metadata_json={
            **(existing.metadata_json or {}),
            **(discovered.metadata_json or {}),
        }
        if existing
        else discovered.metadata_json,
    )
    if discovered.attributes:
        upsert_asset_attributes(db, result.asset, discovered.attributes)
    return result


def seed(
    db: Session,
    *,
    source_descriptions: dict[str, str] | None = None,
    data_domain_name: str | None = None,
) -> SeedResult:
    """Create or refresh the complete Unity Catalog demo hierarchy atomically."""
    # Offline imports maintain retained metadata without granting scan or discovery eligibility.
    from scripts.seed_dap_technical_assets import retained_inventory

    with db.begin(), retained_inventory(db):
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        seed_default_metamodel(db.connection())
        source, source_created = _get_source_system(db)
        # Complete demos explicitly select an existing business Domain; independent metadata imports keep their scope.
        if data_domain_name is not None:
            domains = list(
                db.scalars(select(Domain).where(Domain.name == data_domain_name))
            )
            if len(domains) != 1:
                raise RuntimeError(
                    "Choose one existing Data Domain before admitting demo metadata."
                )
            if source.data_domain_id not in (None, domains[0].id):
                raise RuntimeError(
                    "The demo Source System belongs to another Data Domain."
                )
            source.data_domain_id = domains[0].id
            db.flush()
        types = {
            row.code: row
            for row in db.scalars(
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
        if set(types) != {"catalog", "schema", "table", "column"} or contains is None:
            raise RuntimeError(
                "The default technical metadata metamodel is incomplete."
            )

        assets_by_name: dict[str, Asset] = {}
        created_assets = 0
        created_relationships = 0
        description_counts: dict[str, int] = {}

        def persist(discovered: DiscoveredAsset) -> None:
            nonlocal created_assets, created_relationships
            # An explicitly connected demo source supplies authoritative comments for missing local descriptions.
            if (
                source_descriptions
                and discovered.external_qualified_name in source_descriptions
            ):
                discovered = discovered.model_copy(
                    update={
                        "description": source_descriptions[
                            discovered.external_qualified_name
                        ]
                    }
                )
            result = _upsert_discovered_asset(
                db, source, types, discovered, description_counts
            )
            asset = result.asset
            if (
                source_descriptions
                and discovered.external_qualified_name in source_descriptions
                and asset.description != discovered.description
            ):
                # A locally curated description is retained even when it differs from a connected source's comment.
                description_counts["source_conflicts"] = (
                    description_counts.get("source_conflicts", 0) + 1
                )
            created_assets += int(result.created)
            assets_by_name[discovered.external_qualified_name] = asset
            if discovered.parent_external_qualified_name is None:
                return
            parent = assets_by_name.get(discovered.parent_external_qualified_name)
            if parent is None:
                raise RuntimeError(
                    "A Unity Catalog demo parent must be seeded before its child."
                )
            link = upsert_asset_relationship(
                db,
                relationship_type=contains,
                source=parent,
                target=asset,
            )
            created_relationships += int(link.created)

        catalog = catalog_asset(
            SOURCE_CODE,
            {
                "name": CATALOG_NAME,
                "comment": CATALOG_DESCRIPTION,
            },
        )
        persist(catalog)
        for schema_definition in SCHEMAS:
            schema = schema_asset(
                SOURCE_CODE,
                CATALOG_NAME,
                {
                    "name": schema_definition.name,
                    "comment": schema_definition.description,
                },
                include_relationships=True,
            )
            persist(schema)
            for table_definition in schema_definition.tables:
                table = table_asset(
                    SOURCE_CODE,
                    CATALOG_NAME,
                    schema_definition.name,
                    {
                        "name": table_definition.name,
                        "table_type": "MANAGED",
                        "comment": description(
                            schema_definition.name,
                            table_definition.name,
                            None,
                            table_definition.description,
                        ),
                    },
                    include_relationships=True,
                )
                persist(table)
                for position, column in enumerate(table_definition.columns, start=1):
                    data_type, precision, scale = _column_type_details(column.type_text)
                    discovered_column = column_asset(
                        SOURCE_CODE,
                        CATALOG_NAME,
                        schema_definition.name,
                        table_definition.name,
                        ColumnInfo(
                            name=column.name,
                            type_name=data_type,
                            type_text=column.type_text,
                            nullable=column.nullable,
                            type_precision=precision,
                            type_scale=scale,
                            position=position,
                            comment=description(
                                schema_definition.name,
                                table_definition.name,
                                column.name,
                            ),
                        ),
                        include_relationships=True,
                    )
                    persist(discovered_column)
        # Classify only this declared synthetic hierarchy, within its existing all-or-nothing transaction.
        from app.tags.entity_types import TagEntityType
        from scripts.seed_tags import seed_tags

        tag_result = seed_tags(db, (TagEntityType.DATA_ASSET,))
        from app.assets.history_service import finalize_history_unit

        if data_domain_name is not None:
            # Reimporting retained metadata applies the explicit connection assignment at the Asset-write boundary.
            apply_source_default_assignments(db, source)
        finalize_history_unit(db)
        return SeedResult(
            source_systems=int(source_created),
            assets=created_assets,
            relationships=created_relationships,
            tags=tag_result.tags,
            tag_assignments=tag_result.assignments,
            descriptions_filled=description_counts.get("filled", 0),
            descriptions_preserved=description_counts.get("preserved", 0),
            source_comment_conflicts=description_counts.get("source_conflicts", 0),
        )


def main() -> None:
    """Require explicit confirmation before writing demo metadata."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--database-name",
        required=True,
        help="acknowledge the exact configured database",
    )
    parser.add_argument("--confirm", action="store_true", help="write the seed data")
    parser.add_argument(
        "--data-domain",
        help="explicit existing Data Domain for the demo connection; existing different ownership is preserved",
    )
    parser.add_argument(
        "--unity-catalog-warehouse-id",
        help="also fill blank remote comments through the declared demo source's existing connection and this SQL warehouse",
    )
    parser.add_argument(
        "--classification-administrator-username",
        help="explicit existing administrator for the optional final confidentiality seed phase",
    )
    args = parser.parse_args()
    if application_environment() == "PRODUCTION":
        raise SystemExit("Unity Catalog demo seeds cannot run in production.")
    # Reject the optional demo classification workflow before its preceding technical writes in production.
    if (
        args.classification_administrator_username
        and application_environment() == "PRODUCTION"
    ):
        raise SystemExit("Classification demo seeds cannot run in production.")
    database_name = engine.url.database
    # Require the operator to identify the target without imposing a naming convention.
    if not database_name or args.database_name != database_name:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(f"Would seed {database_name!r}. Re-run with --confirm.")
    source_descriptions = None
    if args.unity_catalog_warehouse_id:
        # Remote comments are read/preserved first; incomplete source knowledge never becomes conflicting local seed content.
        from scripts.unity_catalog_demo_descriptions import configured_update

        with SessionLocal() as db:
            remote = configured_update(db, args.unity_catalog_warehouse_id)
        print(
            f"Unity Catalog: updated {remote.updated}, preserved {remote.preserved}, unavailable {remote.unavailable}. {remote.message}"
        )
        if not remote.comments or remote.unavailable:
            print(
                "Local description seed skipped because the authoritative demo source could not be fully verified."
            )
            return
        source_descriptions = remote.comments
    with SessionLocal() as db:
        if args.data_domain is not None:
            result = seed(
                db,
                source_descriptions=source_descriptions,
                data_domain_name=args.data_domain,
            )
        elif source_descriptions is None:
            result = seed(db)
        else:
            result = seed(db, source_descriptions=source_descriptions)
    print(
        f"Created {result.source_systems} source systems, {result.assets} technical "
        f"assets and {result.relationships} containment relationships. "
        f"Created {result.tags} global Tags and {result.tag_assignments} Asset Tag assignments."
        f" Filled {result.descriptions_filled} descriptions; preserved {result.descriptions_preserved} existing descriptions."
        f" Source comment differences preserved for steward review: {result.source_comment_conflicts}."
    )
    if not args.unity_catalog_warehouse_id:
        print(
            "Unity Catalog: 0 remote updates; local synthetic demo only. Configure the demo source and pass --unity-catalog-warehouse-id to update remote comments."
        )
    # A later technical seed can fill previously unavailable declared Asset decisions without rewriting earlier ones.
    if args.classification_administrator_username:
        from scripts.seed_classifications import report, seed_classifications

        with SessionLocal() as db, db.begin():
            classifications = seed_classifications(
                db, args.classification_administrator_username
            )
        report(classifications)


if __name__ == "__main__":
    main()
