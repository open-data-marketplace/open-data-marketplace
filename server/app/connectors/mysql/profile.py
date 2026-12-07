"""Existing MySQL setup metadata for generic configuration screens."""

from app.connectors.models import (
    ConnectorConfiguration,
    ConnectorOptionChoice,
    ConnectorOptionField,
)

PROFILE = ConnectorConfiguration(
    code="mysql",
    name="MySQL",
    source_types=["mysql"],
    default_port=3306,
    flow="database",
    lineage_provider_selection=False,
    ssl_modes=["disabled", "preferred", "required", "verify_ca", "verify_identity"],
    default_ssl_mode="verify_identity",
    ssl_mode_choices=[
        ConnectorOptionChoice(value=value, label=label)
        for value, label in [
            ("verify_identity", "Verify certificate and hostname"),
            ("verify_ca", "Verify certificate"),
            ("required", "Require TLS"),
            ("preferred", "Prefer TLS"),
            ("disabled", "Disabled (trusted local development only)"),
        ]
    ],
    option_fields=[
        ConnectorOptionField(
            key="connect_timeout",
            label="Connect timeout (seconds)",
            kind="number",
            default=10,
            minimum=1,
            maximum=2147483647,
        ),
        ConnectorOptionField(
            key="charset",
            label="Character set",
            kind="select",
            default="utf8mb4",
            choices=[
                ConnectorOptionChoice(value=value, label=value)
                for value in ("utf8mb4", "utf8", "ascii", "latin1")
            ],
        ),
        ConnectorOptionField(
            key="verify_server_certificate",
            label="Verify server certificate",
            kind="checkbox",
            default=True,
            required_ssl_modes=["verify_ca", "verify_identity"],
        ),
    ],
)
