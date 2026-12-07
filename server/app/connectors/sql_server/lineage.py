"""Database-local SQL Server/Azure SQL expression dependencies with verified object generations."""

from collections.abc import Iterator
from typing import TYPE_CHECKING, cast
from urllib.parse import quote

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.connectors.errors import ConnectorPermissionError
from app.connectors.lineage import (
    LineageCapability,
    LineageIdentity,
    LineageObservation,
)
from app.connectors.native_lineage import (
    DependencyCoverageError,
    NativeDependencyProvider,
    checkpoint,
    identity_parts,
)
from app.connectors.sql_server.mapping import external_id, qualified_name

if TYPE_CHECKING:
    from app.connectors.sql_server.connector import SQLServerMetadataConnector

PERMISSIONS = "SELECT HAS_PERMS_BY_NAME(DB_NAME(),'DATABASE','VIEW DEFINITION') AS can_view,HAS_PERMS_BY_NAME('sys.sql_expression_dependencies','OBJECT','SELECT') AS can_read"
QUERY = """SELECT v.object_id AS down_oid,v.name AS down_name,s.name AS down_schema,v.create_date AS down_creation,
 d.referencing_id,d.referenced_server_name,d.referenced_database_name,d.referenced_schema_name,d.referenced_entity_name,
 u.object_id AS up_oid,u.name AS up_name,us.name AS up_schema,u.create_date AS up_creation,RTRIM(u.type) AS up_kind
 FROM sys.views v JOIN sys.schemas s ON s.schema_id=v.schema_id
 LEFT JOIN sys.sql_expression_dependencies d ON d.referencing_id=v.object_id AND d.referenced_class=1
 LEFT JOIN sys.objects u ON u.object_id=d.referenced_id LEFT JOIN sys.schemas us ON us.schema_id=u.schema_id
 WHERE s.name=:schema AND v.name=:name ORDER BY d.referenced_id"""


def capability() -> LineageCapability:
    # Permissions are verified during collection rather than presenting filtered empty results as complete.
    return LineageCapability(
        supported=True,
        provider="sql_server_expression_dependencies",
        label="SQL Server declared view dependencies",
        granularity=["table", "view"],
        reason="Reads sys.sql_expression_dependencies. Requires database VIEW DEFINITION and SELECT on that catalog. Dynamic SQL and procedure read/write direction are not inferred.",
    )


def provider(adapter: "SQLServerMetadataConnector") -> NativeDependencyProvider:
    # SQL Server and Azure SQL use the same database-scoped dependency contract.
    return NativeDependencyProvider(
        capability(),
        lambda identities, cancelled, deadline: read(
            adapter, identities, cancelled, deadline
        ),
    )


def read(
    adapter: "SQLServerMetadataConnector", identities, cancelled, deadline
) -> Iterator[LineageObservation]:
    # Read only selected consumers and normalize source identities before shared scope enforcement.
    from app.connectors.sql_server.connector import source_error

    try:
        if not identities:
            return
        with adapter._connection() as connection:
            permission = connection.execute(text(PERMISSIONS)).mappings().one()
            if not permission["can_view"] or not permission["can_read"]:
                raise ConnectorPermissionError()
            incomplete = False
            for identity in identities:
                checkpoint(cancelled, deadline)
                database, schema, name = identity_parts(
                    identity, "mssql", adapter.source, 3
                )
                found = False
                for row in adapter._rows(
                    connection, QUERY, {"schema": schema, "name": name}
                ):
                    checkpoint(cancelled, deadline)
                    found = True
                    downstream = LineageIdentity(
                        qualified_name=qualified_name(
                            adapter.source,
                            database,
                            str(row["down_schema"]),
                            str(row["down_name"]),
                        ),
                        external_id=external_id(
                            database,
                            "relation",
                            int(cast(int, row["down_oid"])),
                            str(row["down_creation"]),
                        ),
                    )
                    if row["referencing_id"] is None:
                        continue
                    remote_database = row["referenced_database_name"]
                    if (
                        row["referenced_server_name"] is not None
                        or remote_database is not None
                        and str(remote_database).casefold() != database.casefold()
                    ):
                        # No cross-database/server lookup or discovery occurs; shared resolution records an external endpoint.
                        names = (
                            str(row["referenced_server_name"] or ""),
                            str(remote_database or ""),
                            str(row["referenced_schema_name"] or ""),
                            str(row["referenced_entity_name"] or ""),
                        )
                        upstream = LineageIdentity(
                            qualified_name="mssql://__external__/"
                            + "/".join(quote(n, safe="") for n in names)
                        )
                    elif row["up_oid"] is None:
                        incomplete = True
                        continue
                    elif row["up_kind"] not in {"U", "V"}:
                        continue
                    else:
                        upstream = LineageIdentity(
                            qualified_name=qualified_name(
                                adapter.source,
                                database,
                                str(row["up_schema"]),
                                str(row["up_name"]),
                            ),
                            external_id=external_id(
                                database,
                                "relation",
                                int(cast(int, row["up_oid"])),
                                str(row["up_creation"]),
                            ),
                        )
                    yield LineageObservation(
                        upstream=upstream,
                        downstream=downstream,
                        evidence="Native SQL Server sys.sql_expression_dependencies dependency",
                    )
                if not found:
                    raise DependencyCoverageError(
                        "unavailable", "dependency_object_unavailable"
                    )
            if incomplete:
                raise DependencyCoverageError("partial", "unresolved_native_dependency")
    except DBAPIError as error:
        raise source_error(error) from None
