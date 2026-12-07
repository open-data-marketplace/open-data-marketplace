"""PostgreSQL owns its configuration defaults and optional schema-scoping fields."""

from app.connectors.models import ConnectorConfiguration, ConnectorOptionField

PROFILE = ConnectorConfiguration(
    code="postgresql",
    name="PostgreSQL",
    source_types=["postgresql"],
    default_port=5432,
    flow="database",
    lineage_provider_selection=False,
    database_required=True,
    container_kinds=["database", "schema"],
    ssl_modes=["disable", "allow", "prefer", "require", "verify-ca", "verify-full"],
    default_ssl_mode="verify-full",
    option_fields=[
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
            key="statement_timeout",
            label="Statement timeout (milliseconds)",
            kind="number",
            default=30000,
            minimum=1,
            maximum=300000,
        ),
        ConnectorOptionField(
            key="include_view_definitions",
            label="Collect view definitions",
            kind="checkbox",
            default=False,
        ),
    ],
)
