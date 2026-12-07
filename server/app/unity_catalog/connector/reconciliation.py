"""Unity Catalog population evidence defines safe missing-container coverage."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.connectors.models import DiscoveryEnumeration
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_schemas import NAMESPACE_KINDS


def missing_boundaries(
    db: Session,
    source_id: int,
    run_id: int,
    enumerations: list[DiscoveryEnumeration],
    scope_roots: set[str],
) -> tuple[set[str], set[str], bool]:
    # Only Unity's explicit population evidence can prove that an entire earlier container disappeared.
    root_complete = any(
        item.container_identity is None
        and item.status == "complete"
        and "catalog" in item.asset_type_codes
        for item in enumerations
    )
    containers = list(
        db.scalars(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == source_id,
                DiscoveredContainer.kind.in_(NAMESPACE_KINDS),
            )
        )
    )
    observed = [row for row in containers if row.discovery_run_id == run_id]
    names = {row.qualified_name for row in observed}
    identities = {(row.kind, row.external_id) for row in observed if row.external_id}
    absent: set[str] = set()
    roots = set(scope_roots)
    for row in containers:
        # A complete metastore listing also covers previously imported roots absent from this run.
        if root_complete and row.kind == "catalog":
            roots.add(row.name)
        # A renamed, still-observed identity cannot prove its old children disappeared if the new scope is inaccessible.
        if row.qualified_name in names or (
            row.external_id and (row.kind, row.external_id) in identities
        ):
            continue
        if (root_complete and row.kind == "catalog") or any(
            item.covers(row.qualified_name, row.kind) for item in enumerations
        ):
            absent.add(row.qualified_name)
    return roots, absent, root_complete
