"""Remote catalog browsing and token configuration use the simple database workflow."""

from app.connectors.models import ConnectorConfiguration, ConnectorOptionField

PROFILE = ConnectorConfiguration(
    code="duckdb",
    name="DuckDB (Quack)",
    source_types=["duckdb"],
    default_port=9494,
    flow="database",
    lineage_provider_selection=False,
    container_kinds=["catalog", "schema"],
    credential_kind="token",
    credential_label="Authentication token",
    protocol_label="Quack",
    database_label="Remote catalog (optional)",
    database_help="Leave empty for all non-system remote catalogs. This is a catalog name, never a database file path.",
    connection_description="Connect to a running DuckDB service over Quack. Marketplace does not open or copy its database file.",
    discovery_notice="Metadata queries execute on the remote service. The token may permit writes; Marketplace issues metadata queries only. HTTP timeout bounds stalled transport requests, not total SQL execution time. Cancellation is checked between requests and result batches.",
    option_fields=[
        ConnectorOptionField(
            key="tls",
            label="Use TLS (HTTPS)",
            kind="checkbox",
            default=True,
            help_text="Certificate verification remains enabled. Plain HTTP is allowed only when explicitly selected for localhost.",
        ),
        ConnectorOptionField(
            key="ssl_fingerprint",
            label="TLS certificate fingerprint (optional)",
            kind="text",
            default="",
            help_text="Use the approved SHA-256 fingerprint for a self-signed server; otherwise the certificate must validate normally.",
        ),
        ConnectorOptionField(
            key="http_timeout",
            label="HTTP request timeout (seconds)",
            kind="number",
            default=10,
            minimum=1,
            maximum=120,
        ),
        ConnectorOptionField(key="schemas", label="Schemas (optional)", kind="schemas"),
        ConnectorOptionField(
            key="include_view_definitions",
            label="Collect view definitions",
            kind="checkbox",
            default=False,
        ),
    ],
)
