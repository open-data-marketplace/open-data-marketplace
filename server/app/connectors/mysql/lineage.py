"""MySQL 8.0.13+ native view-to-relation usage; names retain their connector-scoped identity."""

from collections.abc import Iterator
from hashlib import sha256
from typing import TYPE_CHECKING

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.connectors.lineage import (
    LineageCapability,
    LineageIdentity,
    LineageObservation,
)
from app.connectors.mysql.mapping import qualified_name
from app.connectors.native_lineage import (
    DependencyCoverageError,
    NativeDependencyProvider,
    checkpoint,
    identity_parts,
)

if TYPE_CHECKING:
    from app.connectors.mysql.connector import MySQLMetadataConnector

QUERY = """SELECT v.TABLE_SCHEMA AS down_schema,v.TABLE_NAME AS down_name,
 u.TABLE_SCHEMA AS up_schema,u.TABLE_NAME AS up_name
 FROM information_schema.VIEWS v LEFT JOIN information_schema.VIEW_TABLE_USAGE u
 ON u.VIEW_SCHEMA=v.TABLE_SCHEMA AND u.VIEW_NAME=v.TABLE_NAME
 WHERE v.TABLE_SCHEMA=:database AND v.TABLE_NAME=:name ORDER BY u.TABLE_SCHEMA,u.TABLE_NAME"""


def capability() -> LineageCapability:
    # Visibility is limited by the source account; collection remains additive rather than retiring absent evidence.
    return LineageCapability(
        supported=True,
        provider="mysql_view_table_usage",
        label="MySQL declared view dependencies",
        granularity=["table", "view"],
        reason="Reads VIEW_TABLE_USAGE on MySQL 8.0.13+. Only dependencies visible to the source account are available; runtime query/ETL lineage is not inferred.",
    )


def endpoint(source: str, database: str, name: str) -> LineageIdentity:
    # MySQL identities use the same canonical locator hash as metadata import.
    uri = qualified_name(source, database, name)
    return LineageIdentity(
        qualified_name=uri, external_id=sha256(uri.encode()).hexdigest()
    )


def provider(adapter: "MySQLMetadataConnector") -> NativeDependencyProvider:
    # The metadata phase and lineage share connector-owned TLS, credential handling and driver cleanup.
    return NativeDependencyProvider(
        capability(),
        lambda identities, cancelled, deadline: read(
            adapter, identities, cancelled, deadline
        ),
    )


def read(
    adapter: "MySQLMetadataConnector", identities, cancelled, deadline
) -> Iterator[LineageObservation]:
    # Read only selected consumers and normalize source identities before shared scope enforcement.
    if not identities:
        return
    engine = adapter._engine()
    try:
        with engine.connect() as connection:
            for identity in identities:
                checkpoint(cancelled, deadline)
                database, name = identity_parts(
                    identity, "mysql", adapter._source_system_code, 2
                )
                found = False
                with connection.execute(
                    text(QUERY), {"database": database, "name": name}
                ).mappings() as result:
                    while rows := result.fetchmany(adapter._batch_size):
                        for row in rows:
                            checkpoint(cancelled, deadline)
                            found = True
                            if (
                                row["up_schema"] is not None
                                and row["up_name"] is not None
                            ):
                                yield LineageObservation(
                                    upstream=endpoint(
                                        adapter._source_system_code,
                                        str(row["up_schema"]),
                                        str(row["up_name"]),
                                    ),
                                    downstream=endpoint(
                                        adapter._source_system_code,
                                        str(row["down_schema"]),
                                        str(row["down_name"]),
                                    ),
                                    evidence="Native MySQL INFORMATION_SCHEMA.VIEW_TABLE_USAGE dependency",
                                )
                if not found:
                    raise DependencyCoverageError(
                        "unavailable", "dependency_object_unavailable"
                    )
    except SQLAlchemyError as error:
        # A genuinely absent catalog is a version capability issue, never a successful empty result.
        if getattr(getattr(error, "orig", None), "errno", None) in {1109, 1146}:
            raise DependencyCoverageError(
                "unsupported", "dependency_catalog_unavailable"
            ) from None
        raise adapter._error(error) from None
    finally:
        engine.dispose()
