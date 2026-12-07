"""One database configuration for SQL Server and Azure SQL Database."""

from app.connectors.models import ConnectorConfiguration, ConnectorOptionField

PROFILE = ConnectorConfiguration(
    code="sql_server",
    name="SQL Server / Azure SQL",
    source_types=["sql_server"],
    default_port=1433,
    flow="database",
    lineage_provider_selection=False,
    database_required=True,
    container_kinds=["database", "schema"],
    option_fields=[
        ConnectorOptionField(
            key="encrypt", label="Encrypt connection", kind="checkbox", default=True
        ),
        ConnectorOptionField(
            key="trust_server_certificate",
            label="Trust server certificate",
            kind="checkbox",
            default=False,
            help_text="For local or self-signed servers only. Leave off to validate the server certificate.",
        ),
        ConnectorOptionField(key="schemas", label="Schemas (optional)", kind="schemas"),
        ConnectorOptionField(
            key="connect_timeout",
            label="Connect timeout (seconds)",
            kind="number",
            default=10,
            minimum=1,
            maximum=120,
        ),
        ConnectorOptionField(
            key="query_timeout",
            label="Query timeout (seconds)",
            kind="number",
            default=30,
            minimum=1,
            maximum=300,
        ),
        ConnectorOptionField(
            key="include_view_definitions",
            label="Collect view definitions",
            kind="checkbox",
            default=False,
        ),
    ],
)
