"""Unity Catalog REST options; generic Source contracts remain shared."""

import re
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.connectors.egress import (
    SourceTransportDenied,
    require_authenticated_source_tls,
)
from app.source_systems.connection_options import _RedactedConnectionModel


class UnityCatalogConnectionOptions(_RedactedConnectionModel):
    # Local open-source Unity Catalog supports anonymous HTTP; remote defaults remain HTTPS/token.
    protocol: Literal["http", "https"] = "https"
    authentication: Literal["none", "bearer"] = "bearer"
    scan_all_catalogs: bool = False
    import_runtime_lineage: bool = False
    sql_warehouse_id: str | None = Field(default=None, max_length=128)

    @field_validator("sql_warehouse_id")
    @classmethod
    def normalize_warehouse_id(cls, value: str | None) -> str | None:
        # An omitted Unity warehouse must stay unset when shared connection options are revalidated.
        warehouse_id = (value or "").strip() or None
        if warehouse_id and not re.fullmatch(
            r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", warehouse_id
        ):
            raise ValueError(
                "Enter only the SQL warehouse ID, not a URL or warehouse HTTP path"
            )
        return warehouse_id

    @model_validator(mode="after")
    def runtime_settings(self):
        # SQL system-table reads are a separate, opt-in Databricks HTTPS capability.
        if (self.import_runtime_lineage or self.sql_enrichment_enabled) and (
            not self.sql_warehouse_id
            or self.protocol != "https"
            or self.authentication != "bearer"
        ):
            raise ValueError(
                "SQL extraction requires HTTPS, bearer authentication and a SQL warehouse ID"
            )
        if self.import_runtime_lineage and not (
            self.sql_table_lineage or self.sql_column_lineage
        ):
            raise ValueError(
                "Select table or column lineage for SQL lineage extraction"
            )
        return self

    # SQL enrichment shares the saved workspace/PAT/warehouse while remaining opt-in and independently observable.
    sql_enrichment_enabled: bool = False
    sql_structural_metadata: bool = True
    sql_constraints: bool = True
    sql_tags: bool = True
    sql_privileges: bool = False
    sql_view_definitions: bool = False
    sql_table_lineage: bool = True
    sql_column_lineage: bool = True
    sql_audit: bool = False
    sql_volume_files: bool = False
    sql_lineage_lookback_days: int = Field(default=30, ge=1, le=365)
    sql_audit_lookback_days: int = Field(default=7, ge=1, le=90)
    sql_audit_retention_days: int = Field(default=30, ge=1, le=365)
    sql_statement_timeout_seconds: int = Field(default=300, ge=10, le=900)
    sql_maximum_rows: int = Field(default=50000, ge=500, le=1000000)
    sql_file_maximum_depth: int = Field(default=10, ge=1, le=100)
    sql_file_maximum_files: int = Field(default=10000, ge=1, le=1000000)

    include_view_definitions: bool = False
    include_volumes: bool = False
    # Operators can group endpoint aliases under one provider rate budget without retaining credentials.
    quota_group: str | None = Field(default=None, min_length=1, max_length=64)
    # Empty inherits the operator default; limits are pinned for the next scan, not changed mid-run.
    request_starts_per_second: float | None = Field(
        default=None, ge=0.1, le=1000, allow_inf_nan=False, strict=True
    )


def validate_runtime_host(host: str, options: UnityCatalogConnectionOptions) -> None:
    # Anonymous discovery carries protected metadata too and shares the production transport policy.
    try:
        require_authenticated_source_tls(verified=options.protocol == "https")
    except SourceTransportDenied as error:
        # Configuration errors must remain a deliberate 422 response in Pydantic-backed HTTP forms.
        raise ValueError(error.user_message) from None
    if options.authentication == "bearer" and options.protocol != "https":
        raise ValueError("Unity Catalog bearer authentication requires HTTPS")
    # Standalone/OSS registrations cannot opt into the Databricks-only system table adapter.
    if (
        options.import_runtime_lineage or options.sql_enrichment_enabled
    ) and not databricks_host(host):
        raise ValueError("Runtime lineage requires a Databricks workspace hostname")


def databricks_host(host: str) -> bool:
    # Explicit workspace domains distinguish Databricks from secured standalone Unity servers.
    value = host.lower().rstrip(".")
    return bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", value)) and any(
        value.endswith("." + suffix)
        for suffix in (
            "databricks.com",
            "azuredatabricks.net",
            "databricks.us",
            "azuredatabricks.us",
        )
    )
