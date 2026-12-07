"""Unity Catalog retains its catalog-to-domain mapping and publication workflow."""

from app.connectors.models import (
    ConnectorAuthenticationMode,
    ConnectorConfiguration,
    ConnectorOptionChoice,
    ConnectorOptionField,
)

PROFILE = ConnectorConfiguration(
    code="unity_catalog",
    name="Unity Catalog (REST)",
    source_types=["unity_catalog", "databricks_unity_catalog"],
    source_type_choices=[
        ConnectorOptionChoice(value="unity_catalog", label="Unity Catalog (REST)"),
        ConnectorOptionChoice(
            value="databricks_unity_catalog", label="Unity Catalog Databricks-native"
        ),
    ],
    default_port=443,
    flow="catalog_mapping",
    credential_kind="token",
    credential_label="Bearer token",
    authentication_option="authentication",
    default_authentication="bearer",
    authentication_modes=[
        ConnectorAuthenticationMode(
            code="bearer", label="Bearer token", credential_kind="token"
        ),
        ConnectorAuthenticationMode(
            code="none", label="None (local server)", credential_kind="none"
        ),
    ],
    review_container_kind="catalog",
    scope_preview_supported=True,
    lineage_provider_selection=False,
    lineage_help_text="Import table and view dependencies reported by Unity Catalog during scans.",
    option_fields=[
        ConnectorOptionField(
            key="protocol",
            label="Protocol",
            kind="select",
            default="https",
            choices=[
                ConnectorOptionChoice(value="https", label="HTTPS"),
                ConnectorOptionChoice(value="http", label="HTTP (local development)"),
            ],
        ),
        ConnectorOptionField(
            key="include_view_definitions",
            label="Collect view definitions",
            kind="checkbox",
            default=False,
            help_text="Optional stored SQL or metric-view definitions. Definitions are never executed or used to infer lineage.",
        ),
        ConnectorOptionField(
            key="include_volumes",
            label="Scan volumes and files",
            kind="checkbox",
            default=False,
            help_text="Import volumes, directories and file metadata.",
        ),
    ],
    container_kinds=["catalog", "schema"],
)
