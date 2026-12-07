"""Resolve physical identities from connector identifiers, without opening source connections."""

import re
from urllib.parse import quote, unquote, urlsplit

from pydantic import Field

from app.assets.model import Asset
from app.connectors.mysql.mapping import qualified_name as mysql_name
from app.data_use_contracts.policies import PolicyModel
from app.data_use_contracts.policy_validation_errors import invalid
from app.source_systems.model import SourceSystem
from app.unity_catalog.connector.mapping import qualified_name as unity_name

# Preserve the existing ODCS source profile for both Unity Catalog registration codes.
UNITY_SOURCE_TYPES = frozenset({"unity_catalog", "databricks_unity_catalog"})


class PhysicalLocation(PolicyModel):
    # Source identity and context disambiguate identical catalog/schema/table names across environments.
    source_system_id: int = Field(gt=0)
    source_system_code: str
    source_type: str
    environment: str | None
    canonical_uri: str
    catalog: str | None = None
    database: str | None = None
    schema_name: str | None = None
    table: str
    column: str | None = None
    physical_name: str
    server_reference: str
    cloud: str | None = None
    workspace: str | None = None
    metastore: str | None = None


def identifier(parts: list[str]) -> str:
    # Quoting preserves component boundaries when a physical identifier itself contains dots or backticks.
    return ".".join(
        part
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part)
        else "`" + part.replace("`", "``") + "`"
        for part in parts
    )


def resolve_location(asset: Asset, source: SourceSystem) -> PhysicalLocation:
    # Connector-qualified identities, never display names or decrypted connection settings, establish location.
    value = asset.external_qualified_name
    if not value or asset.source_system_id != source.id:
        raise invalid(
            "PHYSICAL_LOCATION",
            f"assets/{asset.id}",
            "Provide a source-qualified physical identifier for this Asset",
        )
    is_column = asset.asset_type.code == "column"
    unity = source.source_type in UNITY_SOURCE_TYPES
    # DAP catalogue identities describe registered metadata without claiming a live database connector.
    dap = source.source_type == "other" and value.startswith("dap_catalog://")
    catalogued = unity or dap
    # The existing Unity connector uses an underscore scheme; normalize only for parsing, never the persisted identity.
    expected_scheme = "unity-catalog" if unity else "dap-catalog" if dap else "mysql"
    try:
        parsed = urlsplit(
            value.replace("unity_catalog://", "unity-catalog://", 1)
            if unity
            else value.replace("dap_catalog://", "dap-catalog://", 1)
            if dap
            else value
        )
        parts = [
            unquote(part, errors="strict")
            for part in parsed.path.removeprefix("/").split("/")
        ]
    except (ValueError, UnicodeError):
        raise invalid(
            "PHYSICAL_LOCATION",
            f"assets/{asset.id}",
            "Malformed connector-qualified physical identity",
        ) from None
    expected_length = (3 if catalogued else 2) + int(is_column)
    if unity:
        canonical = unity_name(source.code, *parts)
    elif dap:
        canonical = "dap_catalog://" + "/".join(
            quote(part, safe="") for part in (source.code, *parts)
        )
    else:
        canonical = mysql_name(source.code, *parts)
    if (
        (source.source_type != "mysql" and not unity and not dap)
        or parsed.scheme != expected_scheme
        or unquote(parsed.netloc) != source.code
        or parsed.query
        or parsed.fragment
        or len(parts) != expected_length
        or any(
            not part or any(ord(char) < 32 or ord(char) == 127 for char in part)
            for part in parts
        )
        or canonical != value
    ):
        raise invalid(
            "PHYSICAL_LOCATION",
            f"assets/{asset.id}",
            "Use the exact supported connector-qualified source/catalog/schema/table identity",
        )
    table_parts = parts[:-1] if is_column else parts
    metadata = asset.metadata_json or {}
    # Only allowlisted public context is copied; source credentials and connection option dictionaries never enter ODCS.
    context = {
        name: metadata.get(name + "_id") or metadata.get(name)
        for name in ("cloud", "workspace", "metastore")
    }
    if unity and source.external_url:
        # A recognized public workspace URL supplies context; unrelated homepages and private connection settings do not.
        try:
            public_url = urlsplit(source.external_url)
            hostname = public_url.hostname or ""
            cloud = next(
                (
                    provider
                    for suffix, provider in {
                        ".azuredatabricks.net": "azure",
                        ".gcp.databricks.com": "gcp",
                        ".cloud.databricks.com": "aws",
                    }.items()
                    if hostname.endswith(suffix)
                ),
                None,
            )
            if (
                public_url.scheme == "https"
                and public_url.username is None
                and public_url.password is None
                and cloud
            ):
                context["workspace"] = (
                    context["workspace"] or f"https://{public_url.netloc}"
                )
                context["cloud"] = context["cloud"] or cloud
        except ValueError:
            # A malformed optional display link cannot replace a valid stable Source System identity.
            pass
    return PhysicalLocation(
        source_system_id=source.id,
        source_system_code=source.code,
        source_type="databricks_unity_catalog" if unity else source.source_type,
        environment=source.environment,
        canonical_uri=value,
        catalog=parts[0] if catalogued else None,
        database=None if catalogued else parts[0],
        schema_name=parts[1] if catalogued else None,
        table=table_parts[-1],
        column=parts[-1] if is_column else None,
        physical_name=identifier(table_parts),
        server_reference=value.rsplit("/", 2 if is_column else 1)[0],
        **{key: value for key, value in context.items() if isinstance(value, str)},
    )


def validate_column_location(column: PhysicalLocation, table: PhysicalLocation) -> None:
    # A real containment edge is insufficient if the physical identifiers point at different tables or sources.
    if (
        column.source_system_id != table.source_system_id
        or column.physical_name != table.physical_name
        or column.column is None
        or column.canonical_uri.rsplit("/", 1)[0] != table.canonical_uri
    ):
        raise invalid(
            "COLUMN_LOCATION",
            "bindings.columns",
            "Column identity must resolve beneath its exact source-qualified table",
        )
