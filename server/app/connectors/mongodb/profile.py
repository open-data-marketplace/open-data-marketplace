"""MongoDB exposes document sampling through the shared database setup form."""

from app.connectors.models import ConnectorConfiguration, ConnectorOptionField


def number(
    key: str, label: str, default: int, minimum: int, maximum: int
) -> ConnectorOptionField:
    # Limits are visible configuration, rather than hidden decisions made during collection scans.
    return ConnectorOptionField(
        key=key,
        label=label,
        kind="number",
        default=default,
        minimum=minimum,
        maximum=maximum,
    )


PROFILE = ConnectorConfiguration(
    code="mongodb",
    name="MongoDB",
    source_types=["mongodb"],
    default_port=27017,
    flow="database",
    lineage_provider_selection=False,
    database_required=True,
    dataset_type="collection",
    field_type="field",
    database_help="One database per source. MongoDB has no separate schema namespace.",
    connection_description="Connect using a host or comma-separated replica-set seeds. For SRV, supply a DNS hostname and enable SRV below. Credentials are stored separately from the address.",
    discovery_notice="Metadata-only mode reads collection definitions, validators and indexes. Optional bounded sampling reads documents transiently to infer field structure; document values are never stored or sent to an LLM. Samples are not exhaustive or Data Quality scores. Views are never sampled and pipelines do not imply inferred lineage.",
    option_fields=[
        ConnectorOptionField(
            key="auth_source",
            label="Authentication database (authSource, optional)",
            kind="text",
            help_text="Leave empty to authenticate against the selected database.",
        ),
        ConnectorOptionField(
            key="replica_set", label="Replica set (optional)", kind="text"
        ),
        ConnectorOptionField(
            key="srv", label="Use MongoDB SRV discovery", kind="checkbox", default=False
        ),
        ConnectorOptionField(key="tls", label="Use TLS", kind="checkbox", default=True),
        ConnectorOptionField(
            key="tls_ca_file",
            label="TLS CA certificate path (optional)",
            kind="text",
            help_text="Certificate verification cannot be bypassed. Use an approved file on the API/worker host.",
        ),
        ConnectorOptionField(
            key="collections",
            label="Collections and views (optional)",
            kind="names",
            help_text="One exact collection or view name per line; empty selects all non-system objects in this database.",
        ),
        number(
            "server_selection_timeout_ms",
            "Server selection timeout (milliseconds)",
            5000,
            100,
            120000,
        ),
        number(
            "connect_timeout_ms",
            "Connection timeout (milliseconds)",
            10000,
            100,
            120000,
        ),
        number(
            "socket_timeout_ms", "Socket timeout (milliseconds)", 30000, 100, 120000
        ),
        number("query_timeout_ms", "Query timeout (milliseconds)", 5000, 100, 120000),
        number("scan_timeout_seconds", "Scan deadline (seconds)", 300, 1, 3600),
        ConnectorOptionField(
            key="sampling",
            label="Enable bounded document sampling",
            kind="checkbox",
            default=False,
            help_text="Opt-in document reads. Only structure and aggregate observations are persisted; values and example documents are not stored.",
        ),
        number("sample_documents", "Maximum documents per collection", 100, 1, 1000),
        number("max_depth", "Maximum field nesting depth", 8, 1, 16),
        number("array_elements", "Maximum elements inspected per array", 20, 1, 100),
        number("max_fields", "Maximum fields per collection", 500, 1, 2000),
        number(
            "max_sample_bytes",
            "Maximum sampled BSON bytes per collection",
            4194304,
            1024,
            16777216,
        ),
    ],
)
