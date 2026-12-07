"""Initialize required confidentiality records in the caller's transaction."""

from sqlalchemy import Integer, String, Text, column, select, table
from sqlalchemy.engine import Connection

from app.classifications.definitions import CLASSIFICATIONS, validate_definition

# A frozen Core projection keeps historical migrations independent of future ORM columns.
_reference_table = table(
    "classifications",
    column("code", String(32)),
    column("name", String(100)),
    column("rank", Integer),
    column("description", Text),
)


def initialize_classifications(connection: Connection) -> int:
    # Preflight all existing definitions before inserting anything; never repair conflicts silently.
    reference_table = _reference_table
    existing = connection.execute(select(reference_table)).mappings().all()
    for row in existing:
        try:
            validate_definition(row["code"], row["name"], row["rank"])
        except ValueError as exc:
            raise RuntimeError(
                f"Conflicting confidentiality reference data: {row['code']!r}, rank {row['rank']!r}"
            ) from exc
    codes = {row["code"] for row in existing}
    if len(codes) != len(existing) or len({row["rank"] for row in existing}) != len(
        existing
    ):
        raise RuntimeError("Duplicate confidentiality reference codes or ranks")
    missing = [item for item in CLASSIFICATIONS if item.code not in codes]
    for item in missing:
        # Preserve matching records exactly, including IDs, descriptions and timestamps.
        connection.execute(
            reference_table.insert().values(
                code=item.code,
                name=item.name,
                rank=item.rank,
                description=item.description,
            )
        )
    return len(missing)
