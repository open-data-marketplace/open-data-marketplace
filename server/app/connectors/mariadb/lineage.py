"""MariaDB native dependency availability is distinct from MySQL protocol compatibility."""

from app.connectors.lineage import LineageCapability


def capability() -> LineageCapability:
    # MariaDB 11.8 exposes view SQL but not a native view-dependency catalog; parsing it would be different provenance.
    return LineageCapability(
        reason="MariaDB 11.8 does not expose a native view-dependency catalog such as MySQL VIEW_TABLE_USAGE. SQL definitions alone are not native lineage; a separately labeled SQL-derived or source-emitted lineage integration would be required."
    )
