"""MariaDB uses one database and one source-level Data Domain."""

from app.connectors.models import ConnectorConfiguration, ConnectorOptionField

PROFILE = ConnectorConfiguration(
    code="mariadb",
    name="MariaDB",
    source_types=["mariadb"],
    default_port=3306,
    flow="database",
    lineage_provider_selection=False,
    database_required=True,
    database_label="Database name",
    database_help="MariaDB databases and schemas are synonyms; select one database for this source.",
    ssl_modes=["disabled", "preferred", "required", "verify_ca", "verify_identity"],
    default_ssl_mode="verify_identity",
    discovery_notice="Scans metadata accessible to the configured reader, without reading business records. MariaDB reports JSON as LONGTEXT with a validation check and BOOLEAN as TINYINT(1); native types are preserved. View definitions do not imply lineage.",
    option_fields=[
        ConnectorOptionField(
            key="connect_timeout",
            label="Connect timeout (seconds)",
            kind="number",
            default=10,
            minimum=1,
            maximum=300,
        ),
        ConnectorOptionField(
            key="read_timeout",
            label="Socket read timeout (seconds)",
            kind="number",
            default=30,
            minimum=1,
            maximum=300,
        ),
        ConnectorOptionField(
            key="write_timeout",
            label="Socket write timeout (seconds)",
            kind="number",
            default=30,
            minimum=1,
            maximum=300,
        ),
        ConnectorOptionField(
            key="ssl_ca",
            label="TLS CA certificate path (optional)",
            kind="text",
            help_text="For TLS, use an approved absolute certificate path on the API/worker host, or leave empty for the system trust store.",
        ),
        ConnectorOptionField(
            key="verify_server_certificate",
            label="Verify server certificate",
            kind="checkbox",
            default=True,
        ),
        ConnectorOptionField(
            key="include_view_definitions",
            label="Collect view definitions",
            kind="checkbox",
            default=False,
        ),
    ],
)
