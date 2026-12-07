"""Optional remote comment phase for the existing Unity Catalog demo seed, never a separate data generator."""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.errors import ConnectorDiscoveryError, ConnectorError
from app.core.credentials import decrypt_password
from app.source_systems.model import SourceSystem, SourceSystemConnection
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.connector.mapping import qualified_name
from scripts.reference_asset_descriptions import description


@dataclass
class RemoteDescriptionResult:
    # Report completed operations even if connectivity fails halfway through this nontransactional remote phase.
    updated: int = 0
    preserved: int = 0
    unavailable: int = 0
    message: str = ""
    comments: dict[str, str] = field(default_factory=dict)


def quote_identifier(value: str) -> str:
    # Even source-defined names must remain identifiers rather than executable SQL text.
    return "`" + value.replace("`", "``") + "`"


def comment_statement(parts: tuple[str, ...], text: str) -> str:
    # SQL comments change only descriptions; they never create objects, replace columns or touch data rows.
    name = ".".join(quote_identifier(part) for part in parts)
    literal = "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"
    if len(parts) == 4:
        table = ".".join(quote_identifier(part) for part in parts[:3])
        return f"ALTER TABLE {table} ALTER COLUMN {quote_identifier(parts[3])} COMMENT {literal}"
    kind = {1: "CATALOG", 2: "SCHEMA", 3: "TABLE"}[len(parts)]
    return f"COMMENT ON {kind} {name} IS {literal}"


def update_comments(
    client: UnityCatalogRestClient, warehouse_id: str
) -> RemoteDescriptionResult:
    # Only identities in the checked-in seed are eligible; unrelated remote objects are never changed.
    from scripts.seed_unity_catalog_demo import (
        CATALOG_DESCRIPTION,
        CATALOG_NAME,
        SCHEMAS,
        SOURCE_CODE,
    )

    result = RemoteDescriptionResult()
    expected = 1 + sum(
        1 + sum(1 + len(table.columns) for table in schema.tables) for schema in SCHEMAS
    )

    def apply(parts: tuple[str, ...], proposed: str, current: object) -> None:
        # Preserve every nonblank remote comment; it is authoritative when filling missing Marketplace descriptions.
        identity = qualified_name(SOURCE_CODE, *parts)
        if current is not None and not isinstance(current, str):
            raise ConnectorDiscoveryError()
        if isinstance(current, str) and current.strip():
            result.preserved += 1
            result.comments[identity] = current
            return
        client.execute_comment_statement(
            warehouse_id, comment_statement(parts, proposed)
        )
        result.updated += 1
        result.comments[identity] = proposed

    try:
        catalogs = {item.get("name"): item for item in client.list_catalogs()}
        catalog = catalogs.get(CATALOG_NAME)
        if catalog is None:
            result.unavailable += expected
            result.message = "The declared demo catalog is unavailable; no remote objects were created."
            return result
        apply((CATALOG_NAME,), CATALOG_DESCRIPTION, catalog.get("comment"))
        schemas = {item.get("name"): item for item in client.list_schemas(CATALOG_NAME)}
        for schema in SCHEMAS:
            remote_schema = schemas.get(schema.name)
            if remote_schema is None:
                result.unavailable += 1 + sum(
                    1 + len(table.columns) for table in schema.tables
                )
                continue
            apply(
                (CATALOG_NAME, schema.name),
                schema.description,
                remote_schema.get("comment"),
            )
            tables = {
                item.get("name"): item
                for item in client.list_tables(
                    CATALOG_NAME, schema.name, include_columns=True
                )
            }
            for table in schema.tables:
                remote = tables.get(table.name)
                if remote is None:
                    result.unavailable += 1 + len(table.columns)
                    continue
                parts = (CATALOG_NAME, schema.name, table.name)
                apply(
                    parts,
                    description(schema.name, table.name, None, table.description),
                    remote.get("comment"),
                )
                raw_columns = remote.get("columns")
                if not isinstance(raw_columns, list) or any(
                    not isinstance(column, dict) for column in raw_columns
                ):
                    raise ConnectorDiscoveryError()
                columns = {column.get("name"): column for column in raw_columns}
                for column in table.columns:
                    remote_column = columns.get(column.name)
                    if remote_column is None:
                        result.unavailable += 1
                        continue
                    apply(
                        (*parts, column.name),
                        description(schema.name, table.name, column.name),
                        remote_column.get("comment"),
                    )
        result.message = "Remote comments processed; nonblank comments were preserved."
    except ConnectorError as error:
        # Source errors are already sanitized and never include bearer tokens, statements or credential-bearing URLs.
        result.message = f"{error.user_message}; completed remote changes remain and can be safely rerun."
        result.unavailable = expected - result.updated - result.preserved
    return result


def configured_update(db: Session, warehouse_id: str) -> RemoteDescriptionResult:
    # Only the source explicitly declared by the demo seed may lend its existing encrypted connection to this phase.
    from scripts.seed_unity_catalog_demo import SOURCE_CODE, SOURCE_TYPE

    source = db.scalar(select(SourceSystem).where(SourceSystem.code == SOURCE_CODE))
    if source is None:
        return RemoteDescriptionResult(
            message="Demo source is absent; run the local demo seed first."
        )
    if (
        source.environment != "demo"
        or source.source_type != SOURCE_TYPE
        or not source.is_active
    ):
        raise RuntimeError(
            "Remote descriptions require the active declared source with environment=demo."
        )
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    if (
        connection is None
        or not connection.is_enabled
        or not connection.encrypted_password
    ):
        return RemoteDescriptionResult(
            message="Unity Catalog connection or credentials are not configured; remote updates skipped."
        )
    if connection.connector_type != "unity_catalog":
        raise RuntimeError(
            "The declared demo source must use the existing unity_catalog connector."
        )
    password = decrypt_password(connection.encrypted_password)
    client = UnityCatalogRestClient(
        connection.host,
        connection.port,
        password.get_secret_value(),
        timeout_seconds=30,
    )
    try:
        return update_comments(client, warehouse_id)
    finally:
        client.close()
