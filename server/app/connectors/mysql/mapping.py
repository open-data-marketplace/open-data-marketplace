"""Pure normalization of MySQL INFORMATION_SCHEMA rows."""

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from hashlib import sha256
from typing import ClassVar, TypedDict
from urllib.parse import quote, unquote, urlsplit

from pydantic import JsonValue, SecretStr

from app.connectors.base import SyncPolicy
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import DiscoveredAsset, DiscoveryScope

SYSTEM_DATABASES = frozenset(
    {"information_schema", "mysql", "performance_schema", "sys"}
)


@dataclass(frozen=True)
class MySQLSyncPolicy(SyncPolicy):
    # Compatible adapters share scope rules while retaining distinct source identity namespaces.
    scheme: ClassVar[str] = "mysql"
    connector_code: ClassVar[str] = "mysql"
    source_system_code: str
    scope: DiscoveryScope
    options: dict[str, JsonValue]

    @property
    def included_types(self) -> list[str]:
        codes = ["database"]
        if self.scope.include_tables:
            codes.append("table")
        if self.scope.include_views:
            codes.append("view")
        if self.scope.include_columns and (
            self.scope.include_tables or self.scope.include_views
        ):
            codes.append("column")
        return codes

    @property
    def asset_order(self) -> Mapping[str, int]:
        return {"database": 0, "table": 1, "view": 1, "column": 2}

    def _parts(self, name: str) -> list[str]:
        url = urlsplit(name)
        parts = [unquote(part) for part in url.path.removeprefix("/").split("/")]
        if (
            url.scheme != self.scheme
            or url.netloc != self.source_system_code
            or url.query
            or url.fragment
            or not all(parts)
            or qualified_name(self.source_system_code, *parts, scheme=self.scheme)
            != name
        ):
            raise ConnectorDiscoveryError()
        database = parts[0]
        if (
            (self.scope.databases is not None and database not in self.scope.databases)
            or (self.scope.schemas is not None and database not in self.scope.schemas)
            or (
                database.lower() in SYSTEM_DATABASES
                and not self.options.get("include_system_databases")
            )
        ):
            raise ConnectorDiscoveryError()
        return parts

    def scope_root(self, qualified_name: str) -> str:
        return self._parts(qualified_name)[0]

    @property
    def root_asset_type(self) -> str:
        return "database"

    @property
    def root_scope_name(self) -> str:
        return "databases"

    def container(self, item: DiscoveredAsset) -> str | None:
        return (
            item.external_qualified_name.rsplit("/", 1)[0]
            if item.asset_type_code == "column"
            else None
        )

    def identity(self, item: DiscoveredAsset) -> tuple[str, str]:
        parts = self._parts(item.external_qualified_name)
        depth = {"database": 1, "table": 2, "view": 2, "column": 3}
        if (
            item.asset_type_code not in self.included_types
            or len(parts) != depth[item.asset_type_code]
        ):
            raise ConnectorDiscoveryError()
        return parts[0], sha256(
            item.external_qualified_name.encode("utf-8")
        ).hexdigest()

    def roots(self, scope_roots: set[str]) -> list[str]:
        return [
            qualified_name(self.source_system_code, database, scheme=self.scheme)
            for database in sorted(scope_roots)
        ]

    def includes_missing(
        self,
        asset_type_code: str,
        external_qualified_name: str,
        ownership: dict[str, JsonValue],
        scope_roots: set[str],
    ) -> bool:
        del external_qualified_name
        root = ownership.get("scope_root", ownership.get("database"))
        if (
            ownership.get("connector_type") != self.connector_code
            or root not in scope_roots
        ):
            return False
        return asset_type_code != "column" or (
            (ownership.get("container_type") == "table" and self.scope.include_tables)
            or (ownership.get("container_type") == "view" and self.scope.include_views)
        )


MetadataRow = Mapping[str, object]


def text_value(value: object) -> str:
    if not isinstance(value, str):
        raise ConnectorDiscoveryError()
    return value


def integer_value(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        raise ConnectorDiscoveryError()
    if int(value) != value:
        raise ConnectorDiscoveryError()
    return int(value)


def qualified_name(source_system_code: str, *names: str, scheme: str = "mysql") -> str:
    # Namespace remains adapter-owned; individual identifier components are encoded without altering spelling.
    return (
        scheme
        + "://"
        + "/".join(quote(name, safe="") for name in (source_system_code, *names))
    )


def safe_value(value: object, password: SecretStr) -> JsonValue:
    """Serialize source text without reflecting the runtime password or URL userinfo."""
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ConnectorDiscoveryError()
        return value
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, str):
        secret = password.get_secret_value()
        if secret:
            value = value.replace(secret, "[redacted]")
        return re.sub(r"([a-zA-Z][a-zA-Z0-9+.-]*://)[^/\s]*@", r"\1[redacted]@", value)
    raise ConnectorDiscoveryError()


class _AssetIdentity(TypedDict):
    external_qualified_name: str
    external_id: str


def _identity(
    source_system_code: str, *names: str, scheme: str = "mysql"
) -> _AssetIdentity:
    # Name-based identities are source scoped; neither compatible server types nor quoted names collapse.
    name = qualified_name(source_system_code, *names, scheme=scheme)
    return {
        "external_qualified_name": name,
        # MySQL exposes no stable IDs across renames. Hashing keeps catalogue
        # identity case-sensitive even under a case-insensitive MySQL collation.
        "external_id": sha256(name.encode("utf-8")).hexdigest(),
    }


def database_asset(
    source_system_code: str, row: MetadataRow, *, scheme: str = "mysql"
) -> DiscoveredAsset:
    # Preserve the compatible server's native database metadata in its own source namespace.
    database = text_value(row["schema_name"])
    return DiscoveredAsset(
        asset_type_code="database",
        name=database,
        **_identity(source_system_code, database, scheme=scheme),
        metadata_json={
            "character_set_name": text_value(row["default_character_set_name"]),
            "collation_name": text_value(row["default_collation_name"]),
        },
    )


def table_asset(
    source_system_code: str,
    database: str,
    row: MetadataRow,
    *,
    password: SecretStr,
    keys: dict[str, JsonValue],
    indexes: list[JsonValue] | None,
    include_relationships: bool,
    scheme: str = "mysql",
) -> DiscoveredAsset:
    # Normalize the shared dictionary shape without interpreting definitions or changing source types.
    name = text_value(row["table_name"])
    is_view = row["table_type"] in ("VIEW", "SYSTEM VIEW")
    metadata: dict[str, JsonValue] = {}
    attributes: dict[str, JsonValue]
    if is_view:
        attributes = {"view_type": "standard"}
        fields = ("is_updatable", "security_type", "check_option", "view_definition")
    else:
        attributes = {"table_type": text_value(row["table_type"])}
        if row["table_rows"] is not None:
            attributes["row_count"] = integer_value(row["table_rows"])
            metadata["row_count_is_estimated"] = True
        fields = ("engine", "table_collation", "create_options", "table_comment")
        for source, target in (
            ("data_length", "estimated_data_length"),
            ("index_length", "estimated_index_length"),
        ):
            if row[source] is not None:
                metadata[target] = integer_value(row[source])
        metadata.update(keys)
        if indexes is not None:
            metadata["indexes"] = indexes
    for field in fields:
        if field in row:
            metadata[field] = safe_value(row[field], password)
    return DiscoveredAsset(
        asset_type_code="view" if is_view else "table",
        name=name,
        **_identity(source_system_code, database, name, scheme=scheme),
        attributes=attributes,
        metadata_json=metadata,
        parent_external_qualified_name=(
            qualified_name(source_system_code, database, scheme=scheme)
            if include_relationships
            else None
        ),
    )


def column_asset(
    source_system_code: str,
    database: str,
    row: MetadataRow,
    *,
    password: SecretStr,
    include_relationships: bool,
    scheme: str = "mysql",
) -> DiscoveredAsset:
    # Technical type details and original column names remain provider-owned metadata.
    table = text_value(row["table_name"])
    name = text_value(row["column_name"])
    attributes: dict[str, JsonValue] = {
        "data_type": text_value(row["data_type"]),
        "native_type": text_value(row["column_type"]),
        "nullable": row["is_nullable"] == "YES",
    }
    for source, target in (
        ("numeric_precision", "precision"),
        ("numeric_scale", "scale"),
    ):
        if row[source] is not None:
            attributes[target] = integer_value(row[source])
    metadata = {
        field: safe_value(row[field], password)
        for field in (
            "ordinal_position",
            "character_maximum_length",
            "character_octet_length",
            "datetime_precision",
            "character_set_name",
            "collation_name",
            "column_default",
            "extra",
            "generation_expression",
            "column_key",
            "column_comment",
        )
    }
    return DiscoveredAsset(
        asset_type_code="column",
        name=name,
        **_identity(source_system_code, database, table, name, scheme=scheme),
        attributes=attributes,
        metadata_json=metadata,
        parent_external_qualified_name=(
            qualified_name(source_system_code, database, table, scheme=scheme)
            if include_relationships
            else None
        ),
    )


def key_metadata(
    source_system_code: str,
    rows: Sequence[MetadataRow],
    password: SecretStr,
    *,
    referential_constraints: Sequence[MetadataRow],
    scheme: str = "mysql",
) -> dict[str, dict[str, JsonValue]]:
    # Attach action rules by exact table and constraint identity, preserving the source's key column order.
    rules = {
        (text_value(rule["table_name"]), text_value(rule["constraint_name"])): rule
        for rule in referential_constraints
    }
    tables: dict[str, dict[str, JsonValue]] = {}
    foreign_keys: dict[tuple[str, str], dict[str, JsonValue]] = {}
    primary_keys: dict[str, dict[str, JsonValue]] = {}
    for row in rows:
        table = text_value(row["table_name"])
        name = text_value(row["constraint_name"])
        metadata = tables.setdefault(table, {"primary_key": None, "foreign_keys": []})
        column = text_value(row["column_name"])
        if row["constraint_type"] == "PRIMARY KEY":
            primary = primary_keys.setdefault(table, {"name": name, "columns": []})
            columns = primary["columns"]
            if not isinstance(columns, list):
                raise ConnectorDiscoveryError()
            columns.append(column)
            metadata["primary_key"] = primary
        elif row["constraint_type"] == "FOREIGN KEY":
            key = (table, name)
            if key not in foreign_keys:
                rule = rules.get(key, {})
                fk: dict[str, JsonValue] = {
                    "name": name,
                    "columns": [],
                    "referenced_database": text_value(row["referenced_table_schema"]),
                    "referenced_table": text_value(row["referenced_table_name"]),
                    "referenced_columns": [],
                    "column_mappings": [],
                    "update_rule": safe_value(rule.get("update_rule"), password),
                    "delete_rule": safe_value(rule.get("delete_rule"), password),
                }
                foreign_keys[key] = fk
                keys = metadata["foreign_keys"]
                if not isinstance(keys, list):
                    raise ConnectorDiscoveryError()
                keys.append(fk)
            fk = foreign_keys[key]
            target_column = text_value(row["referenced_column_name"])
            for field, value in (
                ("columns", column),
                ("referenced_columns", target_column),
            ):
                values = fk[field]
                if not isinstance(values, list):
                    raise ConnectorDiscoveryError()
                values.append(value)
            mappings = fk["column_mappings"]
            if not isinstance(mappings, list):
                raise ConnectorDiscoveryError()
            mappings.append(
                {
                    "source_external_qualified_name": qualified_name(
                        source_system_code,
                        text_value(row["table_schema"]),
                        table,
                        column,
                        scheme=scheme,
                    ),
                    "target_external_qualified_name": qualified_name(
                        source_system_code,
                        text_value(row["referenced_table_schema"]),
                        text_value(row["referenced_table_name"]),
                        target_column,
                        scheme=scheme,
                    ),
                    "ordinal_position": integer_value(row["ordinal_position"]),
                }
            )
    return tables


def index_metadata(
    rows: Sequence[MetadataRow], password: SecretStr
) -> dict[str, list[JsonValue]]:
    tables: dict[str, list[JsonValue]] = {}
    indexes: dict[tuple[str, str], dict[str, JsonValue]] = {}
    for row in rows:
        table = text_value(row["table_name"])
        name = text_value(row["index_name"])
        key = (table, name)
        if key not in indexes:
            index: dict[str, JsonValue] = {
                "name": name,
                "unique": integer_value(row["non_unique"]) == 0,
                "index_type": safe_value(row["index_type"], password),
                "comment": safe_value(row["index_comment"], password),
                "is_visible": row["is_visible"] == "YES",
                "columns": [],
            }
            indexes[key] = index
            tables.setdefault(table, []).append(index)
        columns = indexes[key]["columns"]
        if not isinstance(columns, list):
            raise ConnectorDiscoveryError()
        columns.append(
            {
                "name": safe_value(row["column_name"], password),
                "expression": safe_value(row["expression"], password),
                "ordinal_position": integer_value(row["seq_in_index"]),
                "prefix_length": safe_value(row["sub_part"], password),
                "collation": safe_value(row["collation"], password),
            }
        )
    return tables
