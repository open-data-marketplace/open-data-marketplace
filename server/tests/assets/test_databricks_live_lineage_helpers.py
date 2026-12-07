"""Unit coverage for Databricks lineage payload parsing helpers."""

from app.assets import lineage_service


def test_extracts_upstream_and_downstream_table_identifiers() -> None:
    payload = {
        "upstreams": [
            {
                "tableInfo": {
                    "catalog_name": "bank_frtdl_dev",
                    "schema_name": "raw",
                    "name": "a",
                }
            },
            {"table_name": "bank_frtdl_dev.raw.b"},
        ],
        "downstream_tables": [
            {
                "table": {
                    "catalog_name": "bank_frtdl_dev",
                    "schema_name": "curated",
                    "name": "c",
                }
            }
        ],
    }

    upstream = lineage_service._lineage_table_identifiers(payload, "upstream")
    downstream = lineage_service._lineage_table_identifiers(payload, "downstream")

    assert upstream == {"bank_frtdl_dev.raw.a", "bank_frtdl_dev.raw.b"}
    assert downstream == {"bank_frtdl_dev.curated.c"}


def test_parses_backtick_quoted_identifier_segments() -> None:
    entry = {
        "table_name": "`bank.frtdl.dev`.`intermediate ambit`.`treasury.instrument`"
    }
    parts = lineage_service._table_parts_from_lineage_entry(entry)

    assert parts == ("bank.frtdl.dev", "intermediate ambit", "treasury.instrument")


def test_reads_unity_catalog_asset_qualified_name_segments() -> None:
    qualified_name = "unity_catalog://unity_catalog_dmo_dev/bank_frtdl_dev/intermediate_ambit/treasury_instrument"
    parts = lineage_service._table_parts_from_asset_qualified_name(
        qualified_name, "unity_catalog_dmo_dev"
    )

    assert parts == ("bank_frtdl_dev", "intermediate_ambit", "treasury_instrument")
