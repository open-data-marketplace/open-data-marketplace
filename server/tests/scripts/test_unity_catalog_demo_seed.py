from app.connectors.models import DiscoveredAsset
from app.unity_catalog.connector.mapping import (
    ColumnInfo,
    catalog_asset,
    column_asset,
    qualified_name,
    schema_asset,
    table_asset,
)
from scripts.seed_unity_catalog_demo import (
    BRONZE,
    GOLD,
    SCHEMAS,
    SILVER,
    SOURCE_CODE,
)


def test_demo_catalog_has_distinct_medallion_layers_and_required_tables() -> None:
    assert len(SCHEMAS) == 3
    assert [schema.name for schema in SCHEMAS] == [
        "bronze_crm",
        "silver_crm",
        "gold_marketing",
    ]
    assert len(BRONZE.tables) >= 7
    assert len(SILVER.tables) >= 9
    assert len(GOLD.tables) >= 9
    assert [table.name for table in BRONZE.tables] == [
        "customers",
        "contacts",
        "accounts",
        "leads",
        "opportunities",
        "activities",
        "campaigns",
    ]
    assert [table.name for table in SILVER.tables] == [
        "customers",
        "contacts",
        "accounts",
        "leads",
        "opportunities",
        "activities",
        "campaigns",
        "customer_addresses",
        "customer_preferences",
    ]
    assert [table.name for table in GOLD.tables] == [
        "dim_customer",
        "dim_account",
        "dim_campaign",
        "dim_channel",
        "dim_date",
        "fact_campaign_interaction",
        "fact_lead_conversion",
        "fact_marketing_engagement",
        "fact_opportunity",
    ]
    assert all(table.columns for schema in SCHEMAS for table in schema.tables)
    assert BRONZE.description != SILVER.description != GOLD.description


def test_representative_columns_show_standardization_and_data_types() -> None:
    def columns(schema_name: str, table_name: str) -> dict[str, ColumnInfo]:
        schema = next(schema for schema in SCHEMAS if schema.name == schema_name)
        table = next(table for table in schema.tables if table.name == table_name)
        return {
            column.name: ColumnInfo(
                name=column.name,
                type_name=column.type_text.partition("(")[0],
                type_text=column.type_text,
                nullable=column.nullable,
            )
            for column in table.columns
        }

    bronze_customer_columns = columns("bronze_crm", "customers")
    assert bronze_customer_columns["customer_id"].type_name == "BIGINT"
    assert bronze_customer_columns["customer_id"].nullable is False
    assert "external_customer_id" in bronze_customer_columns

    silver_customer_columns = columns("silver_crm", "customers")
    assert "full_name" in silver_customer_columns
    assert silver_customer_columns["is_active"].type_name == "BOOLEAN"
    assert "processed_at" in silver_customer_columns

    gold_measure_columns = columns("gold_marketing", "fact_marketing_engagement")
    assert gold_measure_columns["engagement_score"].type_text == "DECIMAL(10,4)"
    assert gold_measure_columns["engagement_score"].type_name == "DECIMAL"


def test_seed_uses_unity_catalog_canonical_names_and_identity_mapping() -> None:
    catalog = catalog_asset(SOURCE_CODE, {"name": "customer_analytics"})
    schema = schema_asset(
        SOURCE_CODE,
        "customer_analytics",
        {"name": "bronze_crm"},
        include_relationships=True,
    )
    table = table_asset(
        SOURCE_CODE,
        "customer_analytics",
        "bronze_crm",
        {"name": "customers", "table_type": "MANAGED"},
        include_relationships=True,
    )
    column = column_asset(
        SOURCE_CODE,
        "customer_analytics",
        "bronze_crm",
        "customers",
        ColumnInfo(
            name="customer_id",
            type_name="BIGINT",
            type_text="BIGINT",
            nullable=False,
            position=1,
        ),
        include_relationships=True,
    )

    assert catalog.external_qualified_name == (
        "unity_catalog://databricks_customer_analytics/customer_analytics"
    )
    assert schema.external_qualified_name == qualified_name(
        SOURCE_CODE, "customer_analytics", "bronze_crm"
    )
    assert table.parent_external_qualified_name == schema.external_qualified_name
    assert column.parent_external_qualified_name == table.external_qualified_name
    assert (
        catalog.external_id
        == catalog_asset(SOURCE_CODE, {"name": "customer_analytics"}).external_id
    )
    assert (
        schema.external_id
        == schema_asset(
            SOURCE_CODE,
            "customer_analytics",
            {"name": "bronze_crm"},
            include_relationships=True,
        ).external_id
    )
    assert (
        table.external_id
        == table_asset(
            SOURCE_CODE,
            "customer_analytics",
            "bronze_crm",
            {"name": "customers", "table_type": "MANAGED"},
            include_relationships=True,
        ).external_id
    )
    assert (
        column.external_id
        == column_asset(
            SOURCE_CODE,
            "customer_analytics",
            "bronze_crm",
            "customers",
            ColumnInfo(
                name="customer_id",
                type_name="BIGINT",
                type_text="BIGINT",
                nullable=False,
                position=1,
            ),
            include_relationships=True,
        ).external_id
    )
    assert column.metadata_json == {"position": 1}
    assert column.attributes == {
        "data_type": "BIGINT",
        "native_type": "BIGINT",
        "nullable": False,
    }


def test_seed_metadata_definitions_are_connector_discovery_assets() -> None:
    # Every table declares enough native structure to pass Unity Catalog mapping.
    for schema in SCHEMAS:
        for table in schema.tables:
            mapped_table = table_asset(
                SOURCE_CODE,
                "customer_analytics",
                schema.name,
                {
                    "name": table.name,
                    "table_type": "MANAGED",
                    "comment": table.description,
                },
                include_relationships=True,
            )
            assert isinstance(mapped_table, DiscoveredAsset)
            for position, column in enumerate(table.columns, start=1):
                type_name = column.type_text.partition("(")[0]
                precision = scale = None
                if type_name == "DECIMAL":
                    precision_text = column.type_text.partition("(")[2].rstrip(")")
                    precision, scale = (
                        int(value) for value in precision_text.split(",")
                    )
                mapped_column = column_asset(
                    SOURCE_CODE,
                    "customer_analytics",
                    schema.name,
                    table.name,
                    ColumnInfo(
                        name=column.name,
                        type_name=type_name,
                        type_text=column.type_text,
                        nullable=column.nullable,
                        type_precision=precision,
                        type_scale=scale,
                        position=position,
                    ),
                    include_relationships=True,
                )
                assert isinstance(mapped_column, DiscoveredAsset)
                assert mapped_column.external_qualified_name == qualified_name(
                    SOURCE_CODE,
                    "customer_analytics",
                    schema.name,
                    table.name,
                    column.name,
                )
