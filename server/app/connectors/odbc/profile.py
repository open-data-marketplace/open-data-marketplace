"""Generic metadata access through an operator-managed ODBC data source."""

from app.connectors.models import ConnectorConfiguration, ConnectorOptionField

PROFILE = ConnectorConfiguration(
    code="odbc",
    name="Generic ODBC",
    source_types=["odbc"],
    default_port=1,
    flow="database",
    lineage_provider_selection=False,
    container_kinds=["database", "schema"],
    discovery_notice="Scans import metadata reported by the driver. Unseen assets are retained.",
    option_fields=[
        ConnectorOptionField(key="schemas", label="Schemas (optional)", kind="schemas"),
    ],
)
