"""Seed column Data Flow after scripts.seed_unity_catalog_demo.

    uv run python -m scripts.seed_unity_catalog_demo_lineage \
        --database-name marketplace --confirm
"""

import argparse
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.assets.default_metamodel import DATA_FLOW_CODE
from app.assets.model import Asset, AssetRelationshipType
from app.assets.relationship_service import validate_relationship
from app.assets.source_sync_service import upsert_asset_relationship
from app.audit.context import AuditContext, bind_audit_context
from app.core.database.session import SessionLocal, engine
from app.source_systems.model import SourceSystem
from app.unity_catalog.connector.mapping import qualified_name
from scripts.seed_unity_catalog_demo import CATALOG_NAME, SOURCE_CODE, SOURCE_TYPE

MappingKind = Literal["direct", "renamed", "derived", "aggregated"]


@dataclass(frozen=True)
class ColumnMapping:
    """Describe contributing columns, not an executable transformation."""

    sources: tuple[str, ...]
    target: str
    kind: MappingKind


@dataclass(frozen=True)
class SeedResult:
    relationships: int
    existing_relationships: int


def _table_mappings(
    source: str,
    target: str,
    *,
    direct: tuple[str, ...] = (),
    renamed: tuple[tuple[str, str], ...] = (),
    derived: tuple[tuple[tuple[str, ...], str], ...] = (),
    aggregated: tuple[tuple[tuple[str, ...], str], ...] = (),
) -> tuple[ColumnMapping, ...]:
    """Keep straightforward copies concise and multi-source dependencies explicit."""
    return (
        *(
            ColumnMapping((f"{source}.{name}",), f"{target}.{name}", "direct")
            for name in direct
        ),
        *(
            ColumnMapping((f"{source}.{name}",), f"{target}.{destination}", "renamed")
            for name, destination in renamed
        ),
        *(
            ColumnMapping(
                tuple(f"{source}.{name}" for name in names),
                f"{target}.{destination}",
                "derived",
            )
            for names, destination in derived
        ),
        *(
            ColumnMapping(
                tuple(f"{source}.{name}" for name in names),
                f"{target}.{destination}",
                "aggregated",
            )
            for names, destination in aggregated
        ),
    )


# Status fields can contribute to flags; processing timestamps have no CRM source.
MAPPINGS: tuple[ColumnMapping, ...] = (
    *_table_mappings(
        "bronze_crm.customers",
        "silver_crm.customers",
        direct=(
            "customer_id",
            "first_name",
            "last_name",
            "customer_type",
            "customer_status",
            "country_code",
            "email_address",
            "phone_number",
        ),
        renamed=(
            ("external_customer_id", "source_customer_id"),
            ("date_of_birth", "birth_date"),
            ("preferred_language", "preferred_language_code"),
            ("source_system", "source_system_code"),
            ("created_at", "source_created_at"),
            ("updated_at", "source_updated_at"),
        ),
        derived=(
            (("first_name", "middle_name", "last_name"), "full_name"),
            (("customer_status",), "is_active"),
        ),
    ),
    *_table_mappings(
        "bronze_crm.accounts",
        "silver_crm.accounts",
        direct=(
            "account_id",
            "account_number",
            "account_name",
            "account_type",
            "account_status",
        ),
        renamed=(
            ("account_id", "source_account_id"),
            ("industry", "industry_code"),
            ("website", "website_url"),
            ("billing_country_code", "country_code"),
            ("created_at", "source_created_at"),
            ("updated_at", "source_updated_at"),
        ),
        derived=((("account_status",), "is_active"),),
    ),
    *_table_mappings(
        "bronze_crm.contacts",
        "silver_crm.contacts",
        direct=(
            "contact_id",
            "customer_id",
            "account_id",
            "job_title",
            "department",
            "email_address",
            "phone_number",
            "preferred_contact_method",
            "contact_status",
        ),
        renamed=(
            ("contact_id", "source_contact_id"),
            ("created_at", "source_created_at"),
            ("updated_at", "source_updated_at"),
        ),
        derived=(
            (("first_name", "last_name"), "full_name"),
            (("contact_status",), "is_active"),
        ),
    ),
    *_table_mappings(
        "bronze_crm.leads",
        "silver_crm.leads",
        direct=(
            "lead_id",
            "campaign_id",
            "lead_source",
            "lead_status",
            "lead_score",
            "email_address",
            "country_code",
        ),
        renamed=(("lead_id", "source_lead_id"),),
        derived=(
            (("created_at",), "created_date"),
            (("converted_at",), "converted_date"),
            (("converted_at",), "is_converted"),
        ),
    ),
    *_table_mappings(
        "bronze_crm.opportunities",
        "silver_crm.opportunities",
        direct=(
            "opportunity_id",
            "account_id",
            "opportunity_name",
            "opportunity_stage",
            "opportunity_type",
            "currency_code",
            "estimated_value",
            "probability_percentage",
            "expected_close_date",
            "actual_close_date",
        ),
        renamed=(
            ("opportunity_id", "source_opportunity_id"),
            ("contact_id", "primary_contact_id"),
        ),
        derived=(
            (("estimated_value", "probability_percentage"), "weighted_value"),
            (("opportunity_stage", "actual_close_date"), "is_closed"),
            (("opportunity_stage",), "is_won"),
        ),
    ),
    *_table_mappings(
        "bronze_crm.activities",
        "silver_crm.activities",
        direct=(
            "activity_id",
            "customer_id",
            "contact_id",
            "account_id",
            "opportunity_id",
            "campaign_id",
            "activity_type",
            "activity_status",
        ),
        renamed=(
            ("activity_id", "source_activity_id"),
            ("channel", "activity_channel"),
            ("activity_date", "activity_timestamp"),
        ),
    ),
    *_table_mappings(
        "bronze_crm.campaigns",
        "silver_crm.campaigns",
        direct=(
            "campaign_id",
            "campaign_name",
            "campaign_type",
            "campaign_status",
            "target_segment",
            "start_date",
            "end_date",
            "budget_amount",
            "currency_code",
        ),
        renamed=(("campaign_id", "source_campaign_id"), ("channel", "channel_code")),
        derived=((("campaign_status",), "is_active"),),
    ),
    # Customer preferences reuse only identifiers/language actually present in Bronze.
    *_table_mappings(
        "bronze_crm.customers",
        "silver_crm.customer_preferences",
        direct=("customer_id",),
        renamed=(("preferred_language", "preferred_language_code"),),
    ),
    *_table_mappings(
        "silver_crm.customers",
        "gold_marketing.dim_customer",
        direct=(
            "customer_id",
            "customer_number",
            "full_name",
            "customer_type",
            "customer_status",
            "preferred_language_code",
            "country_code",
        ),
        derived=(
            (("birth_date",), "age_group"),
            (("country_code",), "country_name"),
            (("customer_type", "customer_status"), "customer_segment"),
        ),
    ),
    *_table_mappings(
        "silver_crm.customer_preferences",
        "gold_marketing.dim_customer",
        derived=(
            (
                (
                    "email_marketing_consent",
                    "sms_marketing_consent",
                    "phone_marketing_consent",
                ),
                "marketing_consent",
            ),
        ),
    ),
    *_table_mappings(
        "silver_crm.accounts",
        "gold_marketing.dim_account",
        direct=(
            "account_id",
            "account_number",
            "account_name",
            "account_type",
            "country_code",
            "is_active",
        ),
        renamed=(("industry_code", "industry"),),
        derived=(
            (("country_code",), "country_name"),
            (("account_type", "industry_code"), "account_segment"),
        ),
    ),
    *_table_mappings(
        "silver_crm.campaigns",
        "gold_marketing.dim_campaign",
        direct=(
            "campaign_id",
            "campaign_name",
            "campaign_type",
            "campaign_status",
            "target_segment",
            "start_date",
            "end_date",
            "budget_amount",
            "currency_code",
        ),
        derived=((("channel_code",), "channel_key"),),
    ),
    *_table_mappings(
        "silver_crm.campaigns",
        "gold_marketing.dim_channel",
        direct=("channel_code",),
        derived=((("channel_code",), "channel_name"),),
    ),
    *_table_mappings(
        "silver_crm.activities",
        "gold_marketing.dim_channel",
        renamed=(("activity_channel", "channel_code"),),
    ),
    # Fact foreign keys depend on business identifiers; generated row keys stay unmapped.
    *_table_mappings(
        "silver_crm.activities",
        "gold_marketing.fact_campaign_interaction",
        renamed=(
            ("activity_type", "interaction_type"),
            ("activity_timestamp", "interaction_timestamp"),
        ),
        derived=(
            (("customer_id",), "customer_key"),
            (("campaign_id",), "campaign_key"),
            (("activity_channel",), "channel_key"),
            (("activity_timestamp",), "date_key"),
            (("activity_type",), "clicked_ind"),
            (("activity_type",), "opened_ind"),
            (("activity_status",), "responded_ind"),
            (("activity_status",), "converted_ind"),
        ),
        aggregated=((("activity_id",), "interaction_count"),),
    ),
    *_table_mappings(
        "silver_crm.leads",
        "gold_marketing.fact_lead_conversion",
        direct=("lead_id", "lead_score"),
        renamed=(("is_converted", "converted_ind"),),
        derived=(
            (("customer_id",), "customer_key"),
            (("campaign_id",), "campaign_key"),
            (("created_date", "converted_date"), "days_to_conversion"),
            (("converted_date",), "date_key"),
        ),
    ),
    *_table_mappings(
        "silver_crm.activities",
        "gold_marketing.fact_marketing_engagement",
        derived=(
            (("customer_id",), "customer_key"),
            (("campaign_id",), "campaign_key"),
            (("activity_channel",), "channel_key"),
            (("activity_timestamp",), "date_key"),
        ),
        aggregated=(
            (("activity_type",), "impression_count"),
            (("activity_type",), "open_count"),
            (("activity_type",), "click_count"),
            (("activity_status",), "response_count"),
            (("activity_status",), "conversion_count"),
            (("activity_type", "activity_status"), "engagement_score"),
        ),
    ),
    *_table_mappings(
        "silver_crm.opportunities",
        "gold_marketing.fact_opportunity",
        direct=(
            "opportunity_id",
            "opportunity_stage",
            "estimated_value",
            "weighted_value",
            "currency_code",
            "probability_percentage",
        ),
        renamed=(("is_won", "won_ind"), ("is_closed", "closed_ind")),
        derived=(
            (("account_id",), "account_key"),
            (("actual_close_date",), "date_key"),
        ),
    ),
)


def column_qualified_name(path: str) -> str:
    """Resolve demo paths with the connector's canonical, escaped namespace."""
    schema, table, column = path.split(".")
    return qualified_name(SOURCE_CODE, CATALOG_NAME, schema, table, column)


def seed(db: Session) -> SeedResult:
    """Add only Data Flow edges, failing atomically if prerequisites are missing."""
    # Declared offline lineage belongs to retained metadata even when discovery excludes its endpoints.
    from scripts.seed_dap_technical_assets import retained_inventory

    with db.begin(), retained_inventory(db):
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        # Serialize demo lineage reruns without changing source-system metadata.
        source = db.scalar(
            select(SourceSystem)
            .where(SourceSystem.code == SOURCE_CODE)
            .with_for_update(of=SourceSystem)
        )
        if source is None:
            raise RuntimeError(
                "Run scripts.seed_unity_catalog_demo before seeding lineage."
            )
        if source.source_type != SOURCE_TYPE or not source.is_active:
            raise RuntimeError(
                f"Demo source {SOURCE_CODE!r} must be active Unity Catalog."
            )
        data_flow = db.scalar(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == DATA_FLOW_CODE
            )
        )
        if data_flow is None or not data_flow.is_active:
            raise RuntimeError(
                "An active default Data Flow relationship is required; apply migrations "
                "and check the technical metamodel."
            )

        # Resolve every endpoint before writing; display names are not identities.
        names = {
            path: column_qualified_name(path)
            for mapping in MAPPINGS
            for path in (*mapping.sources, mapping.target)
        }
        assets: dict[str, Asset] = {}
        for asset in db.scalars(
            select(Asset)
            .options(joinedload(Asset.asset_type))
            .where(
                Asset.source_system_id == source.id,
                Asset.external_qualified_name.in_(names.values()),
            )
        ):
            name = asset.external_qualified_name
            if name is None:
                raise RuntimeError(
                    "A demo lineage column has no canonical qualified name."
                )
            if name in assets:
                raise RuntimeError(f"Ambiguous demo lineage column: {name}")
            assets[name] = asset
        for path, name in names.items():
            asset = assets.get(name)
            if asset is None:
                raise RuntimeError(
                    f"Missing demo lineage column {path!r} ({name}); "
                    "run scripts.seed_unity_catalog_demo first."
                )
            if asset.asset_type.code != "column" or asset.status == "archived":
                raise RuntimeError(
                    f"Demo lineage endpoint {path!r} must be a live column."
                )

        created = existing = 0
        for mapping in MAPPINGS:
            target = assets[names[mapping.target]]
            for path in mapping.sources:
                upstream = assets[names[path]]
                # Respect administrator pair restrictions, including on reruns.
                validate_relationship(data_flow, upstream, target)
                result = upsert_asset_relationship(
                    db,
                    relationship_type=data_flow,
                    source=upstream,
                    target=target,
                    metadata_json={
                        "source": "unity_catalog_demo",
                        "mapping_kind": mapping.kind,
                    },
                )
                created += int(result.created)
                existing += int(not result.created)
        return SeedResult(relationships=created, existing_relationships=existing)


def main() -> None:
    """Require an explicitly acknowledged database and confirmation for demo writes."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-name", required=True)
    parser.add_argument("--confirm", action="store_true", help="write demo lineage")
    args = parser.parse_args()
    database_name = engine.url.database
    # Require the operator to identify the target without imposing a naming convention.
    if not database_name or args.database_name != database_name:
        raise SystemExit("The acknowledged database must match DB_NAME.")
    if not args.confirm:
        raise SystemExit(
            f"Would seed lineage in {database_name!r}. Re-run with --confirm."
        )
    with SessionLocal() as db:
        result = seed(db)
    print(
        f"Created {result.relationships} column Data Flow relationships; "
        f"reused {result.existing_relationships} existing relationships. No assets created."
    )


if __name__ == "__main__":
    main()
