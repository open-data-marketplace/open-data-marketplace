"""Direct PostgreSQL view dependencies from rewrite/catalog identities, never SQL parsing."""

from collections.abc import Iterator
from time import monotonic
from typing import TYPE_CHECKING, cast

import psycopg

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
from app.connectors.postgresql.mapping import external_id, qualified_name

if TYPE_CHECKING:
    from app.connectors.postgresql.connector import PostgreSQLMetadataConnector

QUERY = """SELECT v.oid::bigint AS down_oid,v.relname AS down_name,vn.nspname AS down_schema,
 t.oid::bigint AS up_oid,t.relname AS up_name,tn.nspname AS up_schema
 FROM pg_class v JOIN pg_namespace vn ON vn.oid=v.relnamespace
 LEFT JOIN pg_rewrite r ON r.ev_class=v.oid AND r.rulename='_RETURN'
 LEFT JOIN pg_depend d ON d.classid='pg_rewrite'::regclass AND d.objid=r.oid
 AND d.refclassid='pg_class'::regclass AND d.deptype='n' AND d.refobjid<>v.oid
 LEFT JOIN pg_class t ON t.oid=d.refobjid AND t.relkind IN ('r','p','v','m','f')
 LEFT JOIN pg_namespace tn ON tn.oid=t.relnamespace
 WHERE vn.nspname=%s AND v.relname=%s AND v.relkind IN ('v','m')
 AND has_schema_privilege(vn.oid,'USAGE') AND has_table_privilege(v.oid,'SELECT')
 ORDER BY t.oid"""


def capability() -> LineageCapability:
    # pg_depend describes declared dependencies, not data movements executed by applications or procedures.
    return LineageCapability(
        supported=True,
        provider="postgresql_catalog_dependencies",
        label="PostgreSQL declared view dependencies",
        granularity=["table", "view"],
        reason="Reads direct view/materialized-view dependencies from pg_rewrite and pg_depend. Does not infer runtime ETL or function-body lineage.",
    )


def provider(adapter: "PostgreSQLMetadataConnector") -> NativeDependencyProvider:
    # Use the adapter's authenticated read-only connection and sanitized driver classification.
    return NativeDependencyProvider(
        capability(),
        lambda identities, cancelled, deadline: read(
            adapter, identities, cancelled, deadline
        ),
    )


def read(
    adapter: "PostgreSQLMetadataConnector", identities, cancelled, deadline
) -> Iterator[LineageObservation]:
    # Read only selected consumers and normalize source identities before shared scope enforcement.
    from app.connectors.postgresql.connector import source_error

    try:
        if not identities:
            return
        with adapter._connect() as connection:
            for identity in identities:
                checkpoint(cancelled, deadline)
                database, schema, name = identity_parts(
                    identity, "postgresql", adapter.source, 3
                )
                # Each catalog statement observes current provider IDs and obeys the remaining collection budget.
                milliseconds = max(
                    1,
                    min(
                        adapter.options.statement_timeout,
                        int((deadline - monotonic()) * 1000),
                    ),
                )
                connection.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    [str(milliseconds)],
                )
                with connection.cursor() as cursor:
                    cursor.execute(QUERY, (schema, name))
                    found = False
                    while rows := cursor.fetchmany(adapter.batch_size):
                        for row in rows:
                            checkpoint(cancelled, deadline)
                            found = True
                            if row["up_oid"] is None:
                                continue
                            yield LineageObservation(
                                upstream=LineageIdentity(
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
                                    ),
                                ),
                                downstream=LineageIdentity(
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
                                    ),
                                ),
                                evidence="Native PostgreSQL pg_rewrite/pg_depend dependency",
                            )
                    if not found:
                        raise DependencyCoverageError(
                            "unavailable", "dependency_object_unavailable"
                        )
    except psycopg.Error as error:
        raise source_error(error) from None
