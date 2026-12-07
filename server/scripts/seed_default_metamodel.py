"""Ensure the default technical metadata metamodel exists.

Safe to run repeatedly (for example after every deployment): it only creates
missing default definitions and never changes or deletes existing ones.

Usage:

    uv run python -m scripts.seed_default_metamodel
"""

from app.assets.default_metamodel import seed_default_metamodel
from app.core.database.session import engine


def main() -> None:
    with engine.begin() as connection:
        result = seed_default_metamodel(connection)
    print(
        f"Created {result.asset_types} asset types, "
        f"{result.relationship_types} relationship types, "
        f"{result.relationship_type_constraints} relationship type constraints and "
        f"{result.attribute_types} attribute types."
    )


if __name__ == "__main__":
    main()
