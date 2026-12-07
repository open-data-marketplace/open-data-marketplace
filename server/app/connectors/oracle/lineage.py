"""Oracle ALL_DEPENDENCIES with local owner/object identities and no database-link traversal."""

from collections.abc import Iterator
from typing import TYPE_CHECKING, cast
from urllib.parse import quote

import oracledb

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
from app.connectors.oracle.mapping import external_id, qualified_name

if TYPE_CHECKING:
    from app.connectors.oracle.connector import OracleMetadataConnector

QUERY = """SELECT v.object_id AS down_oid,v.created AS down_creation,v.owner AS down_schema,v.object_name AS down_name,
 d.name AS dependency_name,d.referenced_owner,d.referenced_name,d.referenced_link_name,
 COALESCE(mv.object_id,u.object_id) AS up_oid,COALESCE(mv.created,u.created) AS up_creation
 FROM all_objects v LEFT JOIN all_dependencies d ON d.owner=v.owner AND d.name=v.object_name AND d.type=v.object_type
 AND d.referenced_type IN ('TABLE','VIEW','MATERIALIZED VIEW')
 LEFT JOIN all_objects u ON u.owner=d.referenced_owner AND u.object_name=d.referenced_name AND u.object_type=d.referenced_type AND u.subobject_name IS NULL
 LEFT JOIN all_objects mv ON mv.owner=d.referenced_owner AND mv.object_name=d.referenced_name AND mv.object_type='MATERIALIZED VIEW' AND mv.subobject_name IS NULL
 WHERE v.owner=:owner AND v.object_name=:name AND v.object_type IN ('VIEW','MATERIALIZED VIEW') AND v.subobject_name IS NULL
 ORDER BY d.referenced_owner,d.referenced_name"""


def capability() -> LineageCapability:
    # ALL_* access avoids demanding DBA catalog grants or accessing unrelated source data.
    return LineageCapability(
        supported=True,
        provider="oracle_all_dependencies",
        label="Oracle declared view dependencies",
        granularity=["table", "view"],
        reason="Reads direct visible view/materialized-view dependencies from ALL_DEPENDENCIES and ALL_OBJECTS. Database links are skipped; runtime PL/SQL/ETL lineage is not inferred.",
    )


def provider(adapter: "OracleMetadataConnector") -> NativeDependencyProvider:
    # Reuse normal Thin-mode credentials, call timeouts and fixed Oracle error classifications.
    return NativeDependencyProvider(
        capability(),
        lambda identities, cancelled, deadline: read(
            adapter, identities, cancelled, deadline
        ),
    )


def read(
    adapter: "OracleMetadataConnector", identities, cancelled, deadline
) -> Iterator[LineageObservation]:
    # Read only selected consumers and normalize source identities before shared scope enforcement.
    from app.connectors.oracle.connector import source_error

    try:
        if not identities:
            return
        with adapter._connect() as connection:
            incomplete = False
            for identity in identities:
                checkpoint(cancelled, deadline)
                service, owner, name = identity_parts(
                    identity, "oracle", adapter.source, 3
                )
                found = False
                for row in adapter._rows(
                    connection, QUERY, {"owner": owner, "name": name}
                ):
                    checkpoint(cancelled, deadline)
                    found = True
                    if row["dependency_name"] is None:
                        continue
                    downstream = LineageIdentity(
                        qualified_name=qualified_name(
                            adapter.source,
                            service,
                            str(row["down_schema"]),
                            str(row["down_name"]),
                        ),
                        external_id=external_id(
                            service,
                            "relation",
                            int(cast(int, row["down_oid"])),
                            str(row["down_creation"]),
                        ),
                    )
                    if row["referenced_link_name"] is not None:
                        upstream = LineageIdentity(
                            qualified_name="oracle://__external__/"
                            + "/".join(
                                quote(str(row[key] or ""), safe="")
                                for key in (
                                    "referenced_link_name",
                                    "referenced_owner",
                                    "referenced_name",
                                )
                            )
                        )
                    elif row["up_oid"] is None:
                        incomplete = True
                        continue
                    else:
                        upstream = LineageIdentity(
                            qualified_name=qualified_name(
                                adapter.source,
                                service,
                                str(row["referenced_owner"]),
                                str(row["referenced_name"]),
                            ),
                            external_id=external_id(
                                service,
                                "relation",
                                int(cast(int, row["up_oid"])),
                                str(row["up_creation"]),
                            ),
                        )
                    yield LineageObservation(
                        upstream=upstream,
                        downstream=downstream,
                        evidence="Native Oracle ALL_DEPENDENCIES dependency",
                    )
                if not found:
                    raise DependencyCoverageError(
                        "unavailable", "dependency_object_unavailable"
                    )
            if incomplete:
                raise DependencyCoverageError("partial", "unresolved_native_dependency")
    except oracledb.Error as error:
        raise source_error(error) from None
