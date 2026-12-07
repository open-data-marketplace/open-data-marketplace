"""Read actual remote DuckDB dependency records; never parse SQL or treat foreign keys as data flow."""

from collections.abc import Iterator
from typing import TYPE_CHECKING

import duckdb

from app.connectors.duckdb_quack.mapping import external_id, qualified_name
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

if TYPE_CHECKING:
    from app.connectors.duckdb_quack.connector import DuckDBQuackMetadataConnector

QUERY = """WITH objects AS (
 SELECT database_name,schema_name,table_name AS name,table_oid AS oid,'table' AS kind FROM duckdb_tables() WHERE NOT internal AND NOT temporary
 UNION ALL SELECT database_name,schema_name,view_name,view_oid,'view' FROM duckdb_views() WHERE NOT internal AND NOT temporary)
 SELECT v.database_name AS down_database,v.schema_name AS down_schema,v.view_name AS down_name,
 d.objid AS dependency_oid,u.database_name AS up_database,u.schema_name AS up_schema,u.name AS up_name,u.kind AS up_kind,
 (SELECT COUNT(*) FROM objects x WHERE x.oid=v.view_oid) AS down_matches,
 (SELECT COUNT(*) FROM objects x WHERE x.oid=d.objid) AS up_matches
 FROM duckdb_views() v LEFT JOIN duckdb_dependencies() d ON d.refobjid=v.view_oid AND d.deptype='n'
 LEFT JOIN objects u ON u.oid=d.objid
 WHERE v.database_name={catalog} AND v.schema_name={schema} AND v.view_name={view} AND NOT v.internal AND NOT v.temporary
 ORDER BY d.objid"""


def capability() -> LineageCapability:
    # Tracking is opt-in at view creation and may not survive source reloads; an absent record is unknown coverage.
    return LineageCapability(
        supported=True,
        provider="duckdb_native_dependencies",
        label="DuckDB recorded view dependencies",
        granularity=["table", "view"],
        reason="Reads remote duckdb_dependencies(). Views must have been created with enable_view_dependencies enabled. Unrecorded view coverage is reported as partial; SQL definitions and foreign keys are not inferred as lineage.",
    )


def provider(adapter: "DuckDBQuackMetadataConnector") -> NativeDependencyProvider:
    # Queries use the existing Quack transport, TLS/token handling and bounded result batches.
    return NativeDependencyProvider(
        capability(),
        lambda identities, cancelled, deadline: read(
            adapter, identities, cancelled, deadline
        ),
    )


def read(
    adapter: "DuckDBQuackMetadataConnector", identities, cancelled, deadline
) -> Iterator[LineageObservation]:
    # Read only selected consumers and normalize source identities before shared scope enforcement.
    from app.connectors.duckdb_quack.connector import source_error

    try:
        if not identities:
            return
        with adapter._connect() as connection:
            incomplete = False
            for identity in identities:
                checkpoint(cancelled, deadline)
                catalog, schema, name = identity_parts(
                    identity, "duckdb", adapter.source, 3
                )
                found = False
                for row in adapter._rows(
                    connection, QUERY, catalog=catalog, schema=schema, view=name
                ):
                    checkpoint(cancelled, deadline)
                    found = True
                    if row["down_matches"] != 1 or row["up_matches"] != 1:
                        incomplete = True
                        continue
                    if row["dependency_oid"] is None or row["up_name"] is None:
                        incomplete = True
                        continue
                    up = (
                        str(row["up_database"]),
                        str(row["up_schema"]),
                        str(row["up_name"]),
                    )
                    down = (
                        str(row["down_database"]),
                        str(row["down_schema"]),
                        str(row["down_name"]),
                    )
                    yield LineageObservation(
                        upstream=LineageIdentity(
                            qualified_name=qualified_name(adapter.source, *up),
                            external_id=external_id(
                                adapter.source, str(row["up_kind"]), *up
                            ),
                        ),
                        downstream=LineageIdentity(
                            qualified_name=qualified_name(adapter.source, *down),
                            external_id=external_id(adapter.source, "view", *down),
                        ),
                        evidence="Native remote DuckDB duckdb_dependencies record",
                    )
                if not found:
                    raise DependencyCoverageError(
                        "unavailable", "dependency_object_unavailable"
                    )
            if incomplete:
                raise DependencyCoverageError(
                    "partial", "view_dependency_tracking_not_recorded"
                )
    except duckdb.Error as error:
        raise source_error(error) from None
