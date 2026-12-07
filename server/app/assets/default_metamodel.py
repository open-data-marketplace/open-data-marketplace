"""Default technical metadata metamodel: AssetTypes, relationships and attributes.

The seed only ensures that required default definitions exist. It never updates,
deactivates or deletes anything an administrator may have changed, and it never
touches custom definitions. It uses lightweight table definitions on a plain
connection so it can run from an Alembic migration as well as from the command
line (`python -m scripts.seed_default_metamodel`).
The PostgreSQL installation migrations keep their own frozen reference data and
do not import this runtime seed.

Only technical objects belong here; business and governance concepts are not
Asset types.
"""

from dataclasses import dataclass
from typing import NamedTuple

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.assets.model import AssetAttributeType


class DefaultAssetType(NamedTuple):
    code: str
    name: str
    description: str


class DefaultAttributeType(NamedTuple):
    asset_type_code: str
    code: str
    name: str
    data_type: str
    description: str


DEFAULT_ASSET_TYPES: tuple[DefaultAssetType, ...] = (
    DefaultAssetType(
        "system",
        "System",
        "A technical platform or application that provides or manages data.",
    ),
    DefaultAssetType(
        "database",
        "Database",
        "A logical or physical database containing structured data objects.",
    ),
    DefaultAssetType(
        "catalog",
        "Catalog",
        "A metadata namespace containing schemas and other technical data objects.",
    ),
    DefaultAssetType(
        "schema",
        "Schema",
        "A logical namespace used to organize technical data objects such as tables and views.",
    ),
    DefaultAssetType(
        "table",
        "Table",
        "A structured collection of data stored in rows and columns.",
    ),
    DefaultAssetType(
        "view",
        "View",
        "A virtual data object derived from one or more underlying data objects.",
    ),
    DefaultAssetType(
        "column",
        "Column",
        "An individual data field within a table, view or comparable structured data object.",
    ),
    DefaultAssetType(
        "file",
        "File",
        "A technical data object representing data stored as a file.",
    ),
    DefaultAssetType(
        "dashboard",
        "Dashboard",
        "An interactive visualization used to present metrics, insights and analytical information.",
    ),
    DefaultAssetType(
        "report",
        "Report",
        "A structured presentation of data or analytical information.",
    ),
    DefaultAssetType(
        "api",
        "API",
        "A technical interface through which data or functionality can be accessed programmatically.",
    ),
    DefaultAssetType(
        "ai_model",
        "AI Model",
        "A technical model used to perform machine learning or artificial intelligence tasks.",
    ),
)

# Append new kinds so existing default positions and every installed AssetType identity remain unchanged.
DEFAULT_ASSET_TYPES += (
    DefaultAssetType(
        "collection",
        "Collection",
        "A document-store dataset containing documents, not relational rows.",
    ),
    DefaultAssetType(
        "field",
        "Field",
        "A declared or observed document property identified by a canonical structured path.",
    ),
    DefaultAssetType(
        "volume",
        "Volume",
        "A storage container in a catalog schema for files and directories.",
    ),
    DefaultAssetType(
        "directory",
        "Directory",
        "A folder in a volume that can hold files and subdirectories.",
    ),
)

CONTAINS_CODE = "contains"
CONTAINS_NAME = "Contains"
CONTAINS_DESCRIPTION = (
    "Indicates that one technical Asset logically contains another technical Asset."
)
DATA_FLOW_CODE = "data_flow"
DATA_FLOW_NAME = "Data Flow"
DATA_FLOW_DESCRIPTION = (
    "Indicates that data in the source technical asset contributes to or is used "
    "to derive data in the target technical asset."
)

DEFAULT_CONTAINS_PAIRS: tuple[tuple[str, str], ...] = (
    ("system", "database"),
    ("system", "catalog"),
    ("database", "schema"),
    ("database", "table"),
    ("database", "view"),
    ("catalog", "schema"),
    ("schema", "table"),
    ("schema", "view"),
    ("table", "column"),
    ("view", "column"),
    ("system", "file"),
    ("system", "dashboard"),
    ("system", "report"),
    ("system", "api"),
    ("system", "ai_model"),
)

DEFAULT_CONTAINS_PAIRS += (
    ("database", "collection"),
    ("collection", "field"),
    ("view", "field"),
    ("schema", "volume"),
    ("volume", "directory"),
    ("volume", "file"),
    ("directory", "directory"),
    ("directory", "file"),
)

DEFAULT_DATA_FLOW_PAIRS: tuple[tuple[str, str], ...] = (
    ("table", "table"),
    ("table", "view"),
    ("view", "table"),
    ("view", "view"),
    ("column", "column"),
    ("collection", "collection"),
    ("collection", "view"),
    ("view", "collection"),
)

DEFAULT_ATTRIBUTE_TYPES: tuple[DefaultAttributeType, ...] = (
    DefaultAttributeType(
        "column", "data_type", "Data Type", "string", "Logical data type of the column."
    ),
    DefaultAttributeType(
        "column",
        "native_type",
        "Native Type",
        "text",
        "Data type as declared by the source platform.",
    ),
    DefaultAttributeType(
        "column", "nullable", "Nullable", "boolean", "Whether the column accepts nulls."
    ),
    DefaultAttributeType(
        "column", "precision", "Precision", "integer", "Numeric precision."
    ),
    DefaultAttributeType("column", "scale", "Scale", "integer", "Numeric scale."),
    DefaultAttributeType(
        "table",
        "table_type",
        "Table Type",
        "string",
        "Kind of table, such as managed or external.",
    ),
    DefaultAttributeType(
        "table", "row_count", "Row Count", "integer", "Number of rows in the table."
    ),
    DefaultAttributeType(
        "view",
        "view_type",
        "View Type",
        "string",
        "Kind of view, such as standard or materialized.",
    ),
    DefaultAttributeType(
        "file",
        "file_format",
        "File Format",
        "string",
        "Format of the file, such as csv or parquet.",
    ),
    DefaultAttributeType(
        "file", "file_size", "File Size", "integer", "Size of the file in bytes."
    ),
    DefaultAttributeType(
        "api",
        "protocol",
        "Protocol",
        "string",
        "Access protocol, such as REST or GraphQL.",
    ),
    DefaultAttributeType(
        "ai_model",
        "model_type",
        "Model Type",
        "string",
        "Kind of model, such as classification.",
    ),
)

DEFAULT_ATTRIBUTE_TYPES += (
    DefaultAttributeType(
        "field",
        "data_type",
        "BSON types",
        "string",
        "Declared and observed BSON type names; mixed types remain distinct.",
    ),
    DefaultAttributeType(
        "field",
        "native_type",
        "Native BSON types",
        "string",
        "Provider BSON types, not inferred SQL types.",
    ),
)

_asset_type = sa.table(
    "asset_type",
    sa.column("id", sa.Integer),
    sa.column("code", sa.String),
    sa.column("name", sa.String),
    sa.column("description", sa.Text),
    sa.column("is_active", sa.Boolean),
    sa.column("is_system_default", sa.Boolean),
    sa.column("sort_order", sa.Integer),
)
_relationship_type = sa.table(
    "asset_relationship_type",
    sa.column("id", sa.Integer),
    sa.column("code", sa.String),
    sa.column("name", sa.String),
    sa.column("description", sa.Text),
    sa.column("allow_self", sa.Boolean),
    sa.column("is_active", sa.Boolean),
    sa.column("is_system_default", sa.Boolean),
)
_constraint = sa.table(
    "asset_relationship_type_constraint",
    sa.column("id", sa.Integer),
    sa.column("relationship_type_id", sa.Integer),
    sa.column("source_asset_type_id", sa.Integer),
    sa.column("target_asset_type_id", sa.Integer),
)
_attribute_type = sa.table(
    "asset_attribute_type",
    sa.column("id", sa.Integer),
    sa.column("asset_type_id", sa.Integer),
    sa.column("code", sa.String),
    sa.column("name", sa.String),
    sa.column("description", sa.Text),
    # Restoring a deleted definition must bind the same native enum as ordinary Asset administration.
    sa.column("data_type", AssetAttributeType.__table__.c.data_type.type),
    sa.column("is_required", sa.Boolean),
    sa.column("is_multi_value", sa.Boolean),
    sa.column("sort_order", sa.Integer),
    sa.column("is_active", sa.Boolean),
)


@dataclass
class SeedResult:
    asset_types: int = 0
    relationship_types: int = 0
    relationship_type_constraints: int = 0
    attribute_types: int = 0


def seed_default_metamodel(connection: Connection) -> SeedResult:
    """Create missing default definitions by stable code without overwriting administrator edits."""
    result = SeedResult()
    asset_type_ids = _seed_asset_types(connection, result)
    _seed_contains(connection, asset_type_ids, result)
    _seed_data_flow(connection, asset_type_ids, result)
    _seed_attribute_types(connection, asset_type_ids, result)
    _seed_field_parent(connection, asset_type_ids, result)
    return result


def _seed_asset_types(connection: Connection, result: SeedResult) -> dict[str, int]:
    """Create missing Asset types and retain the identities of configured types."""
    existing = {
        row.code: row for row in connection.execute(sa.select(_asset_type)).all()
    }
    ids: dict[str, int] = {}
    for position, default in enumerate(DEFAULT_ASSET_TYPES, start=1):
        row = existing.get(default.code)
        if row is None:
            ids[default.code] = connection.execute(
                sa.insert(_asset_type)
                .values(
                    code=default.code,
                    name=default.name,
                    description=default.description,
                    is_active=True,
                    is_system_default=True,
                    sort_order=position,
                )
                .returning(_asset_type.c.id)
            ).scalar_one()
            result.asset_types += 1
            continue
        ids[default.code] = row.id
    return ids


def _seed_contains(
    connection: Connection,
    asset_type_ids: dict[str, int],
    result: SeedResult,
) -> None:
    """Install permitted containment defaults only when the relationship is absent."""
    _seed_relationship_type(
        connection,
        asset_type_ids,
        result,
        code=CONTAINS_CODE,
        name=CONTAINS_NAME,
        description=CONTAINS_DESCRIPTION,
        allowed_pairs=DEFAULT_CONTAINS_PAIRS,
    )


def _seed_data_flow(
    connection: Connection,
    asset_type_ids: dict[str, int],
    result: SeedResult,
) -> None:
    """Install defaults for data contributions between technical Assets."""
    _seed_relationship_type(
        connection,
        asset_type_ids,
        result,
        code=DATA_FLOW_CODE,
        name=DATA_FLOW_NAME,
        description=DATA_FLOW_DESCRIPTION,
        allowed_pairs=DEFAULT_DATA_FLOW_PAIRS,
    )


def _seed_relationship_type(
    connection: Connection,
    asset_type_ids: dict[str, int],
    result: SeedResult,
    *,
    code: str,
    name: str,
    description: str,
    allowed_pairs: tuple[tuple[str, str], ...],
) -> None:
    """Create a missing default relationship without resetting administrator edits."""
    row = connection.execute(
        sa.select(_relationship_type).where(_relationship_type.c.code == code)
    ).one_or_none()
    if row is not None:
        # Existing definitions and allowed pairs belong to administrators, including intentionally empty pairs.
        return
    type_id = connection.execute(
        sa.insert(_relationship_type)
        .values(
            code=code,
            name=name,
            description=description,
            allow_self=False,
            is_active=True,
            is_system_default=True,
        )
        .returning(_relationship_type.c.id)
    ).scalar_one()
    result.relationship_types += 1
    # A newly created relationship receives its canonical permitted Asset pairs once.
    for source_code, target_code in allowed_pairs:
        connection.execute(
            sa.insert(_constraint).values(
                relationship_type_id=type_id,
                source_asset_type_id=asset_type_ids[source_code],
                target_asset_type_id=asset_type_ids[target_code],
            )
        )
        result.relationship_type_constraints += 1


def _seed_attribute_types(
    connection: Connection, asset_type_ids: dict[str, int], result: SeedResult
) -> None:
    existing = {
        (row.asset_type_id, row.code)
        for row in connection.execute(
            sa.select(_attribute_type.c.asset_type_id, _attribute_type.c.code)
        )
    }
    positions: dict[str, int] = {}
    for default in DEFAULT_ATTRIBUTE_TYPES:
        position = positions[default.asset_type_code] = (
            positions.get(default.asset_type_code, 0) + 1
        )
        asset_type_id = asset_type_ids[default.asset_type_code]
        if (asset_type_id, default.code) in existing:
            continue
        connection.execute(
            sa.insert(_attribute_type).values(
                asset_type_id=asset_type_id,
                code=default.code,
                name=default.name,
                description=default.description,
                data_type=default.data_type,
                is_required=False,
                is_multi_value=False,
                sort_order=position,
                is_active=True,
            )
        )
        result.attribute_types += 1


def _seed_field_parent(
    connection: Connection, ids: dict[str, int], result: SeedResult
) -> None:
    # Nested navigation is distinct from direct dataset containment, preserving easy collection membership queries.
    relation = connection.scalar(
        sa.select(_relationship_type.c.id).where(
            _relationship_type.c.code == "field_parent"
        )
    )
    if relation is None:
        relation = connection.execute(
            sa.insert(_relationship_type)
            .values(
                code="field_parent",
                name="Parent field",
                description="Declared or observed nested field structure; not a foreign key or lineage edge",
                allow_self=False,
                is_active=True,
                is_system_default=True,
            )
            .returning(_relationship_type.c.id)
        ).scalar_one()
        result.relationship_types += 1
    exists = connection.scalar(
        sa.select(_constraint.c.id).where(
            _constraint.c.relationship_type_id == relation,
            _constraint.c.source_asset_type_id == ids["field"],
            _constraint.c.target_asset_type_id == ids["field"],
        )
    )
    if exists is None:
        connection.execute(
            sa.insert(_constraint).values(
                relationship_type_id=relation,
                source_asset_type_id=ids["field"],
                target_asset_type_id=ids["field"],
            )
        )
        result.relationship_type_constraints += 1
