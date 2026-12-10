"""Pure mappings from Unity Catalog API objects to normalized discovery assets."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from typing import TYPE_CHECKING, Literal, TypedDict
from urllib.parse import quote, unquote, urlsplit

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationError,
    field_validator,
    model_validator,
)

from app.connectors.base import SyncPolicy
from app.connectors.errors import ConnectorConfigurationError, ConnectorDiscoveryError
from app.connectors.models import DiscoveredAsset, DiscoveryScope

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from app.assets.model import Asset, AssetType
    from app.connectors.models import DiscoveryEnumeration


class _ApiModel(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=True)

    @model_validator(mode="before")
    @classmethod
    def consistent_aliases(cls, value: object) -> object:
        # Conflicting native-ID aliases are contradictory provider assertions, never a choice of convenience.
        if isinstance(value, dict):
            field = {"CatalogInfo": "catalog_id", "SchemaInfo": "schema_id"}.get(
                cls.__name__
            )
            if (
                field is not None
                and field in value
                and "id" in value
                and value[field] != value["id"]
            ):
                raise ValueError("Conflicting provider identifiers")
        return value


class CatalogInfo(_ApiModel):
    name: str
    catalog_id: str | None = Field(
        default=None, validation_alias=AliasChoices("catalog_id", "id")
    )
    catalog_type: str | None = None
    comment: str | None = None


class SchemaInfo(_ApiModel):
    name: str
    schema_id: str | None = Field(
        default=None, validation_alias=AliasChoices("schema_id", "id")
    )
    comment: str | None = None


class ColumnInfo(_ApiModel):
    # Ignore empty type spellings so a partial observation cannot clear a retained type.
    @field_validator("type_name", "type_text", mode="before")
    @classmethod
    def usable_type(cls, value: object) -> object:
        return None if isinstance(value, str) and not value.strip() else value

    name: str
    column_id: str | int | None = None
    type_name: str | None = None
    type_text: str | None = None
    nullable: bool | None = None
    type_precision: int | None = None
    type_scale: int | None = None
    position: int | None = None
    comment: str | None = None


class TableInfo(_ApiModel):
    name: str
    table_id: str | None = None
    metastore_id: str | None = Field(default=None, min_length=1, max_length=700)
    table_type: str
    data_source_format: str | None = None
    created_at: int | None = None
    updated_at: int | None = None
    comment: str | None = None
    view_definition: str | None = None


# Explicit provider kinds prevent unfamiliar objects from being silently imported as tables.
TABLE_TYPES = frozenset(
    {
        "MANAGED",
        "EXTERNAL",
        "MANAGED_SHALLOW_CLONE",
        "EXTERNAL_SHALLOW_CLONE",
        "FOREIGN",
        "STREAMING_TABLE",
    }
)
VIEW_TYPES = frozenset({"VIEW", "MATERIALIZED_VIEW", "METRIC_VIEW"})


def object_kind(provider_type: object) -> Literal["table", "view"] | None:
    # Materialized and metric views retain their provider kind while sharing Marketplace's View type.
    if isinstance(provider_type, str):
        if provider_type in TABLE_TYPES:
            return "table"
        if provider_type in VIEW_TYPES:
            return "view"
    return None


class _AssetIdentity(TypedDict):
    external_qualified_name: str
    external_id: str


class _Description(TypedDict, total=False):
    description: str | None


def _description(
    value: CatalogInfo | SchemaInfo | TableInfo | ColumnInfo,
) -> _Description:
    # Presence survives normalization and staging, so an omitted source comment never becomes an explicit clear.
    return {"description": value.comment} if "comment" in value.model_fields_set else {}


def _parse[ApiModel: BaseModel](
    model: type[ApiModel], value: dict[str, object]
) -> ApiModel:
    try:
        return model.model_validate(value)
    except ValidationError:
        raise ConnectorDiscoveryError() from None


# A literal colon cannot occur in a canonical table locator segment.
VOLUME_MARKER = ":volume:"


def qualified_name(source_system_code: str, *names: str) -> str:
    return "unity_catalog://" + "/".join(
        quote(name, safe="") for name in (source_system_code, *names)
    )


def provider_identity(namespace: str, native_id: str) -> str:
    # Provider IDs are opaque and case-sensitive; type namespaces separate catalogs/schemas from shared table/view IDs.
    if not native_id.strip() or len(native_id) > 700:
        raise ConnectorDiscoveryError()
    return "uc:" + namespace + ":id:" + sha256(native_id.encode()).hexdigest()


def _identity(
    source_system_code: str, names: tuple[str, ...], native_id: str | None
) -> _AssetIdentity:
    # Source registration scopes the token; locators are encoded without changing original names.
    name = qualified_name(source_system_code, *names)
    namespace = {1: "catalog", 2: "schema", 3: "object", 4: "column"}[len(names)]
    return {
        "external_qualified_name": name,
        "external_id": provider_identity(namespace, native_id)
        if native_id is not None
        else "uc:" + namespace + ":name:" + sha256(name.encode()).hexdigest(),
    }


def catalog_asset(source_system_code: str, value: dict[str, object]) -> DiscoveredAsset:
    catalog = _parse(CatalogInfo, value)
    assert isinstance(catalog, CatalogInfo)
    metadata: dict[str, JsonValue] = {}
    if catalog.catalog_type is not None:
        metadata["catalog_type"] = catalog.catalog_type
    if catalog.catalog_id is not None:
        metadata["catalog_id"] = catalog.catalog_id
    return DiscoveredAsset(
        asset_type_code="catalog",
        name=catalog.name,
        **_description(catalog),
        **_identity(source_system_code, (catalog.name,), catalog.catalog_id),
        metadata_json=metadata,
    )


def schema_asset(
    source_system_code: str,
    catalog_name: str,
    value: dict[str, object],
    *,
    include_relationships: bool,
) -> DiscoveredAsset:
    schema = _parse(SchemaInfo, value)
    assert isinstance(schema, SchemaInfo)
    names = (catalog_name, schema.name)
    metadata: dict[str, JsonValue] = {}
    if schema.schema_id is not None:
        metadata["schema_id"] = schema.schema_id
    return DiscoveredAsset(
        asset_type_code="schema",
        name=schema.name,
        **_description(schema),
        **_identity(source_system_code, names, schema.schema_id),
        metadata_json=metadata,
        parent_external_qualified_name=(
            qualified_name(source_system_code, catalog_name)
            if include_relationships
            else None
        ),
    )


def table_asset(
    source_system_code: str,
    catalog_name: str,
    schema_name: str,
    value: dict[str, object],
    *,
    include_relationships: bool,
    include_view_definitions: bool = False,
) -> DiscoveredAsset:
    # Disabled collection ignores embedded SQL without parsing, retaining or requesting a definition separately.
    if not include_view_definitions:
        value = {key: item for key, item in value.items() if key != "view_definition"}
    table = _parse(TableInfo, value)
    assert isinstance(table, TableInfo)
    kind = object_kind(table.table_type)
    if kind is None:
        raise ConnectorDiscoveryError()
    names = (catalog_name, schema_name, table.name)
    metadata: dict[str, JsonValue] = {"table_type": table.table_type}
    if table.table_id is not None:
        metadata["table_id"] = table.table_id
    # Keep provider timestamps separate from Marketplace's own Asset lifecycle timestamps.
    for key, observed in (
        ("metastore_id", table.metastore_id),
        ("data_source_format", table.data_source_format),
        ("provider_created_at_ms", table.created_at),
        ("provider_updated_at_ms", table.updated_at),
    ):
        if observed is not None:
            metadata[key] = observed
    # Definitions use the existing source-owned property convention and are never retained by default.
    if (
        kind == "view"
        and include_view_definitions
        and "view_definition" in table.model_fields_set
    ):
        metadata["view_definition"] = table.view_definition
    return DiscoveredAsset(
        asset_type_code=kind,
        name=table.name,
        **_description(table),
        **_identity(source_system_code, names, table.table_id),
        attributes={"view_type" if kind == "view" else "table_type": table.table_type},
        metadata_json=metadata,
        parent_external_qualified_name=(
            qualified_name(source_system_code, catalog_name, schema_name)
            if include_relationships
            else None
        ),
    )


def column_asset(
    source_system_code: str,
    catalog_name: str,
    schema_name: str,
    table_name: str,
    column: ColumnInfo,
    *,
    include_relationships: bool,
) -> DiscoveredAsset:
    names = (catalog_name, schema_name, table_name, column.name)
    # Either spelling can make a column usable. Keep their provenance separate so a redacted
    # spelling cannot overwrite a retained value or appear as a type change on a release.
    attributes: dict[str, JsonValue] = {}
    if column.type_name is not None:
        attributes["data_type"] = column.type_name
    if column.type_text is not None:
        attributes["native_type"] = column.type_text
    if "nullable" in column.model_fields_set:
        attributes["nullable"] = column.nullable
    if "type_precision" in column.model_fields_set:
        attributes["precision"] = column.type_precision
    if "type_scale" in column.model_fields_set:
        attributes["scale"] = column.type_scale
    metadata: dict[str, JsonValue] = {}
    if "position" in column.model_fields_set:
        metadata["position"] = column.position
    return DiscoveredAsset(
        asset_type_code="column",
        name=column.name,
        **_description(column),
        **_identity(source_system_code, names, None),
        attributes=attributes,
        metadata_json=metadata,
        parent_external_qualified_name=(
            qualified_name(source_system_code, catalog_name, schema_name, table_name)
            if include_relationships
            else None
        ),
    )


def provider_table_name(parts: tuple[str, str, str] | list[str]) -> str:
    # Databricks accepts a qualified identifier, not the connector's URI encoding.
    return ".".join(
        "`" + part.replace("`", "``") + "`"
        if any(c in part for c in ".`") or any(c.isspace() for c in part)
        else part
        for part in parts
    )


def missing_metadata_fields(value: dict[str, object]) -> tuple[str, ...]:
    # Both setup and scans use the same object and column contracts for typed metadata.
    missing = []
    if not isinstance(value.get("name"), str) or not value["name"]:
        missing.append("name")
    if object_kind(value.get("table_type")) is None:
        missing.append("table_type")
    columns = value.get("columns")
    if not isinstance(columns, list) or not columns:
        missing.append("columns")
    else:
        seen: set[str] = set()
        for column in columns:
            try:
                parsed = ColumnInfo.model_validate(column)
            except ValidationError:
                missing.append("columns.name or invalid column metadata")
                continue
            if not parsed.name.strip() or parsed.name in seen:
                missing.append("columns.name")
            seen.add(parsed.name)
            if not (parsed.type_name or parsed.type_text):
                missing.append("columns.type_name or columns.type_text")
    return tuple(dict.fromkeys(missing))


def population_visibility(
    authoritative: bool, *, browse_only: bool
) -> tuple[str, str | None]:
    # Pagination describes the visible result set. Only independent source authority permits absence claims.
    if browse_only:
        return "limited", "browse_only_visibility"
    if not authoritative:
        return "limited", "visibility_unverified"
    return "complete", None


def column_assets(
    source_system_code: str,
    catalog_name: str,
    schema_name: str,
    table_value: dict[str, object],
    *,
    include_relationships: bool,
) -> Iterator[DiscoveredAsset]:
    table = _parse(TableInfo, table_value)
    assert isinstance(table, TableInfo)
    if object_kind(table.table_type) is None:
        raise ConnectorDiscoveryError()
    # Some view providers omit output columns; incomplete enumeration must not mark old columns missing.
    columns = table_value.get("columns")
    if not isinstance(columns, list):
        raise ConnectorDiscoveryError()
    # One malformed row blocks authoritative coverage while healthy columns remain importable.
    for value in columns:
        try:
            column = ColumnInfo.model_validate(value)
        except ValidationError:
            continue
        if not column.name.strip():
            continue
        item = column_asset(
            source_system_code,
            catalog_name,
            schema_name,
            table.name,
            column,
            include_relationships=include_relationships,
        )
        # Native column IDs are parent-scoped; name-only columns survive parent moves, never a column rename.
        parent = _identity(
            source_system_code, (catalog_name, schema_name, table.name), table.table_id
        )["external_id"]
        column_key = (
            str(column.column_id) if column.column_id is not None else column.name
        )
        item = item.model_copy(
            update={
                "external_id": "uc:column:"
                + ("id:" if column.column_id is not None else "name:")
                + sha256((parent + "\0" + column_key).encode()).hexdigest(),
                "metadata_json": {
                    **(item.metadata_json or {}),
                    "column_id": column.column_id,
                    "parent_identity": parent,
                },
            }
        )
        yield item


@dataclass(frozen=True)
class UnityCatalogSyncPolicy(SyncPolicy):
    source_system_code: str
    scope: DiscoveryScope
    options: dict[str, JsonValue]
    include_volumes: bool = False

    @property
    def strict_provider_identity(self) -> bool:
        # A reused locator is never proof that a replacement owns its predecessor's governance.
        return True

    @property
    def managed_field_ownership(self) -> bool:
        # Provider observations must preserve steward overrides and omitted metadata.
        return True

    @property
    def observed_parents_must_be_discovered(self) -> bool:
        # A provider identity may never adopt a manually registered parent by its name.
        return True

    @property
    def replace_owned_containment(self) -> bool:
        # A verified same-ID move replaces only this source's previous containment.
        return True

    def lineage_identity_observed(self, asset: "Asset", seen_at: datetime) -> bool:
        # Current provider observations disambiguate reused Unity locators without adopting manual Assets.
        return asset.origin == "discovered" and asset.last_seen_at == seen_at

    def identity_base(
        self, item: DiscoveredAsset, external_id: str | None
    ) -> str | None:
        # Name-only generations retain the original provider claim separately from their lifecycle suffix.
        return (
            external_id.split(":g:", 1)[0]
            if external_id is not None
            else item.external_id
        )

    def match_asset(
        self,
        db: "Session",
        source_id: int,
        run_id: int,
        item: DiscoveredAsset,
        parent: "Asset | None",
        asset_type: "AssetType",
    ) -> tuple["Asset | None", str | None]:
        # Provider UUIDs, name-only generations and supported type evolution remain Unity-owned rules.
        from app.unity_catalog.connector.identity import evolve_type, match

        existing, external_id = match(db, source_id, run_id, item, parent)
        if existing is not None:
            evolve_type(db, existing, asset_type)
        return existing, external_id

    def missing_boundaries(
        self,
        db: "Session",
        source_id: int,
        run_id: int,
        enumerations: list["DiscoveryEnumeration"],
        scope_roots: set[str],
    ) -> tuple[set[str], set[str], bool]:
        # Only complete Unity population evidence can prove absence of an earlier catalog/schema.
        from app.unity_catalog.connector.reconciliation import missing_boundaries

        return missing_boundaries(db, source_id, run_id, enumerations, scope_roots)

    def __post_init__(self) -> None:
        if self.scope.databases is not None:
            raise ConnectorConfigurationError()

    @property
    def included_types(self) -> list[str]:
        included = ["catalog", "schema"]
        if self.include_volumes:
            included.extend(("volume", "directory", "file"))
        if self.scope.include_tables:
            included.append("table")
        if self.scope.include_views:
            included.append("view")
        if self.scope.include_columns and (
            self.scope.include_tables or self.scope.include_views
        ):
            included.append("column")
        return included

    @property
    def asset_order(self) -> dict[str, int]:
        order = {"catalog": 0, "schema": 1, "table": 2, "view": 2, "column": 3}
        if self.include_volumes:
            # A volume and each directory are emitted before their children.
            order.update(volume=2, directory=3, file=4)
        return order

    @property
    def root_asset_type(self) -> str:
        return "catalog"

    @property
    def root_scope_name(self) -> str:
        return "catalogs"

    def _parts(self, name: str) -> list[str]:
        scheme, separator, remainder = name.partition("://")
        if separator != "://" or scheme != "unity_catalog":
            raise ConnectorDiscoveryError()
        try:
            url = urlsplit(f"unitycatalog://{remainder}")
        except ValueError:
            raise ConnectorDiscoveryError() from None
        encoded = url.path.removeprefix("/").split("/")
        is_volume = len(encoded) >= 3 and encoded[2].startswith(VOLUME_MARKER)
        if is_volume:
            encoded[2] = encoded[2].removeprefix(VOLUME_MARKER)
        parts = [unquote(part) for part in encoded]
        canonical = qualified_name(self.source_system_code, *parts)
        if is_volume:
            prefix = qualified_name(self.source_system_code, *parts[:2]) + "/"
            canonical = prefix + VOLUME_MARKER + canonical[len(prefix) :]
        if (
            url.scheme != "unitycatalog"
            or url.netloc != self.source_system_code
            or url.query
            or url.fragment
            or not all(parts)
            or canonical != name
        ):
            raise ConnectorDiscoveryError()
        catalog = parts[0]
        if self.scope.catalogs is not None and catalog not in self.scope.catalogs:
            raise ConnectorDiscoveryError()
        if len(parts) > 1 and self.scope.schemas is not None:
            if parts[1] not in self.scope.schemas:
                raise ConnectorDiscoveryError()
        return parts

    def tag_parts(self, locator: str) -> list[str]:
        # Tags use provider names, but only after validating the persisted canonical locator.
        return self._parts(locator)

    def scope_root(self, qualified_name_value: str) -> str:
        return self._parts(qualified_name_value)[0]

    def container(self, item: DiscoveredAsset) -> str | None:
        if item.asset_type_code == "column":
            return item.external_qualified_name.rsplit("/", 1)[0]
        return None

    @staticmethod
    def _matches_type(kind: str, name: str, parts: list[str]) -> bool:
        # Volume paths share catalog and schema policy but cannot impersonate relational objects.
        volume = name.split("://", 1)[1].split("/")[3:4]
        if volume and volume[0].startswith(VOLUME_MARKER):
            return (kind == "volume" and len(parts) == 3) or (
                kind in {"directory", "file"} and len(parts) >= 4
            )
        return len(parts) == {
            "catalog": 1,
            "schema": 2,
            "table": 3,
            "view": 3,
            "column": 4,
        }.get(kind)

    def identity(self, item: DiscoveredAsset) -> tuple[str, str]:
        parts = self._parts(item.external_qualified_name)
        if (
            item.asset_type_code not in self.included_types
            or not self._matches_type(
                item.asset_type_code, item.external_qualified_name, parts
            )
            or parts[-1] != item.name
        ):
            raise ConnectorDiscoveryError()
        external_id = (
            item.external_id
            or sha256(item.external_qualified_name.encode("utf-8")).hexdigest()
        )
        return parts[0], external_id

    def roots(self, scope_roots: set[str]) -> list[str]:
        return [
            qualified_name(self.source_system_code, catalog)
            for catalog in sorted(scope_roots)
        ]

    def includes_missing(
        self,
        asset_type_code: str,
        external_qualified_name: str,
        ownership: dict[str, JsonValue],
        scope_roots: set[str],
    ) -> bool:
        scope_root = ownership.get("scope_root")
        if (
            ownership.get("connector_type") != "unity_catalog"
            or not isinstance(scope_root, str)
            or scope_root not in scope_roots
            or asset_type_code not in self.included_types
        ):
            return False
        try:
            parts = self._parts(external_qualified_name)
        except ConnectorDiscoveryError:
            return False
        if parts[0] != scope_root:
            return False
        if not self._matches_type(asset_type_code, external_qualified_name, parts):
            return False
        if asset_type_code in {"volume", "directory", "file"}:
            return True
        if asset_type_code == "column":
            return self.scope.include_columns and (
                (
                    ownership.get("container_type") == "table"
                    and self.scope.include_tables
                )
                or (
                    ownership.get("container_type") == "view"
                    and self.scope.include_views
                )
            )
        if asset_type_code == "table":
            return self.scope.include_tables
        if asset_type_code == "view":
            return self.scope.include_views
        return (asset_type_code == "catalog" and len(parts) == 1) or (
            asset_type_code == "schema" and len(parts) == 2
        )
