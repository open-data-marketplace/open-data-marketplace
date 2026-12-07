"""Adapter-owned Oracle service labels and restricted dictionary coverage."""

from app.connectors.models import ConnectorConfiguration, ConnectorOptionField

PROFILE = ConnectorConfiguration(
    code="oracle",
    name="Oracle",
    source_types=["oracle"],
    default_port=1521,
    flow="database",
    lineage_provider_selection=False,
    database_required=True,
    container_kinds=["database", "schema"],
    database_label="Service name",
    database_help="Enter a service name, for example FREEPDB1. This is not an Oracle SID.",
    discovery_notice="Oracle scans inventory objects accessible to the reader within the selected service and owners. Unseen objects may be inaccessible; owner-wide missing detection is disabled. Columns are reconciled only for successfully observed objects.",
    option_fields=[
        ConnectorOptionField(
            key="schemas",
            label="Owners / schemas (optional)",
            kind="schemas",
            help_text="Use exact owner names, such as CUSTOMER and INSURANCE. Quoted mixed-case names retain their original spelling.",
        ),
        ConnectorOptionField(
            key="connect_timeout",
            label="Connect timeout (seconds)",
            kind="number",
            default=10,
            minimum=1,
            maximum=120,
        ),
        ConnectorOptionField(
            key="call_timeout",
            label="Call timeout (milliseconds)",
            kind="number",
            default=30000,
            minimum=1,
            maximum=300000,
        ),
        ConnectorOptionField(
            key="tls",
            label="Use verified Oracle TLS (TCPS)",
            kind="checkbox",
            default=False,
            help_text="Required in production. Use the Oracle TCPS listener port.",
        ),
        ConnectorOptionField(
            key="include_view_definitions",
            label="Collect view definitions",
            kind="checkbox",
            default=False,
        ),
    ],
)
